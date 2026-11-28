from app.repository.base import Audience, Group, NewGroup
from app.repository.files.base import alive, locked
from app.repository.files.store import decode_time, encode_time
from app.repository.models import new_id, utcnow

_GROUP_EDITABLE = ("name", "features", "categories", "limits")


def to_audience(record: dict) -> Audience:
    return Audience(
        id=record["id"],
        name=record["name"],
        profile=record["profile"],
        is_default=record["is_default"],
        created_at=decode_time(record["created_at"]),
        updated_at=decode_time(record["updated_at"]),
    )


def to_group(record: dict) -> Group:
    categories = record["categories"]
    return Group(
        id=record["id"],
        audience_id=record["audience_id"],
        name=record["name"],
        features=record["features"],
        categories=tuple(categories) if categories is not None else None,
        limits=record["limits"],
        created_at=decode_time(record["created_at"]),
        updated_at=decode_time(record["updated_at"]),
    )


def _by_name(record: dict) -> tuple[str, str]:
    return record["name"], record["id"]


def _new_record(values: dict) -> dict:
    now = encode_time(utcnow())
    return {"id": new_id(), **values, "created_at": now, "updated_at": now, "deleted_at": None}


class AudiencesFiles:
    def _active_audience(self, audience_id: str) -> dict | None:
        record = self._audiences.get(audience_id)
        return record if record and alive(record) else None

    def _unset_default(self, except_id: str) -> None:
        for other in self._audiences.find(lambda r: r["is_default"] and r["id"] != except_id):
            self._audiences.save({**other, "is_default": False})

    @locked
    def list_audiences(self) -> tuple[Audience, ...]:
        found = sorted(self._audiences.find(alive), key=_by_name)
        return tuple(to_audience(r) for r in found)

    @locked
    def get_audience(self, audience_id: str) -> Audience | None:
        record = self._active_audience(audience_id)
        return to_audience(record) if record else None

    @locked
    def get_default_audience(self) -> Audience | None:
        found = self._audiences.find(lambda r: alive(r) and r["is_default"])
        return to_audience(found[0]) if found else None

    @locked
    def create_audience(self, name: str, profile: dict, is_default: bool = False) -> Audience:
        record = self._audiences.save(
            _new_record({"name": name, "profile": profile, "is_default": is_default})
        )
        if is_default:
            self._unset_default(record["id"])
        return to_audience(record)

    @locked
    def update_audience(self, audience_id: str, changes: dict) -> Audience | None:
        record = self._active_audience(audience_id)
        if record is None:
            return None
        values = {key: changes[key] for key in ("name", "profile") if key in changes}
        if changes.get("is_default") is True:
            values["is_default"] = True
        saved = self._audiences.save({**record, **values, "updated_at": encode_time(utcnow())})
        if values.get("is_default"):
            self._unset_default(audience_id)
        return to_audience(saved)

    @locked
    def delete_audience(self, audience_id: str) -> bool:
        record = self._active_audience(audience_id)
        if record is None:
            return False
        self._audiences.save({**record, "deleted_at": encode_time(utcnow()), "is_default": False})
        return True


class GroupsFiles:
    def _active_group(self, group_id: str) -> dict | None:
        record = self._groups.get(group_id)
        return record if record and alive(record) else None

    @locked
    def list_groups(self) -> tuple[Group, ...]:
        return tuple(to_group(r) for r in sorted(self._groups.find(alive), key=_by_name))

    @locked
    def get_group(self, group_id: str) -> Group | None:
        record = self._active_group(group_id)
        return to_group(record) if record else None

    @locked
    def create_group(self, new: NewGroup) -> Group:
        categories = list(new.categories) if new.categories is not None else None
        record = _new_record(
            {
                "audience_id": new.audience_id,
                "name": new.name,
                "features": dict(new.features),
                "categories": categories,
                "limits": dict(new.limits or {}),
            }
        )
        return to_group(self._groups.save(record))

    @locked
    def update_group(self, group_id: str, changes: dict) -> Group | None:
        record = self._active_group(group_id)
        if record is None:
            return None
        values = {key: changes[key] for key in _GROUP_EDITABLE if key in changes}
        if values.get("categories") is not None:
            values["categories"] = list(values["categories"])
        saved = self._groups.save({**record, **values, "updated_at": encode_time(utcnow())})
        return to_group(saved)

    @locked
    def delete_group(self, group_id: str) -> bool:
        record = self._active_group(group_id)
        if record is None:
            return False
        self._groups.save({**record, "deleted_at": encode_time(utcnow())})
        return True

    @locked
    def count_groups_by_audience(self, audience_id: str) -> int:
        return len(self._groups.find(lambda r: alive(r) and r["audience_id"] == audience_id))
