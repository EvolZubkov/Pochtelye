"""Получатели в виде, в котором они лежат в базе и в файлах."""

from app.repository.sends_base import Recipient, RecipientStatus


def encode_recipients(recipients: tuple[Recipient, ...]) -> list[dict]:
    return [{"email": r.email, "status": r.status.value, "error": r.error} for r in recipients]


def decode_recipients(items: list[dict]) -> tuple[Recipient, ...]:
    return tuple(
        Recipient(item["email"], RecipientStatus(item["status"]), item.get("error"))
        for item in items
    )
