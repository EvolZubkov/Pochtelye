"""Отложенные письма в «Исходящих»: список, отмена, правка на месте, замена текста."""

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.mail import Attachment, MailCredentials, MailError, ScheduledChanges, scheduled
from app.mail import exchange as ex

CREDENTIALS = MailCredentials("cas.rt.ru", "pr\\ivanov", "S3cret", "ivanov@rt.ru")
NOW = datetime(2030, 5, 1, 6, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=3)
PNG = base64.b64encode(b"\x89PNG-data").decode()


def _box(address):
    return SimpleNamespace(email_address=address)


class Outbox:
    def __init__(self, *items):
        self.items = list(items)
        for item in self.items:
            item.outbox = self

    def all(self):
        return self

    def only(self, *fields):
        self.asked = fields
        return list(self.items)

    def __iter__(self):
        return iter(list(self.items))


class OutboxItem:
    def __init__(self, item_id="old", *, deferred=LATER, flags=scheduled.FLAG_SUBMITTED, **fields):
        self.id = item_id
        self.subject = "Новости"
        self.to_recipients = [_box("a@rt.ru")]
        self.cc_recipients = None
        self.bcc_recipients = None
        self.has_attachments = False
        self.deferred_delivery_time = deferred
        self.schedule_message_flags = flags
        self.pochtelye_schedule_id = "job-1"
        self.importance = "Normal"
        self.is_read_receipt_requested = False
        self.body = "<p>старый</p>"
        self.attachments = []
        self.trashed = False
        self.fail_to_trash = False
        self.vanishes = True
        self.__dict__.update(fields)

    def move_to_trash(self):
        if self.fail_to_trash:
            raise RuntimeError("locked")
        self.trashed = True
        if self.vanishes:
            self.outbox.items.remove(self)


class NewMessage:
    created: list["NewMessage"] = []
    send_error: Exception | None = None
    move_error: Exception | None = None

    def __init__(self, **fields):
        self.fields = fields
        self.attached = []
        self.saved = False
        self.sent = False
        self.deleted = False
        self.moved_to = None
        NewMessage.created.append(self)

    def attach(self, attachment):
        self.attached.append(attachment)

    def save(self):
        self.saved = True

    def send(self, **kwargs):
        if NewMessage.send_error:
            raise NewMessage.send_error
        self.sent = True
        self.send_kwargs = kwargs

    def move(self, folder):
        if NewMessage.move_error:
            raise NewMessage.move_error
        self.moved_to = folder

    def delete(self):
        self.deleted = True


class Account:
    sent = "sent-folder"
    drafts = "drafts-folder"

    def __init__(self, *items):
        self.outbox = Outbox(*items)


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    NewMessage.created = []
    NewMessage.send_error = None
    NewMessage.move_error = None
    monkeypatch.setattr(scheduled, "Message", NewMessage)
    monkeypatch.setattr(ex, "_source_ids", lambda account: {"job-1"})
    monkeypatch.setattr(ex, "_delete_source", lambda account, job_id: deleted.append(job_id))
    monkeypatch.setattr(ex, "_mailboxes", lambda account, names: [_box(n) for n in names] or None)
    deleted.clear()


deleted: list[str] = []


def _sender(account):
    return ex.ExchangeSender(open_account=lambda credentials: account)


def _changes(**fields):
    values = {"subject": "Новая тема", "to": ("a@rt.ru",), "send_at": LATER + timedelta(hours=1)}
    return ScheduledChanges(**{**values, **fields})


# --- список -------------------------------------------------------------------------------


def test_list_describes_deferred_letters_nearest_first_and_skips_ordinary_ones():
    later = OutboxItem("b", deferred=LATER + timedelta(days=1), pochtelye_schedule_id=None)
    sooner = OutboxItem("a", cc_recipients=[_box("c@rt.ru")], has_attachments=True)
    ordinary = OutboxItem("x", deferred=None)

    rows = _sender(Account(later, sooner, ordinary)).list_scheduled(CREDENTIALS)

    assert [row["id"] for row in rows] == ["a", "b"]
    first, second = rows
    assert first == {
        "id": "a",
        "subject": "Новости",
        "to": ["a@rt.ru"],
        "cc": ["c@rt.ru"],
        "bcc": [],
        "sendAt": LATER.isoformat(),
        "hasAttachments": True,
        "waiting": True,
        "scheduleId": "job-1",
        "editable": True,
    }
    assert second["editable"] is False  # без метки исходника нет


