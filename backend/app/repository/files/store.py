"""Файлы хранилища: одна запись — один JSON-файл в папке своего вида.

Пишет один процесс (ADR-0006), поэтому записи держатся в памяти и читаются с диска один раз.
Файл заменяется целиком: сбой посреди записи оставляет прежнюю версию.
"""

import json
import os
import re
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from app.repository.convert import required_utc

_SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class DataFileError(RuntimeError):
    """Файл хранилища повреждён или пропал. В сообщении только путь, без содержимого."""


def encode_time(value: datetime | None) -> str | None:
    if value is None:
        return None
    return required_utc(value).astimezone(UTC).isoformat(timespec="microseconds")


def decode_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def write_record(directory: Path, record: dict) -> None:
    if not _SAFE_ID.fullmatch(record["id"]):
        raise ValueError("недопустимый id записи")
    content = json.dumps(record, ensure_ascii=False)  # до открытия файла: может не получиться
    target = directory / f"{record['id']}.json"
    temporary = target.with_name(f"{target.name}.tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)


def read_record(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DataFileError(f"Не читается файл хранилища: {path}") from error
    if not isinstance(record, dict) or record.get("id") != path.stem:
        raise DataFileError(f"Неверная запись в файле хранилища: {path}")
    return record


class Collection:
    """Записи одного вида. `heavy` — крупные поля, которые остаются только на диске."""

    def __init__(self, directory: Path, heavy: tuple[str, ...] = ()) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self._directory = directory
        self._heavy = heavy
        self._records: dict[str, dict] = {}
        for path in sorted(directory.glob("*.json")):
            self._remember(read_record(path))

    def _remember(self, record: dict) -> None:
        light = {key: value for key, value in record.items() if key not in self._heavy}
        self._records[record["id"]] = deepcopy(light)

    def get(self, record_id: str) -> dict | None:
        """Запись без крупных полей."""
        record = self._records.get(record_id)
        return deepcopy(record) if record else None

    def load(self, record_id: str) -> dict | None:
        """Запись целиком, с диска."""
        if record_id not in self._records:
            return None
        return read_record(self._directory / f"{record_id}.json")

    def find(self, matches: Callable[[dict], bool] = lambda _: True) -> list[dict]:
        return [deepcopy(record) for record in self._records.values() if matches(record)]

    def save(self, record: dict) -> dict:
        write_record(self._directory, record)
        self._remember(record)
        return deepcopy(record)
