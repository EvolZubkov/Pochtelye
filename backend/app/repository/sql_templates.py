import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import defer

from app.repository.base import (
    AudienceScope,
    NewTemplate,
    Template,
    TemplatePage,
    TemplateScope,
    TemplateSummary,
)
from app.repository.convert import required_utc
from app.repository.errors import StaleVersionError
from app.repository.models import TemplateRow, utcnow

_TEMPLATE_EDITABLE = ("name", "category", "blocks", "preview", "audience_ids", "updated_by")


def _summary_fields(row: TemplateRow) -> dict:
    return {
        "id": row.id,
        "owner_sub": row.owner_sub,
        "scope": TemplateScope(row.scope),
        "name": row.name,
        "category": row.category,
        "preview": row.preview,
        "audience_ids": tuple(row.audience_ids or ()),
        "updated_by": row.updated_by,
        "created_at": required_utc(row.created_at),
        "updated_at": required_utc(row.updated_at),
    }


def to_summary(row: TemplateRow) -> TemplateSummary:
    return TemplateSummary(**_summary_fields(row))


def to_template(row: TemplateRow) -> Template:
    return Template(**_summary_fields(row), blocks=tuple(row.blocks))


class TemplatesMixin:
    def _active_template(self, session, template_id: str) -> TemplateRow | None:
        return session.scalar(
            select(TemplateRow).where(
                TemplateRow.id == template_id, TemplateRow.deleted_at.is_(None)
            )
        )

    def list_templates(
        self,
        viewer_sub: str,
        page: int,
        limit: int,
        scope: TemplateScope | None = None,
        shared_categories: frozenset[str] | None = None,
        audience_scope: AudienceScope | None = None,
    ) -> TemplatePage:
        shared = TemplateRow.scope == TemplateScope.SHARED.value
        if shared_categories is not None:
            shared = and_(shared, TemplateRow.category.in_(shared_categories))
        visible = or_(shared, TemplateRow.owner_sub == viewer_sub)
        conditions = [TemplateRow.deleted_at.is_(None), visible]
        if scope is not None:
            conditions.append(TemplateRow.scope == scope.value)
        with self._sessions() as session:
            if audience_scope is not None:
                return self._page_for_audience(
                    session, conditions, viewer_sub, audience_scope, page, limit
                )
            total = session.scalar(select(func.count()).select_from(TemplateRow).where(*conditions))
            rows = session.scalars(
                select(TemplateRow)
                .options(defer(TemplateRow.blocks))  # блоки списку не нужны, а они большие
                .where(*conditions)
                .order_by(TemplateRow.name, TemplateRow.id)
                .offset((page - 1) * limit)
                .limit(limit)
            ).all()
            return TemplatePage(items=tuple(to_summary(r) for r in rows), total=total or 0)

    def _page_for_audience(
        self, session, conditions, viewer_sub: str, scope: AudienceScope, page: int, limit: int
    ) -> TemplatePage:
        """Привязка к аудитории лежит в JSON: отбираем по id и привязке, страницу берём из них."""
        keys = session.execute(
            select(TemplateRow.id, TemplateRow.owner_sub, TemplateRow.audience_ids)
            .where(*conditions)
            .order_by(TemplateRow.name, TemplateRow.id)
        ).all()
        shown = [
            key.id
            for key in keys
            if key.owner_sub == viewer_sub or scope.sees(tuple(key.audience_ids or ()))
        ]
        page_ids = shown[(page - 1) * limit : page * limit]
        rows = {
            row.id: row
            for row in session.scalars(
                select(TemplateRow)
                .options(defer(TemplateRow.blocks))
                .where(TemplateRow.id.in_(page_ids))
            )
        }
        return TemplatePage(items=tuple(to_summary(rows[i]) for i in page_ids), total=len(shown))

    def count_templates_by_audience(self, audience_id: str) -> int:
        with self._sessions() as session:
            bindings = session.scalars(
                select(TemplateRow.audience_ids).where(
                    TemplateRow.deleted_at.is_(None),
                    TemplateRow.scope == TemplateScope.SHARED.value,
                )
            )
            return sum(audience_id in (ids or ()) for ids in bindings)

    def get_template(self, template_id: str) -> Template | None:
        with self._sessions() as session:
            row = self._active_template(session, template_id)
            return to_template(row) if row else None

    def create_template(self, new: NewTemplate) -> Template:
        with self._sessions.begin() as session:
            row = TemplateRow(
                id=str(uuid.uuid4()),
                owner_sub=new.owner_sub,
                scope=new.scope.value,
                name=new.name,
                category=new.category,
                blocks=list(new.blocks),
                preview=new.preview,
                audience_ids=list(new.audience_ids),
                updated_by=new.owner_sub,
            )
            session.add(row)
            session.flush()
            return to_template(row)

    def update_template(
        self, template_id: str, changes: dict, expected_updated_at: datetime | None = None
    ) -> Template | None:
        with self._sessions.begin() as session:
            # Пустая запись берёт блокировку на запись раньше чтения: проверка версии и сама
            # запись не пускают между собой чужую правку.
            session.execute(
                update(TemplateRow)
                .where(TemplateRow.id == template_id)
                .values(updated_at=TemplateRow.updated_at)
            )
            row = self._active_template(session, template_id)
            if row is None:
                return None
            if expected_updated_at is not None and (
                required_utc(row.updated_at) != expected_updated_at
            ):
                raise StaleVersionError
            for key in _TEMPLATE_EDITABLE:
                if key in changes:
                    value = changes[key]
                    setattr(row, key, list(value) if key == "audience_ids" else value)
            row.updated_at = utcnow()
            return to_template(row)

    def delete_template(self, template_id: str) -> bool:
        with self._sessions.begin() as session:
            row = self._active_template(session, template_id)
            if row is None:
                return False
            row.deleted_at = utcnow()
            return True
