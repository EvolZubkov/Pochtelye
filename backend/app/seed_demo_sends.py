"""Выдуманные записи об отправках для проверки интерфейса. Только при ENV=dev.

Запуск из backend (хранилище берётся из DATA_DIR или DATABASE_URL):
    $env:ENV="dev"; .venv\\Scripts\\python -m app.seed_demo_sends

Письма никуда не уходят. Повторный запуск ничего не добавляет.
"""

import sys
from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.repository import (
    NewSendJob,
    Recipient,
    RecipientStatus,
    Repository,
    SendJobFilter,
    SendKind,
    SendStatus,
)
from app.repository.factory import build_repository

MARK = "[демо]"
OTHER_AUTHORS = 2
DEFAULT_FROM = "sender@example.com"

# (кто: 0 — вы, 1 и 2 — другие; тип; тема; часов от текущего времени; статусы получателей)
DEMO = (
    (0, SendKind.LETTER, "Приглашение на вебинар", 26, ("pending",) * 3),
    (0, SendKind.BULK, "Новости недели", -1, ("sent", "sent", "sending", "pending", "pending")),
    (0, SendKind.LETTER, "Отчёт за квартал", -30, ("sent", "sent")),
    (0, SendKind.BULK, "Опрос о столовой", -5, ("sent", "failed", "sent")),
    (0, SendKind.MEETING, "Встреча команды", 48, ("pending", "pending")),
    (1, SendKind.LETTER, "Анонс обучения", 3, ("pending",)),
    (1, SendKind.BULK, "Дайджест отдела", -50, ("sent", "sent", "sent")),
    (2, SendKind.BULK, "Напоминание об отпусках", -20, ("failed", "failed")),
)


def _recipients(statuses: tuple[str, ...]) -> tuple[Recipient, ...]:
    return tuple(
        Recipient(
            f"user{number}@example.com",
            RecipientStatus(status),
            "Ящик получателя не найден" if status == "failed" else None,
        )
        for number, status in enumerate(statuses, start=1)
    )


def seed_demo_sends(repository: Repository, settings: Settings) -> int:
    """Возвращает число добавленных записей."""
    if not settings.is_dev:
        raise PermissionError("Демо-данные добавляются только при ENV=dev")
    existing = repository.list_send_jobs(
        SendJobFilter(query=MARK), tuple(SendStatus), 1, 1, ascending=True
    )
    if existing.total:
        return 0

    me = repository.ensure_superuser(settings.dev_user_sub)
    others = [u for u in repository.list_users(1, 50).items if u.id != me.id][:OTHER_AUTHORS]
    authors = [me, *others]
    now = datetime.now(UTC)
    for number, kind, subject, hours, statuses in DEMO:
        author = authors[number % len(authors)]
        repository.create_send_job(
            NewSendJob(
                sender_id=author.id,
                kind=kind,
                subject=f"{MARK} {subject}",
                from_address=author.email or DEFAULT_FROM,
                send_at=now + timedelta(hours=hours),
                recipients=_recipients(statuses),
            )
        )
    return len(DEMO)


def main() -> int:
    settings = Settings()
    if not settings.is_dev:
        print("Задайте ENV=dev: демо-данные не добавляются в рабочее хранилище.")
        return 2
    added = seed_demo_sends(build_repository(settings), settings)
    print(f"Добавлено отправок: {added}" if added else "Демо-отправки уже есть.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
