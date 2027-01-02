import uuid
from datetime import UTC, datetime, timedelta
import html
import urllib.parse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    MAX_PASSWORD_LENGTH,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
    generate_password_reset_token,
    hash_password_reset_token,
)
from app.models.refresh_session import RefreshSession
from app.models.user import User, UserRole
from app.repositories import refresh_session_repository, user_repository,password_reset_repository
from app.schemas.auth import RegisterRequest, TokenResponse
from app.utils.email import normalize_email
from app.services import notification_service
from app.models.password_reset_token import PasswordResetToken
from app.services import email_provider
from app.services.email_provider import OutgoingEmail

# Verified against when the email is unknown, so both failure paths cost the same time.
_DUMMY_HASH = hash_password("dummy-password-for-timing-only-1")


class EmailAlreadyRegisteredError(Exception):
    """Raised when registering an email that already has an account."""


class InvalidCredentialsError(Exception):
    """Unknown email or wrong password (deliberately indistinguishable)."""


class InactiveUserError(Exception):
    """Correct credentials, but the account is disabled."""


class InvalidRefreshTokenError(Exception):
    """Unknown, expired, revoked or reused refresh token (deliberately indistinguishable)."""

class PasswordAlreadySetError(Exception):
    """Raised when a user already has a password."""

class InvalidPasswordResetTokenError(Exception):
    """Unknown, expired or already-used password reset token."""


def register_user(db: Session, data: RegisterRequest) -> User:
    if user_repository.get_by_email(db, data.email) is not None:
        raise EmailAlreadyRegisteredError

    user = User(
        full_name=data.full_name,
        email=data.email,  # already normalized by the schema
        hashed_password=hash_password(data.password),
        role=UserRole.CUSTOMER,  # never taken from the request
    )

    try:
        user_repository.add(db, user)
        notification_service.notify_welcome(db, user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Lost a race with a concurrent registration of the same email?
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_users_email":
            raise EmailAlreadyRegisteredError from None
        raise

    return user


def _issue_tokens(db: Session, user: User, family_id: uuid.UUID) -> TokenResponse:
    """Create an access token and a new refresh session. The caller commits."""
    settings = get_settings()
    raw_refresh, refresh_hash = generate_refresh_token()
    refresh_session_repository.add(
        db,
        RefreshSession(
            user_id=user.id,
            family_id=family_id,
            token_hash=refresh_hash,
            expires_at=datetime.now(UTC)
            + timedelta(days=settings.refresh_token_expire_days),
        ),
    )
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=raw_refresh,
        expires_in=settings.access_token_expire_minutes * 60,
    )


def issue_tokens_for_user(db: Session, user: User) -> TokenResponse:
    """Issue an access token and a new refresh session family. The caller commits."""
    return _issue_tokens(db, user, family_id=uuid.uuid4())


def login_user(db: Session, email: str, password: str) -> TokenResponse:
    # Refuse absurdly long input before spending any Argon2 time on it.
    if len(password) > MAX_PASSWORD_LENGTH:
        raise InvalidCredentialsError

    user = user_repository.get_by_email(db, normalize_email(email))

    if user is None or user.hashed_password is None:
        verify_password(password, _DUMMY_HASH)  # equalize timing; result ignored
        raise InvalidCredentialsError

    if not verify_password(password, user.hashed_password):
        raise InvalidCredentialsError

    if not user.is_active:
        raise InactiveUserError

    tokens = _issue_tokens(db, user, family_id=uuid.uuid4())  # new family per login
    db.commit()
    return tokens


