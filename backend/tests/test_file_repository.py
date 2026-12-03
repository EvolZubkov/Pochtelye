"""Свойства файлового хранилища сверх общих тестов Repository (они идут на обоих вариантах)."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.export_to_files import export_database
from app.main import create_app
from app.repository import (
    NewApproval,
    NewGroup,
    NewSend,
    NewTemplate,
    NewUser,
    Role,
    SendFilter,
    SendLogStatus,
    SqlRepository,
    TemplateScope,
)
from app.repository.factory import build_repository
from app.repository.files import DataFileError, FileRepository
from app.repository.sql import make_engine


def _template(name="Письмо", blocks=({"type": "text"},)) -> NewTemplate:
    return NewTemplate(
        owner_sub="s1",
        scope=TemplateScope.SHARED,
        name=name,
        category="Новости",
        blocks=blocks,
        preview="data:image/png;base64,AAAA",
    )


def _fill(repository):
    audience = repository.create_audience("B2C", {"blocks": {}}, is_default=True)
    group = repository.create_group(NewGroup(audience.id, "Редакторы", {"bulk_mail": True}))
    user = repository.create_user(
        NewUser(email="a@rt.ru", role=Role.EDITOR, sub="s1", group_id=group.id)
    )
    template = repository.create_template(_template())
    repository.record_send(NewSend(user.id, user.email, "Тема", ("x@rt.ru",), SendLogStatus.SENT))
    return audience, group, user, template


def test_data_survives_a_restart(tmp_path):
    audience, group, user, template = _fill(FileRepository(tmp_path))

    reopened = FileRepository(tmp_path)

    assert reopened.get_default_audience() == audience
    assert reopened.get_group(group.id) == group
    assert reopened.get_user_by_sub("s1") == user
    assert reopened.get_template(template.id) == template
    assert reopened.list_sends(1, 10, SendFilter()).total == 1


def test_each_record_is_its_own_file(tmp_path):
    repository = FileRepository(tmp_path)

    first = repository.create_template(_template("Первый"))
    second = repository.create_template(_template("Второй"))

    names = sorted(path.name for path in (tmp_path / "templates").iterdir())
    assert names == sorted([f"{first.id}.json", f"{second.id}.json"])
    stored = json.loads((tmp_path / "templates" / names[0]).read_text(encoding="utf-8"))
    assert stored["category"] == "Новости"


def test_changing_returned_data_does_not_change_the_store(tmp_path):
    repository = FileRepository(tmp_path)
    audience = repository.create_audience("B2C", {"blocks": {"text": True}})

    audience.profile["blocks"]["text"] = False

    assert repository.get_audience(audience.id).profile == {"blocks": {"text": True}}


def test_failed_write_keeps_the_previous_file(tmp_path):
    repository = FileRepository(tmp_path)
    template = repository.create_template(_template())

    with pytest.raises(TypeError):
        repository.update_template(template.id, {"blocks": [{"bad": object()}]})

    assert repository.get_template(template.id) == template
    assert FileRepository(tmp_path).get_template(template.id) == template
    assert [p.suffix for p in (tmp_path / "templates").iterdir()] == [".json"]


@pytest.mark.parametrize("content", ["{не json", "[]", '{"name": "без id"}', '{"id": "other"}'])
def test_damaged_file_stops_startup_and_is_named(tmp_path, content):
    FileRepository(tmp_path)
    (tmp_path / "users" / "broken.json").write_text(content, encoding="utf-8")

    with pytest.raises(DataFileError, match="broken.json"):
        FileRepository(tmp_path)


def test_leftover_temporary_file_is_ignored(tmp_path):
    FileRepository(tmp_path)
    (tmp_path / "users" / "x.json.tmp").write_text("{", encoding="utf-8")

    assert FileRepository(tmp_path).list_users(1, 10).total == 0


def test_template_removed_from_disk_is_reported(tmp_path):
    repository = FileRepository(tmp_path)
    template = repository.create_template(_template())
    (tmp_path / "templates" / f"{template.id}.json").unlink()

    with pytest.raises(DataFileError, match=template.id):
        repository.get_template(template.id)


def test_one_invite_is_claimed_once_under_parallel_requests(tmp_path):
    repository = FileRepository(tmp_path)
    user = repository.create_user(NewUser(email="a@rt.ru", role=Role.EDITOR))
    now = datetime.now(UTC)
    repository.set_invite(user.id, "hash", now + timedelta(days=1))

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda n: repository.claim_invite("hash", f"s{n}", now), range(16)))

    assert len([result for result in results if result is not None]) == 1


def test_factory_picks_files_when_a_data_directory_is_set(tmp_path):
    settings = Settings(data_dir=str(tmp_path), database_url="sqlite:///:memory:")

    assert isinstance(build_repository(settings), FileRepository)


def test_factory_uses_the_database_otherwise(tmp_path):
    settings = Settings(data_dir=None, database_url=f"sqlite:///{tmp_path / 'db.sqlite3'}")

    assert isinstance(build_repository(settings), SqlRepository)


def test_application_starts_on_files(tmp_path):
    settings = Settings(env="dev", data_dir=str(tmp_path), static_dir=None)

    create_app(settings)

    assert FileRepository(tmp_path).get_default_audience() is not None


def test_export_moves_the_database_into_files(tmp_path):
    url = f"sqlite:///{tmp_path / 'db.sqlite3'}"
    source = build_repository(Settings(data_dir=None, database_url=url))
    audience, group, user, template = _fill(source)
    approval = source.create_approval(NewApproval(template.id, "Шаблон", user.id, user.id, ""))

    counts = export_database(make_engine(url), tmp_path / "data")

    target = FileRepository(tmp_path / "data")
    assert counts == {
        "users": 1,
        "audiences": 1,
        "groups": 1,
        "templates": 1,
        "sendlog": 1,
        "sends": 0,
        "approvals": 1,
    }
    assert target.get_approval(approval.id) == approval
    assert target.get_user(user.id) == user
    assert target.get_template(template.id) == template
    assert target.get_group(group.id) == group
    assert target.get_audience(audience.id) == audience


def test_export_refuses_to_overwrite_existing_data(tmp_path):
    url = f"sqlite:///{tmp_path / 'db.sqlite3'}"
    _fill(build_repository(Settings(data_dir=None, database_url=url)))
    export_database(make_engine(url), tmp_path / "data")

    with pytest.raises(FileExistsError):
        export_database(make_engine(url), tmp_path / "data")
