"""Согласование шаблонов (ADR-0008).

Пользователь отдаёт копию письма редактору своей аудитории. Копия становится личным шаблоном
просящего; пока запрос ждёт решения, согласующий может читать и править её. Согласование
необязательное: отправлять без него можно. Включается функцией группы `approval`.
"""

from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, Depends
from pydantic import Field, model_validator

from app.access import Access, get_access
from app.approvers import is_eligible
from app.config import Settings
from app.deps import get_current_user, get_repository, get_settings
from app.envelope import CamelModel, Envelope, ok
from app.errors import AppError
from app.repository import (
    Approval,
    ApprovalBox,
    ApprovalStatus,
    NewApproval,
    NewTemplate,
    Repository,
    Template,
    TemplateScope,
    User,
)
from app.routes_templates import TemplateCreate

router = APIRouter(prefix="/api/approvals")
log = structlog.get_logger()

FEATURE = "approval"
USERS_PAGE = 200
MAX_TEXT = 2000
MAX_NOTES = 50
MAX_NOTE_TEXT = 1000
MAX_BLOCK_LABEL = 200


class ApprovalCreate(CamelModel):
    approver_id: str = Field(max_length=36)
    message: str = Field(default="", max_length=MAX_TEXT)
    template: TemplateCreate
    # Личный шаблон просящего, который он правит: согласуется и меняется он сам, а не копия.
    template_id: str | None = Field(default=None, max_length=36)


class Note(CamelModel):
    """Замечание к месту письма: что поменять в блоке (block_id None: в письме в целом)."""

    block_id: int | None = None
    block: str = Field(default="", max_length=MAX_BLOCK_LABEL)
    text: str = Field(min_length=1, max_length=MAX_NOTE_TEXT)


class Resubmit(CamelModel):
    message: str = Field(default="", max_length=MAX_TEXT)


class Notes(CamelModel):
    notes: list[Note] = Field(max_length=MAX_NOTES)


class Decision(CamelModel):
    status: ApprovalStatus
    comment: str = Field(default="", max_length=MAX_TEXT)
    #: updatedAt шаблона, который согласующий смотрел: если его успели изменить, решение
    #: к новой версии не относится.
    expected_updated_at: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _check(self) -> "Decision":
        if self.status in (ApprovalStatus.PENDING, ApprovalStatus.WITHDRAWN):
            raise ValueError("решение: approved, revision или rejected")
        return self


def _name(user: User | None) -> str | None:
    return (user.display_name or user.email) if user else None


def _dto(repository: Repository, approval: Approval) -> dict:
    return {
        "id": approval.id,
        "templateId": approval.template_id,
        "templateName": approval.template_name,
        "requesterId": approval.requester_id,
        "requesterName": _name(repository.get_user(approval.requester_id)),
        "approverId": approval.approver_id,
        "approverName": _name(repository.get_user(approval.approver_id)),
        "message": approval.message,
        "status": approval.status.value,
        "comment": approval.comment,
        "notes": list(approval.notes),
        "createdAt": approval.created_at.isoformat(),
        "decidedAt": approval.decided_at.isoformat() if approval.decided_at else None,
        "seen": approval.seen_at is not None,
    }


def _require_feature(user: User, access: Access) -> None:
    features = access.profile.get("features") or {}
    if not user.role.is_manager and not features.get(FEATURE):
        raise AppError("feature_disabled", "Согласование для вашей группы выключено", 403)


def _all_users(repository: Repository) -> list[User]:
    found: list[User] = []
    page = 1
    while True:
        batch = repository.list_users(page, USERS_PAGE)
        found.extend(batch.items)
        if not batch.items or len(found) >= batch.total:
            return found
        page += 1


def _approvers(
    user: User, access: Access, repository: Repository, settings: Settings
) -> list[User]:
    """Редакторы той же аудитории, что и у просящего (после группы и умолчания)."""
    return [
        other for other in _all_users(repository) if is_eligible(other, user, repository, settings)
    ]


def _template_to_approve(repository: Repository, user: User, body: ApprovalCreate) -> Template:
    """Свой личный шаблон обновляется письмом из редактора; для остального заводится копия."""
    source = body.template
    own = repository.get_template(body.template_id) if body.template_id else None
    if own is not None and own.owner_sub == user.sub and own.scope == TemplateScope.PERSONAL:
        changes = {"name": source.name, "blocks": list(source.blocks), "updated_by": user.sub}
        if source.preview:
            changes["preview"] = source.preview
        updated = repository.update_template(own.id, changes)
        if updated is not None:
            return updated
    return repository.create_template(
        NewTemplate(
            owner_sub=user.sub,
            scope=TemplateScope.PERSONAL,
            name=source.name,
            category=source.category,
            blocks=tuple(source.blocks),
            preview=source.preview,
        )
    )


def _participant(repository: Repository, user: User, approval_id: str) -> Approval:
    approval = repository.get_approval(approval_id)
    if approval is None or user.id not in (approval.requester_id, approval.approver_id):
        raise _not_found()
    return approval


