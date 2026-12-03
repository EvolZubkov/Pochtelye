import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.platform import StubPlatformClient


def _client(repository, static_dir):
    settings = Settings(env="dev", database_url="sqlite:///:memory:", static_dir=static_dir)
    app = create_app(settings, repository=repository, platform_client=StubPlatformClient())
    return TestClient(app)


def test_serves_frontend_and_keeps_api(repository, tmp_path):
    (tmp_path / "index.html").write_text("<h1>Почтелье</h1>", encoding="utf-8")

    with _client(repository, str(tmp_path)) as client:
        assert "Почтелье" in client.get("/").text
        assert client.get("/api/health").json()["data"]["status"] == "ok"


def test_skips_static_when_directory_missing(repository, tmp_path):
    with _client(repository, str(tmp_path / "nope")) as client:
        assert client.get("/").status_code == 404


@pytest.mark.parametrize("path", ["/", "/editor/bridge.js"])
def test_browser_must_check_for_a_new_version_of_frontend_files(repository, tmp_path, path):
    (tmp_path / "editor").mkdir()
    (tmp_path / "index.html").write_text("<h1>Почтелье</h1>", encoding="utf-8")
    (tmp_path / "editor" / "bridge.js").write_text("//", encoding="utf-8")

    with _client(repository, str(tmp_path)) as client:
        first = client.get(path)
        again = client.get(path, headers={"if-none-match": first.headers["etag"]})

    assert first.headers["cache-control"] == "no-cache"
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"
