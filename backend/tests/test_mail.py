"""Проверка подключения к почтовому серверу: пароль нигде не остаётся."""

import ssl
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests
from exchangelib import errors
from fastapi.testclient import TestClient

from app.config import Settings
from app.mail import MailCredentials, MailError
from app.mail import exchange as exchange_module
from app.mail.exchange import ExchangeSender
from app.main import create_app
from app.platform import StubPlatformClient

PASSWORD = "S3cret-пароль"
BODY = {
    "server": "cas.rt.ru",
    "login": "pr\\ivanov",
    "password": PASSWORD,
    "email": "ivanov@rt.ru",
}


class FakeSender:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.checked: list[MailCredentials] = []

    def check_connection(self, credentials: MailCredentials) -> None:
        self.checked.append(credentials)
        if self.error:
            raise self.error


def _client(repository, sender) -> TestClient:
    settings = Settings(env="dev", database_url="sqlite:///:memory:", static_dir=None)
    app = create_app(
        settings, repository=repository, platform_client=StubPlatformClient(), sender=sender
    )
    return TestClient(app)


def _check(client, **changes):
    return client.post("/api/mail/check", json={**BODY, **changes})


def test_successful_check_passes_the_credentials_to_the_sender(repository):
    sender = FakeSender()

    response = _check(_client(repository, sender), server=" CAS.rt.ru ")

    assert response.status_code == 200
    assert response.json()["data"] == {"connected": True}
    assert sender.checked == [MailCredentials("cas.rt.ru", "pr\\ivanov", PASSWORD, "ivanov@rt.ru")]


def test_credentials_do_not_show_the_password():
    credentials = MailCredentials("cas.rt.ru", "login", PASSWORD, "a@rt.ru")

    assert PASSWORD not in repr(credentials)
    assert PASSWORD not in str(credentials)


@pytest.mark.parametrize("server", ["evil.example.com", "cas.rt.ru.evil.com", "127.0.0.1"])
def test_only_allowed_servers_are_contacted(repository, server):
    sender = FakeSender()

    response = _check(_client(repository, sender), server=server)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "mail_server_not_allowed"
    assert sender.checked == []


@pytest.mark.parametrize(
    "changes",
    [{"password": ""}, {"login": " "}, {"email": "не почта"}, {"password": "x" * 300}],
)
def test_bad_input_is_refused_without_echoing_the_password(repository, changes):
    sender = FakeSender()

    response = _check(_client(repository, sender), **changes)

    assert response.status_code == 422
    assert PASSWORD not in response.text
    assert sender.checked == []


def test_failure_returns_a_code_and_never_logs_the_secrets(repository, capsys):
    client = _client(repository, FakeSender(MailError("mail_unreachable")))

    response = _check(client)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "mail_unreachable"
    output = capsys.readouterr()
    for secret in (PASSWORD, BODY["login"], BODY["email"]):
        assert secret not in output.out + output.err + response.text


def test_wrong_password_is_limited_to_avoid_locking_the_account(repository):
    sender = FakeSender(MailError("mail_auth_failed"))
    client = _client(repository, sender)

    answers = [_check(client).json()["error"]["code"] for _ in range(4)]

    assert answers == ["mail_auth_failed"] * 3 + ["too_many_attempts"]
    assert len(sender.checked) == 3


def test_unreachable_server_does_not_count_as_a_wrong_password(repository):
    client = _client(repository, FakeSender(MailError("mail_unreachable")))

    codes = {_check(client).json()["error"]["code"] for _ in range(5)}

    assert codes == {"mail_unreachable"}


def test_success_clears_the_count_of_wrong_passwords(repository):
    sender = FakeSender(MailError("mail_auth_failed"))
    client = _client(repository, sender)
    _check(client)
    _check(client)
    sender.error = None
    _check(client)
    sender.error = MailError("mail_auth_failed")

    assert _check(client).json()["error"]["code"] == "mail_auth_failed"


def _login(login):
    return {**BODY, "login": login}


BS = chr(92)  # обратный слэш: «домен\\имя»


def test_own_login_is_bound_after_the_first_success_and_others_are_refused(repository):
    sender = FakeSender()
    client = _client(repository, sender)
    client.post("/api/mail/check", json=BODY)
    sender.error = MailError("mail_auth_failed")

    other = client.post("/api/mail/check", json=_login(f"pr{BS}victim"))

    assert other.status_code == 403
    assert other.json()["error"]["code"] == "mail_login_mismatch"
    assert len(sender.checked) == 1  # чужой логин до почты не дошёл


def test_the_same_login_in_any_spelling_is_still_the_own_one(repository):
    sender = FakeSender()
    client = _client(repository, sender)
    client.post("/api/mail/check", json=BODY)

    spellings = [f"PR.EXAMPLE{BS}IVANOV", "ivanov@rt.ru", "Ivanov"]
    codes = [client.post("/api/mail/check", json=_login(name)).status_code for name in spellings]

    assert codes == [200, 200, 200]


def test_before_binding_every_spelling_counts_against_one_account(repository):
    sender = FakeSender(MailError("mail_auth_failed"))
    client = _client(repository, sender)
    names = [f"pr{BS}victim", f"PR.EXAMPLE{BS}VICTIM", "victim@rt.ru", "victim", f"pr{BS}victim"]
    names += [f"pr{BS}\u017fidorov"] * 3 + [f"pr{BS}sidorov"] * 3

    codes = [client.post("/api/mail/check", json=_login(n)).json()["error"]["code"] for n in names]

    assert codes[:3] == ["mail_auth_failed"] * 3
    assert codes[3:5] == ["too_many_attempts"] * 2
    assert len(sender.checked) == 3 + 3  # victim 3, потом sidorov 3 (ſ и s — одна запись)


