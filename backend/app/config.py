from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки из окружения. Переменные PY_PLATFORM_* задаёт платформа skript.rt.ru."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Режим dev включает вход без JWT и делает dev-пользователя админом: только явно, ENV=dev.
    env: str = "prod"
    database_url: str = "sqlite:///./pochtelye.sqlite3"
    # Папка файлового хранилища (ADR-0006). Если задана, база не используется.
    data_dir: str | None = None
    log_level: str = "INFO"
    # Каталог собранного фронтенда (frontend/dist). Если не задан или не существует, не раздаём.
    static_dir: str | None = "../frontend/dist"

    # Каталог ресурсов редактора: config.json, icons/, images/, bullets/ и т.д.
    # (каталог ресурсов РТК, не хранится в git). Если не задан, редактор работает без каталога.
    resources_dir: str | None = None
    editor_profile: str = "default"

    # Открытый ключ подписи JWT платформы (PEM). Пока не задан, подпись не проверяется и
    # привязка пользователя по login отключена (только коды приглашений, ADR-0004).
    jwt_public_key: str | None = None
    # Явное разрешение работать без проверки подписи (только пока ключа платформы нет).
    # Без ключа любой, кто достучится до приложения мимо платформы, подделает sub админа.
    allow_unsigned_jwt: bool = False

    # Почтовые серверы, с которыми разрешено соединяться. В env — JSON-список.
    exchange_servers: list[str] = ["cas.rt.ru"]
    # Файл корневого сертификата компании (PEM), если его нет в хранилище системы.
    exchange_ca_file: str | None = None

    py_platform_api_base: str | None = None
    py_platform_send_status: str | None = None

    # Идентичность разработчика, когда платформы нет (только env=dev).
    dev_user_sub: str = "00000000-0000-0000-0000-000000000001"

    # sub администраторов. В env задаётся JSON-списком: ADMIN_SUBS='["uuid1","uuid2"]'.
    admin_subs: list[str] = []

    @property
    def is_dev(self) -> bool:
        return self.env == "dev"

    def is_admin_sub(self, sub: str) -> bool:
        return sub in self.admin_subs or (self.is_dev and sub == self.dev_user_sub)
