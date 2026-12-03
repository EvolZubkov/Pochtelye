from pathlib import Path

from app.config import Settings
from app.migrate import upgrade_database
from app.repository.base import Repository
from app.repository.files import FileRepository
from app.repository.sql import SqlRepository, make_engine


def build_repository(settings: Settings) -> Repository:
    """Файлы, если задан DATA_DIR; иначе база из DATABASE_URL."""
    if settings.data_dir:
        return FileRepository(Path(settings.data_dir))
    upgrade_database(settings.database_url)
    return SqlRepository(make_engine(settings.database_url))
