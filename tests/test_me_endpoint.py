from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import create_access_token

settings = get_settings()


def forge(key: str | None = None, **overrides) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": "1",
        "role": "customer",
        "type": "access",
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(overrides)
    return jwt.encode(claims, key or settings.secret_key.get_secret_value(), algorithm="HS256")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_me_without_token_returns_401(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_with_wrong_auth_scheme_returns_401(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc123"})

    assert response.status_code == 401


def test_me_with_malformed_token_returns_401(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers=bearer("not.a.jwt"))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


def test_me_with_expired_token_returns_401(client: TestClient) -> None:
    token = create_access_token(1, "customer", expires_delta=timedelta(seconds=-1))

    response = client.get("/api/v1/auth/me", headers=bearer(token))

    assert response.status_code == 401
    assert response.json() == {"detail": "Token expired"}


def test_me_with_token_signed_by_another_key_returns_401(client: TestClient) -> None:
    token = forge(key="a-different-key-" + "x" * 32, role="admin")

    response = client.get("/api/v1/auth/me", headers=bearer(token))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


def test_me_with_non_numeric_subject_returns_401(client: TestClient) -> None:
    # Correctly signed, but sub is not a user ID: rejected before any DB lookup.
    response = client.get("/api/v1/auth/me", headers=bearer(forge(sub="abc")))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}