def test_a_letter_taken_off_sending_is_not_waiting():
    item = OutboxItem(flags=0)

    [row] = _sender(Account(item)).list_scheduled(CREDENTIALS)

    assert row["waiting"] is False


# --- отмена -------------------------------------------------------------------------------


def test_cancel_moves_the_letter_to_trash_and_deletes_its_source():
    item = OutboxItem()
    account = Account(item)

    schedule_id = _sender(account).cancel_item(CREDENTIALS, "old")

    assert (schedule_id, item.trashed, deleted) == ("job-1", True, ["job-1"])


def test_cancel_of_a_missing_letter_has_its_own_code():
    with pytest.raises(MailError) as raised:
        _sender(Account()).cancel_item(CREDENTIALS, "old")

    assert raised.value.code == "mail_scheduled_gone"


def test_cancel_fails_when_the_letter_stays_in_the_outbox():
    item = OutboxItem(vanishes=False)

    with pytest.raises(MailError) as raised:
        _sender(Account(item)).cancel_item(CREDENTIALS, "old")

    assert raised.value.code == "mail_failed" and deleted == []


# --- правка на месте ----------------------------------------------------------------------


def test_update_replaces_the_letter_keeping_text_and_label():
    old = OutboxItem(importance="High", is_read_receipt_requested=True)
    account = Account(old)

    _sender(account).update_scheduled(CREDENTIALS, "old", _changes(to=("a@rt.ru", "b@rt.ru")))

    [new] = NewMessage.created
    assert (new.saved, new.sent, old.trashed) == (True, True, True)
    assert new.send_kwargs == {"save_copy": True, "copy_to_folder": "sent-folder"}
    assert new.fields["subject"] == "Новая тема"
    assert str(new.fields["body"]) == "<p>старый</p>"
    assert new.fields["to_recipients"][1].email_address == "b@rt.ru"
    assert new.pochtelye_schedule_id == "job-1"
    assert (new.importance, new.is_read_receipt_requested) == ("High", True)
    assert new.deferred_delivery_time == new.client_deferred_delivery_time


def test_unchanged_recipients_are_not_resolved_again():
    old = OutboxItem()

    _sender(Account(old)).update_scheduled(CREDENTIALS, "old", _changes())

    assert NewMessage.created[0].fields["to_recipients"] is old.to_recipients


def test_update_close_to_sending_is_refused(monkeypatch):
    soon = datetime.now(UTC) + timedelta(seconds=30)

    with pytest.raises(MailError) as raised:
        _sender(Account(OutboxItem())).update_scheduled(CREDENTIALS, "old", _changes(send_at=soon))

    assert raised.value.code == "mail_too_close" and NewMessage.created == []


def test_a_letter_about_to_leave_cannot_be_replaced(monkeypatch):
    monkeypatch.setattr(scheduled, "datetime", SimpleNamespace(now=lambda tz=None: NOW))
    old = OutboxItem(deferred=NOW + timedelta(seconds=30))

    with pytest.raises(MailError) as raised:
        _sender(Account(old)).update_scheduled(CREDENTIALS, "old", _changes())

    assert raised.value.code == "mail_too_close"
    assert NewMessage.created == [] and old.trashed is False


def test_update_of_a_missing_letter_has_its_own_code():
    with pytest.raises(MailError) as raised:
        _sender(Account()).update_scheduled(CREDENTIALS, "old", _changes())

    assert raised.value.code == "mail_scheduled_gone"


def test_files_are_copied_and_mail_items_inside_are_refused():
    file = SimpleNamespace(
        name="a.txt", content=b"hi", content_type="text/plain", is_inline=False, content_id=None
    )
    item = SimpleNamespace(name="forward", content=None)

    copied = scheduled._copy_files([file])
    with pytest.raises(MailError) as raised:
        scheduled._copy_files([item])

    assert copied[0].name == "a.txt" and copied[0].content == b"hi"
    assert raised.value.code == "mail_unsupported_attachment"


# --- сбои замены --------------------------------------------------------------------------


