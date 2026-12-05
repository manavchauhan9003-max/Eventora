from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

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