import uuid
from datetime import UTC, datetime, timedelta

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
)
from app.models.refresh_session import RefreshSession
from app.models.user import User, UserRole
from app.repositories import refresh_session_repository, user_repository
from app.schemas.auth import RegisterRequest, TokenResponse
from app.utils.email import normalize_email
from app.services import notification_service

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