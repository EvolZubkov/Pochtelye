from datetime import datetime

from app.repository.base import NewUser, Role, User, UserPage
from app.repository.errors import DuplicateEmailError
from app.repository.files.base import alive, locked
from app.repository.files.store import decode_time, encode_time
from app.repository.models import new_id, utcnow
from app.repository.sql_users import normalize_email

_USER_EDITABLE = ("email", "display_name", "role", "audience_id", "group_id", "mail_login")
_NO_INVITE = {"invite_hash": None, "invite_expires_at": None}


def to_user(record: dict) -> User:
    return User(
        id=record["id"],
        sub=record["sub"],
        email=record["email"],
        display_name=record["display_name"],
        role=Role(record["role"]),
        audience_id=record["audience_id"],
        group_id=record["group_id"],
        created_at=decode_time(record["created_at"]),
        last_seen_at=decode_time(record["last_seen_at"]),
        invite_expires_at=decode_time(record["invite_expires_at"]),
        mail_login=record.get("mail_login"),
    )


class UsersFiles:
    def _one_user(self, **values) -> dict | None:
        found = self._users.find(
            lambda r: alive(r) and all(r[key] == value for key, value in values.items())
        )
        return found[0] if found else None

    def _check_email_free(self, email: str | None, exclude_id: str | None = None) -> None:
        if email and self._users.find(lambda r: r["email"] == email and r["id"] != exclude_id):
            raise DuplicateEmailError(email)

    def _change_user(self, user_id: str, changes: dict) -> User | None:
        record = self._one_user(id=user_id)
        if record is None:
            return None
        return to_user(self._users.save({**record, **changes}))

    @locked
    def get_user(self, user_id: str) -> User | None:
        record = self._one_user(id=user_id)
        return to_user(record) if record else None

    @locked
    def get_user_by_sub(self, sub: str) -> User | None:
        record = self._one_user(sub=sub)
        return to_user(record) if record else None

    @locked
    def list_users(self, page: int, limit: int, search: str | None = None) -> UserPage:
        needle = (search or "").strip().casefold()

        def matches(record: dict) -> bool:
            texts = (record["email"], record["display_name"])
            return alive(record) and (
                not needle or any(needle in (text or "").casefold() for text in texts)
            )

        found = sorted(self._users.find(matches), key=lambda r: (r["created_at"], r["id"]))
        start = (page - 1) * limit
        return UserPage(
            items=tuple(to_user(r) for r in found[start : start + limit]), total=len(found)
        )

    @locked
    def ensure_superuser(self, sub: str) -> User:
        user = self.get_user_by_sub(sub) or self.create_user(
            NewUser(email=None, role=Role.SUPERUSER, sub=sub)
        )
        if user.role != Role.SUPERUSER:
            user = self.update_user(user.id, {"role": Role.SUPERUSER}) or user
        return user

    @locked
    def create_user(self, new: NewUser) -> User:
        email = normalize_email(new.email)
        self._check_email_free(email)
        if new.sub and self._one_user(sub=new.sub):
            raise ValueError("sub уже занят")
        record = {
            "id": new_id(),
            "sub": new.sub,
            "email": email,
            "display_name": new.display_name,
            "role": new.role.value,
            "audience_id": new.audience_id,
            "group_id": new.group_id,
            **_NO_INVITE,
            "last_seen_at": None,
            "created_at": encode_time(utcnow()),
            "deleted_at": None,
        }
        return to_user(self._users.save(record))

    @locked
    def update_user(self, user_id: str, changes: dict) -> User | None:
        if self._one_user(id=user_id) is None:
            return None
        values = {key: changes[key] for key in _USER_EDITABLE if key in changes}
        if "email" in values:
            values["email"] = normalize_email(values["email"])
            self._check_email_free(values["email"], exclude_id=user_id)
        if "role" in values:
            values["role"] = Role(values["role"]).value
        return self._change_user(user_id, values)

    @locked
    def delete_user(self, user_id: str) -> bool:
        # Освобождаем sub и почту: человека можно завести заново.
        freed = {"deleted_at": encode_time(utcnow()), "sub": None, "email": None, **_NO_INVITE}
        return self._change_user(user_id, freed) is not None

    @locked
    def set_invite(self, user_id: str, code_hash: str, expires_at: datetime) -> User | None:
        return self._change_user(
            user_id, {"invite_hash": code_hash, "invite_expires_at": encode_time(expires_at)}
        )

    def _bind(self, record: dict, sub: str, now: datetime, **extra) -> User:
        changes = {"sub": sub, "last_seen_at": encode_time(now), **_NO_INVITE, **extra}
        return to_user(self._users.save({**record, **changes}))

    @locked
    def claim_invite(self, code_hash: str, sub: str, now: datetime) -> User | None:
        record = self._one_user(sub=None, invite_hash=code_hash)
        if record is None or self._one_user(sub=sub):
            return None
        expires_at = decode_time(record["invite_expires_at"])
        if expires_at is None or expires_at <= now:
            return None
        return self._bind(record, sub, now)

    @locked
    def claim_by_email(
        self, email: str, sub: str, display_name: str | None, now: datetime
    ) -> User | None:
        normalized = normalize_email(email)
        if not normalized:
            return None
        record = self._one_user(sub=None, email=normalized)
        if record is None or self._one_user(sub=sub):
            return self.get_user_by_sub(sub)
        name = record["display_name"] or display_name
        return self._bind(record, sub, now, display_name=name)

    @locked
    def touch_last_seen(self, user_id: str, now: datetime) -> None:
        self._change_user(user_id, {"last_seen_at": encode_time(now)})

    @locked
    def get_user_labels(self, user_ids: list[str]) -> dict[str, str]:
        found = [self._users.get(user_id) for user_id in user_ids]
        return {r["id"]: label for r in found if r and (label := r["display_name"] or r["email"])}

    @locked
    def count_users_by_audience(self, audience_id: str) -> int:
        return len(self._users.find(lambda r: alive(r) and r["audience_id"] == audience_id))

    @locked
    def count_users_by_group(self, group_id: str) -> int:
        return len(self._users.find(lambda r: alive(r) and r["group_id"] == group_id))
