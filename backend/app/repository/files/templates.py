from datetime import datetime

from app.repository.base import (
    AudienceScope,
    NewTemplate,
    Template,
    TemplatePage,
    TemplateScope,
    TemplateSummary,
)
from app.repository.errors import StaleVersionError
from app.repository.files.base import alive, locked
from app.repository.files.store import decode_time, encode_time
from app.repository.models import new_id, utcnow

_TEMPLATE_EDITABLE = ("name", "category", "blocks", "preview", "audience_ids", "updated_by")


def _summary_fields(record: dict) -> dict:
    return {
        "id": record["id"],
        "owner_sub": record["owner_sub"],
        "scope": TemplateScope(record["scope"]),
        "name": record["name"],
        "category": record["category"],
        "preview": record["preview"],
        "audience_ids": tuple(record.get("audience_ids") or ()),
        "updated_by": record.get("updated_by") or record["owner_sub"],
        "created_at": decode_time(record["created_at"]),
        "updated_at": decode_time(record["updated_at"]),
    }


def to_template(record: dict) -> Template:
    return Template(**_summary_fields(record), blocks=tuple(record["blocks"]))


class TemplatesFiles:
    def _active_template(self, template_id: str) -> dict | None:
        """Запись целиком, вместе с блоками."""
        record = self._templates.get(template_id)
        if record is None or not alive(record):
            return None
        return self._templates.load(template_id)

    @locked
    def list_templates(
        self,
        viewer_sub: str,
        page: int,
        limit: int,
        scope: TemplateScope | None = None,
        shared_categories: frozenset[str] | None = None,
        audience_scope: AudienceScope | None = None,
    ) -> TemplatePage:
        def visible(record: dict) -> bool:
            if not alive(record) or (scope is not None and record["scope"] != scope.value):
                return False
            if record["owner_sub"] == viewer_sub:
                return True
            if record["scope"] != TemplateScope.SHARED.value:
                return False
            if shared_categories is not None and record["category"] not in shared_categories:
                return False
            return audience_scope is None or audience_scope.sees(
                tuple(record.get("audience_ids") or ())
            )

        found = sorted(self._templates.find(visible), key=lambda r: (r["name"], r["id"]))
        start = (page - 1) * limit
        items = tuple(TemplateSummary(**_summary_fields(r)) for r in found[start : start + limit])
        return TemplatePage(items=items, total=len(found))

    @locked
    def count_templates_by_audience(self, audience_id: str) -> int:
        bound = self._templates.find(
            lambda r: (
                alive(r)
                and r["scope"] == TemplateScope.SHARED.value
                and audience_id in (r.get("audience_ids") or ())
            )
        )
        return len(list(bound))

    @locked
    def get_template(self, template_id: str) -> Template | None:
        record = self._active_template(template_id)
        return to_template(record) if record else None

    @locked
    def create_template(self, new: NewTemplate) -> Template:
        now = encode_time(utcnow())
        record = {
            "id": new_id(),
            "owner_sub": new.owner_sub,
            "scope": new.scope.value,
            "name": new.name,
            "category": new.category,
            "blocks": list(new.blocks),
            "preview": new.preview,
            "audience_ids": list(new.audience_ids),
            "updated_by": new.owner_sub,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        return to_template(self._templates.save(record))

    @locked
    def update_template(
        self, template_id: str, changes: dict, expected_updated_at: datetime | None = None
    ) -> Template | None:
        record = self._active_template(template_id)
        if record is None:
            return None
        if (
            expected_updated_at is not None
            and decode_time(record["updated_at"]) != expected_updated_at
        ):
            raise StaleVersionError
        values = {key: changes[key] for key in _TEMPLATE_EDITABLE if key in changes}
        if "audience_ids" in values:
            values["audience_ids"] = list(values["audience_ids"])
        saved = self._templates.save({**record, **values, "updated_at": encode_time(utcnow())})
        return to_template(saved)

    @locked
    def delete_template(self, template_id: str) -> bool:
        record = self._active_template(template_id)
        if record is None:
            return False
        self._templates.save({**record, "deleted_at": encode_time(utcnow())})
        return True
