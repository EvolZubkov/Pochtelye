"""Отложенные письма в «Исходящих» Exchange: список, отмена, правка.

Порт проверенной на настоящем Exchange логики v2 (exchange_scheduled.py). Сервер не даёт
менять такое письмо на месте, поэтому изменение — это замена: новое сохраняется в «Исходящие»,
старое убирается (и это проверяется), новое отправляется. Так сбой не приводит к двум письмам.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from exchangelib import ExtendedProperty, FileAttachment, HTMLBody, Message

from app.mail.base import Attachment, MailError, ScheduledChanges

#: Письмо ближе этого к отправке уже не трогаем: сервер может его отправлять.
MIN_LEAD = timedelta(minutes=2)
#: PidTagMessageFlags: письмо передано на отправку и ждёт своего времени.
FLAG_SUBMITTED = 0x4
_RECIPIENT_KINDS = ("to", "cc", "bcc")
_LIST_FIELDS = (
    "subject",
    "to_recipients",
    "cc_recipients",
    "bcc_recipients",
    "has_attachments",
    "deferred_delivery_time",
    "schedule_message_flags",
    "pochtelye_schedule_id",
)


class MessageFlags(ExtendedProperty):
    property_tag = 0x0E07
    property_type = "Integer"


try:
    Message.register("schedule_message_flags", MessageFlags)
except ValueError:  # уже зарегистрировано (повторный импорт)
    pass


def _ex() -> Any:
    """Общие помощники живут в exchange.py, а он сам подключает этот модуль."""
    from app.mail import exchange

    return exchange


# --- список ----------------------------------------------------------------------------------


def outbox_items(account: Any) -> list:
    """Отложенные письма из «Исходящих»; обычные письма не включаются."""
    items = account.outbox.all().only(*_LIST_FIELDS)
    return [i for i in items if getattr(i, "deferred_delivery_time", None) is not None]


def _addresses(mailboxes: Any) -> list[str]:
    return [m.email_address for m in (mailboxes or []) if m.email_address]


def describe(item: Any, editable_ids: set[str]) -> dict[str, Any]:
    schedule_id = getattr(item, "pochtelye_schedule_id", None)
    flags = getattr(item, "schedule_message_flags", None) or 0
    return {
        "id": item.id,
        "subject": item.subject or "",
        "to": _addresses(item.to_recipients),
        "cc": _addresses(item.cc_recipients),
        "bcc": _addresses(item.bcc_recipients),
        "sendAt": item.deferred_delivery_time.isoformat(),
        "hasAttachments": bool(item.has_attachments),
        # waiting=False: письмо сняли с отправки (например, открыли в Outlook).
        "waiting": bool(flags & FLAG_SUBMITTED),
        "scheduleId": schedule_id,
        "editable": schedule_id in editable_ids,
    }


def list_scheduled(account: Any) -> list[dict[str, Any]]:
    """Ожидающие письма ящика, ближайшие по времени — первыми."""
    editable = _ex()._source_ids(account)
    rows = [describe(item, editable) for item in outbox_items(account)]
    return sorted(rows, key=lambda row: row["sendAt"])


# --- отмена ----------------------------------------------------------------------------------


def cancel_item(account: Any, item_id: str) -> str | None:
    """Переносит письмо из «Исходящих» в «Удалённые». Возвращает его метку (номер отправки)."""
    item = next((i for i in outbox_items(account) if i.id == item_id), None)
    if item is None:
        raise MailError("mail_scheduled_gone")
    schedule_id = getattr(item, "pochtelye_schedule_id", None)
    item.move_to_trash()
    if any(i.id == item_id for i in outbox_items(account)):
        raise MailError("mail_failed")
    if schedule_id:
        _ex()._delete_source(account, schedule_id)
    return schedule_id


# --- правка ----------------------------------------------------------------------------------


def update_scheduled(
    account: Any, item_id: str, changes: ScheduledChanges, now: datetime | None = None
) -> None:
    """Меняет тему, получателей и время; текст и вложения остаются."""
    now = now or datetime.now(UTC)
    if changes.send_at - now < MIN_LEAD:
        raise MailError("mail_too_close")
    ex = _ex()

    def build(old: Any) -> Any:
        wanted = {"to": changes.to, "cc": changes.cc, "bcc": changes.bcc}
        recipients = {}
        for kind in _RECIPIENT_KINDS:
            current = getattr(old, f"{kind}_recipients")
            same = wanted[kind] == tuple(_addresses(current))
            recipients[f"{kind}_recipients"] = (
                current if same else ex._mailboxes(account, wanted[kind])
            )
        return _replacement(
            account,
            old,
            subject=changes.subject,
            recipients=recipients,
            body=old.body or "",
            when=ex._ews_time(changes.send_at),
            attachments=_copy_files(old.attachments),
        )

    _swap(account, lambda item: item.id == item_id, build, now)


def replace_body(
    account: Any,
    schedule_id: str,
    html: str,
    attachments: tuple[Attachment, ...] = (),
    now: datetime | None = None,
) -> None:
    """Меняет текст; тема, получатели и время остаются. Картинки берутся из нового HTML,
    обычные вложения — из письма на сервере (одноимённые заменяются новыми)."""
    now = now or datetime.now(UTC)
    ex = _ex()
    added = [
        FileAttachment(name=a.name, content=a.content, content_type=a.mime_type)
        for a in attachments
    ]
    replaced = {a.name for a in attachments}
    new_review = any(_is_review_file(name) for name in replaced)

    def build(old: Any) -> Any:
        # Время остаётся прежним: если оно уже подошло (даже у снятого с отправки письма),
        # замена отправила бы письмо сразу.
        if old.deferred_delivery_time - now < MIN_LEAD:
            raise MailError("mail_too_close")
        changed_html, pictures = ex.convert_inline_images(html)
        kept = [
            a
            for a in old.attachments or []
            if not a.is_inline
            and a.name not in replaced
            and not (new_review and _is_review_file(a.name))
        ]
        recipients = {f"{k}_recipients": getattr(old, f"{k}_recipients") for k in _RECIPIENT_KINDS}
        return _replacement(
            account,
            old,
            subject=old.subject,
            recipients=recipients,
            body=changed_html,
            when=old.deferred_delivery_time,
            attachments=[*_copy_files(kept), *pictures, *added],
        )

    def matches(item: Any) -> bool:
        return getattr(item, "pochtelye_schedule_id", None) == schedule_id

    _swap(account, matches, build, now)


def _is_review_file(name: str | None) -> bool:
    """JSON с блоками, который прикладывается к письму «На согласование»."""
    name = name or ""
    return name.startswith("review_") and name.endswith(".json")


def _copy_files(attachments: Any) -> list:
    copies = []
    for attachment in attachments or []:
        content = getattr(attachment, "content", None)
        if content is None:  # вложенное письмо или элемент Outlook
            raise MailError("mail_unsupported_attachment")
        copies.append(
            FileAttachment(
                name=attachment.name,
                content_type=attachment.content_type,
                content=content,
                is_inline=attachment.is_inline,
                content_id=attachment.content_id,
            )
        )
    return copies


def _replacement(
    account: Any,
    old: Any,
    *,
    subject: str,
    recipients: dict,
    body: str,
    when: Any,
    attachments: list,
) -> Any:
    """Новое письмо взамен старого (ещё не сохранено)."""
    new = Message(
        account=account,
        folder=account.outbox,
        subject=subject,
        body=HTMLBody(body),
        **recipients,
    )
    new.importance = old.importance
    new.is_read_receipt_requested = old.is_read_receipt_requested
    new.deferred_delivery_time = when
    new.client_deferred_delivery_time = when
    new.pochtelye_schedule_id = getattr(old, "pochtelye_schedule_id", None)
    for attachment in attachments:
        new.attach(attachment)
    return new


def _swap(
    account: Any, matches: Callable[[Any], bool], build: Callable[[Any], Any], now: datetime
) -> None:
    """Находит письмо в «Исходящих», сохраняет новое, убирает старое и отправляет новое."""
    old = next((i for i in account.outbox.all() if matches(i)), None)
    if old is None:
        raise MailError("mail_scheduled_gone")
    waiting = bool((getattr(old, "schedule_message_flags", None) or 0) & FLAG_SUBMITTED)
    if waiting and old.deferred_delivery_time - now < MIN_LEAD:
        raise MailError("mail_too_close")
    new = build(old)
    new.save()
    _replace(account, old, new)


def _remove(account: Any, old: Any) -> bool:
    old_id = old.id
    try:
        old.move_to_trash()
        return not any(i.id == old_id for i in outbox_items(account))
    except Exception:  # noqa: BLE001 - причина не важна: старое письмо осталось на месте
        return False


def _keep_as_draft(account: Any, message: Any) -> None:
    try:
        message.move(account.drafts)
    except Exception:  # noqa: BLE001 - исходная ошибка отправки важнее
        pass


def _replace(account: Any, old: Any, new: Any) -> None:
    if not _remove(account, old):
        _ex()._discard(new)
        raise MailError("mail_replace_failed")  # старое письмо осталось без изменений
    try:
        new.send(save_copy=True, copy_to_folder=account.sent)
    except Exception:
        _keep_as_draft(account, new)
        raise MailError("mail_replace_unsent") from None  # старое убрано, новое в «Черновиках»
