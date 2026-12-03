"""Правила доступа к шаблонам.

- user: читает общие шаблоны, правит их под себя в личных копиях.
- Группа может ограничить видимые категории общих шаблонов (см. access.py).
- editor: режим конструктора; создаёт общие шаблоны только для своей аудитории и правит свои и
  привязанные к его аудитории.
- admin и superuser: управляют общими шаблонами и видят их все на запись.
"""

from app.errors import AppError
from app.repository import AudienceScope, TemplateScope, User
from app.repository.base import TemplateSummary


def can_read_template(
    user: User,
    template: TemplateSummary,
    shared_categories: frozenset[str] | None = None,
    audience_scope: AudienceScope | None = None,
) -> bool:
    if template.owner_sub == user.sub:
        return True
    if template.scope != TemplateScope.SHARED:
        return False
    if shared_categories is not None and template.category not in shared_categories:
        return False
    return audience_scope is None or audience_scope.sees(template.audience_ids)


def can_create_template(user: User, scope: TemplateScope) -> bool:
    if scope == TemplateScope.SHARED:
        return user.role.can_build
    return True


def can_modify_template(
    user: User, template: TemplateSummary, audience_id: str | None = None
) -> bool:
    if template.scope == TemplateScope.SHARED:
        if user.role.is_manager:
            return True
        # Редактор правит свои общие шаблоны и шаблоны, привязанные к его аудитории.
        # Шаблон «для всех» (без привязки) ничей: его правят только автор и администратор.
        in_audience = audience_id is not None and audience_id in template.audience_ids
        return user.role.can_build and (template.owner_sub == user.sub or in_audience)
    return template.owner_sub == user.sub


def require(allowed: bool, message: str = "Недостаточно прав") -> None:
    if not allowed:
        raise AppError("forbidden", message, 403)


def not_found() -> AppError:
    # Чужой личный шаблон неотличим от несуществующего: не раскрываем факт его наличия.
    return AppError("template_not_found", "Шаблон не найден", 404)