def refresh_tokens(db: Session, raw_token: str) -> TokenResponse:
    """Rotate a refresh token: revoke the old one, issue a new pair."""
    now = datetime.now(UTC)
    session = refresh_session_repository.get_by_hash_for_update(
        db, hash_refresh_token(raw_token)
    )

    if session is None:
        raise InvalidRefreshTokenError

    if session.revoked_at is not None:
        # An already-used token came back: possible theft. Kill the whole family.
        refresh_session_repository.revoke_family(db, session.family_id, now)
        db.commit()
        raise InvalidRefreshTokenError

    if session.expires_at <= now:
        raise InvalidRefreshTokenError

    user = user_repository.get_by_id(db, session.user_id)
    if user is None or not user.is_active:
        refresh_session_repository.revoke_family(db, session.family_id, now)
        db.commit()
        raise InvalidRefreshTokenError

    session.revoked_at = now  # rotate: the presented token can never be used again
    tokens = _issue_tokens(db, user, family_id=session.family_id)
    db.commit()
    return tokens


def logout(db: Session, raw_token: str) -> None:
    """Revoke a refresh token. Idempotent: unknown or already-revoked tokens are ignored."""
    session = refresh_session_repository.get_by_hash_for_update(
        db, hash_refresh_token(raw_token)
    )
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()

def set_password(db: Session, user_id: int, password: str) -> None:
    """Set an initial password for an account that does not have one."""
    hashed_password = hash_password(password)

    updated = user_repository.set_password_if_unset(
        db,
        user_id,
        hashed_password,
    )

    if not updated:
        db.rollback()
        raise PasswordAlreadySetError

    db.commit()

def request_password_reset(db: Session, email: str) -> None:
    """Request a reset email without revealing whether an account exists."""
    settings = get_settings()

    if not settings.email_enabled:
        return

    user = user_repository.get_by_email(db, normalize_email(email))

    if user is None or not user.is_active:
        return

    now = datetime.now(UTC)
    raw_token, token_hash = generate_password_reset_token()

    password_reset_repository.invalidate_active_for_user(
        db, user.id, now
    )

    password_reset_repository.add(
        db,
        PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=now + timedelta(minutes=30),
        ),
    )
    db.commit()

    reset_url = (
        f"{settings.frontend_base_url.rstrip('/')}/reset-password?"
        f"{urllib.parse.urlencode({'token': raw_token})}"
    )

    safe_name = html.escape(user.full_name)
    safe_url = html.escape(reset_url, quote=True)

    message = OutgoingEmail(
        to_address=user.email,
        to_name=user.full_name,
        subject="Reset your Eventora password",
        text_body=(
            f"Hello {user.full_name},\n\n"
            f"Use this link to reset your Eventora password:\n{reset_url}\n\n"
            "This link expires in 30 minutes and can only be used once.\n"
            "If you did not request this, you can ignore this email."
        ),
        html_body=(
            f"<p>Hello {safe_name},</p>"
            "<p>We received a request to reset your Eventora password.</p>"
            f'<p><a href="{safe_url}">Reset your password</a></p>'
            "<p>This link expires in 30 minutes and can only be used once.</p>"
            "<p>If you did not request this, you can ignore this email.</p>"
        ),
    )

    try:
        provider = email_provider.get_email_provider()
        provider.send(message)
    except email_provider.EmailError:
        password_reset_repository.invalidate_active_for_user(
            db, user.id, datetime.now(UTC)
        )
        db.commit()


def reset_password(
    db: Session,
    raw_token: str,
    password: str,
) -> None:
    """Reset a password using a valid, unused, unexpired token."""
    now = datetime.now(UTC)

    token = password_reset_repository.get_by_hash_for_update(
        db,
        hash_password_reset_token(raw_token),
    )

    if token is None or token.used_at is not None or token.expires_at <= now:
        db.rollback()
        raise InvalidPasswordResetTokenError

    user = user_repository.get_by_id(db, token.user_id)

    if user is None or not user.is_active:
        db.rollback()
        raise InvalidPasswordResetTokenError

    user.hashed_password = hash_password(password)
    user.email_verified = True  # the reset link reached this inbox
    password_reset_repository.mark_used(token, now)

    password_reset_repository.invalidate_active_for_user(
        db, user.id, now
    )

    refresh_session_repository.revoke_all_for_user(
        db, user.id, now
    )

    db.commit()