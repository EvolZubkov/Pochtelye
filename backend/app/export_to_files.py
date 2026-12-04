"""Перенос данных из базы в файловое хранилище.

Запуск из backend:
    .venv\\Scripts\\python -m app.export_to_files D:\\path\\to\\data

База берётся из DATABASE_URL и не изменяется. Папка с уже существующими данными не
перезаписывается.
"""

import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.migrate import upgrade_database
from app.repository.files.store import encode_time, write_record
from app.repository.models import (
    ApprovalRow,
    AudienceRow,
    GroupRow,
    SendJobRow,
    SendLogRow,
    TemplateRow,
    UserRow,
)
from app.repository.sql import make_engine

# Поля записи в файле совпадают с колонками таблицы.
TABLES = {
    "users": UserRow,
    "audiences": AudienceRow,
    "groups": GroupRow,
    "templates": TemplateRow,
    "sendlog": SendLogRow,
    "sends": SendJobRow,
    "approvals": ApprovalRow,
}


def _to_record(row) -> dict:
    values = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    return {
        key: encode_time(value) if isinstance(value, datetime) else value
        for key, value in values.items()
    }


def export_database(engine: Engine, directory: Path) -> dict[str, int]:
    """Возвращает число перенесённых записей по видам, включая мягко удалённые."""
    root = Path(directory)
    if any(any((root / name).glob("*.json")) for name in TABLES):
        raise FileExistsError(f"В папке уже есть данные: {root}")
    counts: dict[str, int] = {}
    with Session(engine) as session:
        for name, model in TABLES.items():
            folder = root / name
            folder.mkdir(parents=True, exist_ok=True)
            counts[name] = 0
            for row in session.scalars(select(model).execution_options(yield_per=20)):
                write_record(folder, _to_record(row))
                counts[name] += 1
    return counts


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Укажите папку для данных: python -m app.export_to_files <папка>")
        return 2
    database_url = Settings().database_url
    upgrade_database(database_url)
    try:
        counts = export_database(make_engine(database_url), Path(argv[0]))
    except FileExistsError as error:
        print(error)
        return 1
    print("Перенесено: " + ", ".join(f"{name}: {count}" for name, count in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
