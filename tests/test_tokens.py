from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.security import (
    TokenError,
    TokenExpiredError,
    create_access_token,
    decode_access_token,
)

settings = get_settings()
SECRET = settings.secret_key.get_secret_value()


def forge(remove: tuple[str, ...] = (), key: str = SECRET, **overrides) -> str:
    """Build a token by hand so tests can produce deliberately bad ones."""
    now = datetime.now(UTC)
    claims = {
        "sub": "42",
        "role": "customer",
        "type": "access",
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(overrides)
    for name in remove:
        claims.pop(name)
    return jwt.encode(claims, key, algorithm="HS256")


def test_round_trip_contains_expected_claims() -> None:
    claims = decode_access_token(create_access_token(user_id=42, role="customer"))

    assert claims["sub"] == "42"
    assert claims["role"] == "customer"
    assert claims["type"] == "access"
    assert claims["iss"] == settings.jwt_issuer
    assert claims["exp"] - claims["iat"] == settings.access_token_expire_minutes * 60


def test_payload_is_readable_without_the_key_and_holds_no_secrets() -> None:
    token = create_access_token(user_id=42, role="customer")

    # A JWT is signed, not encrypted: anyone can read this.
    payload = jwt.decode(token, options={"verify_signature": False})

    assert set(payload) == {"sub", "role", "type", "iss", "iat", "exp"}


def test_expired_token_is_rejected() -> None:
    token = create_access_token(42, "customer", expires_delta=timedelta(seconds=-1))

    with pytest.raises(TokenExpiredError):
        decode_access_token(token)


def test_tampered_payload_is_rejected() -> None:
    header, payload, signature = create_access_token(42, "customer").split(".")
    tampered = ".".join([header, payload[:-3] + "AAA", signature])

    with pytest.raises(TokenError):
        decode_access_token(tampered)


def test_token_signed_with_another_key_is_rejected() -> None:
    # An attacker "promoting" themselves but without the real key.
    token = forge(key="a-different-key-" + "x" * 32, role="admin")

    with pytest.raises(TokenError):
        decode_access_token(token)


def test_alg_none_token_is_rejected() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "1",
            "role": "admin",
            "type": "access",
            "iss": settings.jwt_issuer,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        "",
        algorithm="none",
    )

    with pytest.raises(TokenError):
        decode_access_token(token)


def test_wrong_token_type_is_rejected() -> None:
    with pytest.raises(TokenError):
        decode_access_token(forge(type="refresh"))


def test_token_without_expiry_is_rejected() -> None:
    with pytest.raises(TokenError):
        decode_access_token(forge(remove=("exp",)))


def test_wrong_issuer_is_rejected() -> None:
    with pytest.raises(TokenError):
        decode_access_token(forge(iss="someone-else"))