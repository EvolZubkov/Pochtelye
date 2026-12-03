"""Exchange (EWS) по образцу v2: вход NTLM, без автоопределения сервера."""

import base64
import binascii
import json
import logging
import mimetypes
import re
import ssl
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TypeVar

import requests
from exchangelib import (
    DELEGATE,
    NTLM,
    Account,
    Attendee,
    Build,
    CalendarItem,
    Configuration,
    Credentials,
    ExtendedProperty,
    FileAttachment,
    Folder,
    HTMLBody,
    Mailbox,
    Message,
    Version,
    errors,
)
from exchangelib.ewsdatetime import EWSDateTime
from exchangelib.protocol import BaseProtocol, close_connections

from app.mail import scheduled
from app.mail.base import (
    Attachment,
    Letter,
    MailCredentials,
    MailError,
    Meeting,
    ScheduledChanges,
    Suggestion,
)

EXCHANGE_BUILD = (15, 1)  # Exchange 2016
TIMEOUT_SECONDS = 30
SUGGEST_LIMIT = 8
_T = TypeVar("_T")
_CERTIFICATE_MARK = "CERTIFICATE_VERIFY_FAILED"
_IMPORTANCE = {"low": "Low", "high": "High"}
_INLINE_IMAGE = re.compile(r'src="data:([^;"]+);base64,([^"]+)"')
SOURCE_FOLDER = "Почтелье"  # служебная папка ящика автора
SOURCE_FILE = "source.json"
SOURCE_SUBJECT = "Почтелье: исходник"


class DeferredSendTime(ExtendedProperty):
    property_tag = 0x3FEF  # по нему сервер держит письмо до срока
    property_type = "SystemTime"


class ClientDeferredTime(ExtendedProperty):
    property_tag = 0x000F  # по нему задержку показывает Outlook
    property_type = "SystemTime"


class ScheduleId(ExtendedProperty):
    distinguished_property_set_id = "PublicStrings"
    property_name = "PochtelyeScheduleId"  # номер отправки на письме в «Исходящих»
    property_type = "String"


def _register_properties() -> None:
    for name, prop in (
        ("deferred_delivery_time", DeferredSendTime),
        ("client_deferred_delivery_time", ClientDeferredTime),
        ("pochtelye_schedule_id", ScheduleId),
    ):
        try:
            Message.register(name, prop)
        except ValueError:  # уже зарегистрировано (повторный импорт)
            pass


_register_properties()


class RecipientNotFound(Exception):
    """Имя получателя не нашлось в адресной книге."""


def build_ssl_context(ca_file: str | None) -> ssl.SSLContext:
    """Проверка сертификата всегда включена. Доверяем хранилищу системы (там корневой
    сертификат компании) и, если задан, файлу EXCHANGE_CA_FILE."""
    context = ssl.create_default_context()
    if ca_file:
        context.load_verify_locations(cafile=ca_file)
    return context


def configure_exchange(ca_file: str | None) -> None:
    """Общие настройки библиотеки: сертификаты, таймаут и тишина в журнале."""
    context = build_ssl_context(ca_file)

    class SystemTrustAdapter(requests.adapters.HTTPAdapter):
        def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
            super().init_poolmanager(*args, ssl_context=context, **kwargs)

    BaseProtocol.HTTP_ADAPTER_CLS = SystemTrustAdapter
    BaseProtocol.TIMEOUT = TIMEOUT_SECONDS
    # Сообщения библиотеки могут содержать адреса и логины.
    logging.getLogger("exchangelib").setLevel(logging.CRITICAL)


def open_exchange_account(credentials: MailCredentials) -> Any:
    config = Configuration(
        server=credentials.server,
        credentials=Credentials(username=credentials.login, password=credentials.password),
        auth_type=NTLM,
        version=Version(build=Build(*EXCHANGE_BUILD)),
    )
    return Account(
        primary_smtp_address=credentials.email,
        config=config,
        autodiscover=False,
        access_type=DELEGATE,
    )


# --- ошибки ----------------------------------------------------------------------------------


def _is_certificate_problem(error: BaseException | None) -> bool:
    while error is not None:
        if isinstance(error, requests.exceptions.SSLError) or _CERTIFICATE_MARK in str(error):
            return True
        error = error.__cause__ or error.__context__
    return False


