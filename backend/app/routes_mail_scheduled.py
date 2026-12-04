"""Отложенные письма в Exchange: сверка статуса, список, отмена и правка (ADR-0006).

Письмо ждёт в «Исходящих» ящика автора, а пароль есть только в его браузере, поэтому всё это
выполняется по запросу браузера с паролем, а не фоном на сервере. Источник правды о том, что
ждёт отправки, — сам Exchange; запись об отправке в «Моих отправках» подстраивается под него.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from typing import Any

import structlog
from fastapi import APIRouter, Depends
from pydantic import Field

from app.access import Access, get_access
from app.block_sanitizer import clean_blocks
from app.config import Settings
from app.deps import get_current_user, get_repository, get_settings
from app.envelope import CamelModel, Envelope, ok
from app.errors import AppError
from app.inflight import letters_in_flight
from app.mail import MailCredentials, ScheduledChanges, SenderBackend
from app.repository import (
    Recipient,
    RecipientStatus,
    Repository,
    SendJob,
    SendJobFilter,
    SendKind,
    SendStatus,
    User,
)
from app.routes_mail import (
    MAX_FIELD,
    Address,
    AttachmentRequest,
    ConnectionRequest,
    MailLimiter,
    _clean,
    _credentials,
    _decoded,
    _guarded,
    _moment,
    _require_function,
    cancel_record,
    get_mail_limiter,
    get_sender,
    mark_recipients,
    reconcile_gone,
)

router = APIRouter(prefix="/api/mail")
log = structlog.get_logger()

REFRESH_LIMIT = 200  # столько ближайших отложенных писем сверяется за раз
MAX_RECIPIENTS = 500
MAX_BLOCKS = 2000
MAX_HTML_CHARS = 10_000_000


class MailboxRequest(CamelModel):
    connection: ConnectionRequest


class PanelRequest(MailboxRequest):
    #: Ящик, в «Исходящих» которого лежат письма; по умолчанию свой.
    mailbox: str | None = Field(default=None, max_length=MAX_FIELD)


class ItemRequest(PanelRequest):
    id: str = Field(min_length=1, max_length=500)
    #: Номер отправки (метка письма): по нему обновляется запись в «Моих отправках».
    schedule_id: str | None = Field(default=None, max_length=36)


class ChangesRequest(MailboxRequest):
    """Новые тема, получатели и время (местное время пользователя и его пояс)."""

    subject: str = Field(max_length=500)
    to: list[Address] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    cc: list[Address] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    bcc: list[Address] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    send_at: str = Field(max_length=40)
    utc_offset: float = Field(default=3, ge=-12, le=14)


class UpdateRequest(ChangesRequest, ItemRequest):
    pass


class SourceRequest(PanelRequest):
    schedule_id: str = Field(min_length=1, max_length=36)


class BodyRequest(SourceRequest):
    html_body: str = Field(min_length=1, max_length=MAX_HTML_CHARS)
    blocks: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_BLOCKS)
    comment: str = Field(default="", max_length=10_000)
    review: bool = False
    attachments: list[AttachmentRequest] = Field(default_factory=list, max_length=20)


def _own_scheduled_letter(repository: Repository, user: User, job_id: str) -> SendJob:
    """Чужая отправка неотличима от несуществующей."""
    job = repository.get_send_job(job_id)
    if job is None or job.sender_id != user.id or job.kind != SendKind.LETTER:
        raise AppError("send_not_found", "Отправка не найдена", 404)
    if job.status != SendStatus.SCHEDULED:
        raise AppError("not_scheduled", "Письмо уже не ждёт отправки", 409)
    return job


def _refuse_while_sending(job_id: str | None) -> None:
    """Письмо прямо сейчас уходит или заменяется: ответить «отменено» было бы неправдой."""
    if job_id and job_id in letters_in_flight:
        raise AppError("mail_busy", "Письмо сейчас обрабатывается, повторите через минуту", 429)


def _own_record(repository: Repository, user: User, job_id: str | None) -> SendJob | None:
    """Запись своего ещё не ушедшего письма; для остальных (письма из v2, чужие) None."""
    job = repository.get_send_job(job_id) if job_id else None
    mine = job is not None and job.sender_id == user.id and job.kind == SendKind.LETTER
    return job if mine and job.status == SendStatus.SCHEDULED else None


# --- «Мои отправки»: сверка и отмена по записи ---------------------------------------------------


@router.post("/refresh", response_model=Envelope)
def refresh_scheduled(
    body: MailboxRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    """Сверяет свои отложенные письма с «Исходящими»: ушедшие и убранные вручную меняют статус."""
    page = repository.list_send_jobs(
        SendJobFilter(sender_id=user.id), (SendStatus.SCHEDULED,), 1, REFRESH_LIMIT, ascending=True
    )
    by_mailbox: dict[str, list] = defaultdict(list)
    for job in page.items:
        if job.kind == SendKind.LETTER:
            by_mailbox[job.from_address.lower()].append(job)

    own = body.connection.email.lower()
    now = datetime.now(UTC)
    totals: Counter[str] = Counter()
    for mailbox, jobs in by_mailbox.items():
        credentials = _credentials(body.connection, settings, mailbox)
        ids = tuple(job.id for job in jobs)
        try:
            present = _guarded(
                limiter, user, credentials, partial(sender.waiting, credentials, ids)
            )
        except AppError:
            if mailbox == own:
                raise
            totals["skipped"] += len(jobs)  # чужой ящик может быть недоступен: пропускаем
            continue
        for job in jobs:
            if job.id in present:
                totals["waiting"] += 1
                continue
            changed = reconcile_gone(repository, job.id, user.id, now)
            totals[changed.status.value if changed else "skipped"] += 1
    log.info("mail_refresh", **totals)
    return ok(
        {
            "waiting": totals["waiting"],
            "sent": totals["sent"],
            "canceled": totals["canceled"],
            "skipped": totals["skipped"],
        }
    )


@router.post("/sends/{job_id}/cancel", response_model=Envelope)
def cancel_scheduled(
    job_id: str,
    body: MailboxRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    """Убирает письмо из «Исходящих» и только потом отменяет запись."""
    job = _own_scheduled_letter(repository, user, job_id)
    credentials = _credentials(body.connection, settings, job.from_address)
    now = datetime.now(UTC)
    try:
        _guarded(limiter, user, credentials, lambda: sender.cancel_scheduled(credentials, job.id))
    except AppError as error:
        if error.code != "mail_scheduled_gone":
            raise
        _refuse_while_sending(job.id)
        changed = reconcile_gone(repository, job.id, user.id, now)  # письма уже нет в почте
    else:
        changed = cancel_record(repository, job.id, user.id, now)
    if changed is None:
        raise AppError("send_not_found", "Отправка не найдена", 404)
    log.info("mail_canceled", send_id=job.id, status=changed.status.value)
    return ok({"status": changed.status.value})


# --- панель «Запланированные письма» --------------------------------------------------------------


def _panel_credentials(body: PanelRequest, settings: Settings) -> MailCredentials:
    return _credentials(body.connection, settings, body.mailbox)


def _sync_with_mailbox(
    repository: Repository, user: User, mailbox: str, present: set[str | None]
) -> None:
    """Записи об отправках этого ящика, которых нет в «Исходящих», получают итоговый статус."""
    now = datetime.now(UTC)
    page = repository.list_send_jobs(
        SendJobFilter(sender_id=user.id), (SendStatus.SCHEDULED,), 1, REFRESH_LIMIT, ascending=True
    )
    for job in page.items:
        mine = job.kind == SendKind.LETTER and job.from_address.lower() == mailbox.lower()
        if mine and job.id not in present:
            reconcile_gone(repository, job.id, user.id, now)


@router.post("/scheduled/list", response_model=Envelope)
def list_panel(
    body: PanelRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    credentials = _panel_credentials(body, settings)
    rows = _guarded(limiter, user, credentials, partial(sender.list_scheduled, credentials))
    _sync_with_mailbox(repository, user, credentials.email, {row["scheduleId"] for row in rows})
    return ok(rows)


@router.post("/scheduled/cancel", response_model=Envelope)
def cancel_panel_item(
    body: ItemRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    credentials = _panel_credentials(body, settings)
    now = datetime.now(UTC)
    try:
        schedule_id = _guarded(
            limiter, user, credentials, partial(sender.cancel_item, credentials, body.id)
        )
    except AppError as error:
        if error.code == "mail_scheduled_gone" and _own_record(repository, user, body.schedule_id):
            _refuse_while_sending(body.schedule_id)
            reconcile_gone(repository, body.schedule_id or "", user.id, now)
        raise
    if _own_record(repository, user, schedule_id):
        cancel_record(repository, schedule_id or "", user.id, now)
    log.info("mail_canceled", send_id=schedule_id)
    return ok({})


def _changes(body: "ChangesRequest") -> ScheduledChanges:
    subject = body.subject.strip()
    if not subject:
        raise AppError("subject_required", "Укажите тему", 400)
    to, cc, bcc = _clean(body.to), _clean(body.cc), _clean(body.bcc)
    if not (to or cc or bcc):
        raise AppError("recipients_required", "Укажите хотя бы одного получателя", 400)
    send_at = _moment(body.send_at, body.utc_offset)
    if send_at <= datetime.now(UTC):
        raise AppError("time_in_past", "Время отправки должно быть в будущем", 400)
    return ScheduledChanges(subject, to, cc, bcc, send_at)


def _sync_record(repository: Repository, record: SendJob | None, changes: ScheduledChanges) -> None:
    """Запись об отправке следует за тем, что теперь лежит в «Исходящих»."""
    if record is None:
        return
    recipients = tuple(
        Recipient(address, RecipientStatus.PENDING)
        for address in dict.fromkeys((*changes.to, *changes.cc, *changes.bcc))
    )
    repository.change_send_job(
        record.id,
        lambda current: current.with_changes(
            subject=changes.subject, send_at=changes.send_at, recipients=recipients
        ),
    )


@contextmanager
def _replacing(repository: Repository, user: User, job_id: str | None) -> Iterator[SendJob | None]:
    """Замена письма в «Исходящих»: пока она идёт, сверка не считает письмо пропавшим, а если
    старое убрано и новое не ушло, запись становится неудачной, иначе потом значилась бы
    отправленной."""
    record = _own_record(repository, user, job_id)
    with letters_in_flight.hold(record.id if record else None):
        try:
            yield record
        except AppError as error:
            if record and error.code == "mail_replace_unsent":
                mark_recipients(repository, record, RecipientStatus.FAILED, error.code)
            raise


@router.post("/scheduled/update", response_model=Envelope)
def update_panel_item(
    body: UpdateRequest,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    _require_function(user, access, SendKind.LETTER)
    changes = _changes(body)
    credentials = _panel_credentials(body, settings)
    # Номер отправки берём из самого письма в Exchange, а не из слов браузера: иначе чужую
    # запись можно было бы подменить своими данными.
    rows = _guarded(limiter, user, credentials, partial(sender.list_scheduled, credentials))
    row = next((r for r in rows if r["id"] == body.id), None)
    if row is None:
        raise AppError("mail_scheduled_gone", "Письма уже нет в «Исходящих»", 409)
    schedule_id = row.get("scheduleId")
    with _replacing(repository, user, schedule_id) as record:
        _guarded(
            limiter,
            user,
            credentials,
            partial(sender.update_scheduled, credentials, body.id, changes),
        )
        _sync_record(repository, record, changes)
    log.info("mail_updated", send_id=schedule_id)
    return ok({})


# --- «Мои отправки»: то же по записи, без выбора письма в списке ---------------------------------


def _row_of(
    repository: Repository,
    user: User,
    sender: SenderBackend,
    limiter: MailLimiter,
    credentials: MailCredentials,
    job: SendJob,
) -> dict:
    """Письмо записи в «Исходящих»; если его там уже нет, запись получает итоговый статус."""
    rows = _guarded(limiter, user, credentials, partial(sender.list_scheduled, credentials))
    row = next((r for r in rows if r["scheduleId"] == job.id), None)
    if row is None:
        reconcile_gone(repository, job.id, user.id, datetime.now(UTC))
        raise AppError("mail_scheduled_gone", "Письма уже нет в «Исходящих»", 409)
    return row


@router.post("/sends/{job_id}/scheduled", response_model=Envelope)
def scheduled_of_send(
    job_id: str,
    body: MailboxRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    """Письмо из «Исходящих» (тема, получатели по полям, время) для формы изменения."""
    job = _own_scheduled_letter(repository, user, job_id)
    credentials = _credentials(body.connection, settings, job.from_address)
    row = _row_of(repository, user, sender, limiter, credentials, job)
    return ok({**row, "mailbox": job.from_address})


@router.post("/sends/{job_id}/update", response_model=Envelope)
def update_send(
    job_id: str,
    body: ChangesRequest,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    """Меняет тему, получателей и время отложенного письма."""
    _require_function(user, access, SendKind.LETTER)
    job = _own_scheduled_letter(repository, user, job_id)
    changes = _changes(body)
    credentials = _credentials(body.connection, settings, job.from_address)
    row = _row_of(repository, user, sender, limiter, credentials, job)
    with _replacing(repository, user, job.id):
        _guarded(
            limiter,
            user,
            credentials,
            partial(sender.update_scheduled, credentials, row["id"], changes),
        )
        _sync_record(repository, job, changes)
    log.info("mail_updated", send_id=job.id)
    return ok({})


@router.post("/scheduled/source", response_model=Envelope)
def read_panel_source(
    body: SourceRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    """Блоки и комментарий письма из служебной папки ящика автора, чтобы изменить текст."""
    credentials = _panel_credentials(body, settings)
    source = _guarded(
        limiter, user, credentials, partial(sender.read_source, credentials, body.schedule_id)
    )
    if source is None or not source.get("blocks"):
        raise AppError("source_not_found", "Исходник письма не найден", 404)
    # Исходник лежит в ящике, куда мог писать и другой делегат: чистим так же, как шаблоны.
    return ok({**source, "blocks": clean_blocks(list(source["blocks"]))})


@router.post("/scheduled/body", response_model=Envelope)
def replace_panel_body(
    body: BodyRequest,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    _require_function(user, access, SendKind.LETTER)
    credentials = _panel_credentials(body, settings)
    attachments = _decoded(body.attachments)
    source = {"blocks": body.blocks, "comment": body.comment, "review": body.review}
    replace = partial(
        sender.replace_body, credentials, body.schedule_id, body.html_body, attachments, source
    )
    # Письмо ищем в «Исходящих» ящика: номер отправки из запроса одним не подтверждается.
    rows = _guarded(limiter, user, credentials, partial(sender.list_scheduled, credentials))
    if not any(r.get("scheduleId") == body.schedule_id for r in rows):
        raise AppError("mail_scheduled_gone", "Письма уже нет в «Исходящих»", 409)
    with _replacing(repository, user, body.schedule_id):
        _guarded(limiter, user, credentials, replace)
    log.info("mail_body_replaced", send_id=body.schedule_id)
    return ok({})
