import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.platform import StubPlatformClient


def _client(repository, static_dir, env="dev") -> TestClient:
    settings = Settings(
        env=env,
        database_url="sqlite:///:memory:",
        static_dir=str(static_dir),
        allow_unsigned_jwt=True,
    )
    app = create_app(settings, repository=repository, platform_client=StubPlatformClient())
    return TestClient(app)


@pytest.fixture
def static_dir(tmp_path):
    (tmp_path / "editor").mkdir()
    (tmp_path / "index.html").write_text("app", encoding="utf-8")
    (tmp_path / "editor" / "index.html").write_text("editor", encoding="utf-8")
    return tmp_path


def _directives(response) -> dict[str, str]:
    parts = response.headers["content-security-policy"].split("; ")
    return dict(part.split(" ", 1) for part in parts)


@pytest.mark.parametrize("path", ["/", "/api/health", "/api/nothing-here", "/editor/index.html"])
def test_every_answer_refuses_foreign_framing_and_connections(repository, static_dir, path):
    response = _client(repository, static_dir).get(path)

    policy = _directives(response)
    assert policy["frame-ancestors"] == "'self'"
    assert policy["object-src"] == "'none'"
    assert policy["base-uri"] == "'self'"
    assert "https:" not in policy["connect-src"]
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_inline_scripts_are_allowed_only_inside_the_old_editor(repository, static_dir):
    client = _client(repository, static_dir)

    assert _directives(client.get("/"))["script-src"] == "'self'"
    assert _directives(client.get("/api/health"))["script-src"] == "'self'"
    assert "'unsafe-inline'" in _directives(client.get("/editor/index.html"))["script-src"]


def test_api_docs_keep_working_for_the_developer_only(repository, static_dir):
    dev = _client(repository, static_dir).get("/docs")
    prod = _client(repository, static_dir, env="prod").get("/docs")

    assert "content-security-policy" not in dev.headers
    assert "content-security-policy" in prod.headers
