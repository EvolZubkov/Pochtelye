import os
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from app.body_limit import BodyLimitMiddleware
from app.config import Settings
from app.editor_resources import RESOURCE_DIRS, load_editor_profile
from app.errors import register_error_handlers
from app.identity import DevIdentityProvider, IdentityProvider, PlatformJwtProvider
from app.logging_setup import RequestIdMiddleware, configure_logging
from app.mail import SenderBackend
from app.mail.exchange import ExchangeSender, configure_exchange
from app.platform import HttpPlatformClient, PlatformClient, PodStatus, StubPlatformClient
from app.ratelimit import FailureLimiter
from app.repository import Repository
from app.repository.factory import build_repository
from app.routes import router
from app.routes_admin import router as admin_router
from app.routes_approvals import router as approvals_router
from app.routes_dev import router as dev_router
from app.routes_editor import router as editor_router
from app.routes_mail import MailLimiter
from app.routes_mail import router as mail_router
from app.routes_mail_scheduled import router as mail_scheduled_router
from app.routes_sends import admin_router as admin_sends_router
from app.routes_sends import router as sends_router
from app.routes_templates import router as templates_router
from app.security_headers import SecurityHeadersMiddleware

log = structlog.get_logger()

# После трёх неверных паролей подряд пауза: домен блокирует учётную запись за перебор.
MAIL_MAX_WRONG_PASSWORDS = 3


def _ensure_default_audience(repository: Repository, settings: Settings) -> None:
    """При первом запуске создаёт аудиторию по умолчанию из встроенного профиля."""
    if repository.get_default_audience() is None:
        profile = load_editor_profile(settings.editor_profile, settings.resources_dir)
        repository.create_audience("По умолчанию", profile, is_default=True)


def _build_platform_client(settings: Settings) -> PlatformClient:
    if settings.py_platform_send_status:
        return HttpPlatformClient(
            settings.py_platform_send_status, os.environ.get("PY_PLATFORM_JWT")
        )
    return StubPlatformClient()


def _build_identity_provider(settings: Settings) -> IdentityProvider:
    if settings.is_dev:
        return DevIdentityProvider(settings.dev_user_sub)
    if not settings.jwt_public_key:
        if not settings.allow_unsigned_jwt:
            raise RuntimeError(
                "Не задан JWT_PUBLIC_KEY: подпись токена платформы не проверялась бы. "
                "Задайте ключ или явно ALLOW_UNSIGNED_JWT=true (небезопасно)."
            )
        log.warning("jwt_signature_not_verified")
    return PlatformJwtProvider(settings.jwt_public_key)


def create_app(
    settings: Settings | None = None,
    repository: Repository | None = None,
    identity_provider: IdentityProvider | None = None,
    platform_client: PlatformClient | None = None,
    sender: SenderBackend | None = None,
) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level)

    repository = repository or build_repository(settings)
    _ensure_default_audience(repository, settings)
    platform_client = platform_client or _build_platform_client(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await platform_client.send_status(PodStatus.CREATING)
        await platform_client.send_status(PodStatus.RUNNING)
        yield
        await platform_client.send_status(PodStatus.TERMINATING)

    app = FastAPI(title="Почтелье v3", lifespan=lifespan)
    app.state.settings = settings
    app.state.repository = repository
    app.state.activation_limiter = FailureLimiter()
    app.state.mail_limiter = MailLimiter(repository, max_failures=MAIL_MAX_WRONG_PASSWORDS)
    if sender is None:
        configure_exchange(settings.exchange_ca_file)
        sender = ExchangeSender()
    app.state.sender = sender
    app.state.identity_provider = identity_provider or _build_identity_provider(settings)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, allow_docs=settings.is_dev)
    register_error_handlers(app)
    app.include_router(router)
    app.include_router(templates_router)
    app.include_router(admin_router)
    app.include_router(editor_router)
    app.include_router(mail_router)
    app.include_router(mail_scheduled_router)
    app.include_router(sends_router)
    app.include_router(admin_sends_router)
    app.include_router(approvals_router)
    if settings.is_dev:
        app.include_router(dev_router)
    _mount_resources(app, settings.resources_dir)
    _mount_static(app, settings.static_dir)
    return app


# Откуда редактор берёт картинки и шрифты: корень сайта, ссылки v2 из шаблонов (/cache) и
# относительные пути со страниц /editor/.
RESOURCE_PREFIXES = ("", "/cache", "/editor")


def _mount_resources(app: FastAPI, resources_dir: str | None) -> None:
    # Картинки редактора раздаются от корня сайта, поэтому монтируются до фронтенда.
    if not resources_dir:
        return
    for name in RESOURCE_DIRS:
        directory = Path(resources_dir) / name
        if not directory.is_dir():
            continue
        for prefix in RESOURCE_PREFIXES:
            app.mount(
                f"{prefix}/{name}",
                StaticFiles(directory=directory),
                name=f"resources{prefix}-{name}",
            )


class FrontendFiles(StaticFiles):
    """Файлы интерфейса: браузер хранит их, но перед использованием сверяет версию.

    Без заголовка он сам решает, как долго не спрашивать сервер, и после обновления
    приложения показывает старые скрипты редактора.
    """

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _mount_static(app: FastAPI, static_dir: str | None) -> None:
    # Монтируем после API-роутов, иначе "/" перехватит /api/*.
    if static_dir and Path(static_dir).is_dir():
        app.mount("/", FrontendFiles(directory=static_dir, html=True), name="frontend")