def test_an_admin_can_release_the_bound_login(repository):
    from app.repository import NewUser, Role
    from tests.conftest import ADMIN_SUB, USER_SUB, HeaderIdentityProvider

    settings = Settings(env="prod", database_url="sqlite:///:memory:", static_dir=None)
    repository.create_user(NewUser(email="admin@rt.ru", role=Role.ADMIN, sub=ADMIN_SUB))
    user = repository.create_user(NewUser(email="user@rt.ru", role=Role.USER, sub=USER_SUB))
    app = create_app(
        settings,
        repository=repository,
        platform_client=StubPlatformClient(),
        identity_provider=HeaderIdentityProvider(),
        sender=FakeSender(),
    )
    client = TestClient(app)
    as_user, as_admin = {"x-test-sub": USER_SUB}, {"x-test-sub": ADMIN_SUB}
    client.post("/api/mail/check", json=BODY, headers=as_user)
    bound = repository.get_user(user.id).mail_login
    refused = client.post("/api/mail/check", json=_login("petrov"), headers=as_user)

    released = client.post(f"/api/admin/users/{user.id}/reset-mail-login", headers=as_admin)
    again = client.post("/api/mail/check", json=_login("petrov"), headers=as_user)

    assert bound == "ivanov"
    assert refused.json()["error"]["code"] == "mail_login_mismatch"
    assert released.status_code == 200 and again.status_code == 200
    assert repository.get_user(user.id).mail_login == "petrov"


def test_guessing_across_many_accounts_is_limited_per_user(repository):
    sender = FakeSender(MailError("mail_auth_failed"))
    client = _client(repository, sender)

    codes = [
        client.post("/api/mail/check", json=_login(f"pr/user{i}")).json()["error"]["code"]
        for i in range(7)
    ]

    assert codes == ["mail_auth_failed"] * 6 + ["too_many_attempts"]
    assert len(sender.checked) == 6


def test_parallel_attempts_cannot_outrun_the_limit(repository):
    class SlowSender(FakeSender):
        def check_connection(self, credentials):
            time.sleep(0.05)
            super().check_connection(credentials)

    sender = SlowSender(MailError("mail_auth_failed"))
    client = _client(repository, sender)
    client.get("/api/me")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: _check(client), range(8)))

    assert len(sender.checked) == 3


def test_not_activated_user_cannot_use_the_server_as_a_probe(multi_client):
    response = multi_client.post("/api/mail/check", json=BODY, headers={"x-test-sub": "nobody"})

    assert response.status_code == 403


# --- Exchange ---------------------------------------------------------------------------


class FakeAccount:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    @property
    def outbox(self):
        if self.error:
            raise self.error
        return object()


def _sender(monkeypatch, error: Exception | None = None):
    opened: list = []
    closed: list = []

    def open_account(credentials):
        opened.append(credentials)
        return FakeAccount(error)

    monkeypatch.setattr(exchange_module, "close_connections", lambda: closed.append(True))
    return ExchangeSender(open_account=open_account), opened, closed


CREDENTIALS = MailCredentials("cas.rt.ru", "pr\\ivanov", PASSWORD, "ivanov@rt.ru")


def test_exchange_check_opens_the_mailbox_and_drops_the_connection(monkeypatch):
    sender, opened, closed = _sender(monkeypatch)

    sender.check_connection(CREDENTIALS)

    assert opened == [CREDENTIALS]
    assert closed == [True]


def _wrapped_certificate_error() -> Exception:
    try:
        try:
            raise requests.exceptions.SSLError("[SSL: CERTIFICATE_VERIFY_FAILED]")
        except requests.exceptions.SSLError as cause:
            raise errors.TransportError("request failed") from cause
    except errors.TransportError as wrapped:
        return wrapped


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (errors.UnauthorizedError(PASSWORD), "mail_auth_failed"),
        (errors.ErrorNonExistentMailbox("x"), "mail_mailbox_not_found"),
        (errors.ErrorAccessDenied("x"), "mail_access_denied"),
        (_wrapped_certificate_error(), "mail_certificate"),
        (requests.exceptions.SSLError("bad"), "mail_certificate"),
        (errors.TransportError("timeout"), "mail_unreachable"),
        (requests.exceptions.ConnectionError("no route"), "mail_unreachable"),
        (RuntimeError(PASSWORD), "mail_failed"),
    ],
)
def test_exchange_errors_become_codes_without_details(monkeypatch, error, code):
    sender, _, closed = _sender(monkeypatch, error)

    with pytest.raises(MailError) as raised:
        sender.check_connection(CREDENTIALS)

    assert raised.value.code == code
    assert PASSWORD not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    assert closed == [True]


def test_exchange_account_uses_ntlm_without_autodiscovery(monkeypatch):
    seen: dict = {}
    monkeypatch.setattr(exchange_module, "Account", lambda **kwargs: seen.update(kwargs) or "a")

    assert exchange_module.open_exchange_account(CREDENTIALS) == "a"

    assert seen["autodiscover"] is False
    assert seen["primary_smtp_address"] == "ivanov@rt.ru"
    assert seen["config"].service_endpoint == "https://cas.rt.ru/EWS/Exchange.asmx"
    assert seen["config"].auth_type == "NTLM"


def test_server_certificate_is_always_verified(monkeypatch):
    context = exchange_module.build_ssl_context(None)

    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_extra_certificate_authority_can_be_added(monkeypatch):
    loaded: list = []

    def remember(self, cafile=None, **_):
        loaded.append(cafile)

    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", remember)

    exchange_module.build_ssl_context("corp-ca.pem")

    assert "corp-ca.pem" in loaded
