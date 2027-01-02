"""Email verification links. The token is signed, so nothing extra is stored in the database."""
import hashlib
import hmac
import html
import logging
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.repositories import user_repository
from app.services import email_provider

logger = logging.getLogger(__name__)

LINK_HOURS = 24


class InvalidVerificationTokenError(Exception):
    """The link is malformed, expired, or no longer matches the account."""


def _key() -> bytes:
    # Its own key: a verification link can never be used as a login token, or the reverse.
    secret = get_settings().secret_key.get_secret_value().encode()
    return hmac.new(secret, b"email-verification", hashlib.sha256).digest()


def create_token(user_id: int, email: str) -> str:
    expires = datetime.now(UTC) + timedelta(hours=LINK_HOURS)
    return jwt.encode({"sub": str(user_id), "email": email, "exp": expires}, _key(), algorithm="HS256")


def verify(db: Session, token: str) -> None:
    try:
        claims = jwt.decode(token, _key(), algorithms=["HS256"], options={"require": ["sub", "email", "exp"]})
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise InvalidVerificationTokenError from None

    user = user_repository.get_by_id(db, user_id)
    if user is None or not user.is_active or user.email != claims["email"]:
        raise InvalidVerificationTokenError
    user.email_verified = True  # opening the link twice is harmless
    db.commit()


def send_verification(user_id: int) -> None:
    """Runs after the response, with its own session. Never raises on a send failure."""
    settings = get_settings()
    if not settings.email_enabled:
        return
    with SessionLocal() as db:
        user = user_repository.get_by_id(db, user_id)
        if user is None or not user.is_active or user.email_verified:
            return
        url = f"{settings.frontend_base_url.rstrip('/')}/verify-email?token={create_token(user.id, user.email)}"
        message = email_provider.OutgoingEmail(
            to_address=user.email,
            to_name=user.full_name,
            subject="Verify your Eventora email",
            text_body=(
                f"Hello {user.full_name},\n\nVerify your email address:\n{url}\n\n"
                f"This link expires in {LINK_HOURS} hours. If you did not sign up, ignore this email."
            ),
            html_body=(
                f"<p>Hello {html.escape(user.full_name)},</p>"
                f'<p><a href="{html.escape(url, quote=True)}">Verify your email address</a></p>'
                f"<p>This link expires in {LINK_HOURS} hours. If you did not sign up, ignore this email.</p>"
            ),
        )
    try:
        email_provider.get_email_provider().send(message)
    except email_provider.EmailError as exc:
        logger.warning("Verification email for user %s not sent (%s)", user_id, exc)