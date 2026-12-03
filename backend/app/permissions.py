"""Правила доступа к шаблонам.

- user: читает общие шаблоны, правит их под себя в личных копиях.
- Группа может ограничить видимые категории общих шаблонов (см. access.py).
- editor: режим конструктора, создаёт общие шаблоны и правит свои; шаблоны своей аудитории
  появятся вместе с их привязкой к аудитории.
- admin и superuser: управляют общими шаблонами и видят их все на запись.
"""

from app.errors import AppError
from app.repository import TemplateScope, User
from app.repository.base import TemplateSummary


def can_read_template(
    user: User,
    template: TemplateSummary,
    shared_categories: frozenset[str] | None = None,
) -> bool:
    if template.owner_sub == user.sub:
        return True
    if template.scope != TemplateScope.SHARED:
        return False
    return shared_categories is None or template.category in shared_categories


def can_create_template(user: User, scope: TemplateScope) -> bool:
    if scope == TemplateScope.SHARED:
        return user.role.can_build
    return True


def can_modify_template(user: User, template: TemplateSummary) -> bool:
    if template.scope == TemplateScope.SHARED:
        # Редактор правит свои общие шаблоны; чужие и шаблоны аудитории появятся с их привязкой.
        return user.role.is_manager or (user.role.can_build and template.owner_sub == user.sub)
    return template.owner_sub == user.sub


def require(allowed: bool, message: str = "Недостаточно прав") -> None:
    if not allowed:
        raise AppError("forbidden", message, 403)


def not_found() -> AppError:
    # Чужой личный шаблон неотличим от несуществующего: не раскрываем факт его наличия.
    return AppError("template_not_found", "Шаблон не найден", 404)
