import smtplib

import pytest

from app.services import email_provider
from app.services.email_provider import (
    Attachment,
    EmailNotConfiguredError,
    OutgoingEmail,
    PermanentEmailError,
    SmtpEmailProvider,
    TemporaryEmailError,
)


class FakeSMTP:
    instances: list["FakeSMTP"] = []
    failures: dict[str, Exception] = {}

    def __init__(self, host, port, timeout=None, context=None):
        self.calls: list[str] = []
        self.sent = []
        self.timeout = timeout
        self.closed = False
        FakeSMTP.instances.append(self)
        self._maybe_fail("connect")

    def _maybe_fail(self, step):
        if step in FakeSMTP.failures:
            raise FakeSMTP.failures[step]

    def starttls(self, context=None):
        self.calls.append("starttls")
        assert context is not None and context.check_hostname

    def login(self, username, password):
        self.calls.append("login")
        self._maybe_fail("login")

    def send_message(self, message):
        self.calls.append("send")
        self._maybe_fail("send")
        self.sent.append(message)

    def quit(self):
        self.calls.append("quit")
        self._maybe_fail("quit")

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.instances, FakeSMTP.failures = [], {}
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


def provider(**overrides) -> SmtpEmailProvider:
    values = dict(
        host="smtp.test", port=587, security="starttls", username="mailer", password="s3cret-pass",
        timeout=7.0, from_address="no-reply@eventora.test", from_name="Eventora",
    )
    return SmtpEmailProvider(**{**values, **overrides})


def email(**overrides) -> OutgoingEmail:
    values = dict(
        to_address="ann@example.com", to_name="Ann", subject="Hello",
        text_body="plain", html_body="<p>rich</p>",
    )
    return OutgoingEmail(**{**values, **overrides})


def test_sends_with_tls_then_login_and_a_timeout(fake_smtp):
    provider().send(email())
    client = fake_smtp.instances[0]
    assert client.calls == ["starttls", "login", "send", "quit"]
    assert client.timeout == 7.0


def test_local_smtp_needs_neither_tls_nor_login(fake_smtp):
    provider(security="none", username=None, password=None).send(email())
    assert fake_smtp.instances[0].calls == ["send", "quit"]


def test_message_has_text_html_and_attachment():
    message = provider().build_message(email(attachments=(Attachment("t.pdf", b"%PDF-1"),)))
    types = [part.get_content_type() for part in message.walk()]
    assert types.index("text/plain") < types.index("text/html")
    assert "application/pdf" in types


def test_newlines_in_headers_cannot_inject_more_headers():
    message = provider().build_message(email(subject="Hi\r\nBcc: evil@x.com", to_name="A\nB"))
    assert message["Bcc"] is None
    assert message["Subject"] == "Hi Bcc: evil@x.com"


def test_malformed_address_is_permanent():
    with pytest.raises(PermanentEmailError):
        provider().send(email(to_address="not an address"))


@pytest.mark.parametrize(
    ("step", "failure", "expected"),
    [
        ("connect", ConnectionRefusedError(), TemporaryEmailError),
        ("connect", TimeoutError(), TemporaryEmailError),
        ("login", smtplib.SMTPAuthenticationError(535, b"bad"), TemporaryEmailError),
        ("send", smtplib.SMTPServerDisconnected(), TemporaryEmailError),
        ("send", smtplib.SMTPDataError(451, b"later"), TemporaryEmailError),
        ("send", smtplib.SMTPDataError(554, b"spam"), PermanentEmailError),
        ("send", smtplib.SMTPRecipientsRefused({"a@b.c": (450, b"busy")}), TemporaryEmailError),
        ("send", smtplib.SMTPRecipientsRefused({"a@b.c": (550, b"unknown")}), PermanentEmailError),
    ],
)
def test_failures_are_classified(fake_smtp, step, failure, expected):
    fake_smtp.failures[step] = failure
    with pytest.raises(expected):
        provider().send(email())


def test_errors_do_not_leak_credentials_or_addresses(fake_smtp):
    fake_smtp.failures["login"] = smtplib.SMTPAuthenticationError(535, b"mailer s3cret-pass ann@example.com")
    with pytest.raises(TemporaryEmailError) as caught:
        provider().send(email())
    for secret in ("s3cret-pass", "mailer", "ann@example.com"):
        assert secret not in str(caught.value)
    assert caught.value.__cause__ is None


def test_a_failed_quit_does_not_fail_a_delivered_email(fake_smtp):
    fake_smtp.failures["quit"] = smtplib.SMTPServerDisconnected()
    provider().send(email())
    assert fake_smtp.instances[0].sent and fake_smtp.instances[0].closed


def test_disabled_email_is_reported():
    with pytest.raises(EmailNotConfiguredError):
        email_provider.get_email_provider()