def _code_of(error: Exception) -> str:
    # Порядок важен: ошибки ящика в библиотеке наследуют TransportError.
    if isinstance(error, errors.UnauthorizedError):
        return "mail_auth_failed"
    if isinstance(error, errors.ErrorNonExistentMailbox):
        return "mail_mailbox_not_found"
    if isinstance(error, errors.ErrorAccessDenied):
        return "mail_access_denied"
    if _is_certificate_problem(error):
        return "mail_certificate"
    if isinstance(error, errors.TransportError | requests.exceptions.RequestException):
        return "mail_unreachable"
    return "mail_failed"


def _folders_unavailable(error: Exception) -> bool:
    """Так выглядит ящик с правом только SendAs: у него нет своих папок."""
    text = f"{type(error).__name__} {error}"
    return "ErrorFolderNotFound" in text or "No usable default" in text


# --- получатели ------------------------------------------------------------------------------


def _resolve_names(account: Any, query: str) -> list:
    """Поиск по адресной книге Exchange (ResolveNames)."""
    from exchangelib.services import ResolveNames

    service = ResolveNames(protocol=account.protocol)
    try:
        return list(
            service.call(
                unresolved_entries=[query],
                return_full_contact_data=False,
                search_scope="ContactsActiveDirectory",
            )
        )
    except errors.ErrorNameResolutionNoResults:
        return []


def _mailbox(account: Any, name: str) -> Any:
    """Адрес берётся как есть; имя ищется в адресной книге (в том числе личные группы)."""
    if "@" in name:
        return Mailbox(email_address=name)
    try:
        found = _resolve_names(account, name)
    except errors.UnauthorizedError:
        raise
    except Exception:  # noqa: BLE001 - не нашли: получатель указан неверно
        found = []
    for item in found:
        mailbox = item[0] if isinstance(item, tuple) else item
        if isinstance(mailbox, Exception):
            continue
        address = getattr(mailbox, "email_address", None)
        if address and "@" in address:
            return Mailbox(email_address=address)
        item_id = getattr(mailbox, "item_id", None)
        if item_id and getattr(mailbox, "mailbox_type", None) == "PrivateDL":
            return Mailbox(
                name=getattr(mailbox, "name", name),
                routing_type="MAPIPDL",
                mailbox_type="PrivateDL",
                item_id=item_id,
            )
    raise RecipientNotFound


def _attendee(account: Any, name: str) -> Any:
    return Attendee(mailbox=_mailbox(account, name))


def _mailboxes(account: Any, names: tuple[str, ...]) -> list | None:
    return [_mailbox(account, name) for name in names] or None


# --- содержимое ------------------------------------------------------------------------------


def convert_inline_images(html: str) -> tuple[str, list[Any]]:
    """Outlook не показывает data: в письме, поэтому картинки становятся вложениями с cid."""
    attachments: list[Any] = []

    def replace(match: re.Match) -> str:
        mime_type, data = match.group(1), match.group(2)
        try:
            content = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            return match.group(0)
        content_id = f"img_{len(attachments)}_{uuid.uuid4().hex[:8]}"
        extension = (mimetypes.guess_extension(mime_type) or ".png").replace(".jpe", ".jpg")
        attachments.append(
            FileAttachment(
                name=f"img_{len(attachments) + 1}{extension}",
                content_type=mime_type,
                content_id=content_id,
                is_inline=True,
                content=content,
            )
        )
        return f'src="cid:{content_id}"'

    return _INLINE_IMAGE.sub(replace, html), attachments


def _files(attachments: tuple[Attachment, ...]) -> list[Any]:
    return [
        FileAttachment(name=a.name, content_type=a.mime_type, content=a.content)
        for a in attachments
    ]


def _ews_time(moment: datetime) -> EWSDateTime:
    return EWSDateTime.from_datetime(moment.astimezone(UTC))


# --- отложенные письма и исходники -----------------------------------------------------------


def _waiting_items(account: Any, job_id: str) -> list:
    return [
        item
        for item in account.outbox.all()
        if getattr(item, "pochtelye_schedule_id", None) == job_id
    ]


def _remove_waiting(account: Any, job_id: str) -> None:
    """Письмо уходит в «Удалённые»; если его в «Исходящих» уже нет, это отдельная ошибка."""
    items = _waiting_items(account, job_id)
    if not items:
        raise MailError("mail_scheduled_gone")
    for item in items:
        item.move_to_trash()
    if _waiting_items(account, job_id):
        raise MailError("mail_failed")


