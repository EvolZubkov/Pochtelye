"""Exchange: сборка письма и встречи, замена картинок, SendAs, отложенная отправка."""

import base64
import json
from datetime import UTC, datetime

import pytest
from exchangelib import errors

from app.mail import Attachment, Letter, MailCredentials, MailError, Meeting
from app.mail import exchange as ex

CREDENTIALS = MailCredentials("cas.rt.ru", "pr\\ivanov", "S3cret", "ivanov@rt.ru")
PNG = base64.b64encode(b"\x89PNG-data").decode()


class FakeFolder:
    pass


class FakeAccount:
    primary_smtp_address = "ivanov@rt.ru"
    outbox = FakeFolder()
    sent = FakeFolder()
    calendar = FakeFolder()


class FakeMessage:
    """Запоминает, что с письмом сделали; send умеет падать как ящик без папок."""

    instances: list["FakeMessage"] = []
    send_error: Exception | None = None

    def __init__(self, **fields):
        self.fields = fields
        self.account = fields["account"]
        self.attached = []
        self.calls = []
        self.deleted = False
        FakeMessage.instances.append(self)

    def attach(self, attachment):
        self.attached.append(attachment)

    def save(self):
        self.calls.append("save")

    def send(self, **kwargs):
        self.calls.append(("send", kwargs))
        error, FakeMessage.send_error = FakeMessage.send_error, None
        if error:
            raise error

    def delete(self):
        self.deleted = True


class FakeItem(FakeMessage):
    instances: list["FakeItem"] = []

    def __init__(self, **fields):
        super().__init__(**fields)
        FakeMessage.instances.remove(self)
        FakeItem.instances.append(self)

    def save(self, **kwargs):
        self.calls.append(("save", kwargs))


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeMessage.instances = []
    FakeMessage.send_error = None
    FakeItem.instances = []
    closed = []
    monkeypatch.setattr(ex, "Message", FakeMessage)
    monkeypatch.setattr(ex, "CalendarItem", FakeItem)
    monkeypatch.setattr(ex, "close_connections", lambda: closed.append(True))
    monkeypatch.setattr(ex, "_mailbox", lambda account, name: f"<{name}>")
    monkeypatch.setattr(ex, "_attendee", lambda account, name: f"<attendee {name}>")
    return closed


def _sender(account=None, error=None):
    def open_account(credentials):
        if error:
            raise error
        return account or FakeAccount()

    return ex.ExchangeSender(open_account=open_account)


def _letter(**changes) -> Letter:
    return Letter(subject="Тема", html="<p>x</p>", to=("a@rt.ru",), **changes)


def test_letter_goes_out_with_a_copy_in_sent_items(fakes):
    saved = _sender().send_letter(CREDENTIALS, _letter(cc=("c@rt.ru",)))

    [message] = FakeMessage.instances
    assert saved is True
    assert message.calls == [("send", {})]
    assert message.fields["to_recipients"] == ["<a@rt.ru>"]
    assert message.fields["cc_recipients"] == ["<c@rt.ru>"]
    assert message.fields["bcc_recipients"] is None
    assert fakes == [True]


def test_importance_and_receipt_are_set_only_when_asked():
    _sender().send_letter(CREDENTIALS, _letter())
    _sender().send_letter(CREDENTIALS, _letter(importance="high", read_receipt=True))

    plain, special = FakeMessage.instances
    assert not hasattr(plain, "importance") and not hasattr(plain, "is_read_receipt_requested")
    assert (special.importance, special.is_read_receipt_requested) == ("High", True)


def test_mailbox_with_only_send_as_right_sends_without_a_copy():
    FakeMessage.send_error = errors.ErrorFolderNotFound("no folders")

    saved = _sender().send_letter(CREDENTIALS, _letter())

    [message] = FakeMessage.instances
    assert saved is False
    assert message.calls[-1] == ("send", {"save_copy": False})
    assert message.author.email_address == "ivanov@rt.ru"


def test_deferred_letter_waits_in_the_outbox():
    when = datetime(2030, 5, 1, 7, 0, tzinfo=UTC)

    saved = _sender().send_letter(CREDENTIALS, _letter(send_at=when))

    [message] = FakeMessage.instances
    assert saved is True
    assert message.folder is FakeAccount.outbox
    assert message.deferred_delivery_time == message.client_deferred_delivery_time
    assert (message.deferred_delivery_time.year, message.deferred_delivery_time.hour) == (2030, 7)
    assert message.calls == [
        "save",
        ("send", {"save_copy": True, "copy_to_folder": FakeAccount.sent}),
    ]


