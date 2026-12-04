"""Почта пользователя. Пароль приходит с каждым запросом и нигде не сохраняется (ADR-0006).

Перед отправкой создаётся запись об отправке: если хранилище недоступно, письмо не уходит.
Адреса, темы и тексты писем в журнал не попадают.
"""

import base64
import binascii
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Annotated, Any, TypeVar

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import Field, SecretStr, StringConstraints, field_validator

from app import send_rules
from app.access import Access, get_access
from app.config import Settings
from app.deps import get_current_user, get_repository, get_settings
from app.envelope import CamelModel, Envelope, ok
from app.errors import AppError
from app.inflight import letters_in_flight
from app.mail import (
    Attachment,
    Letter,
    MailCredentials,
    MailError,
    Meeting,
    SenderBackend,
)
from app.ratelimit import Attempt, FailureLimiter
from app.repository import (
    NewSendJob,
    Recipient,
    RecipientStatus,
    Repository,
    SendJob,
    SendKind,
    SendStatus,
    User,
)
from app.routes_sends import KIND_FEATURES

router = APIRouter(prefix="/api/mail")
log = structlog.get_logger()

MAX_FIELD = 200
MAX_RECIPIENTS = 500
MAX_ATTACHMENTS = 20
MAX_ATTACHMENTS_BYTES = 25 * 1024 * 1024
MAX_HTML_CHARS = 10_000_000
MAX_BASE64_CHARS = MAX_ATTACHMENTS_BYTES * 4 // 3 + 4
MIN_SUGGEST_CHARS = 2
MAX_SUGGEST_CHARS = 100
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
# Ошибка адресата — не сбой сервера, остальные ошибки почты отдаются как 502.
STATUS_BY_CODE = {
    "mail_recipient_not_found": 400,
    "mail_scheduled_gone": 409,
    "mail_too_close": 409,
    "mail_replace_failed": 409,
    "mail_unsupported_attachment": 400,
}
# Письма нет в «Исходящих»: если срок уже пришёл, оно ушло (запас на задержку часов).
SENT_GRACE = timedelta(minutes=1)

Address = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_FIELD)]
T = TypeVar("T")


