from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.repository import (
    NewGroup,
    NewSendJob,
    Recipient,
    RecipientStatus,
    SendJobFilter,
    SendKind,
    SendStatus,
)
from app.seed_demo_sends import seed_demo_sends
from tests.conftest import ADMIN_SUB, EDITOR_SUB, OTHER_EDITOR_SUB, USER_SUB

SOON = datetime.now(UTC) + timedelta(days=1)
ALL = tuple(SendStatus)


def _new(
    sender_id="u1",
    subject="Приглашение",
    send_at=SOON,
    statuses=("pending",),
    kind=SendKind.LETTER,
):
    return NewSendJob(
        sender_id=sender_id,
        kind=kind,
        subject=subject,
        from_address="me@rt.ru",
        send_at=send_at,
        recipients=tuple(
            Recipient(f"to{i}@rt.ru", RecipientStatus(s)) for i, s in enumerate(statuses)
        ),
    )


def _body(**over):
    return {
        "kind": "letter",
        "subject": "Приглашение",
        "from": "me@rt.ru",
        "sendAt": SOON.isoformat(),
        "recipients": ["A@rt.ru", "a@rt.ru", "b@rt.ru"],
        **over,
    }


def _as(sub):
    return {"x-test-sub": sub}


def _create(client, sub=EDITOR_SUB, **over):
    response = client.post("/api/sends", json=_body(**over), headers=_as(sub))
    assert response.status_code == 201, response.json()
    return response.json()["data"]


# --- хранилище ---------------------------------------------------------------------


def test_stored_job_is_read_back_with_recipients(repository):
    created = repository.create_send_job(_new(statuses=("sent", "failed")))

    found = repository.get_send_job(created.id)

    assert found == created
    assert found.status == SendStatus.FAILED
    assert repository.get_send_job("нет") is None


def test_change_is_applied_and_derived_fields_follow(repository):
    created = repository.create_send_job(_new(statuses=("pending",)))

    changed = repository.change_send_job(
        created.id,
        lambda job: job.with_changes(recipients=(Recipient("z@rt.ru", RecipientStatus.SENT),)),
    )

    assert changed.status == SendStatus.SENT
    assert repository.get_send_job(created.id) == changed
    assert repository.change_send_job("нет", lambda job: job) is None


def test_list_filters_counts_and_pages(repository):
    base = datetime(2026, 3, 10, tzinfo=UTC)
    early = repository.create_send_job(_new(subject="Отчёт", send_at=base))
    late = repository.create_send_job(_new(subject="Опрос", send_at=base + timedelta(days=2)))
    repository.create_send_job(_new(sender_id="u2", statuses=("sent",), send_at=base))

    own = repository.list_send_jobs(SendJobFilter(sender_id="u1"), ALL, 1, 1, ascending=True)

    assert [job.id for job in own.items] == [early.id]
    assert own.total == 2
    assert own.counts == {SendStatus.SCHEDULED: 2}

    def ids(**flt):
        page = repository.list_send_jobs(SendJobFilter(**flt), ALL, 1, 10, ascending=False)
        return [job.id for job in page.items]

    assert ids(query="  оПРОС ") == [late.id]
    assert ids(sender_id="u1", query="TO0@") == [late.id, early.id]
    assert ids(sender_id="u1", date_from=base + timedelta(days=1)) == [late.id]
    assert ids(sender_id="u1", date_to=base + timedelta(days=1)) == [early.id]
    assert ids(query="100%") == []
    sent = repository.list_send_jobs(SendJobFilter(), (SendStatus.SENT,), 1, 10, ascending=False)
    assert sent.total == 1
    assert sent.counts == {SendStatus.SCHEDULED: 2, SendStatus.SENT: 1}
    assert sorted(repository.list_send_job_senders()) == ["u1", "u2"]


def test_user_labels_include_deleted_users(repository):
    from app.repository import NewUser, Role

    named = repository.create_user(NewUser(email="a@rt.ru", role=Role.EDITOR, display_name="Анна"))
    by_mail = repository.create_user(NewUser(email="b@rt.ru", role=Role.EDITOR))
    repository.delete_user(named.id)

    labels = repository.get_user_labels([named.id, by_mail.id, "нет"])

    assert labels == {named.id: "Анна", by_mail.id: "b@rt.ru"}


