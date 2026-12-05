from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

import hashlib
import secrets

from app.core.config import get_settings

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
ACCESS_TOKEN_TYPE = "access"

# Tiny denylist; extend later or replace with a breached-password check.
_COMMON_PASSWORDS = frozenset(
    {
        "password1",
        "password123",
        "12345678",
        "123456789",
        "1234567890",
        "qwerty123",
        "iloveyou1",
        "admin123",
        "welcome1",
        "letmein123",
    }
)

# recommended() = Argon2id with the library's default parameters.
_password_hash = PasswordHash.recommended()


# ---------------------------------------------------------------- passwords
class WeakPasswordError(ValueError):
    """Raised when a password does not meet the policy."""


def validate_password_strength(password: str) -> None:
    """Raise WeakPasswordError if the password violates the policy."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long"
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise WeakPasswordError(
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters long"
        )
    if not any(ch.isalpha() for ch in password):
        raise WeakPasswordError("Password must contain at least one letter")
    if not any(ch.isdigit() for ch in password):
        raise WeakPasswordError("Password must contain at least one digit")
    if password.lower() in _COMMON_PASSWORDS:
        raise WeakPasswordError("Password is too common")


def hash_password(password: str) -> str:
    """Return a salted Argon2id hash string (safe to store)."""
    return _password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Return True if the password matches the stored hash."""
    try:
        return _password_hash.verify(plain_password, hashed_password)
    except UnknownHashError:
        # Corrupt or non-Argon2 value in the DB: treat as "does not match".
        return False


# ------------------------------------------------------------------- tokens
class TokenError(Exception):
    """The token is invalid for any reason (bad signature, malformed, wrong type...)."""


class TokenExpiredError(TokenError):
    """The token was valid but has expired."""


def create_access_token(
    user_id: int,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token. `expires_delta` exists mainly for tests."""
    settings = get_settings()
    now = datetime.now(UTC)
    lifetime = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload = {
        "sub": str(user_id),  # JWT spec: subject is a string
        "role": str(role),
        "type": ACCESS_TOKEN_TYPE,
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + lifetime,
    }
    return jwt.encode(
        payload,
        settings.secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Verify signature, expiry, issuer, required claims and token type."""
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],  # pinned, never read from the token
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:  # must come before the base class
        raise TokenExpiredError from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError from exc

    if claims.get("type") != ACCESS_TOKEN_TYPE:
        raise TokenError
    return claims

# ----------------------------------------------------------- refresh tokens
def generate_refresh_token() -> tuple[str, str]:
    """Return (raw_token, token_hash). Only the hash is ever stored."""
    raw_token = secrets.token_urlsafe(48)  # 48 random bytes = 384 bits
    return raw_token, hash_refresh_token(raw_token)


def hash_refresh_token(raw_token: str) -> str:
    """SHA-256 hex digest. Fast hashing is fine: the input has 384 bits of entropy."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

