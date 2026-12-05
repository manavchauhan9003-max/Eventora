from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    MAX_PASSWORD_LENGTH,
    create_access_token,
    hash_password,
    verify_password,
)
from app.models.user import User, UserRole
from app.repositories import user_repository
from app.schemas.auth import RegisterRequest, TokenResponse
from app.utils.email import normalize_email

# Verified against when the email is unknown, so both failure paths cost the same time.
_DUMMY_HASH = hash_password("dummy-password-for-timing-only-1")


class EmailAlreadyRegisteredError(Exception):
    """Raised when registering an email that already has an account."""


class InvalidCredentialsError(Exception):
    """Unknown email or wrong password (deliberately indistinguishable)."""


class InactiveUserError(Exception):
    """Correct credentials, but the account is disabled."""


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
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Lost a race with a concurrent registration of the same email?
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_users_email":
            raise EmailAlreadyRegisteredError from None
        raise

    return user


def login_user(db: Session, email: str, password: str) -> TokenResponse:
    # Refuse absurdly long input before spending any Argon2 time on it.
    if len(password) > MAX_PASSWORD_LENGTH:
        raise InvalidCredentialsError

    user = user_repository.get_by_email(db, normalize_email(email))

    if user is None:
        verify_password(password, _DUMMY_HASH)  # equalize timing; result ignored
        raise InvalidCredentialsError

    if not verify_password(password, user.hashed_password):
        raise InvalidCredentialsError

    if not user.is_active:
        raise InactiveUserError

    settings = get_settings()
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        expires_in=settings.access_token_expire_minutes * 60,
    )