def test_when_the_old_letter_stays_the_new_one_is_dropped():
    old = OutboxItem(vanishes=False)

    with pytest.raises(MailError) as raised:
        _sender(Account(old)).update_scheduled(CREDENTIALS, "old", _changes())

    [new] = NewMessage.created
    assert raised.value.code == "mail_replace_failed"
    assert new.deleted is True and new.sent is False


def test_when_trashing_fails_the_old_letter_is_left_alone():
    old = OutboxItem(fail_to_trash=True)

    with pytest.raises(MailError) as raised:
        _sender(Account(old)).update_scheduled(CREDENTIALS, "old", _changes())

    assert raised.value.code == "mail_replace_failed" and NewMessage.created[0].deleted


def test_when_sending_the_new_letter_fails_it_is_kept_as_a_draft():
    NewMessage.send_error = RuntimeError("down")

    with pytest.raises(MailError) as raised:
        _sender(Account(OutboxItem())).update_scheduled(CREDENTIALS, "old", _changes())

    assert raised.value.code == "mail_replace_unsent"
    assert NewMessage.created[0].moved_to == "drafts-folder"


def test_a_failed_draft_move_does_not_hide_the_sending_error():
    NewMessage.send_error = RuntimeError("down")
    NewMessage.move_error = RuntimeError("no drafts")

    with pytest.raises(MailError) as raised:
        _sender(Account(OutboxItem())).update_scheduled(CREDENTIALS, "old", _changes())

    assert raised.value.code == "mail_replace_unsent"


# --- замена текста ------------------------------------------------------------------------


def _file(name, *, inline=False):
    return SimpleNamespace(
        name=name, content=b"x", content_type="text/plain", is_inline=inline, content_id=None
    )


def test_body_is_replaced_keeping_recipients_time_and_ordinary_files():
    old = OutboxItem(
        attachments=[
            _file("keep.txt"),
            _file("old.png", inline=True),
            _file("a.txt"),
            _file("review_old.json"),
        ]
    )
    html = f'<img src="data:image/png;base64,{PNG}"><p>Новый</p>'
    added = (
        Attachment("a.txt", b"new", "text/plain"),
        Attachment("review_new.json", b"{}", "application/json"),
    )

    _sender(Account(old)).replace_body(CREDENTIALS, "job-1", html, added, {"blocks": [1]})

    [new] = NewMessage.created
    names = [a.name for a in new.attached]
    assert names[0] == "keep.txt" and names[-2:] == ["a.txt", "review_new.json"]
    assert "old.png" not in names and "review_old.json" not in names
    assert new.fields["to_recipients"] is old.to_recipients
    assert new.fields["subject"] == "Новости"
    assert "cid:" in str(new.fields["body"]) and "data:image" not in str(new.fields["body"])
    assert new.deferred_delivery_time == old.deferred_delivery_time
    assert old.trashed and new.sent


def test_body_replacement_stores_the_new_source(monkeypatch):
    written = []
    monkeypatch.setattr(
        ex, "_write_source", lambda account, job_id, source: written.append((job_id, source))
    )

    _sender(Account(OutboxItem())).replace_body(
        CREDENTIALS, "job-1", "<p>x</p>", (), {"blocks": [1]}
    )

    assert written == [("job-1", {"blocks": [1]})]


def test_a_failure_to_store_the_source_does_not_fail_the_replacement(monkeypatch):
    def broken(account, job_id, source):
        raise RuntimeError("folder is locked")

    monkeypatch.setattr(ex, "_write_source", broken)

    _sender(Account(OutboxItem())).replace_body(
        CREDENTIALS, "job-1", "<p>x</p>", (), {"blocks": []}
    )

    assert NewMessage.created[0].sent


def test_body_of_an_unknown_letter_is_refused():
    with pytest.raises(MailError) as raised:
        _sender(Account(OutboxItem())).replace_body(CREDENTIALS, "other", "<p>x</p>", (), {})

    assert raised.value.code == "mail_scheduled_gone"


def test_body_of_a_letter_whose_time_has_come_is_not_replaced():
    # Снятое с отправки письмо (открывали в Outlook): замена отправила бы его сразу.
    old = OutboxItem(flags=0, deferred=datetime(2020, 1, 1, tzinfo=UTC))

    with pytest.raises(MailError) as raised:
        _sender(Account(old)).replace_body(CREDENTIALS, "job-1", "<p>x</p>", (), {})

    assert raised.value.code == "mail_too_close"
    assert NewMessage.created == [] and not old.trashed
