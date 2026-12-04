"""Защитные заголовки ответов (ADR-0009).

Пароль почты расшифровывается в браузере, поэтому на нашем адресе не должно выполняться чужое:
скрипты и сетевые запросы разрешены только свои, а страницы нельзя встроить в чужой сайт.
"""

import posixpath

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

#: Редактор v2 держится на встроенных обработчиках событий: на его страницах они разрешены.
EDITOR_PREFIX = "/editor/"
#: Документация API берёт скрипты из интернета; нужна только разработчику.
DOCS_PATHS = ("/docs", "/redoc")


def _policy(script_src: str) -> str:
    directives = (
        "default-src 'self'",
        f"script-src {script_src}",
        "style-src 'self' 'unsafe-inline'",
        # Картинки в письмах бывают по внешним ссылкам.
        "img-src 'self' data: blob: https:",
        "font-src 'self' data:",
        "media-src 'self' data: blob:",
        "connect-src 'self' data: blob:",
        "frame-src 'self' data: blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'self'",
    )
    return "; ".join(directives)


APP_POLICY = _policy("'self'")
EDITOR_POLICY = _policy("'self' 'unsafe-inline'")

COMMON_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "same-origin",
}


def _is_editor_page(path: str) -> bool:
    """Мягкая политика только для настоящих страниц редактора, а не для `/editor/../x`."""
    flat = path.replace("\\", "/")
    return flat.startswith(EDITOR_PREFIX) and posixpath.normpath(flat).startswith(EDITOR_PREFIX)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, allow_docs: bool = False) -> None:
        super().__init__(app)
        self._allow_docs = allow_docs

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        path = request.scope["path"]
        response.headers.update(COMMON_HEADERS)
        if not (self._allow_docs and path in DOCS_PATHS):
            editor = _is_editor_page(path)
            response.headers["Content-Security-Policy"] = EDITOR_POLICY if editor else APP_POLICY
        return response
