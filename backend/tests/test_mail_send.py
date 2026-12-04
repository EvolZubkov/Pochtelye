"""Отправка писем и встреч, подсказки получателей: запись об отправке и защита пароля."""

import base64
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.mail import Attachment, Letter, MailCredentials, MailError, Meeting, Suggestion
from app.main import create_app
from app.platform import StubPlatformClient
from app.repository import RecipientStatus, SendKind, SendStatus

PASSWORD = "S3cret-пароль"
CONNECTION = {
    "server": "cas.rt.ru",
    "login": "pr\\ivanov",
    "password": PASSWORD,
    "email": "ivanov@rt.ru",
}


class FakeSender:
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.copy_saved = True
        self.letters: list[tuple[MailCredentials, Letter]] = []
        self.meetings: list[tuple[MailCredentials, Meeting]] = []
        self.queries: list[str] = []

    def check_connection(self, credentials):
        pass

    def send_letter(self, credentials, letter):
        self.letters.append((credentials, letter))
        if self.error:
            raise self.error
        return self.copy_saved

    def send_meeting(self, credentials, meeting):
        self.meetings.append((credentials, meeting))
        if self.error:
            raise self.error

    def suggest(self, credentials, query):
        self.queries.append(query)
        if self.error:
            raise self.error
        return [Suggestion("Иван Иванов", "ivanov@rt.ru")]


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def client(repository, sender):
    settings = Settings(env="dev", database_url="sqlite:///:memory:", static_dir=None)
    app = create_app(
        settings, repository=repository, platform_client=StubPlatformClient(), sender=sender
    )
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _letter(**changes) -> dict:
    return {
        "connection": CONNECTION,
        "subject": "Новости",
        "to": ["a@rt.ru", "Группа отдела"],
        "cc": ["b@rt.ru"],
        "bcc": [],
        "htmlBody": "<p>Привет</p>",
        "attachments": [],
        **changes,
    }


def _meeting(**changes) -> dict:
    return {
        "connection": CONNECTION,
        "subject": "Планёрка",
        "to": ["a@rt.ru"],
        "cc": [],
        "bcc": [],
        "location": "Переговорная 5",
        "start": "2030-05-01T10:00:00",
        "end": "2030-05-01T11:00:00",
        "utcOffset": 3,
        "htmlBody": "<p>Повестка</p>",
        "attachments": [],
        **changes,
    }


def _jobs(repository):
    from app.repository import SendJobFilter

    page = repository.list_send_jobs(
        SendJobFilter(), tuple(SendStatus), 1, 50, ascending=True
    )
    return [repository.get_send_job(item.id) for item in page.items]


# --- письма --------------------------------------------------------------------------------


def test_letter_is_sent_and_recorded_for_its_author(client, sender, repository):
    response = client.post("/api/mail/letters", json=_letter())

    assert response.status_code == 200
    assert response.json()["data"]["copySaved"] is True
    credentials, letter = sender.letters[0]
    assert credentials == MailCredentials("cas.rt.ru", "pr\\ivanov", PASSWORD, "ivanov@rt.ru")
    assert (letter.subject, letter.to, letter.cc, letter.send_at) == (
        "Новости",
        ("a@rt.ru", "Группа отдела"),
        ("b@rt.ru",),
        None,
    )
    [job] = _jobs(repository)
    assert job.kind == SendKind.LETTER and job.status == SendStatus.SENT
    assert job.sender_id == repository.get_user_by_sub("00000000-0000-0000-0000-000000000001").id
    assert [r.email for r in job.recipients] == ["a@rt.ru", "Группа отдела", "b@rt.ru"]
    assert {r.status for r in job.recipients} == {RecipientStatus.SENT}


def test_the_record_exists_before_the_letter_leaves(client, sender, repository):
    seen: list[int] = []
    original = sender.send_letter

    def spy(credentials, letter):
        seen.append(len(_jobs(repository)))
        return original(credentials, letter)

    sender.send_letter = spy

    client.post("/api/mail/letters", json=_letter())

    assert seen == [1]


def test_nothing_is_sent_when_the_record_cannot_be_saved(client, sender, repository, monkeypatch):
    def broken(_new):
        raise OSError("storage is down")

    monkeypatch.setattr(repository, "create_send_job", broken)

    response = client.post("/api/mail/letters", json=_letter())

    assert response.status_code == 500
    assert sender.letters == []


def test_deferred_letter_waits_in_exchange_and_stays_scheduled(client, sender, repository):
    response = client.post(
        "/api/mail/letters", json=_letter(sendAt="2030-05-01T10:00", utcOffset=5)
    )

    assert response.status_code == 200
    [job] = _jobs(repository)
    expected = datetime(2030, 5, 1, 5, 0, tzinfo=UTC)
    assert sender.letters[0][1].send_at == expected
    assert job.send_at == expected
    assert job.status == SendStatus.SCHEDULED


