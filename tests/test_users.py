from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.config import get_settings
from app.core.security import create_access_token
from app.database.session import SessionLocal
from app.models.user import User, UserRole

ME = "/api/v1/auth/me"
settings = get_settings()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_me_returns_the_profile_for_a_valid_token(client: TestClient, login, make_user) -> None:
    user = make_user("asha@example.com")
    token = login("asha@example.com").json()["access_token"]

    response = client.get(ME, headers=bearer(token))

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user.id
    assert body["email"] == "asha@example.com"
    assert set(body) == {
        "id",
        "full_name",
        "email",
        "role",
        "is_active",
        "created_at",
        "has_password",
        "email_verified",
    }
    assert body["has_password"] is True

def test_me_reports_no_password_for_oauth_only_user(
    client: TestClient, make_user
) -> None:
    user = make_user("google@example.com")

    with SessionLocal() as db:
        db_user = db.get(User, user.id)
        assert db_user is not None
        db_user.hashed_password = None
        db.commit()

    token = create_access_token(user.id, "customer")
    response = client.get(ME, headers=bearer(token))

    assert response.status_code == 200
    assert response.json()["has_password"] is False

def test_me_without_a_token_returns_401(client: TestClient) -> None:
    response = client.get(ME)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_with_an_expired_token_returns_401(client: TestClient, make_user) -> None:
    user = make_user()
    token = create_access_token(user.id, "customer", expires_delta=timedelta(seconds=-1))

    response = client.get(ME, headers=bearer(token))

    assert response.status_code == 401
    assert response.json() == {"detail": "Token expired"}


def test_me_with_a_token_signed_by_another_key_returns_401(client: TestClient, make_user) -> None:
    user = make_user()
    now = datetime.now(UTC)
    forged = jwt.encode(
        {
            "sub": str(user.id), "role": "admin", "type": "access",
            "iss": settings.jwt_issuer, "iat": now, "exp": now + timedelta(minutes=5),
        },
        "some-other-key-" + "x" * 32,
        algorithm="HS256",
    )

    response = client.get(ME, headers=bearer(forged))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


def test_a_refresh_token_is_not_accepted_as_an_access_token(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    refresh_token = login("asha@example.com").json()["refresh_token"]

    assert client.get(ME, headers=bearer(refresh_token)).status_code == 401


def test_me_for_a_deleted_user_returns_401(client: TestClient, login, make_user) -> None:
    user = make_user("asha@example.com")
    token = login("asha@example.com").json()["access_token"]
    with SessionLocal() as db:
        db.execute(delete(User).where(User.id == user.id))
        db.commit()

    response = client.get(ME, headers=bearer(token))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


def test_deactivation_takes_effect_immediately_and_is_reversible(
    client: TestClient, login, make_user, update_user
) -> None:
    user = make_user("asha@example.com")
    token = login("asha@example.com").json()["access_token"]

    update_user(user.id, is_active=False)
    disabled = client.get(ME, headers=bearer(token))
    update_user(user.id, is_active=True)
    restored = client.get(ME, headers=bearer(token))

    assert disabled.status_code == 403
    assert disabled.json() == {"detail": "Account is disabled"}
    assert restored.status_code == 200  # the SAME token: JWTs carry no revocation state


def test_me_reports_the_database_role_not_the_token_claim(
    client: TestClient, login, make_user, update_user
) -> None:
    user = make_user("asha@example.com")
    token = login("asha@example.com").json()["access_token"]
    assert jwt.decode(token, options={"verify_signature": False})["role"] == "customer"

    update_user(user.id, role=UserRole.ORGANIZER)

    assert client.get(ME, headers=bearer(token)).json()["role"] == "organizer"