def test_unsent_deferred_letter_is_removed_from_the_outbox_on_failure():
    FakeMessage.send_error = errors.TransportError("down")
    when = datetime(2030, 5, 1, 7, 0, tzinfo=UTC)

    with pytest.raises(MailError) as raised:
        _sender().send_letter(CREDENTIALS, _letter(send_at=when))

    assert raised.value.code == "mail_unreachable"
    assert FakeMessage.instances[0].deleted is True


def test_inline_images_become_attachments_with_content_ids():
    html = f'<img src="data:image/png;base64,{PNG}"><img src="https://rt.ru/a.png">'

    changed, inline = ex.convert_inline_images(html)

    [image] = inline
    assert image.is_inline and image.content_type == "image/png"
    assert image.content == base64.b64decode(PNG)
    assert f'src="cid:{image.content_id}"' in changed
    assert "https://rt.ru/a.png" in changed and "data:image" not in changed


def test_broken_inline_image_is_left_alone():
    html = '<img src="data:image/png;base64,@@@">'

    changed, inline = ex.convert_inline_images(html)

    assert changed == html and inline == []


def test_user_files_are_attached_after_the_pictures():
    letter = _letter(attachments=(Attachment("a.txt", b"hi", "text/plain"),))
    letter = Letter(**{**letter.__dict__, "html": f'<img src="data:image/png;base64,{PNG}">'})

    _sender().send_letter(CREDENTIALS, letter)

    names = [a.name for a in FakeMessage.instances[0].attached]
    assert names[-1] == "a.txt" and len(names) == 2


def test_unknown_recipient_is_reported_by_a_code(monkeypatch):
    def not_found(account, name):
        raise ex.RecipientNotFound

    monkeypatch.setattr(ex, "_mailbox", not_found)

    with pytest.raises(MailError) as raised:
        _sender().send_letter(CREDENTIALS, _letter())

    assert raised.value.code == "mail_recipient_not_found"
    assert FakeMessage.instances == []


def test_sending_errors_lose_their_details_and_close_the_connection(fakes):
    with pytest.raises(MailError) as raised:
        _sender(error=errors.UnauthorizedError("pr\\ivanov S3cret")).send_letter(
            CREDENTIALS, _letter()
        )

    assert raised.value.code == "mail_auth_failed" and "S3cret" not in str(raised.value)
    assert raised.value.__cause__ is None
    assert fakes == [True]


def test_meeting_is_saved_with_invitations_and_inline_pictures():
    meeting = Meeting(
        subject="Планёрка",
        html=f'<img src="data:image/png;base64,{PNG}">',
        to=("a@rt.ru",),
        cc=("c@rt.ru",),
        location="Зал",
        start=datetime(2030, 5, 1, 7, 0, tzinfo=UTC),
        end=datetime(2030, 5, 1, 8, 0, tzinfo=UTC),
        attachments=(Attachment("p.pdf", b"%PDF", "application/pdf"),),
    )

    _sender().send_meeting(CREDENTIALS, meeting)

    [item] = FakeItem.instances
    assert item.calls == [("save", {"send_meeting_invitations": "SendToAllAndSaveCopy"})]
    assert item.fields["required_attendees"] == ["<attendee a@rt.ru>"]
    assert item.fields["optional_attendees"] == ["<attendee c@rt.ru>"]
    assert item.fields["location"] == "Зал"
    assert [a.name for a in item.fields["attachments"]][-1] == "p.pdf"


def test_meeting_without_to_is_sent_to_hidden_recipients():
    meeting = Meeting(
        subject="s", html="", to=(), bcc=("h@rt.ru",),
        start=datetime(2030, 5, 1, 7, tzinfo=UTC), end=datetime(2030, 5, 1, 8, tzinfo=UTC),
    )

    _sender().send_meeting(CREDENTIALS, meeting)

    assert FakeItem.instances[0].fields["required_attendees"] == ["<attendee h@rt.ru>"]


class _Resolved:
    def __init__(self, name, email):
        self.name, self.email_address = name, email


def test_suggestions_keep_addresses_only_and_skip_duplicates(monkeypatch):
    answers = [
        (_Resolved(" Иван ", "Ivanov@RT.ru"), None),
        _Resolved("Иван (копия)", "ivanov@rt.ru"),
        _Resolved("Личная группа", None),
        RuntimeError("bad item"),
        _Resolved("Пётр", "petrov@rt.ru"),
    ]
    monkeypatch.setattr(ex, "_resolve_names", lambda account, query: answers)

    found = _sender().suggest(CREDENTIALS, "ив")

    assert [(s.name, s.email) for s in found] == [
        ("Иван", "ivanov@rt.ru"),
        ("Пётр", "petrov@rt.ru"),
    ]


