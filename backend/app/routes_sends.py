"""Записи об отправках: свои для каждого, все (только просмотр) для администратора.

Сами письма здесь не отправляются (ADR-0006): это сделает контейнер пользователя через
Exchange и обновит запись.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app import send_rules
from app.access import Access, get_access
from app.deps import get_current_user, get_repository, require_manager
from app.envelope import Envelope, ok
from app.errors import AppError
from app.repository import (
    NewSendJob,
    Recipient,
    RecipientStatus,
    Repository,
    SendJob,
    SendJobFilter,
    SendKind,
    SendStatus,
    User,
)
from app.send_schemas import SendChanges, SendCreate, detail_dto, summary_dto

log = structlog.get_logger()
router = APIRouter(prefix="/api/sends")
admin_router = APIRouter(prefix="/api/admin/sends", dependencies=[Depends(require_manager)])

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_QUERY_LENGTH = 200


class Tab(StrEnum):
    QUEUE = "queue"
    SENT = "sent"
    FAILED = "failed"
    CANCELED = "canceled"


TAB_STATUSES: dict[Tab, tuple[SendStatus, ...]] = {
    Tab.QUEUE: (SendStatus.SCHEDULED, SendStatus.SENDING),
    Tab.SENT: (SendStatus.SENT,),
    Tab.FAILED: (SendStatus.FAILED,),
    Tab.CANCELED: (SendStatus.CANCELED,),
}
# Функция профиля аудитории, без которой отправку такого типа создать нельзя.
KIND_FEATURES = {
    SendKind.LETTER: "exchange_send",
    SendKind.MEETING: "exchange_send",
    SendKind.BULK: "bulk_mail",
}

Page = Annotated[int, Query(ge=1)]
Limit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]


def _list(
    repository: Repository,
    viewer: User,
    flt: SendJobFilter,
    tab: Tab,
    page: int,
    limit: int,
) -> tuple[list[dict], dict]:
    # В очереди первыми ближайшие, в остальных вкладках последние.
    result = repository.list_send_jobs(
        flt, TAB_STATUSES[tab], page, limit, ascending=tab == Tab.QUEUE
    )
    people = {job.sender_id for job in result.items}
    people |= {job.canceled_by for job in result.items if job.canceled_by}
    labels = repository.get_user_labels(sorted(people))
    counts = {
        name.value: sum(result.counts.get(status, 0) for status in statuses)
        for name, statuses in TAB_STATUSES.items()
    }
    meta = {"total": result.total, "page": page, "limit": limit, "counts": counts}
    return [summary_dto(job, viewer, labels) for job in result.items], meta


def _detail(repository: Repository, viewer: User, job: SendJob) -> dict:
    people = [job.sender_id, *([job.canceled_by] if job.canceled_by else [])]
    return detail_dto(job, viewer, repository.get_user_labels(people))


def _not_found() -> AppError:
    return AppError("send_not_found", "Отправка не найдена", 404)


def _visible(repository: Repository, user: User, job_id: str) -> SendJob:
    """Чужая отправка для не-администратора неотличима от несуществующей."""
    job = repository.get_send_job(job_id)
    if job is None or (job.sender_id != user.id and not user.role.is_manager):
        raise _not_found()
    return job


def _change_own(
    repository: Repository, user: User, job_id: str, apply: Callable[[SendJob], SendJob]
) -> dict:
    job = _visible(repository, user, job_id)
    if job.sender_id != user.id:
        raise AppError("forbidden", "Изменить отправку может только автор", 403)
    if job.kind != SendKind.BULK:
        # Письмо лежит в Exchange у автора: правка одной записи обманула бы, а письмо ушло бы.
        # Такие действия идут через /api/mail с паролем почты.
        raise AppError("managed_in_mail", "Это действие выполняется через почту", 409)
    changed = repository.change_send_job(job_id, apply)
    if changed is None:
        raise _not_found()
    log.info("send_changed", send_id=job_id, status=changed.status.value)
    return ok(_detail(repository, user, changed))


@router.get("", response_model=Envelope)
def list_own_sends(
    tab: Tab = Tab.QUEUE,
    page: Page = 1,
    limit: Limit = DEFAULT_PAGE_SIZE,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    items, meta = _list(repository, user, SendJobFilter(sender_id=user.id), tab, page, limit)
    return ok(items, meta)


@router.post("", response_model=Envelope, status_code=201)
def create_send(
    body: SendCreate,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
) -> dict:
    features = access.profile.get("features") or {}
    if not user.role.is_manager and features.get(KIND_FEATURES[body.kind]) is False:
        raise AppError("forbidden", "Этот тип отправки вам недоступен", 403)
    job = repository.create_send_job(
        NewSendJob(
            sender_id=user.id,
            kind=body.kind,
            subject=body.subject,
            from_address=body.from_address,
            send_at=body.send_at,
            recipients=tuple(Recipient(e, RecipientStatus.PENDING) for e in body.recipients),
        )
    )
    log.info("send_created", send_id=job.id, kind=job.kind.value, count=job.recipient_count)
    return ok(_detail(repository, user, job))


@router.get("/{job_id}", response_model=Envelope)
def get_send(
    job_id: str,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    return ok(_detail(repository, user, _visible(repository, user, job_id)))


@router.patch("/{job_id}", response_model=Envelope)
def edit_send(
    job_id: str,
    body: SendChanges,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    changes = body.model_dump(exclude_none=True)
    return _change_own(
        repository,
        user,
        job_id,
        lambda job: send_rules.apply_edit(job, datetime.now(UTC), **changes),
    )


@router.post("/{job_id}/cancel", response_model=Envelope)
def cancel_send(
    job_id: str,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    return _change_own(
        repository,
        user,
        job_id,
        lambda job: send_rules.cancel_job(job, user.id, datetime.now(UTC)),
    )


@router.post("/{job_id}/retry", response_model=Envelope)
def retry_send(
    job_id: str,
    user: User = Depends(get_current_user),
    repository: Repository = Depends(get_repository),
) -> dict:
    return _change_own(
        repository, user, job_id, lambda job: send_rules.retry_job(job, datetime.now(UTC))
    )


@admin_router.get("", response_model=Envelope)
def list_all_sends(
    tab: Tab = Tab.QUEUE,
    page: Page = 1,
    limit: Limit = DEFAULT_PAGE_SIZE,
    sender_id: Annotated[str | None, Query(alias="senderId")] = None,
    date_from: Annotated[AwareDatetime | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[AwareDatetime | None, Query(alias="dateTo")] = None,
    query: Annotated[str, Query(max_length=MAX_QUERY_LENGTH)] = "",
    user: User = Depends(require_manager),
    repository: Repository = Depends(get_repository),
) -> dict:
    flt = SendJobFilter(sender_id, date_from, date_to, query)
    items, meta = _list(repository, user, flt, tab, page, limit)
    sender_ids = repository.list_send_job_senders()
    labels = repository.get_user_labels(list(sender_ids))
    senders = [{"id": i, "name": labels.get(i)} for i in sender_ids]
    meta["senders"] = sorted(senders, key=lambda s: (s["name"] or "", s["id"]))
    return ok(items, meta)