def _assigned(repository: Repository, settings: Settings, user: User, approval_id: str) -> Approval:
    """Запрос, по которому user всё ещё вправе принимать решения."""
    approval = repository.get_approval(approval_id)
    if approval is None or approval.approver_id != user.id:
        raise _not_found()
    requester = repository.get_user(approval.requester_id)
    if requester is None or not is_eligible(user, requester, repository, settings):
        raise AppError("approver_invalid", "Вы больше не согласующий по этому запросу", 403)
    return approval


def _own_request(repository: Repository, user: User, approval_id: str) -> Approval:
    approval = repository.get_approval(approval_id)
    if approval is None or approval.requester_id != user.id:
        raise _not_found()
    return approval


def _not_found() -> AppError:
    return AppError("approval_not_found", "Запрос на согласование не найден", 404)


def _already_decided() -> AppError:
    return AppError("approval_decided", "Решение по запросу уже принято", 409)


@router.get("/approvers", response_model=Envelope)
def list_approvers(
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    _require_feature(user, access)
    found = _approvers(user, access, repository, settings)
    return ok([{"id": u.id, "name": _name(u)} for u in found])


@router.post("", response_model=Envelope, status_code=201)
def request_approval(
    body: ApprovalCreate,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    _require_feature(user, access)
    if body.approver_id not in {u.id for u in _approvers(user, access, repository, settings)}:
        raise AppError("approver_invalid", "Этого человека нельзя выбрать согласующим", 400)
    template = _template_to_approve(repository, user, body)
    approval = repository.create_approval(
        NewApproval(
            template_id=template.id,
            template_name=template.name,
            requester_id=user.id,
            approver_id=body.approver_id,
            message=body.message.strip(),
        )
    )
    log.info("approval_requested", approval_id=approval.id)
    return ok(_dto(repository, approval))


@router.get("", response_model=Envelope)
def list_approvals(
    box: ApprovalBox = ApprovalBox.INCOMING,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    return ok([_dto(repository, a) for a in repository.list_approvals(user.id, box)])


@router.get("/counts", response_model=Envelope)
def counts(
    user: User = Depends(get_current_user), repository: Repository = Depends(get_repository)
) -> dict:
    found = repository.approval_counts(user.id)
    return ok(
        {
            "incoming": found.incoming,
            "outgoing": found.outgoing,
            "approved": found.approved,
            "revision": found.revision,
            "rejected": found.rejected,
        }
    )


@router.post("/seen", response_model=Envelope)
def mark_seen(
    status: ApprovalStatus | None = None,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    repository.see_approvals(user.id, datetime.now(UTC), status)
    return ok({})


@router.post("/{approval_id}/decide", response_model=Envelope)
def decide(
    approval_id: str,
    body: Decision,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    approval = _assigned(repository, settings, user, approval_id)
    comment = body.comment.strip()
    if body.status != ApprovalStatus.APPROVED and not (comment or approval.notes):
        raise AppError("comment_required", "Напишите, что поправить", 422)
    if body.expected_updated_at is not None:
        template = repository.get_template(approval.template_id)
        if template is not None and template.updated_at.isoformat() != body.expected_updated_at:
            raise AppError(
                "template_changed", "Шаблон изменили после просмотра: откройте заново", 409
            )
    decided = repository.decide_approval(approval_id, body.status, comment, datetime.now(UTC))
    if decided is None:
        raise _already_decided()
    log.info("approval_decided", approval_id=approval_id, status=body.status.value)
    return ok(_dto(repository, decided))


@router.get("/{approval_id}", response_model=Envelope)
def get_approval(
    approval_id: str,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    return ok(_dto(repository, _participant(repository, user, approval_id)))


@router.put("/{approval_id}/notes", response_model=Envelope)
def set_notes(
    approval_id: str,
    body: Notes,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    _assigned(repository, settings, user, approval_id)
    notes = tuple(note.model_dump(by_alias=True) for note in body.notes)
    updated = repository.set_approval_notes(approval_id, notes)
    if updated is None:
        raise _already_decided()
    return ok(_dto(repository, updated))


@router.post("/{approval_id}/resubmit", response_model=Envelope)
def resubmit(
    approval_id: str,
    body: Resubmit,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Доработанный шаблон снова уходит тому же согласующему, запрос остаётся тем же."""
    approval = _own_request(repository, user, approval_id)
    _require_feature(user, access)
    if approval.approver_id not in {u.id for u in _approvers(user, access, repository, settings)}:
        raise AppError("approver_gone", "Согласующий больше недоступен: отзовите запрос", 409)
    reopened = repository.reopen_approval(approval_id, body.message.strip() or approval.message)
    if reopened is None:
        raise AppError("approval_not_returned", "Запрос не отправляли на доработку", 409)
    log.info("approval_resubmitted", approval_id=approval_id)
    return ok(_dto(repository, reopened))


@router.post("/{approval_id}/withdraw", response_model=Envelope)
def withdraw(
    approval_id: str,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    """Просящий забирает запрос, например если согласующий больше не может его решить."""
    _own_request(repository, user, approval_id)
    withdrawn = repository.withdraw_approval(approval_id, datetime.now(UTC))
    if withdrawn is None:
        raise _already_decided()
    log.info("approval_withdrawn", approval_id=approval_id)
    return ok(_dto(repository, withdrawn))