def test_suggestions_are_limited(monkeypatch):
    many = [_Resolved(f"n{i}", f"u{i}@rt.ru") for i in range(30)]
    monkeypatch.setattr(ex, "_resolve_names", lambda account, query: many)

    assert len(_sender().suggest(CREDENTIALS, "ив")) == ex.SUGGEST_LIMIT


# --- отложенные письма: метка, сверка, отмена, замена, исходник ---------------------------------


class WaitingItem:
    def __init__(self, outbox, schedule_id):
        self.outbox = outbox
        self.pochtelye_schedule_id = schedule_id
        self.trashed = False

    def move_to_trash(self):
        self.trashed = True
        self.outbox.items.remove(self)


class Outbox(FakeFolder):
    def __init__(self, *schedule_ids):
        self.items = [WaitingItem(self, i) for i in schedule_ids]

    def all(self):
        return list(self.items)


class StoredSource:
    def __init__(self, content=b"", name="source.json"):
        self.attachments = [type("A", (), {"name": name, "content": content})()]
        self.deleted = False

    def delete(self):
        self.deleted = True


class SourceFolder:
    def __init__(self, *items):
        self.items = list(items)

    def filter(self, subject):
        self.asked = subject
        return list(self.items)


def _account(*schedule_ids):
    account = FakeAccount()
    account.outbox = Outbox(*schedule_ids)
    return account


def test_deferred_letter_carries_the_send_id_so_it_can_be_found_later():
    when = datetime(2030, 5, 1, 7, 0, tzinfo=UTC)

    _sender().send_letter(CREDENTIALS, _letter(send_at=when, job_id="job-1"))

    assert FakeMessage.instances[0].pochtelye_schedule_id == "job-1"


def test_waiting_reports_only_letters_still_in_the_outbox():
    sender = _sender(_account("a", "b"))

    found = sender.waiting(CREDENTIALS, ("a", "c"))

    assert found == {"a"}


def test_cancel_removes_the_letter_and_its_source(monkeypatch):
    account = _account("a")
    stored = StoredSource()
    monkeypatch.setattr(ex, "_source_items", lambda acc, job_id: [stored])

    _sender(account).cancel_scheduled(CREDENTIALS, "a")

    assert account.outbox.items == [] and stored.deleted is True


def test_cancelling_a_letter_that_is_gone_has_its_own_code():
    with pytest.raises(MailError) as raised:
        _sender(_account("other")).cancel_scheduled(CREDENTIALS, "a")

    assert raised.value.code == "mail_scheduled_gone"


def test_source_is_saved_as_a_json_attachment(monkeypatch):
    folder = object()
    monkeypatch.setattr(ex, "_source_folder", lambda account, create=False: folder)

    _sender().save_source(CREDENTIALS, "job-1", {"blocks": [{"t": "Привет"}]})

    [item] = FakeMessage.instances
    [attachment] = item.attached
    assert item.fields["folder"] is folder
    assert item.fields["subject"].endswith("job-1")
    assert attachment.name == "source.json"
    assert json.loads(attachment.content.decode()) == {"blocks": [{"t": "Привет"}]}
    assert item.calls == ["save"]


def test_source_is_read_back(monkeypatch):
    content = json.dumps({"blocks": [1]}).encode()
    monkeypatch.setattr(ex, "_source_items", lambda acc, job_id: [StoredSource(content)])

    assert _sender().read_source(CREDENTIALS, "job-1") == {"blocks": [1]}


def test_missing_source_reads_as_none(monkeypatch):
    monkeypatch.setattr(ex, "_source_items", lambda acc, job_id: [StoredSource(b"{}", "other")])

    assert _sender().read_source(CREDENTIALS, "job-1") is None


def test_source_lookup_without_the_service_folder_finds_nothing(monkeypatch):
    monkeypatch.setattr(ex, "_source_folder", lambda account, create=False: None)

    assert ex._source_items(FakeAccount(), "job-1") == []


def test_source_lookup_filters_by_subject(monkeypatch):
    folder = SourceFolder("x")
    monkeypatch.setattr(ex, "_source_folder", lambda account, create=False: folder)

    assert ex._source_items(FakeAccount(), "job-1") == ["x"]
    assert folder.asked.endswith("job-1")


def test_failed_source_deletion_does_not_break_cancel(monkeypatch):
    def broken(account, job_id):
        raise RuntimeError("folder is locked")

    monkeypatch.setattr(ex, "_source_items", broken)

    _sender(_account("a")).cancel_scheduled(CREDENTIALS, "a")