# --- API ---------------------------------------------------------------------------


def _author(client, repository):
    client.get("/api/me", headers=_as(EDITOR_SUB))
    return repository.get_user_by_sub(EDITOR_SUB)


def test_creating_a_send_stores_the_author_and_clean_recipients(multi_client, repository):
    created = _create(multi_client)

    author = repository.get_user_by_sub(EDITOR_SUB)
    stored = repository.get_send_job(created["id"])
    assert stored.sender_id == author.id
    assert [r.email for r in stored.recipients] == ["a@rt.ru", "b@rt.ru"]
    assert created["from"] == "me@rt.ru"
    assert created["status"] == "scheduled"
    assert created["isOwn"] is True


@pytest.mark.parametrize(
    "over",
    [
        {"recipients": []},
        {"recipients": ["не почта"]},
        {"from": "x"},
        {"subject": "  "},
        {"sendAt": "2027-01-01T10:00:00"},
        {"kind": "fax"},
    ],
)
def test_invalid_send_is_rejected(multi_client, over):
    response = multi_client.post("/api/sends", json=_body(**over), headers=_as(EDITOR_SUB))

    assert response.status_code == 422


@pytest.mark.parametrize(("kind", "feature"), [("bulk", "bulk_mail"), ("letter", "exchange_send")])
def test_send_needs_the_feature(multi_client, repository, kind, feature):
    audience = repository.get_default_audience()
    group = repository.create_group(NewGroup(audience.id, "Без права", {feature: False}))
    user = repository.get_user_by_sub(EDITOR_SUB)
    repository.update_user(user.id, {"group_id": group.id})

    response = multi_client.post("/api/sends", json=_body(kind=kind), headers=_as(EDITOR_SUB))

    assert response.status_code == 403


def test_list_shows_only_own_sends_with_tab_counts(multi_client):
    own = _create(multi_client)
    _create(multi_client, OTHER_EDITOR_SUB)

    response = multi_client.get("/api/sends?tab=queue", headers=_as(EDITOR_SUB))

    body = response.json()
    assert [item["id"] for item in body["data"]] == [own["id"]]
    assert body["meta"]["counts"] == {"queue": 1, "sent": 0, "failed": 0, "canceled": 0}
    assert "recipients" not in body["data"][0]


def test_author_reads_edits_cancels(multi_client, repository):
    author = _author(multi_client, repository)
    job = repository.create_send_job(
        _new(sender_id=author.id, statuses=("pending", "pending"), kind=SendKind.BULK)
    )
    url = f"/api/sends/{job.id}"

    detail = multi_client.get(url, headers=_as(EDITOR_SUB)).json()["data"]
    edited = multi_client.patch(url, json={"subject": "Новая"}, headers=_as(EDITOR_SUB))
    canceled = multi_client.post(f"{url}/cancel", headers=_as(EDITOR_SUB)).json()["data"]
    again = multi_client.post(f"{url}/cancel", headers=_as(EDITOR_SUB))

    assert [r["email"] for r in detail["recipients"]] == ["to0@rt.ru", "to1@rt.ru"]
    assert detail["canEditDetails"] is True
    assert edited.json()["data"]["subject"] == "Новая"
    assert canceled["status"] == "canceled"
    assert canceled["canceled"]["by"]["id"] == canceled["sender"]["id"]
    assert again.json()["error"]["code"] == "not_editable"


def test_author_retries_a_failed_send(multi_client, repository):
    author = _author(multi_client, repository)
    job = repository.create_send_job(
        _new(sender_id=author.id, statuses=("failed",), kind=SendKind.BULK)
    )

    response = multi_client.post(f"/api/sends/{job.id}/retry", headers=_as(EDITOR_SUB))

    assert response.json()["data"]["status"] == "scheduled"


