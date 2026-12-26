from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
import unicodedata

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

import hashlib
import secrets

from app.core.config import get_settings

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
ACCESS_TOKEN_TYPE = "access"
COMMON_PASSWORDS_PATH = Path(__file__).resolve().parent / "common_passwords.txt"
_COMMON_PASSWORD_ERROR = "This password is too common. Choose a different password."
_TRAILING_WEAK_PUNCTUATION = "!@#$%^&*?."


def _normalize_for_denylist(password: str) -> str:
    """Normalize a password strictly for denylist lookup (never for hashing)."""
    return unicodedata.normalize("NFKC", password).strip().casefold()


@lru_cache(maxsize=1)
def load_common_passwords() -> frozenset[str]:
    """Load the locally maintained, normalized common-password denylist."""
    entries: set[str] = set()
    with COMMON_PASSWORDS_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            entries.add(_normalize_for_denylist(stripped))
    if not entries:
        raise RuntimeError("Common password denylist is empty")
    return frozenset(entries)


def _is_common_password(password: str) -> bool:
    denylist = load_common_passwords()
    normalized = _normalize_for_denylist(password)
    if normalized in denylist:
        return True
    trimmed_suffix = normalized.rstrip(_TRAILING_WEAK_PUNCTUATION)
    return (
        trimmed_suffix != normalized
        and len(trimmed_suffix) >= MIN_PASSWORD_LENGTH
        and trimmed_suffix in denylist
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
    if _is_common_password(password):
        raise WeakPasswordError(_COMMON_PASSWORD_ERROR)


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

def generate_password_reset_token() -> tuple[str, str]:
    """Return (raw_token, token_hash). Only the hash is stored."""
    raw_token = secrets.token_urlsafe(48)
    return raw_token, hash_password_reset_token(raw_token)


def hash_password_reset_token(raw_token: str) -> str:
    """SHA-256 hash of a high-entropy password reset token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()