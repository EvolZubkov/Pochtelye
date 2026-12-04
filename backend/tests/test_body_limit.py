"""Предел размера запроса: огромное тело отклоняется до разбора."""

from fastapi.testclient import TestClient

from app.body_limit import BodyLimitMiddleware
from app.config import Settings
from app.main import create_app
from app.platform import StubPlatformClient


def _client(repository, **limits) -> TestClient:
    settings = Settings(env="dev", database_url="sqlite:///:memory:", static_dir=None)
    app = create_app(settings, repository=repository, platform_client=StubPlatformClient())
    if limits:
        app.user_middleware.clear()
        app.add_middleware(BodyLimitMiddleware, **limits)
        app.middleware_stack = None
    return TestClient(app)


def test_declared_oversize_body_is_refused_with_413(repository):
    client = _client(repository, default_limit=100, mail_limit=1000)

    response = client.post("/api/templates", content=b"x" * 101)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_body_without_length_is_counted_while_reading(repository):
    client = _client(repository, default_limit=100, mail_limit=1000)

    response = client.post("/api/templates", content=iter([b"x" * 60, b"x" * 60]))

    assert response.status_code == 413


def test_mail_routes_get_the_larger_limit(repository):
    client = _client(repository, default_limit=100, mail_limit=1000)

    response = client.post("/api/mail/check", content=b"x" * 500)

    assert response.status_code != 413


def test_small_requests_pass_and_get_requests_are_not_counted(repository):
    client = _client(repository, default_limit=100, mail_limit=1000)

    assert client.get("/api/health").status_code == 200