class ConnectionRequest(CamelModel):
    server: str = Field(min_length=1, max_length=MAX_FIELD)
    login: str = Field(min_length=1, max_length=MAX_FIELD)
    password: SecretStr = Field(min_length=1, max_length=MAX_FIELD)
    email: str = Field(max_length=MAX_FIELD, pattern=EMAIL_PATTERN)

    @field_validator("server", "login", "email", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class AttachmentRequest(CamelModel):
    name: str = Field(min_length=1, max_length=MAX_FIELD)
    content: str = Field(max_length=MAX_BASE64_CHARS)
    mime_type: str = Field(default="application/octet-stream", max_length=100)


class Message(CamelModel):
    """Общие поля письма и встречи."""

    connection: ConnectionRequest
    from_address: str | None = Field(default=None, max_length=MAX_FIELD)
    subject: str = Field(max_length=500)
    to: list[Address] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    cc: list[Address] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    bcc: list[Address] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    html_body: str = Field(default="", max_length=MAX_HTML_CHARS)
    attachments: list[AttachmentRequest] = Field(default_factory=list, max_length=MAX_ATTACHMENTS)
    #: Часовой пояс пользователя: часы к востоку от UTC.
    utc_offset: float = Field(default=3, ge=-12, le=14)


class LetterRequest(Message):
    send_at: str | None = Field(default=None, max_length=40)
    importance: str = Field(default="normal", pattern="^(low|normal|high)$")
    read_receipt: bool = False
    #: Блоки письма: по ним отложенное письмо потом можно изменить (хранятся в ящике автора).
    source: dict[str, Any] | None = None


class MeetingRequest(Message):
    location: str = Field(default="", max_length=MAX_FIELD)
    start: str = Field(max_length=40)
    end: str = Field(max_length=40)


class SuggestRequest(CamelModel):
    connection: ConnectionRequest
    query: str = Field(max_length=MAX_SUGGEST_CHARS)


class MailLimiter(FailureLimiter):
    """Счётчик неверных паролей, который знает и хранилище: так он закрепляет логин за человеком."""

    def __init__(self, repository: Repository, **options: Any) -> None:
        super().__init__(**options)
        self.repository = repository


def get_sender(request: Request) -> SenderBackend:
    return request.app.state.sender


def get_mail_limiter(request: Request) -> MailLimiter:
    return request.app.state.mail_limiter


def _allowed_server(server: str, settings: Settings) -> str:
    """Сервер берётся из списка: иначе контейнер можно направить с паролем куда угодно."""
    name = server.lower()
    if name not in {allowed.lower() for allowed in settings.exchange_servers}:
        raise AppError("mail_server_not_allowed", "Этот сервер почты не разрешён", 400)
    return name


def _credentials(
    connection: ConnectionRequest, settings: Settings, mailbox: str | None = None
) -> MailCredentials:
    return MailCredentials(
        _allowed_server(connection.server, settings),
        connection.login,
        connection.password.get_secret_value(),
        (mailbox or "").strip() or connection.email,
    )


# На пользователя больше, чем на учётную запись почты: у человека бывают и свои опечатки.
MAX_FAILURES_PER_USER = 6


def canonical_login(login: str) -> str:
    """Один человек под любым написанием: домен\\имя, имя@домен, регистр, «ſ» вместо «s»."""
    name = unicodedata.normalize("NFKC", login).strip()
    name = name.rsplit("\\", 1)[-1].split("@", 1)[0]
    return name.strip().casefold()


def _bind_login(repository: Repository, user_id: str, login: str) -> None:
    """Закрепляет логин, если за это время его не закрепил параллельный запрос. Сбой записи не
    должен превращать уже выполненное действие с почтой в ошибку."""
    try:
        fresh = repository.get_user(user_id)
        if fresh is not None and fresh.mail_login is None:
            repository.update_user(user_id, {"mail_login": login})
    except Exception:
        log.warning("mail_login_bind_failed")


def _guarded(
    limiter: MailLimiter, user: User, credentials: MailCredentials, call: Callable[[], T]
) -> T:
    """Неверные пароли подряд блокируют учётную запись в домене: останавливаемся раньше.

    Логин пользователя закрепляется за ним после первого успешного входа, и чужой логин
    дальше не проверяется вовсе. Пока он не закреплён, считаются два счётчика. По учётной записи
    почты (по имени без домена и регистра): сбрасывается только успехом с ней же. По пользователю
    приложения (против перебора многих записей): успехом не сбрасывается и истекает сам.
    """
    login = canonical_login(credentials.login)
    if user.mail_login is not None and user.mail_login != login:
        raise AppError(
            "mail_login_mismatch",
            "К профилю привязан другой логин почты: если он изменился, обратитесь к администратору",
            403,
        )
    account = f"login|{login}"
    person = f"user|{user.id}"
    with limiter.attempt((account, None), (person, MAX_FAILURES_PER_USER)) as verdict:
        if verdict == Attempt.BUSY:
            raise AppError("mail_busy", "Предыдущие действия с почтой ещё идут", 429)
        if verdict == Attempt.BLOCKED:
            raise AppError("too_many_attempts", "Слишком много попыток, попробуйте позже", 429)
        try:
            result = call()
        except MailError as error:
            if error.code == "mail_auth_failed":
                limiter.record_failure(account)
                limiter.record_failure(person)
            log.info("mail_failed", result=error.code)
            raise AppError(
                error.code,
                "Не удалось выполнить действие с почтой",
                STATUS_BY_CODE.get(error.code, 502),
            ) from None
        limiter.reset(account)
    if user.mail_login is None:
        _bind_login(limiter.repository, user.id, login)
    return result


def _require_function(user: User, access: Access, kind: SendKind) -> None:
    features = access.profile.get("features") or {}
    if not user.role.is_manager and features.get(KIND_FEATURES[kind]) is False:
        raise AppError("forbidden", "Этот тип отправки вам недоступен", 403)


def _moment(text: str, utc_offset: float) -> datetime:
    """Местное время пользователя без пояса → момент в UTC."""
    try:
        local = datetime.fromisoformat(text)
    except ValueError:
        raise AppError("bad_datetime", "Некорректная дата", 400) from None
    if local.tzinfo is None:
        local = local.replace(tzinfo=timezone(timedelta(hours=utc_offset)))
    return local.astimezone(UTC)


def _decoded(items: list[AttachmentRequest]) -> tuple[Attachment, ...]:
    files = []
    encoded = 0
    for item in items:
        encoded += len(item.content)
        if encoded > MAX_ATTACHMENTS_BYTES * 4 // 3 + 4:
            raise AppError("attachments_too_large", "Вложения слишком большие", 400)
        try:
            content = base64.b64decode(item.content, validate=True)
        except (binascii.Error, ValueError):
            raise AppError("bad_attachment", "Вложение повреждено", 400) from None
        files.append(Attachment(item.name, content, item.mime_type))
    if sum(len(f.content) for f in files) > MAX_ATTACHMENTS_BYTES:
        raise AppError("attachments_too_large", "Вложения слишком большие", 400)
    return tuple(files)


def _clean(names: list[str]) -> tuple[str, ...]:
    return tuple(name for name in names if name)


def _prepared(body: Message) -> tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    subject = body.subject.strip()
    if not subject:
        raise AppError("subject_required", "Укажите тему", 400)
    to, cc, bcc = _clean(body.to), _clean(body.cc), _clean(body.bcc)
    if not (to or cc or bcc):
        raise AppError("recipients_required", "Укажите хотя бы одного получателя", 400)
    return subject, to, cc, bcc


def _record(
    repository: Repository,
    user: User,
    kind: SendKind,
    subject: str,
    from_address: str,
    send_at: datetime,
    recipients: tuple[str, ...],
) -> SendJob:
    unique = tuple(dict.fromkeys(recipients))
    return repository.create_send_job(
        NewSendJob(
            sender_id=user.id,
            kind=kind,
            subject=subject,
            from_address=from_address,
            send_at=send_at,
            recipients=tuple(Recipient(address, RecipientStatus.PENDING) for address in unique),
        )
    )


def reconcile_gone(
    repository: Repository, job_id: str, user_id: str, now: datetime
) -> SendJob | None:
    """Письма нет в «Исходящих»: срок пришёл — оно ушло, иначе его убрали из почты вручную.
    Письмо, которое сервер прямо сейчас отправляет или заменяет, не трогается."""
    if job_id in letters_in_flight:
        return repository.get_send_job(job_id)

    def apply(current: SendJob) -> SendJob:
        if current.status != SendStatus.SCHEDULED:
            return current
        if current.send_at <= now + SENT_GRACE:
            return current.with_changes(
                recipients=tuple(
                    Recipient(r.email, RecipientStatus.SENT)
                    if r.status == RecipientStatus.PENDING
                    else r
                    for r in current.recipients
                )
            )
        return send_rules.cancel_job(current, user_id, now)

    return repository.change_send_job(job_id, apply)


def cancel_record(
    repository: Repository, job_id: str, user_id: str, now: datetime
) -> SendJob | None:
    """Письмо убрано из почты: запись становится отменённой."""
    return repository.change_send_job(
        job_id, lambda current: send_rules.cancel_job(current, user_id, now)
    )


def _store_source(
    sender: SenderBackend,
    credentials: MailCredentials,
    job_id: str,
    body: "LetterRequest",
) -> str | None:
    """Исходник нужен только для правки письма: письмо уже отложено, поэтому сбой не ошибка.
    Возвращает код причины, если исходник не сохранён."""
    if body.source is None:
        return "source_missing"
    try:
        sender.save_source(credentials, job_id, body.source)
    except MailError as error:
        log.info("mail_source_not_saved", result=error.code)
        return error.code
    return None


def mark_recipients(
    repository: Repository, job: SendJob, status: RecipientStatus, error: str | None = None
) -> None:
    repository.change_send_job(
        job.id,
        lambda current: current.with_changes(
            recipients=tuple(Recipient(r.email, status, error) for r in current.recipients)
        ),
    )


def _deliver(
    repository: Repository,
    limiter: MailLimiter,
    user: User,
    job: SendJob,
    credentials: MailCredentials,
    send: Callable[[], T],
    done: RecipientStatus | None,
) -> T:
    """Отправляет и обновляет запись: сбой помечает получателей, успех — тех, кому письмо
    ушло сразу (отложенное остаётся в очереди до срока)."""
    try:
        with letters_in_flight.hold(job.id):
            result = _guarded(limiter, user, credentials, send)
    except AppError as error:
        mark_recipients(repository, job, RecipientStatus.FAILED, error.code)
        raise
    if done is not None:
        mark_recipients(repository, job, done)
    return result


@router.post("/check", response_model=Envelope)
def check_connection(
    body: ConnectionRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    credentials = _credentials(body, settings)
    _guarded(limiter, user, credentials, lambda: sender.check_connection(credentials))
    log.info("mail_check", result="ok")
    return ok({"connected": True})


@router.post("/letters", response_model=Envelope)
def send_letter(
    body: LetterRequest,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    _require_function(user, access, SendKind.LETTER)
    credentials = _credentials(body.connection, settings, body.from_address)
    subject, to, cc, bcc = _prepared(body)
    attachments = _decoded(body.attachments)
    now = datetime.now(UTC)
    send_at = _moment(body.send_at, body.utc_offset) if body.send_at else None
    if send_at is not None and send_at <= now:
        raise AppError("time_in_past", "Время отправки должно быть в будущем", 400)

    job = _record(
        repository,
        user,
        SendKind.LETTER,
        subject,
        credentials.email,
        send_at or now,
        (*to, *cc, *bcc),
    )
    letter = Letter(
        subject,
        body.html_body,
        to,
        cc,
        bcc,
        attachments,
        send_at,
        body.importance,
        body.read_receipt,
        job.id,
    )
    copy_saved = _deliver(
        repository,
        limiter,
        user,
        job,
        credentials,
        lambda: sender.send_letter(credentials, letter),
        None if send_at else RecipientStatus.SENT,
    )
    source_error = _store_source(sender, credentials, job.id, body) if send_at else None
    log.info(
        "mail_sent",
        kind="letter",
        send_id=job.id,
        count=job.recipient_count,
        deferred=send_at is not None,
    )
    return ok(
        {
            "sendId": job.id,
            "copySaved": copy_saved,
            "deferred": send_at is not None,
            "sourceSaved": None if not send_at else source_error is None,
            "sourceError": source_error,
        }
    )


@router.post("/meetings", response_model=Envelope)
def send_meeting(
    body: MeetingRequest,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    settings: Settings = Depends(get_settings),
    repository: Repository = Depends(get_repository),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    _require_function(user, access, SendKind.MEETING)
    if _clean(body.to) and _clean(body.bcc):
        # Exchange не знает скрытых участников: вместе с «Кому» они молча не получили бы
        # приглашение, а добавить их к участникам значило бы показать всем.
        raise AppError(
            "mail_meeting_bcc", "У приглашения нет скрытой копии: уберите эти адреса", 400
        )
    credentials = _credentials(body.connection, settings, body.from_address)
    subject, to, cc, bcc = _prepared(body)
    start = _moment(body.start, body.utc_offset)
    end = _moment(body.end, body.utc_offset)
    if end <= start:
        raise AppError("meeting_end_before_start", "Окончание должно быть позже начала", 400)

    meeting = Meeting(
        subject,
        body.html_body,
        to,
        cc,
        bcc,
        body.location.strip(),
        start,
        end,
        _decoded(body.attachments),
    )
    job = _record(
        repository,
        user,
        SendKind.MEETING,
        subject,
        credentials.email,
        datetime.now(UTC),
        (*to, *cc, *bcc),
    )
    _deliver(
        repository,
        limiter,
        user,
        job,
        credentials,
        lambda: sender.send_meeting(credentials, meeting),
        RecipientStatus.SENT,
    )
    log.info("mail_sent", kind="meeting", send_id=job.id, count=job.recipient_count)
    return ok({"sendId": job.id})


@router.post("/suggest", response_model=Envelope)
def suggest_recipients(
    body: SuggestRequest,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    sender: SenderBackend = Depends(get_sender),
    limiter: MailLimiter = Depends(get_mail_limiter),
) -> dict:
    credentials = _credentials(body.connection, settings)
    query = body.query.strip()
    if len(query) < MIN_SUGGEST_CHARS:
        return ok([])
    found = _guarded(limiter, user, credentials, lambda: sender.suggest(credentials, query))
    return ok([{"name": item.name, "email": item.email} for item in found])
