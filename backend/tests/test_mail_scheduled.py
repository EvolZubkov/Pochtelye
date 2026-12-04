"""Отложенные письма: сверка с «Исходящими», отмена, исходник и замена письма."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.mail import MailCredentials, MailError
from app.main import create_app
from app.platform import StubPlatformClient
from app.repository import (
    NewSendJob,
    NewUser,
    Recipient,
    RecipientStatus,
    Role,
    SendKind,
    SendStatus,
)

PASSWORD = "S3cret-пароль"
CONNECTION = {
    "server": "cas.rt.ru",
    "login": "pr\\ivanov",
    "password": PASSWORD,
    "email": "ivanov@rt.ru",
}
OWN_SUB = "00000000-0000-0000-0000-000000000001"
FUTURE = "2030-05-01T10:00"


class FakeSender:
    def __init__(self) -> None:
        self.waiting_ids: set[str] = set()
        self.error: Exception | None = None
        self.cancel_error: Exception | None = None
        self.source: dict | None = {"blocks": [1]}
        self.saved: list[tuple[str, dict]] = []
        self.canceled: list[tuple[MailCredentials, str]] = []
        self.letters: list = []
        self.save_error: Exception | None = None
        self.checked: list[tuple[str, ...]] = []

    def check_connection(self, credentials):
        pass

    def send_letter(self, credentials, letter):
        self.letters.append(letter)
        if self.error:
            raise self.error
        return True

    def send_meeting(self, credentials, meeting):
        pass

    def suggest(self, credentials, query):
        return []

    def waiting(self, credentials, job_ids):
        self.checked.append(tuple(job_ids))
        if self.error:
            raise self.error
        return set(job_ids) & self.waiting_ids

    def cancel_scheduled(self, credentials, job_id):
        self.canceled.append((credentials, job_id))
        if self.cancel_error:
            raise self.cancel_error

    def save_source(self, credentials, job_id, source):
        if self.save_error:
            raise self.save_error
        self.saved.append((job_id, source))

    def read_source(self, credentials, job_id):
        return self.source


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


@pytest.fixture
def me(repository, client):
    client.get("/api/me")  # создаёт пользователя dev-режима
    return repository.get_user_by_sub(OWN_SUB)


def _job(
    repository,
    owner,
    *,
    send_at=None,
    kind=SendKind.LETTER,
    from_address="ivanov@rt.ru",
    status=RecipientStatus.PENDING,
):
    created = repository.create_send_job(
        NewSendJob(
            sender_id=owner.id,
            kind=kind,
            subject="Новости",
            from_address=from_address,
            send_at=send_at or datetime.now(UTC) + timedelta(hours=2),
            recipients=(Recipient("a@rt.ru", status),),
        )
    )
    return created


def _status(repository, job_id):
    return repository.get_send_job(job_id).status


def _letter(**changes):
    return {
        "connection": CONNECTION,
        "subject": "Новости",
        "to": ["a@rt.ru"],
        "htmlBody": "<p>x</p>",
        "sendAt": FUTURE,
        "utcOffset": 3,
        **changes,
    }


# --- сверка -------------------------------------------------------------------------------


def test_refresh_leaves_waiting_letters_alone(client, sender, repository, me):
    job = _job(repository, me)
    sender.waiting_ids = {job.id}

    data = client.post("/api/mail/refresh", json={"connection": CONNECTION}).json()["data"]

    assert data == {"waiting": 1, "sent": 0, "canceled": 0, "skipped": 0}
    assert _status(repository, job.id) == SendStatus.SCHEDULED


def test_refresh_marks_a_letter_sent_when_its_time_has_come(client, repository, me):
    job = _job(repository, me, send_at=datetime.now(UTC) - timedelta(minutes=5))

    data = client.post("/api/mail/refresh", json={"connection": CONNECTION}).json()["data"]

    assert data["sent"] == 1
    assert _status(repository, job.id) == SendStatus.SENT


def test_refresh_cancels_a_letter_removed_before_its_time(client, repository, me):
    job = _job(repository, me)

    data = client.post("/api/mail/refresh", json={"connection": CONNECTION}).json()["data"]

    assert data["canceled"] == 1
    changed = repository.get_send_job(job.id)
    assert changed.status == SendStatus.CANCELED and changed.canceled_by == me.id


def test_refresh_ignores_meetings_and_other_users(client, sender, repository, me):
    other = repository.create_user(NewUser(email="o@rt.ru", role=Role.EDITOR, sub="other"))
    _job(repository, me, kind=SendKind.MEETING)
    _job(repository, other)

    client.post("/api/mail/refresh", json={"connection": CONNECTION})

    assert sender.checked == []


def test_refresh_checks_each_mailbox_with_its_own_address(client, sender, repository, me):
    _job(repository, me)
    team = _job(repository, me, from_address="team@rt.ru")

    client.post("/api/mail/refresh", json={"connection": CONNECTION})

    assert sorted(len(ids) for ids in sender.checked) == [1, 1]
    assert team.id in {i for ids in sender.checked for i in ids}


def test_refresh_skips_a_group_mailbox_that_cannot_be_read(client, sender, repository, me):
    own = _job(repository, me)
    team = _job(repository, me, from_address="team@rt.ru")
    real = sender.waiting

    def waiting(credentials, job_ids):
        if credentials.email == "team@rt.ru":
            raise MailError("mail_access_denied")
        return real(credentials, job_ids)

    sender.waiting = waiting
    sender.waiting_ids = {own.id}

    data = client.post("/api/mail/refresh", json={"connection": CONNECTION}).json()["data"]

    assert data["skipped"] == 1 and data["waiting"] == 1
    assert _status(repository, team.id) == SendStatus.SCHEDULED


def test_refresh_reports_a_failure_of_the_own_mailbox(client, sender, repository, me):
    _job(repository, me)
    sender.error = MailError("mail_unreachable")

    response = client.post("/api/mail/refresh", json={"connection": CONNECTION})

    assert response.status_code == 502
    assert PASSWORD not in response.text


# --- отмена -------------------------------------------------------------------------------


def test_cancel_removes_the_letter_from_the_mailbox_and_the_record(client, sender, repository, me):
    job = _job(repository, me)

    response = client.post(f"/api/mail/sends/{job.id}/cancel", json={"connection": CONNECTION})

    assert response.json()["data"] == {"status": "canceled"}
    assert sender.canceled[0][1] == job.id
    assert _status(repository, job.id) == SendStatus.CANCELED


def test_cancel_uses_the_mailbox_the_letter_was_sent_from(client, sender, repository, me):
    job = _job(repository, me, from_address="team@rt.ru")

    client.post(f"/api/mail/sends/{job.id}/cancel", json={"connection": CONNECTION})

    assert sender.canceled[0][0].email == "team@rt.ru"


def test_cancel_of_a_letter_already_gone_syncs_the_record(client, sender, repository, me):
    job = _job(repository, me, send_at=datetime.now(UTC) - timedelta(minutes=5))
    sender.cancel_error = MailError("mail_scheduled_gone")

    response = client.post(f"/api/mail/sends/{job.id}/cancel", json={"connection": CONNECTION})

    assert response.json()["data"] == {"status": "sent"}


def test_a_failed_removal_keeps_the_record_scheduled(client, sender, repository, me):
    job = _job(repository, me)
    sender.cancel_error = MailError("mail_unreachable")

    response = client.post(f"/api/mail/sends/{job.id}/cancel", json={"connection": CONNECTION})

    assert response.status_code == 502
    assert _status(repository, job.id) == SendStatus.SCHEDULED


def test_other_people_and_finished_sends_cannot_be_canceled(client, sender, repository, me):
    other = repository.create_user(NewUser(email="o@rt.ru", role=Role.EDITOR, sub="other"))
    foreign = _job(repository, other)
    done = _job(repository, me, status=RecipientStatus.SENT)
    meeting = _job(repository, me, kind=SendKind.MEETING)

    codes = [
        client.post(f"/api/mail/sends/{j.id}/cancel", json={"connection": CONNECTION}).json()[
            "error"
        ]["code"]
        for j in (foreign, done, meeting)
    ]

    assert codes == ["send_not_found", "not_scheduled", "send_not_found"]
    assert sender.canceled == []


# --- письмо с исходником ------------------------------------------------------------------


def test_deferred_letter_is_tagged_and_its_source_is_stored(client, sender, repository, me):
    source = {"blocks": [{"type": "text"}], "comment": "", "review": False}

    response = client.post("/api/mail/letters", json=_letter(source=source))

    data = response.json()["data"]
    sent = sender.letters[0]
    assert data["sourceSaved"] is True and sent.job_id == data["sendId"]
    job_id, stored = sender.saved[0]
    assert job_id == data["sendId"] and stored == source
    assert PASSWORD not in str(stored)


def test_letter_without_source_is_scheduled_but_cannot_be_edited_later(client, sender):
    data = client.post("/api/mail/letters", json=_letter()).json()["data"]

    assert data["sourceSaved"] is False and data["sourceError"] == "source_missing"
    assert sender.saved == []


def test_failure_to_store_the_source_does_not_fail_the_letter(client, sender, repository):
    sender.save_error = MailError("mail_access_denied")

    response = client.post("/api/mail/letters", json=_letter(source={"blocks": []}))

    assert response.status_code == 200
    assert response.json()["data"]["sourceSaved"] is False
    assert response.json()["data"]["sourceError"] == "mail_access_denied"


def test_immediate_letters_have_no_source(client, sender):
    data = client.post(
        "/api/mail/letters", json=_letter(sendAt=None, source={"blocks": []})
    ).json()["data"]

    assert data["sourceSaved"] is None and sender.saved == []


def test_source_from_the_mailbox_is_cleaned_before_it_reaches_the_editor(client, sender, me):
    # Ящик общий: исходник мог положить другой делегат.
    sender.source = {"blocks": [{"type": "text", "content": "a<img src=x onerror=alert(1)>"}]}

    response = client.post(
        "/api/mail/scheduled/source", json={"connection": CONNECTION, "scheduleId": "job-1"}
    )

    assert response.status_code == 200
    assert "onerror" not in response.text


# --- замена письма и параллельная сверка --------------------------------------------------


def test_refresh_during_a_deferred_send_does_not_cancel_its_record(client, sender, repository):
    seen = []

    def slow_send(credentials, letter):
        # Другая вкладка сверяется, пока письмо ещё не легло в «Исходящие».
        client.post("/api/mail/refresh", json={"connection": CONNECTION})
        seen.append(_status(repository, letter.job_id))
        return True

    sender.send_letter = slow_send

    response = client.post("/api/mail/letters", json=_letter())

    job_id = response.json()["data"]["sendId"]
    assert seen == [SendStatus.SCHEDULED]
    client.post("/api/mail/refresh", json={"connection": CONNECTION})
    assert _status(repository, job_id) == SendStatus.SCHEDULED


@pytest.mark.parametrize("action", ["update", "body"])
def test_a_replacement_that_lost_the_letter_marks_the_record_failed(
    client, sender, repository, me, action
):
    job = _job(repository, me)

    def lost(*args, **kwargs):
        raise MailError("mail_replace_unsent")

    sender.update_scheduled = lost
    sender.replace_body = lost
    sender.list_scheduled = lambda credentials: [{"id": "item", "scheduleId": job.id}]
    common = {"connection": CONNECTION, "scheduleId": job.id}
    requests = {
        "update": {**common, "id": "item", "subject": "Тема", "to": ["a@rt.ru"], "sendAt": FUTURE},
        "body": {**common, "htmlBody": "<p>x</p>", "blocks": [{"type": "text"}]},
    }

    response = client.post(f"/api/mail/scheduled/{action}", json=requests[action])

    assert response.json()["error"]["code"] == "mail_replace_unsent"
    assert _status(repository, job.id) == SendStatus.FAILED
