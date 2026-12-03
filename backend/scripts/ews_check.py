"""Проверка на настоящем Exchange: исходник отложенного письма в ящике автора (ADR-0006).

Запуск из backend:
    .venv\\Scripts\\python.exe scripts\\ews_check.py --email me@rt.ru --user DOMAIN\\login

Пароль спрашивается в терминале и никуда не записывается. Письмо адресуется только на --email
и отменяется до отправки. В конце скрипт удаляет всё, что создал.

Шаги: вход; отложенное письмо в «Исходящих»; исходник в служебной папке и его чтение; замена
текста письма; отмена; уборка.
"""

import argparse
import datetime
import getpass
import json
import sys
import time
import uuid

from exchangelib import (
    DELEGATE,
    NTLM,
    UTC,
    Account,
    Build,
    Configuration,
    Credentials,
    EWSDateTime,
    ExtendedProperty,
    FileAttachment,
    Folder,
    HTMLBody,
    Mailbox,
    Message,
    Version,
)
from exchangelib.errors import ErrorFolderNotFound

DEFAULT_SERVER = "cas.rt.ru"
# Как в v2: Exchange 2016, без автоопределения типа входа.
EXCHANGE_BUILD = (15, 1)
DELAY_MINUTES = 30
SETTLE_SECONDS = 5
SOURCE_FOLDER = "Почтелье"
SUBJECT_PREFIX = "[проверка Почтелье]"
SOURCE_FILE = "source.json"


class DeferredSendTime(ExtendedProperty):
    property_tag = 0x3FEF  # по нему сервер держит письмо до срока
    property_type = "SystemTime"


class ClientDeferredTime(ExtendedProperty):
    property_tag = 0x000F  # по нему задержку показывает Outlook
    property_type = "SystemTime"


class ScheduleId(ExtendedProperty):
    distinguished_property_set_id = "PublicStrings"
    property_name = "PochtelyeScheduleId"
    property_type = "String"


def register_properties() -> None:
    Message.register("deferred_delivery_time", DeferredSendTime)
    Message.register("client_deferred_delivery_time", ClientDeferredTime)
    Message.register("pochtelye_schedule_id", ScheduleId)


class Run:
    """Один прогон: всё созданное помечено run_id, чужое не трогается."""

    def __init__(self, account, email: str, settle=lambda: time.sleep(SETTLE_SECONDS)):
        self.account = account
        self.email = email
        self.settle = settle
        self.run_id = uuid.uuid4().hex[:12]
        self.subject = f"{SUBJECT_PREFIX} {self.run_id}"
        self.created_folder = False
        self.source = {"blocks": [{"type": "text", "content": f"Проверка {self.run_id}"}]}

    # --- «Исходящие» -----------------------------------------------------------------

    def waiting(self) -> list:
        return [
            item
            for item in self.account.outbox.all()
            if getattr(item, "pochtelye_schedule_id", None) == self.run_id
        ]

    def _letter(self, text: str, when) -> Message:
        message = Message(
            account=self.account,
            folder=self.account.outbox,
            subject=self.subject,
            body=HTMLBody(f"<p>{text}</p>"),
            to_recipients=[Mailbox(email_address=self.email)],
        )
        message.deferred_delivery_time = when
        message.client_deferred_delivery_time = when
        message.pochtelye_schedule_id = self.run_id
        return message

    def schedule(self) -> str:
        later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=DELAY_MINUTES)
        when = EWSDateTime.from_datetime(later.replace(microsecond=0, tzinfo=UTC))
        message = self._letter("Старый текст", when)
        message.save()
        message.send(save_copy=True, copy_to_folder=self.account.sent)
        self.settle()
        found = len(self.waiting())
        if found != 1:
            raise RuntimeError(f"в «Исходящих» писем: {found}, ожидалось 1")
        return f"письмо ждёт отправки ({DELAY_MINUTES} мин)"

    # --- исходник ----------------------------------------------------------------------

    def _folder(self, create: bool = False):
        root = self.account.msg_folder_root
        try:
            return root // SOURCE_FOLDER
        except ErrorFolderNotFound:
            if not create:
                return None
        folder = Folder(parent=root, name=SOURCE_FOLDER)
        folder.save()
        self.created_folder = True
        return folder

    def save_source(self) -> str:
        item = Message(account=self.account, folder=self._folder(create=True), subject=self.subject)
        item.pochtelye_schedule_id = self.run_id
        item.attach(
            FileAttachment(
                name=SOURCE_FILE,
                content_type="application/json",
                content=json.dumps(self.source, ensure_ascii=False).encode("utf-8"),
            )
        )
        item.save()
        return f"сохранён в папке «{SOURCE_FOLDER}»"

    def read_source(self) -> str:
        folder = self._folder()
        if folder is None:
            raise RuntimeError("служебная папка не найдена")
        items = list(folder.filter(subject=self.subject))
        files = [a for item in items for a in item.attachments if a.name == SOURCE_FILE]
        if len(files) != 1:
            raise RuntimeError(f"найдено исходников: {len(files)}, ожидался 1")
        if json.loads(files[0].content.decode("utf-8")) != self.source:
            raise RuntimeError("прочитанный исходник отличается от сохранённого")
        return "прочитан без изменений"

    # --- замена и отмена ---------------------------------------------------------------

    def replace_body(self) -> str:
        """Как в v2: новое сохраняется, старое убирается, новое отправляется."""
        found = self.waiting()
        if len(found) != 1:
            raise RuntimeError(f"в «Исходящих» писем: {len(found)}, ожидалось 1")
        old = found[0]
        old_id = old.id
        new = self._letter("Новый текст", old.deferred_delivery_time)
        new.save()
        old.move_to_trash()
        if any(item.id == old_id for item in self.waiting()):
            new.delete()
            raise RuntimeError("старое письмо не убирается из «Исходящих»")
        new.send(save_copy=True, copy_to_folder=self.account.sent)
        self.settle()
        found = self.waiting()
        if len(found) != 1 or "Новый текст" not in str(found[0].body):
            raise RuntimeError(f"после замены писем: {len(found)}, новый текст не подтверждён")
        return "в «Исходящих» одно письмо с новым текстом"

    def cancel(self) -> str:
        for item in self.waiting():
            item.move_to_trash()
        self.settle()
        if self.waiting():
            raise RuntimeError("письмо осталось в «Исходящих»")
        return "в «Исходящих» писем проверки нет"

    # --- уборка ------------------------------------------------------------------------

    def cleanup(self) -> str:
        for item in self.waiting():
            item.delete()
        folder = self._folder()
        places = [self.account.trash, self.account.sent, self.account.outbox]
        for place in [*places, *([folder] if folder else [])]:
            for item in list(place.filter(subject=self.subject)):
                item.delete()
        if folder is not None and self.created_folder and not list(folder.all()):
            folder.delete()
        return "созданное удалено"


