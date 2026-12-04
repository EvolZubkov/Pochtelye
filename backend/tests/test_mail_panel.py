"""Панель «Запланированные»: список из «Исходящих», отмена, правка, замена текста."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.mail import MailError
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
LATER = "2030-05-01T10:00"


class PanelSender:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.error: Exception | None = None
        self.source: dict | None = {"blocks": [{"type": "text"}], "comment": "", "review": False}
        self.calls: list[tuple] = []

    def check_connection(self, credentials):
        pass

    def send_letter(self, credentials, letter):
        return True

    def send_meeting(self, credentials, meeting):
        pass

    def suggest(self, credentials, query):
        return []

    def _maybe_fail(self):
        if self.error:
            raise self.error

    def list_scheduled(self, credentials):
        self.calls.append(("list", credentials.email))
        self._maybe_fail()
        return self.rows

    def cancel_item(self, credentials, item_id):
        self.calls.append(("cancel", credentials.email, item_id))
        self._maybe_fail()
        return next((r["scheduleId"] for r in self.rows if r["id"] == item_id), None)

    def update_scheduled(self, credentials, item_id, changes):
        self.calls.append(("update", item_id, changes))
        self._maybe_fail()

    def read_source(self, credentials, job_id):
        self.calls.append(("source", job_id))
        self._maybe_fail()
        return self.source

    def replace_body(self, credentials, schedule_id, html, attachments, source):
        self.calls.append(("body", schedule_id, html, attachments, source))
        self._maybe_fail()

    def waiting(self, credentials, job_ids):
        return set()

    def cancel_scheduled(self, credentials, job_id):
        pass

    def save_source(self, credentials, job_id, source):
        pass


@pytest.fixture
def sender():
    return PanelSender()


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
    client.get("/api/me")
    return repository.get_user_by_sub(OWN_SUB)


def _job(repository, owner, *, send_at=None, from_address="ivanov@rt.ru"):
    return repository.create_send_job(
        NewSendJob(
            sender_id=owner.id,
            kind=SendKind.LETTER,
            subject="Новости",
            from_address=from_address,
            send_at=send_at or datetime.now(UTC) + timedelta(hours=2),
            recipients=(Recipient("a@rt.ru", RecipientStatus.PENDING),),
        )
    )


def _row(schedule_id=None, item_id="item-1", **changes):
    return {
        "id": item_id,
        "subject": "Новости",
        "to": ["a@rt.ru"],
        "cc": [],
        "bcc": [],
        "sendAt": "2030-05-01T07:00:00+00:00",
        "hasAttachments": False,
        "waiting": True,
        "scheduleId": schedule_id,
        "editable": True,
        **changes,
    }


def _post(client, path, **fields):
    return client.post(f"/api/mail/scheduled/{path}", json={"connection": CONNECTION, **fields})


def _status(repository, job_id):
    return repository.get_send_job(job_id).status


# --- список -------------------------------------------------------------------------------


def test_list_comes_from_the_mailbox_of_the_connection(client, sender):
    sender.rows = [_row()]

    response = _post(client, "list")

    assert response.json()["data"] == sender.rows
    assert sender.calls == [("list", "ivanov@rt.ru")]


def test_list_can_look_into_a_group_mailbox(client, sender):
    _post(client, "list", mailbox="team@rt.ru")

    assert sender.calls == [("list", "team@rt.ru")]


def test_list_updates_records_of_letters_that_left_the_outbox(client, sender, repository, me):
    gone = _job(repository, me, send_at=datetime.now(UTC) - timedelta(minutes=5))
    waiting = _job(repository, me)
    elsewhere = _job(repository, me, from_address="team@rt.ru")
    sender.rows = [_row(waiting.id)]

    _post(client, "list")

    assert _status(repository, gone.id) == SendStatus.SENT
    assert _status(repository, waiting.id) == SendStatus.SCHEDULED
    assert _status(repository, elsewhere.id) == SendStatus.SCHEDULED  # другой ящик не трогаем


def test_list_failure_hides_the_password(client, sender):
    sender.error = MailError("mail_unreachable")

    response = _post(client, "list")

    assert response.status_code == 502 and PASSWORD not in response.text


# --- отмена -------------------------------------------------------------------------------


def test_cancel_removes_the_item_and_cancels_its_record(client, sender, repository, me):
    job = _job(repository, me)
    sender.rows = [_row(job.id)]

    response = _post(client, "cancel", id="item-1", scheduleId=job.id)

    assert response.status_code == 200
    assert ("cancel", "ivanov@rt.ru", "item-1") in sender.calls
    assert _status(repository, job.id) == SendStatus.CANCELED


def test_cancel_of_a_letter_from_v2_has_no_record_to_update(client, sender):
    sender.rows = [_row(None)]

    assert _post(client, "cancel", id="item-1").status_code == 200


def test_cancel_of_a_letter_that_is_gone_syncs_the_record(client, sender, repository, me):
    job = _job(repository, me, send_at=datetime.now(UTC) - timedelta(minutes=5))
    sender.error = MailError("mail_scheduled_gone")

    response = _post(client, "cancel", id="item-1", scheduleId=job.id)

    assert response.status_code == 409
    assert _status(repository, job.id) == SendStatus.SENT


def test_someone_elses_record_is_not_touched_by_cancel(client, sender, repository):
    other = repository.create_user(NewUser(email="o@rt.ru", role=Role.EDITOR, sub="other"))
    job = _job(repository, other)
    sender.rows = [_row(job.id)]

    _post(client, "cancel", id="item-1", scheduleId=job.id)

    assert _status(repository, job.id) == SendStatus.SCHEDULED


# --- правка -------------------------------------------------------------------------------


def _update(client, **changes):
    fields = {
        "id": "item-1",
        "subject": "Новая тема",
        "to": ["a@rt.ru", "b@rt.ru"],
        "cc": [],
        "bcc": [],
        "sendAt": LATER,
        "utcOffset": 3,
        **changes,
    }
    return _post(client, "update", **fields)


def test_update_sends_new_subject_recipients_and_utc_time(client, sender):
    sender.rows = [_row()]
    response = _update(client)

    assert response.status_code == 200
    _, item_id, changes = sender.calls[-1]
    assert item_id == "item-1"
    assert (changes.subject, changes.to) == ("Новая тема", ("a@rt.ru", "b@rt.ru"))
    assert changes.send_at == datetime(2030, 5, 1, 7, 0, tzinfo=UTC)


def test_update_keeps_the_record_in_step(client, sender, repository, me):
    job = _job(repository, me)
    sender.rows = [_row(schedule_id=job.id)]

    _update(client)

    record = repository.get_send_job(job.id)
    assert record.subject == "Новая тема"
    assert record.send_at == datetime(2030, 5, 1, 7, 0, tzinfo=UTC)
    assert [r.email for r in record.recipients] == ["a@rt.ru", "b@rt.ru"]
    assert record.status == SendStatus.SCHEDULED


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"subject": "  "}, "subject_required"),
        ({"to": [], "cc": [], "bcc": []}, "recipients_required"),
        ({"sendAt": "2020-01-01T10:00"}, "time_in_past"),
        ({"sendAt": "не дата"}, "bad_datetime"),
    ],
)
def test_bad_updates_are_refused_before_contacting_the_server(client, sender, changes, code):
    response = _update(client, **changes)

    assert response.json()["error"]["code"] == code
    assert not any(call[0] == "update" for call in sender.calls)


def test_update_too_close_to_sending_is_a_conflict(client, sender):
    sender.error = MailError("mail_too_close")

    response = _update(client)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "mail_too_close"


# --- исходник и текст ---------------------------------------------------------------------


def test_source_is_read_from_the_mailbox(client, sender):
    response = _post(client, "source", scheduleId="job-1")

    assert response.json()["data"]["blocks"] == [{"type": "text"}]
    assert ("source", "job-1") in sender.calls


@pytest.mark.parametrize("source", [None, {"blocks": []}])
def test_missing_source_is_reported(client, sender, source):
    sender.source = source

    response = _post(client, "source", scheduleId="job-1")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "source_not_found"


def test_body_is_replaced_together_with_its_source(client, sender):
    sender.rows = [_row(schedule_id="job-1")]
    blocks = [{"type": "text", "content": "Новый"}]
    attachment = {"name": "a.txt", "content": "aGk=", "mimeType": "text/plain"}

    response = _post(
        client,
        "body",
        scheduleId="job-1",
        htmlBody="<p>Новый</p>",
        blocks=blocks,
        comment="К сведению",
        review=True,
        attachments=[attachment],
    )

    assert response.status_code == 200
    _, schedule_id, html, attachments, source = sender.calls[-1]
    assert (schedule_id, html) == ("job-1", "<p>Новый</p>")
    assert attachments[0].name == "a.txt" and attachments[0].content == b"hi"
    assert source == {"blocks": blocks, "comment": "К сведению", "review": True}


@pytest.mark.parametrize("fields", [{"htmlBody": ""}, {"blocks": []}])
def test_empty_bodies_are_refused(client, sender, fields):
    payload = {
        "scheduleId": "job-1",
        "htmlBody": "<p>x</p>",
        "blocks": [{"type": "text"}],
        **fields,
    }

    response = _post(client, "body", **payload)

    assert response.status_code == 422
    assert not any(call[0] == "body" for call in sender.calls)


def test_body_failure_is_reported_with_its_code(client, sender):
    sender.rows = [_row(schedule_id="job-1")]
    sender.error = None
    sender.replace_body = lambda *a, **k: (_ for _ in ()).throw(MailError("mail_replace_failed"))

    response = _post(
        client, "body", scheduleId="job-1", htmlBody="<p>x</p>", blocks=[{"type": "text"}]
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "mail_replace_failed"


# --- «Мои отправки»: то же по записи ------------------------------------------------------


def _by_job(client, job_id, action, **fields):
    return client.post(
        f"/api/mail/sends/{job_id}/{action}", json={"connection": CONNECTION, **fields}
    )


def _job_changes(**changes):
    return {
        "subject": "Новая тема",
        "to": ["a@rt.ru", "b@rt.ru"],
        "cc": [],
        "bcc": [],
        "sendAt": LATER,
        "utcOffset": 3,
        **changes,
    }


def test_details_return_the_letter_from_the_outbox_with_its_mailbox(client, sender, repository, me):
    job = _job(repository, me, from_address="team@rt.ru")
    sender.rows = [_row(job.id, item_id="item-9", cc=["c@rt.ru"])]

    data = _by_job(client, job.id, "scheduled").json()["data"]

    assert (data["id"], data["cc"], data["mailbox"]) == ("item-9", ["c@rt.ru"], "team@rt.ru")
    assert ("list", "team@rt.ru") in sender.calls


def test_details_of_a_letter_that_left_update_the_record(client, sender, repository, me):
    job = _job(repository, me, send_at=datetime.now(UTC) - timedelta(minutes=5))

    response = _by_job(client, job.id, "scheduled")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "mail_scheduled_gone"
    assert _status(repository, job.id) == SendStatus.SENT


def test_details_are_only_for_own_scheduled_letters(client, sender, repository, me):
    other = repository.create_user(NewUser(email="o@rt.ru", role=Role.EDITOR, sub="other"))
    done = repository.create_send_job(
        NewSendJob(
            sender_id=me.id,
            kind=SendKind.LETTER,
            subject="x",
            from_address="ivanov@rt.ru",
            send_at=datetime.now(UTC),
            recipients=(Recipient("a@rt.ru", RecipientStatus.SENT),),
        )
    )

    codes = [
        _by_job(client, j.id, "scheduled").json()["error"]["code"]
        for j in (_job(repository, other), done)
    ]

    assert codes == ["send_not_found", "not_scheduled"]


def test_update_by_job_finds_the_letter_and_keeps_the_record_in_step(
    client, sender, repository, me
):
    job = _job(repository, me)
    sender.rows = [_row(job.id, item_id="item-9")]

    response = _by_job(client, job.id, "update", **_job_changes())

    assert response.status_code == 200
    _, item_id, changes = sender.calls[-1]
    assert (item_id, changes.subject) == ("item-9", "Новая тема")
    record = repository.get_send_job(job.id)
    assert record.subject == "Новая тема" and len(record.recipients) == 2


def test_update_by_job_of_a_missing_letter_syncs_the_record(client, sender, repository, me):
    job = _job(repository, me, send_at=datetime.now(UTC) - timedelta(minutes=5))

    response = _by_job(client, job.id, "update", **_job_changes())

    assert response.status_code == 409
    assert _status(repository, job.id) == SendStatus.SENT


def test_bad_update_by_job_does_not_touch_the_mailbox(client, sender, repository, me):
    job = _job(repository, me)

    response = _by_job(client, job.id, "update", **_job_changes(subject=" "))

    assert response.json()["error"]["code"] == "subject_required"
    assert sender.calls == []


def test_update_takes_the_record_from_the_mailbox_not_from_the_browser(
    client, sender, repository, me
):
    mine = _job(repository, me)
    sender.rows = [_row(schedule_id=mine.id)]

    _update(client, scheduleId="someone-elses-record")

    assert repository.get_send_job(mine.id).subject == "Новая тема"


def test_update_of_a_letter_missing_from_the_mailbox_is_a_conflict(client, sender):
    sender.rows = []

    response = _update(client)

    assert response.status_code == 409
    assert not any(call[0] == "update" for call in sender.calls)


def test_a_user_without_the_function_cannot_change_scheduled_letters(repository, sender):
    from app.repository import NewUser, Role
    from tests.conftest import HeaderIdentityProvider

    audience = repository.create_audience(
        "Закрытая", {"blocks": {}, "features": {"exchange_send": False}}, True
    )
    user = repository.create_user(
        NewUser(email="v@rt.ru", role=Role.EDITOR, sub="user-1", audience_id=audience.id)
    )
    job = _job(repository, user)
    sender.rows = [_row(schedule_id=job.id)]
    settings = Settings(env="prod", database_url="sqlite:///:memory:", static_dir=None)
    app = create_app(
        settings,
        repository=repository,
        platform_client=StubPlatformClient(),
        identity_provider=HeaderIdentityProvider(),
        sender=sender,
    )
    client = TestClient(app)
    head = {"x-test-sub": "user-1"}
    connection = {
        "server": "cas.rt.ru",
        "login": "pr\ivanov",
        "password": "p",
        "email": "ivanov@rt.ru",
    }
    update = {"id": "item-1", "subject": "Т", "to": ["a@rt.ru"], "sendAt": LATER}

    codes = [
        client.post(
            "/api/mail/scheduled/update", json={"connection": connection, **update}, headers=head
        ),
        client.post(
            f"/api/mail/sends/{job.id}/update",
            json={"connection": connection, **update},
            headers=head,
        ),
        client.post(
            "/api/mail/scheduled/body",
            json={
                "connection": connection,
                "scheduleId": job.id,
                "htmlBody": "<p>x</p>",
                "blocks": [{"type": "text"}],
            },
            headers=head,
        ),
    ]

    assert [c.status_code for c in codes] == [403, 403, 403]
    assert not any(call[0] in ("update", "body") for call in sender.calls)


def test_cancel_of_a_letter_being_sent_is_busy_not_canceled(client, sender, repository, me):
    from app.inflight import letters_in_flight

    job = _job(repository, me)
    sender.error = MailError("mail_scheduled_gone")

    with letters_in_flight.hold(job.id):
        response = _post(client, "cancel", id="item-1", scheduleId=job.id)

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "mail_busy"
    assert repository.get_send_job(job.id).status == SendStatus.SCHEDULED


def test_body_of_a_letter_not_in_the_mailbox_is_refused(client, sender):
    sender.rows = [_row(schedule_id="other")]

    response = _post(
        client, "body", scheduleId="job-1", htmlBody="<p>x</p>", blocks=[{"type": "text"}]
    )

    assert response.status_code == 409
    assert not any(call[0] == "body" for call in sender.calls)
