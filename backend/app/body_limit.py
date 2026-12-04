"""Предел размера тела запроса (ADR-0009): один запрос не должен съедать память процесса.

Письма с вложениями приходят base64-текстом, поэтому для `/api/mail/` предел выше, чем для
остального API. Проверяется и заголовок Content-Length, и фактически прочитанные байты (тело
без длины, по частям).
"""

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.envelope import fail

MAIL_PREFIX = "/api/mail/"
MAIL_LIMIT = 50 * 1024 * 1024
DEFAULT_LIMIT = 16 * 1024 * 1024
BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class PayloadTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    def __init__(
        self, app: ASGIApp, default_limit: int = DEFAULT_LIMIT, mail_limit: int = MAIL_LIMIT
    ):
        self.app = app
        self._default = default_limit
        self._mail = mail_limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in BODY_METHODS:
            await self.app(scope, receive, send)
            return
        limit = self._mail if scope["path"].startswith(MAIL_PREFIX) else self._default
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await _refuse(send)
            return

        received = 0
        exceeded = False
        refused = False

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise PayloadTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            # Фреймворк мог превратить обрыв чтения в свою ошибку 400: подменяем ответ на 413.
            nonlocal refused
            if not exceeded:
                await send(message)
            elif not refused:
                refused = True
                await _refuse(send)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except PayloadTooLarge:
            if not refused:
                await _refuse(send)


async def _refuse(send: Send) -> None:
    payload = json.dumps(fail("payload_too_large", "Запрос слишком большой")).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})
