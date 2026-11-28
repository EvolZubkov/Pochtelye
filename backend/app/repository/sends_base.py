"""Записи об отправках (ADR-0006): копия того, что лежит в Exchange у автора.

Кто отправил, хранится как id пользователя; имя по нему находит админка. Адреса
получателей — персональные данные, в журналы приложения не пишутся.
Статус не задаётся отдельно: он следует из статусов получателей.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class SendKind(StrEnum):
    LETTER = "letter"
    MEETING = "meeting"
    BULK = "bulk"


class RecipientStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    CANCELED = "canceled"


class SendStatus(StrEnum):
    SCHEDULED = "scheduled"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    CANCELED = "canceled"


@dataclass(frozen=True)
class Recipient:
    email: str
    status: RecipientStatus
    error: str | None = None


def _count(recipients: tuple[Recipient, ...], status: RecipientStatus) -> int:
    return sum(r.status == status for r in recipients)


def status_of(recipients: tuple[Recipient, ...]) -> SendStatus:
    pending = _count(recipients, RecipientStatus.PENDING)
    processed = _count(recipients, RecipientStatus.SENT) + _count(
        recipients, RecipientStatus.FAILED
    )
    if _count(recipients, RecipientStatus.SENDING) or (pending and processed):
        return SendStatus.SENDING
    if pending:
        return SendStatus.SCHEDULED
    if _count(recipients, RecipientStatus.FAILED):
        return SendStatus.FAILED
    sent = _count(recipients, RecipientStatus.SENT)
    return SendStatus.SENT if sent else SendStatus.CANCELED


def derived_fields(recipients: tuple[Recipient, ...]) -> dict:
    return {
        "status": status_of(recipients),
        "recipient_count": len(recipients),
        "sent_count": _count(recipients, RecipientStatus.SENT),
        "pending_count": _count(recipients, RecipientStatus.PENDING),
    }


def search_text(subject: str, recipients: tuple[Recipient, ...]) -> str:
    """По этой строке ищут: тема и адреса получателей без учёта регистра."""
    return "\n".join([subject, *(r.email for r in recipients)]).casefold()


@dataclass(frozen=True)
class SendJobSummary:
    """Отправка без списка получателей: для списков."""

    id: str
    sender_id: str
    kind: SendKind
    subject: str
    from_address: str
    send_at: datetime
    created_at: datetime
    updated_at: datetime
    status: SendStatus
    recipient_count: int
    sent_count: int
    pending_count: int
    canceled_by: str | None
    canceled_at: datetime | None


@dataclass(frozen=True)
class SendJob(SendJobSummary):
    recipients: tuple[Recipient, ...]

    @classmethod
    def build(cls, *, recipients: tuple[Recipient, ...], **fields) -> "SendJob":
        """Статус и счётчики вычисляются по получателям."""
        values = {"canceled_by": None, "canceled_at": None, **fields}
        return cls(recipients=recipients, **values, **derived_fields(recipients))

    def with_changes(self, **changes) -> "SendJob":
        recipients = changes.get("recipients", self.recipients)
        return replace(self, **changes, **derived_fields(recipients))


@dataclass(frozen=True)
class NewSendJob:
    sender_id: str
    kind: SendKind
    subject: str
    from_address: str
    send_at: datetime
    recipients: tuple[Recipient, ...]


@dataclass(frozen=True)
class SendJobFilter:
    sender_id: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    query: str = ""


@dataclass(frozen=True)
class SendJobPage:
    items: tuple[SendJobSummary, ...]
    total: int
    counts: dict[SendStatus, int]  # по всем статусам с тем же фильтром


class SendJobRepository(Protocol):
    def create_send_job(self, new: NewSendJob) -> SendJob: ...

    def get_send_job(self, job_id: str) -> SendJob | None: ...

    def change_send_job(self, job_id: str, apply: Callable[[SendJob], SendJob]) -> SendJob | None:
        """Читает, применяет apply и сохраняет за одну операцию; None, если записи нет.

        Сохраняются тема, время, получатели и отметка об отмене. Исключение из apply
        оставляет запись без изменений.
        """
        ...

    def list_send_jobs(
        self,
        flt: SendJobFilter,
        statuses: tuple[SendStatus, ...],
        page: int,
        limit: int,
        ascending: bool,
    ) -> SendJobPage: ...

    def list_send_job_senders(self) -> tuple[str, ...]: ...
