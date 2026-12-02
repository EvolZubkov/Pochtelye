"""Exchange: сборка письма и встречи, замена картинок, SendAs, отложенная отправка."""

import base64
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