def _source_folder(account: Any, create: bool = False) -> Any:
    root = account.msg_folder_root
    try:
        return root // SOURCE_FOLDER
    except errors.ErrorFolderNotFound:
        if not create:
            return None
    folder = Folder(parent=root, name=SOURCE_FOLDER)
    folder.save()
    return folder


def _source_items(account: Any, job_id: str) -> list:
    folder = _source_folder(account)
    if folder is None:
        return []
    return list(folder.filter(subject=f"{SOURCE_SUBJECT} {job_id}"))


def _source_ids(account: Any) -> set[str]:
    """Номера отправок, у которых в служебной папке есть исходник."""
    folder = _source_folder(account)
    if folder is None:
        return set()
    prefix = f"{SOURCE_SUBJECT} "
    subjects = (item.subject or "" for item in folder.all().only("subject"))
    return {s[len(prefix) :] for s in subjects if s.startswith(prefix)}


def _delete_source(account: Any, job_id: str) -> None:
    """Исходник вторичен: сбой его удаления не должен ломать отмену или замену."""
    try:
        for item in _source_items(account, job_id):
            item.delete()
    except Exception:  # noqa: BLE001
        pass


def _write_source(account: Any, job_id: str, source: dict[str, Any]) -> None:
    """Исходник письма вложением в служебной папке; прежний исходник заменяется."""
    _delete_source(account, job_id)
    item = Message(
        account=account,
        folder=_source_folder(account, create=True),
        subject=f"{SOURCE_SUBJECT} {job_id}",
    )
    item.attach(
        FileAttachment(
            name=SOURCE_FILE,
            content_type="application/json",
            content=json.dumps(source, ensure_ascii=False).encode("utf-8"),
        )
    )
    item.save()


# --- отправка --------------------------------------------------------------------------------


def _send_now(message: Any) -> bool:
    """Обычная отправка с копией. Ящик только с SendAs: шлём от его имени без копии."""
    try:
        message.send()
        return True
    except Exception as error:  # noqa: BLE001
        if not _folders_unavailable(error):
            raise
    message.author = Mailbox(email_address=message.account.primary_smtp_address)
    message.send(save_copy=False)
    return False


def _discard(message: Any) -> None:
    try:
        message.delete()
    except Exception:  # noqa: BLE001 - важнее исходная ошибка отправки
        pass


def _submit_deferred(message: Any) -> bool:
    """Как Outlook: письмо лежит в «Исходящих» одним объектом и уходит в срок с копией."""
    account = message.account
    try:
        message.folder = account.outbox
        sent_folder = account.sent
        message.save()
    except Exception as error:  # noqa: BLE001
        if not _folders_unavailable(error):
            raise
        message.folder = None
        return _send_now(message)
    try:
        message.send(save_copy=True, copy_to_folder=sent_folder)
    except Exception:
        _discard(message)
        raise
    return True


