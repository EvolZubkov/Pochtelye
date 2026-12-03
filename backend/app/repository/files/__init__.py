"""Хранилище в файлах на папке (локальной или сетевой), пока нет PostgreSQL (ADR-0006).

Работать с папкой должен один процесс: он держит записи в памяти и сам выстраивает
изменения в очередь. Второй экземпляр на той же папке запускать нельзя.
"""

from pathlib import Path
from threading import RLock

from app.repository.files.approvals import ApprovalsFiles
from app.repository.files.audiences import AudiencesFiles, GroupsFiles
from app.repository.files.sendlog import SendLogFiles
from app.repository.files.sends import SendJobsFiles
from app.repository.files.store import Collection, DataFileError
from app.repository.files.templates import TemplatesFiles
from app.repository.files.users import UsersFiles

__all__ = ["DataFileError", "FileRepository"]


class FileRepository(
    UsersFiles,
    AudiencesFiles,
    GroupsFiles,
    TemplatesFiles,
    SendLogFiles,
    SendJobsFiles,
    ApprovalsFiles,
):
    def __init__(self, directory: Path) -> None:
        root = Path(directory)
        self._lock = RLock()
        self._users = Collection(root / "users")
        self._audiences = Collection(root / "audiences")
        self._groups = Collection(root / "groups")
        self._templates = Collection(root / "templates", heavy=("blocks",))
        self._sendlog = Collection(root / "sendlog")
        self._sends = Collection(root / "sends", heavy=("recipients",))
        self._approvals = Collection(root / "approvals")
