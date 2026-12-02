from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class MailCredentials:
    """Данные входа в почту. Живут только в памяти запроса: не сохранять и не логировать."""

    server: str
    login: str
    password: str = field(repr=False)
    email: str


@dataclass(frozen=True)
class Attachment:
    name: str
    content: bytes = field(repr=False)
    mime_type: str = "application/octet-stream"


@dataclass(frozen=True)
class Letter:
    """Письмо. Адреса получателей и текст в журналы не попадают (repr скрыт)."""

    subject: str = field(repr=False)
    html: str = field(repr=False)
    to: tuple[str, ...] = field(repr=False)
    cc: tuple[str, ...] = field(default=(), repr=False)
    bcc: tuple[str, ...] = field(default=(), repr=False)
    attachments: tuple[Attachment, ...] = ()
    #: Время отправки в UTC; None — отправить сразу.
    send_at: datetime | None = None
    importance: str = "normal"
    read_receipt: bool = False


@dataclass(frozen=True)
class Meeting:
    subject: str = field(repr=False)
    html: str = field(repr=False)
    to: tuple[str, ...] = field(repr=False)
    cc: tuple[str, ...] = field(default=(), repr=False)
    bcc: tuple[str, ...] = field(default=(), repr=False)
    location: str = ""
    start: datetime | None = None
    end: datetime | None = None
    attachments: tuple[Attachment, ...] = ()


@dataclass(frozen=True)
class Suggestion:
    name: str
    email: str


class MailError(Exception):
    """Сбой почты с кодом для i18n. Текст ошибки сервера не переносится: в нём могут быть
    логин, адрес и другие личные данные."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SenderBackend(Protocol):
    def check_connection(self, credentials: MailCredentials) -> None:
        """Проверяет вход и доступ к своему ящику; MailError при неудаче."""
        ...

    def send_letter(self, credentials: MailCredentials, letter: Letter) -> bool:
        """Отправляет письмо или кладёт его в «Исходящие» до срока. Возвращает True, если
        копия сохранена в «Отправленных» (ящик подключён полностью, а не только по SendAs)."""
        ...

    def send_meeting(self, credentials: MailCredentials, meeting: Meeting) -> None:
        """Создаёт встречу и рассылает приглашения."""
        ...

    def suggest(self, credentials: MailCredentials, query: str) -> list[Suggestion]:
        """Подсказки получателей из адресной книги."""
        ...
