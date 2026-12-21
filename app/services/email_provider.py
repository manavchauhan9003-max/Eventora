"""Sends one ready-made message. Knows SMTP; knows nothing about bookings or events.

To move to a hosted email API later, write another class with the same `send` method."""
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Protocol

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class EmailError(Exception):
    """Base class. Messages never contain addresses, credentials or server text."""


class EmailNotConfiguredError(EmailError):
    pass


class TemporaryEmailError(EmailError):
    """Worth retrying later."""


class PermanentEmailError(EmailError):
    """Retrying the same message cannot succeed."""


@dataclass(frozen=True)
class Attachment:
    filename: str
    content: bytes
    maintype: str = "application"
    subtype: str = "pdf"


@dataclass(frozen=True)
class OutgoingEmail:
    to_address: str
    to_name: str
    subject: str
    text_body: str
    html_body: str
    attachments: tuple[Attachment, ...] = ()


class EmailProvider(Protocol):
    def send(self, email: OutgoingEmail) -> None: ...


def _one_line(value: str) -> str:
    """Headers must be a single line. This also blocks header injection via names and titles."""
    return " ".join(value.split())


class SmtpEmailProvider:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        security: str,
        username: str | None,
        password: str | None,
        timeout: float,
        from_address: str,
        from_name: str,
    ) -> None:
        self.host = host
        self.port = port
        self.security = security
        self.username = username
        self._password = password
        self.timeout = timeout
        self.from_address = from_address
        self.from_name = from_name

    def build_message(self, email: OutgoingEmail) -> EmailMessage:
        message = EmailMessage()
        message["From"] = Address(_one_line(self.from_name), addr_spec=self.from_address)
        message["To"] = Address(_one_line(email.to_name), addr_spec=email.to_address)
        message["Subject"] = _one_line(email.subject)
        message["Date"] = formatdate(usegmt=True)
        message["Message-ID"] = make_msgid(domain=self.from_address.rpartition("@")[2])
        message.set_content(email.text_body)  # the plain-text fallback comes first
        message.add_alternative(email.html_body, subtype="html")
        for item in email.attachments:
            message.add_attachment(
                item.content, maintype=item.maintype, subtype=item.subtype, filename=item.filename
            )
        return message

    def _connect(self) -> smtplib.SMTP:
        if self.security == "ssl":
            return smtplib.SMTP_SSL(
                self.host, self.port, timeout=self.timeout, context=ssl.create_default_context()
            )
        return smtplib.SMTP(self.host, self.port, timeout=self.timeout)

    def send(self, email: OutgoingEmail) -> None:
        try:
            message = self.build_message(email)
        except (ValueError, IndexError):  # the headerregistry raises these for a malformed address
            raise PermanentEmailError("The message could not be built") from None

        client: smtplib.SMTP | None = None
        try:
            client = self._connect()
            if self.security == "starttls":
                client.starttls(context=ssl.create_default_context())  # verifies the certificate
            if self.username is not None:
                client.login(self.username, self._password)
            client.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            codes = [code for code, _ in exc.recipients.values()]
            error = PermanentEmailError if codes and all(c >= 500 for c in codes) else TemporaryEmailError
            raise error("The recipient was refused") from None
        except smtplib.SMTPDataError as exc:
            error = PermanentEmailError if exc.smtp_code >= 500 else TemporaryEmailError
            raise error(f"The message was refused (SMTP {exc.smtp_code})") from None
        except OSError as exc:  # every other SMTPException is an OSError, as are timeouts and TLS errors
            # Includes wrong credentials: keep the email and retry once the configuration is fixed.
            raise TemporaryEmailError(f"SMTP failure ({type(exc).__name__})") from None
        finally:
            if client is not None:
                self._close(client)

    @staticmethod
    def _close(client: smtplib.SMTP) -> None:
        # A failed goodbye must not turn a delivered email into a "failed" one (it would be resent).
        try:
            client.quit()
        except OSError:
            client.close()


def get_email_provider() -> EmailProvider:
    settings = get_settings()
    if not settings.email_enabled:
        raise EmailNotConfiguredError("Email is disabled (EMAIL_ENABLED=false)")
    password = settings.smtp_password.get_secret_value() if settings.smtp_password else None
    return SmtpEmailProvider(
        host=settings.smtp_host,
        port=settings.smtp_port,
        security=settings.smtp_security,
        username=settings.smtp_username,
        password=password,
        timeout=settings.smtp_timeout_seconds,
        from_address=settings.email_from_address,
        from_name=settings.email_from_name,
    )