def test_deferred_time_must_be_in_the_future(client, sender, repository):
    past = (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")

    response = client.post("/api/mail/letters", json=_letter(sendAt=past, utcOffset=0))

    assert response.json()["error"]["code"] == "time_in_past"
    assert sender.letters == [] and _jobs(repository) == []


def test_failed_sending_is_recorded_with_a_code_and_without_secrets(client, sender, repository):
    sender.error = MailError("mail_unreachable")

    response = client.post("/api/mail/letters", json=_letter())

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "mail_unreachable"
    [job] = _jobs(repository)
    assert job.status == SendStatus.FAILED
    assert {r.error for r in job.recipients} == {"mail_unreachable"}
    assert PASSWORD not in response.text


def test_sending_as_a_group_mailbox_uses_that_address(client, sender):
    client.post("/api/mail/letters", json=_letter(fromAddress="team@rt.ru"))

    assert sender.letters[0][0].email == "team@rt.ru"


def test_attachments_are_decoded(client, sender):
    content = base64.b64encode("текст".encode()).decode()
    attachment = {"name": "a.txt", "content": content, "mimeType": "text/plain"}

    client.post("/api/mail/letters", json=_letter(attachments=[attachment]))

    expected = Attachment("a.txt", "текст".encode(), "text/plain")
    assert sender.letters[0][1].attachments == (expected,)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"subject": "  "}, "subject_required"),
        ({"to": [], "cc": [], "bcc": []}, "recipients_required"),
        (
            {"attachments": [{"name": "a", "content": "!!не base64!!", "mimeType": "text/plain"}]},
            "bad_attachment",
        ),
        ({"connection": {**CONNECTION, "server": "evil.example.com"}}, "mail_server_not_allowed"),
    ],
)
def test_bad_letters_are_refused_before_contacting_the_server(client, sender, changes, code):
    response = client.post("/api/mail/letters", json=_letter(**changes))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == code
    assert sender.letters == []


def test_attachments_have_a_size_limit(client, sender, monkeypatch):
    monkeypatch.setattr("app.routes_mail.MAX_ATTACHMENTS_BYTES", 10)
    content = base64.b64encode(b"x" * 11).decode()

    response = client.post(
        "/api/mail/letters",
        json=_letter(attachments=[{"name": "a", "content": content, "mimeType": "text/plain"}]),
    )

    assert response.json()["error"]["code"] == "attachments_too_large"
    assert sender.letters == []


def test_a_user_without_the_function_cannot_send(repository, sender):
    from app.repository import NewUser, Role
    from tests.conftest import HeaderIdentityProvider

    audience = repository.create_audience(
        "Закрытая", {"blocks": {}, "features": {"exchange_send": False}}, True
    )
    repository.create_user(
        NewUser(email="v@rt.ru", role=Role.EDITOR, sub="user-1", audience_id=audience.id)
    )
    settings = Settings(env="prod", database_url="sqlite:///:memory:", static_dir=None)
    app = create_app(
        settings,
        repository=repository,
        platform_client=StubPlatformClient(),
        identity_provider=HeaderIdentityProvider(),
        sender=sender,
    )

    response = TestClient(app).post(
        "/api/mail/letters", json=_letter(), headers={"x-test-sub": "user-1"}
    )

    assert response.status_code == 403
    assert sender.letters == []


def test_wrong_passwords_are_counted_for_every_kind_of_request(client, sender):
    sender.error = MailError("mail_auth_failed")
    calls = [
        ("/api/mail/letters", _letter()),
        ("/api/mail/meetings", _meeting()),
        ("/api/mail/suggest", {"connection": CONNECTION, "query": "ива"}),
    ]

    codes = [client.post(url, json=body).json()["error"]["code"] for url, body in calls]
    blocked = client.post("/api/mail/letters", json=_letter()).json()["error"]["code"]

    assert codes == ["mail_auth_failed"] * 3
    assert blocked == "too_many_attempts"
    assert len(sender.letters) == 1


# --- встречи -------------------------------------------------------------------------------


def test_meeting_is_created_and_recorded(client, sender, repository):
    response = client.post("/api/mail/meetings", json=_meeting())

    assert response.status_code == 200
    _, meeting = sender.meetings[0]
    assert meeting.start == datetime(2030, 5, 1, 7, 0, tzinfo=UTC)
    assert meeting.end == datetime(2030, 5, 1, 8, 0, tzinfo=UTC)
    assert meeting.location == "Переговорная 5"
    [job] = _jobs(repository)
    assert job.kind == SendKind.MEETING and job.status == SendStatus.SENT


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"end": "2030-05-01T09:00:00"}, "meeting_end_before_start"),
        ({"start": "не дата"}, "bad_datetime"),
        ({"to": [], "bcc": []}, "recipients_required"),
        ({"subject": ""}, "subject_required"),
    ],
)
def test_bad_meetings_are_refused(client, sender, changes, code):
    response = client.post("/api/mail/meetings", json=_meeting(**changes))

    assert response.json()["error"]["code"] == code
    assert sender.meetings == []


# --- подсказки -----------------------------------------------------------------------------


def test_suggestions_for_a_fragment_of_a_name(client, sender):
    response = client.post("/api/mail/suggest", json={"connection": CONNECTION, "query": " ива "})

    assert response.json()["data"] == [{"name": "Иван Иванов", "email": "ivanov@rt.ru"}]
    assert sender.queries == ["ива"]


def test_short_queries_do_not_reach_the_server(client, sender):
    response = client.post("/api/mail/suggest", json={"connection": CONNECTION, "query": "и"})

    assert response.json()["data"] == []
    assert sender.queries == []


def test_meeting_with_both_recipients_and_hidden_copy_is_refused(client, sender, repository):
    response = client.post("/api/mail/meetings", json=_meeting(bcc=["hidden@rt.ru"]))

    assert response.json()["error"]["code"] == "mail_meeting_bcc"
    assert sender.meetings == [] and _jobs(repository) == []
