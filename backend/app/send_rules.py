"""Что можно делать с отправкой. До начала меняется всё; после начала только получатели,
которым письмо ещё не ушло. Менять, отменять и повторять может только автор (ADR-0006),
это проверяют маршруты.
"""

from datetime import datetime

from app.errors import AppError
from app.repository import (
    Recipient,
    RecipientStatus,
    SendJob,
    SendJobSummary,
    SendKind,
    SendStatus,
)

_RECIPIENTS_OPEN = (SendStatus.SCHEDULED, SendStatus.SENDING)


def can_edit_details(job: SendJobSummary) -> bool:
    return job.status == SendStatus.SCHEDULED


def can_edit_recipients(job: SendJobSummary) -> bool:
    return job.status in _RECIPIENTS_OPEN


def can_cancel(job: SendJobSummary) -> bool:
    return job.pending_count > 0


def has_edit(job: SendJobSummary) -> bool:
    """Встречи после отправки живут в календаре: из приложения их не меняют."""
    return job.kind != SendKind.MEETING


def can_retry(job: SendJobSummary) -> bool:
    # Письма и встречи повторить нечем: приложение не хранит ни пароль, ни отправленный текст.
    return job.status == SendStatus.FAILED and job.kind == SendKind.BULK


def _reject(code: str) -> AppError:
    return AppError(code, "Действие с отправкой отклонено", 400)


def _replace_pending(job: SendJob, emails: list[str]) -> tuple[Recipient, ...]:
    locked = tuple(r for r in job.recipients if r.status != RecipientStatus.PENDING)
    taken = {r.email for r in locked}
    added = tuple(
        Recipient(email, RecipientStatus.PENDING) for email in emails if email not in taken
    )
    nothing_to_send = job.status == SendStatus.SCHEDULED and not added
    if nothing_to_send or not locked + added:
        raise _reject("recipients_required")
    return locked + added


def apply_edit(
    job: SendJob,
    now: datetime,
    subject: str | None = None,
    send_at: datetime | None = None,
    recipients: list[str] | None = None,
) -> SendJob:
    """recipients — новый список ещё не получивших письмо (адреса уже проверены)."""
    touches_details = subject is not None or send_at is not None
    if not can_edit_recipients(job) or (touches_details and not can_edit_details(job)):
        raise _reject("not_editable")
    if subject is not None and not subject.strip():
        raise _reject("subject_required")
    if send_at is not None and send_at <= now:
        raise _reject("time_in_past")
    changes: dict = {}
    if subject is not None:
        changes["subject"] = subject.strip()
    if send_at is not None:
        changes["send_at"] = send_at
    if recipients is not None:
        changes["recipients"] = _replace_pending(job, recipients)
    return job.with_changes(**changes)


def cancel_job(job: SendJob, user_id: str, now: datetime) -> SendJob:
    if not can_cancel(job):
        raise _reject("not_editable")
    recipients = tuple(
        Recipient(r.email, RecipientStatus.CANCELED) if r.status == RecipientStatus.PENDING else r
        for r in job.recipients
    )
    return job.with_changes(recipients=recipients, canceled_by=user_id, canceled_at=now)


def retry_job(job: SendJob, now: datetime) -> SendJob:
    if not can_retry(job):
        raise _reject("not_editable")
    recipients = tuple(
        Recipient(r.email, RecipientStatus.PENDING) if r.status == RecipientStatus.FAILED else r
        for r in job.recipients
    )
    return job.with_changes(recipients=recipients, send_at=now)
