"""Отправка почты за интерфейсом SenderBackend (Exchange EWS; позже SMTP и клиент)."""

from app.mail.base import (
    Attachment,
    Letter,
    MailCredentials,
    MailError,
    Meeting,
    ScheduledChanges,
    SenderBackend,
    Suggestion,
)

__all__ = [
    "Attachment",
    "Letter",
    "MailCredentials",
    "MailError",
    "Meeting",
    "ScheduledChanges",
    "SenderBackend",
    "Suggestion",
]