@pytest.mark.parametrize("kind", [SendKind.LETTER, SendKind.MEETING])
@pytest.mark.parametrize(("method", "suffix"), [("patch", ""), ("post", "/cancel")])
def test_a_record_of_a_real_mail_is_not_changed_apart_from_the_mailbox(
    multi_client, repository, kind, method, suffix
):
    author = _author(multi_client, repository)
    job = repository.create_send_job(_new(sender_id=author.id, kind=kind))
    kwargs = {"json": {"subject": "x"}} if method == "patch" else {}

    response = multi_client.request(
        method, f"/api/sends/{job.id}{suffix}", headers=_as(EDITOR_SUB), **kwargs
    )

    assert response.json()["error"]["code"] == "managed_in_mail"
    assert repository.get_send_job(job.id) == job


@pytest.mark.parametrize("kind", [SendKind.LETTER, SendKind.MEETING])
def test_failed_mail_cannot_be_retried_from_the_record(multi_client, repository, kind):
    author = _author(multi_client, repository)
    job = repository.create_send_job(_new(sender_id=author.id, statuses=("failed",), kind=kind))

    detail = multi_client.get(f"/api/sends/{job.id}", headers=_as(EDITOR_SUB)).json()["data"]
    response = multi_client.post(f"/api/sends/{job.id}/retry", headers=_as(EDITOR_SUB))

    assert detail["canRetry"] is False
    assert response.status_code in (400, 409)
    assert repository.get_send_job(job.id) == job


@pytest.mark.parametrize(
    ("method", "suffix"), [("get", ""), ("patch", ""), ("post", "/cancel"), ("post", "/retry")]
)
@pytest.mark.parametrize("sub", [OTHER_EDITOR_SUB, USER_SUB])
def test_strangers_cannot_tell_a_send_exists(multi_client, method, suffix, sub):
    created = _create(multi_client)
    kwargs = {"json": {"subject": "x"}} if method == "patch" else {}

    response = multi_client.request(
        method, f"/api/sends/{created['id']}{suffix}", headers=_as(sub), **kwargs
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "send_not_found"


@pytest.mark.parametrize(
    ("method", "suffix"), [("patch", ""), ("post", "/cancel"), ("post", "/retry")]
)
def test_admin_can_look_but_not_change_someone_elses_send(multi_client, method, suffix):
    created = _create(multi_client)
    url = f"/api/sends/{created['id']}"
    kwargs = {"json": {"subject": "x"}} if method == "patch" else {}

    seen = multi_client.get(url, headers=_as(ADMIN_SUB)).json()["data"]
    response = multi_client.request(method, url + suffix, headers=_as(ADMIN_SUB), **kwargs)

    assert (seen["isOwn"], seen["canEdit"], seen["canCancel"]) == (False, False, False)
    assert response.status_code == 403


def test_admin_list_names_the_senders_and_filters(multi_client, repository):
    editor = repository.get_user_by_sub(EDITOR_SUB)
    _create(multi_client)
    _create(multi_client, OTHER_EDITOR_SUB, subject="Другое")

    everything = multi_client.get("/api/admin/sends", headers=_as(ADMIN_SUB)).json()
    filtered = multi_client.get(
        f"/api/admin/sends?senderId={editor.id}&query=приглаш", headers=_as(ADMIN_SUB)
    ).json()

    assert everything["meta"]["total"] == 2
    assert {s["name"] for s in everything["meta"]["senders"]} == {
        "editor1@rt.ru",
        "editor2@rt.ru",
    }
    assert [item["sender"]["name"] for item in filtered["data"]] == ["editor1@rt.ru"]


def test_admin_list_is_closed_to_others(multi_client):
    response = multi_client.get("/api/admin/sends", headers=_as(EDITOR_SUB))

    assert response.status_code == 403


# --- демо-данные -------------------------------------------------------------------


def test_demo_sends_are_added_once(repository):
    settings = Settings(env="dev")

    first = seed_demo_sends(repository, settings)
    second = seed_demo_sends(repository, settings)

    assert first > 0
    assert second == 0


def test_demo_sends_are_refused_outside_dev(repository):
    with pytest.raises(PermissionError):
        seed_demo_sends(repository, Settings(env="prod"))