def check_login(run: Run) -> str:
    run.account.inbox.refresh()
    return f"вход выполнен, писем во «Входящих»: {run.account.inbox.total_count}"


STEPS = (
    ("Вход", check_login),
    ("Отложенное письмо", Run.schedule),
    ("Сохранение исходника", Run.save_source),
    ("Чтение исходника", Run.read_source),
    ("Замена текста", Run.replace_body),
    ("Отмена отправки", Run.cancel),
)


def _attempt(name: str, action, out) -> bool:
    try:
        out(f"[OK]     {name}: {action()}")
        return True
    except Exception as error:  # показываем любую причину: это диагностика
        out(f"[ОШИБКА] {name}: {type(error).__name__}: {error}")
        return False


def check(run: Run, out=print) -> bool:
    """Шаги по порядку до первой ошибки; уборка выполняется всегда, если вход удался."""
    passed = True
    for number, (name, step) in enumerate(STEPS):
        passed = _attempt(name, lambda step=step: step(run), out)
        if not passed:
            if number == 0:
                return False
            break
    cleaned = _attempt("Уборка", run.cleanup, out)
    if not cleaned:
        out(f"Удалите вручную письма с темой «{run.subject}».")
    return passed and cleaned


def connect(server: str, username: str, password: str, email: str) -> Account:
    config = Configuration(
        server=server,
        credentials=Credentials(username=username, password=password),
        auth_type=NTLM,
        version=Version(build=Build(*EXCHANGE_BUILD)),
    )
    return Account(
        primary_smtp_address=email, config=config, autodiscover=False, access_type=DELEGATE
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка Exchange для Почтелья")
    parser.add_argument("--email", required=True, help="ваш адрес; письмо адресуется только ему")
    parser.add_argument("--user", required=True, help=r"логин, например pr\ivanov.ivan")
    parser.add_argument("--server", default=DEFAULT_SERVER)
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="не проверять сертификат сервера (только в сети компании)",
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")

    if args.insecure:
        import urllib3
        from exchangelib.protocol import BaseProtocol, NoVerifyHTTPAdapter

        BaseProtocol.HTTP_ADAPTER_CLS = NoVerifyHTTPAdapter
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        print("Внимание: сертификат сервера не проверяется.")

    register_properties()
    password = getpass.getpass("Пароль Exchange (не отображается): ")
    account = None
    try:
        account = connect(args.server, args.user, password, args.email)
    except Exception as error:
        print(f"[ОШИБКА] Подключение: {type(error).__name__}: {error}")
        return 1
    passed = check(Run(account, args.email))
    print("\nИтог: всё работает." if passed else "\nИтог: есть ошибки, пришлите вывод выше.")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
