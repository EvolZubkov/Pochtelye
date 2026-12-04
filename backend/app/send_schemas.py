"""Запросы и ответы API отправок."""

import re
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, Field, field_validator

from app import send_rules
from app.envelope import CamelModel
from app.repository import SendJob, SendJobSummary, SendKind, User

MAX_RECIPIENTS = 10_000
MAX_SUBJECT_LENGTH = 500
MAX_EMAIL_LENGTH = 255
EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.match(cleaned):
        raise ValueError("некорректный email")
    return cleaned


Email = Annotated[str, AfterValidator(_email)]
Recipients = Annotated[
    list[Email],
    Field(max_length=MAX_RECIPIENTS),
    AfterValidator(lambda items: list(dict.fromkeys(items))),
]


class SendCreate(CamelModel):
    kind: SendKind
    subject: str = Field(min_length=1, max_length=MAX_SUBJECT_LENGTH)
    from_address: Email = Field(alias="from")
    send_at: AwareDatetime
    recipients: Recipients = Field(min_length=1)

    @field_validator("subject")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("пустая тема")
        return value.strip()


class SendChanges(CamelModel):
    subject: str | None = Field(default=None, max_length=MAX_SUBJECT_LENGTH)
    send_at: AwareDatetime | None = None
    recipients: Recipients | None = None


def _person(user_id: str, labels: dict[str, str]) -> dict:
    return {"id": user_id, "name": labels.get(user_id)}


def summary_dto(job: SendJobSummary, viewer: User, labels: dict[str, str]) -> dict:
    own = job.sender_id == viewer.id
    canceled = (
        {"by": _person(job.canceled_by, labels), "at": job.canceled_at.isoformat()}
        if job.canceled_by and job.canceled_at
        else None
    )
    return {
        "id": job.id,
        "kind": job.kind.value,
        "subject": job.subject,
        "from": job.from_address,
        "sendAt": job.send_at.isoformat(),
        "status": job.status.value,
        "recipientCount": job.recipient_count,
        "sentCount": job.sent_count,
        "sender": _person(job.sender_id, labels),
        "canceled": canceled,
        "isOwn": own,
        "canEdit": own and send_rules.can_edit_recipients(job) and send_rules.has_edit(job),
        "canCancel": own and send_rules.can_cancel(job) and send_rules.has_edit(job),
        "canRetry": own and send_rules.can_retry(job),
    }


def detail_dto(job: SendJob, viewer: User, labels: dict[str, str]) -> dict:
    return {
        **summary_dto(job, viewer, labels),
        "canEditDetails": job.sender_id == viewer.id and send_rules.can_edit_details(job),
        "recipients": [
            {"email": r.email, "status": r.status.value, "error": r.error} for r in job.recipients
        ],
    }
