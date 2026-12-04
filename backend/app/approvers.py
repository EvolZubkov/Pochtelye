"""Кто может согласовывать (ADR-0008). Право проверяется не только при выборе, но и при каждом
обращении: согласующего могли понизить, удалить или перевести в другую аудиторию."""

from app.access import resolve_access
from app.config import Settings
from app.repository import Repository, Role, Template, User


def is_eligible(
    approver: User, requester: User, repository: Repository, settings: Settings
) -> bool:
    """Согласующий: действующий редактор той же аудитории, что и просящий."""
    return bool(
        approver.role == Role.EDITOR
        and approver.id != requester.id
        and approver.sub
        and resolve_access(approver, repository, settings).audience_id
        == resolve_access(requester, repository, settings).audience_id
    )


def is_reviewing(
    user: User, template: Template, repository: Repository, settings: Settings
) -> bool:
    """Чужой личный шаблон открыт согласующему, пока запрос ждёт решения и право не потеряно."""
    if not repository.has_pending_approval(template.id, user.id):
        return False
    owner = repository.get_user_by_sub(template.owner_sub)
    return owner is not None and is_eligible(user, owner, repository, settings)