class ExchangeSender:
    def __init__(
        self, open_account: Callable[[MailCredentials], Any] = open_exchange_account
    ) -> None:
        self._open_account = open_account

    def _run(self, credentials: MailCredentials, work: Callable[[Any], _T]) -> _T:
        try:
            return work(self._open_account(credentials))
        except MailError:
            raise
        except RecipientNotFound:
            raise MailError("mail_recipient_not_found") from None
        except Exception as error:  # noqa: BLE001 - любой сбой превращается в код без деталей
            raise MailError(_code_of(error)) from None
        finally:
            # Библиотека держит соединения с паролем в памяти: закрываем сразу.
            close_connections()

    def check_connection(self, credentials: MailCredentials) -> None:
        # Обращение к «Исходящим» требует входа и прав на них (нужны для отложенной отправки).
        self._run(credentials, lambda account: account.outbox)

    def send_letter(self, credentials: MailCredentials, letter: Letter) -> bool:
        def work(account: Any) -> bool:
            html, inline = convert_inline_images(letter.html)
            message = Message(
                account=account,
                subject=letter.subject,
                body=HTMLBody(html),
                to_recipients=_mailboxes(account, letter.to),
                cc_recipients=_mailboxes(account, letter.cc),
                bcc_recipients=_mailboxes(account, letter.bcc),
            )
            if letter.importance in _IMPORTANCE:
                message.importance = _IMPORTANCE[letter.importance]
            if letter.read_receipt:
                message.is_read_receipt_requested = True
            if letter.send_at is not None:
                message.deferred_delivery_time = _ews_time(letter.send_at)
                message.client_deferred_delivery_time = _ews_time(letter.send_at)
                if letter.job_id:
                    message.pochtelye_schedule_id = letter.job_id
            for attachment in [*inline, *_files(letter.attachments)]:
                message.attach(attachment)
            if letter.send_at is not None:
                return _submit_deferred(message)
            return _send_now(message)

        return self._run(credentials, work)

    def send_meeting(self, credentials: MailCredentials, meeting: Meeting) -> None:
        def work(account: Any) -> None:
            html, inline = convert_inline_images(meeting.html)
            required = meeting.to or meeting.bcc
            item = CalendarItem(
                account=account,
                folder=account.calendar,
                subject=meeting.subject,
                body=HTMLBody(html),
                location=meeting.location,
                start=_ews_time(meeting.start),
                end=_ews_time(meeting.end),
                required_attendees=[_attendee(account, name) for name in required],
                optional_attendees=[_attendee(account, name) for name in meeting.cc] or None,
                attachments=[*inline, *_files(meeting.attachments)],
            )
            # Одним вызовом: приглашения уходят при создании.
            item.save(send_meeting_invitations="SendToAllAndSaveCopy")

        self._run(credentials, work)

    def waiting(self, credentials: MailCredentials, job_ids: tuple[str, ...]) -> set[str]:
        wanted = set(job_ids)

        def work(account: Any) -> set[str]:
            found = {getattr(item, "pochtelye_schedule_id", None) for item in account.outbox.all()}
            return wanted & found

        return self._run(credentials, work)

    def cancel_scheduled(self, credentials: MailCredentials, job_id: str) -> None:
        def work(account: Any) -> None:
            _remove_waiting(account, job_id)
            _delete_source(account, job_id)

        self._run(credentials, work)

    def save_source(
        self, credentials: MailCredentials, job_id: str, source: dict[str, Any]
    ) -> None:
        self._run(credentials, lambda account: _write_source(account, job_id, source))

    def read_source(self, credentials: MailCredentials, job_id: str) -> dict[str, Any] | None:
        def work(account: Any) -> dict[str, Any] | None:
            for item in _source_items(account, job_id):
                for attachment in item.attachments:
                    if attachment.name == SOURCE_FILE:
                        return json.loads(attachment.content.decode("utf-8"))
            return None

        return self._run(credentials, work)

    def list_scheduled(self, credentials: MailCredentials) -> list[dict[str, Any]]:
        return self._run(credentials, scheduled.list_scheduled)

    def cancel_item(self, credentials: MailCredentials, item_id: str) -> str | None:
        return self._run(credentials, lambda account: scheduled.cancel_item(account, item_id))

    def update_scheduled(
        self, credentials: MailCredentials, item_id: str, changes: ScheduledChanges
    ) -> None:
        self._run(
            credentials, lambda account: scheduled.update_scheduled(account, item_id, changes)
        )

    def replace_body(
        self,
        credentials: MailCredentials,
        schedule_id: str,
        html: str,
        attachments: tuple[Attachment, ...],
        source: dict[str, Any],
    ) -> None:
        def work(account: Any) -> None:
            scheduled.replace_body(account, schedule_id, html, attachments)
            # Текст уже заменён; сбой исходника не должен выглядеть как сбой письма.
            try:
                _write_source(account, schedule_id, source)
            except Exception:  # noqa: BLE001
                pass

        self._run(credentials, work)

    def suggest(self, credentials: MailCredentials, query: str) -> list[Suggestion]:
        def work(account: Any) -> list[Suggestion]:
            found: list[Suggestion] = []
            seen: set[str] = set()
            for item in _resolve_names(account, query):
                mailbox = item[0] if isinstance(item, tuple) else item
                if isinstance(mailbox, Exception):
                    continue
                address = (getattr(mailbox, "email_address", None) or "").strip().lower()
                if "@" not in address or address in seen:
                    continue
                seen.add(address)
                found.append(Suggestion((getattr(mailbox, "name", None) or "").strip(), address))
                if len(found) >= SUGGEST_LIMIT:
                    break
            return found

        return self._run(credentials, work)
