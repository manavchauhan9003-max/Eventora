from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core.security import decode_access_token, hash_refresh_token,create_access_token
from app.database.session import SessionLocal
from app.models.refresh_session import RefreshSession
from app.models.user import User

API = "/api/v1/auth"
PASSWORD = "Sup3rSecret9"


# ------------------------------------------------------------------ helpers
def register(client: TestClient, email: str = "asha@example.com", password: str = PASSWORD, **extra):
    payload = {"full_name": "Asha Patel", "email": email, "password": password, **extra}
    return client.post(f"{API}/register", json=payload)


def refresh(client: TestClient, token: str):
    return client.post(f"{API}/refresh", json={"refresh_token": token})


def logout(client: TestClient, token: str):
    return client.post(f"{API}/logout", json={"refresh_token": token})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}

def set_password(client: TestClient, token: str, password: str, **extra):
    return client.post(
        f"{API}/set-password",
        headers=bearer(token),
        json={"password": password, **extra},
    )


def count_users() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(User))


def refresh_rows() -> list[RefreshSession]:
    with SessionLocal() as db:
        return list(db.scalars(select(RefreshSession).order_by(RefreshSession.id)))


# ------------------------------------------------------------- registration
def test_register_creates_customer_without_leaking_secrets(client: TestClient) -> None:
    response = register(client)

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "asha@example.com"
    assert body["role"] == "customer"
    assert body["is_active"] is True
    # Exact key set: no password, no hash, nothing unexpected.
    assert set(body) == {"id", "full_name", "email", "role", "is_active", "created_at"}


def test_register_normalizes_email(client: TestClient) -> None:
    response = register(client, email="  Asha.Patel@Example.COM ")

    assert response.status_code == 201
    assert response.json()["email"] == "asha.patel@example.com"


@pytest.mark.parametrize("role", ["admin", "organizer"])
def test_register_rejects_a_role_field(client: TestClient, role: str) -> None:
    response = register(client, role=role)

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"
    assert count_users() == 0


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    assert register(client).status_code == 201

    response = register(client)

    assert response.status_code == 409
    assert response.json() == {"detail": "Email already registered"}
    assert count_users() == 1


def test_register_duplicate_email_is_case_insensitive(client: TestClient) -> None:
    register(client, email="asha@example.com")

    assert register(client, email="ASHA@EXAMPLE.COM").status_code == 409
    assert count_users() == 1


@pytest.mark.parametrize("email", ["not-an-email", "user@@example.com", "@example.com"])
def test_register_invalid_email_returns_422(client: TestClient, email: str) -> None:
    response = register(client, email=email)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "email"]


@pytest.mark.parametrize(
    "password",
    ["short1", "nodigitshere", "12345678", "Password123", "a1" * 65],
)
def test_register_weak_password_returns_422_without_echoing_it(
    client: TestClient, password: str
) -> None:
    response = register(client, password=password)

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "password"]
    assert "input" not in error
    assert password not in response.text
    assert count_users() == 0


def test_register_missing_fields_returns_422(client: TestClient) -> None:
    response = client.post(f"{API}/register", json={})

    assert response.status_code == 422
    assert {e["loc"][-1] for e in response.json()["detail"]} == {"full_name", "email", "password"}


def test_register_stores_an_argon2_hash_not_the_password(client: TestClient) -> None:
    register(client)

    with SessionLocal() as db:
        user = db.scalar(select(User))

    assert user.hashed_password.startswith("$argon2id$")
    assert PASSWORD not in user.hashed_password


# -------------------------------------------------------------------- login
def test_login_returns_tokens(login, make_user) -> None:
    user = make_user("asha@example.com")

    response = login("asha@example.com")

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 15 * 60  # default; update if you changed the setting
    assert response.headers["cache-control"] == "no-store"
    claims = decode_access_token(body["access_token"])
    assert claims["sub"] == str(user.id)
    assert claims["role"] == "customer"


def test_login_normalizes_email(login, make_user) -> None:
    make_user("asha@example.com")

    assert login("  ASHA@Example.COM ").status_code == 200


def test_login_wrong_password_and_unknown_email_look_identical(login, make_user) -> None:
    make_user("asha@example.com")

    wrong_password = login("asha@example.com", "WrongPass99")
    unknown_email = login("nobody@example.com")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Incorrect email or password"}
    assert wrong_password.headers["www-authenticate"] == "Bearer"


def test_login_inactive_user_gets_403_only_with_the_right_password(login, make_user) -> None:
    make_user("asha@example.com", is_active=False)

    assert login("asha@example.com").status_code == 403
    assert login("asha@example.com", "WrongPass99").status_code == 401


def test_login_rejects_json_body(client: TestClient, make_user) -> None:
    make_user("asha@example.com")

    response = client.post(f"{API}/login", json={"username": "asha@example.com", "password": PASSWORD})

    assert response.status_code == 422


def test_login_rejects_overlong_password_without_hashing(login, make_user) -> None:
    make_user("asha@example.com")

    assert login("asha@example.com", "a1" * 100).status_code == 401


def test_login_stores_only_a_hash_of_the_refresh_token(login, make_user) -> None:
    make_user("asha@example.com")

    raw = login("asha@example.com").json()["refresh_token"]

    (row,) = refresh_rows()
    assert row.token_hash == hash_refresh_token(raw)
    assert row.token_hash != raw
    assert row.revoked_at is None
    assert row.expires_at > datetime.now(UTC) + timedelta(days=6)


# ------------------------------------------------------------------ refresh
def test_refresh_rotates_the_token(client: TestClient, login, make_user) -> None:
    user = make_user("asha@example.com")
    first = login("asha@example.com").json()

    response = refresh(client, first["refresh_token"])

    assert response.status_code == 200
    second = response.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert decode_access_token(second["access_token"])["sub"] == str(user.id)

    rows = refresh_rows()
    assert len(rows) == 2
    assert sum(row.revoked_at is not None for row in rows) == 1
    assert len({row.family_id for row in rows}) == 1  # same family

    assert refresh(client, second["refresh_token"]).status_code == 200  # the new one works


def test_reusing_a_rotated_token_revokes_the_whole_family(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    first = login("asha@example.com").json()
    second = refresh(client, first["refresh_token"]).json()

    replay = refresh(client, first["refresh_token"])  # an already-used token comes back

    assert replay.status_code == 401
    assert replay.json() == {"detail": "Invalid refresh token"}
    assert refresh(client, second["refresh_token"]).status_code == 401  # family is dead
    assert all(row.revoked_at is not None for row in refresh_rows())


def test_reuse_in_one_family_does_not_affect_another_login(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    laptop = login("asha@example.com").json()
    phone = login("asha@example.com").json()
    refresh(client, laptop["refresh_token"])

    assert refresh(client, laptop["refresh_token"]).status_code == 401  # replay on the laptop family

    assert refresh(client, phone["refresh_token"]).status_code == 200  # phone unaffected


def test_refresh_with_unknown_token_returns_401(client: TestClient) -> None:
    response = refresh(client, "garbage")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid refresh token"}


def test_refresh_with_expired_token_returns_401(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    token = login("asha@example.com").json()["refresh_token"]
    with SessionLocal() as db:
        db.execute(update(RefreshSession).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        db.commit()

    assert refresh(client, token).status_code == 401


def test_refresh_for_deactivated_user_returns_401_and_revokes(
    client: TestClient, login, make_user, update_user
) -> None:
    user = make_user("asha@example.com")
    token = login("asha@example.com").json()["refresh_token"]
    update_user(user.id, is_active=False)

    assert refresh(client, token).status_code == 401
    assert all(row.revoked_at is not None for row in refresh_rows())


def test_an_access_token_is_not_accepted_as_a_refresh_token(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    tokens = login("asha@example.com").json()

    response = refresh(client, tokens["access_token"])

    # Rejected either by the schema (422, too long) or the service (401, unknown hash).
    assert response.status_code in {401, 422}
    assert "access_token" not in response.json()
    assert len(refresh_rows()) == 1  # no new session was created


@pytest.mark.parametrize(
    "body",
    [{}, {"refresh_token": "x", "role": "admin"}, {"refresh_token": "x" * 500}],
)
def test_refresh_validates_the_request_body(client: TestClient, body: dict) -> None:
    response = client.post(f"{API}/refresh", json=body)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])

# ------------------------------------------------------------- set password

def test_oauth_user_can_set_initial_password(client: TestClient, make_user, login) -> None:
    user = make_user("google@example.com")

    with SessionLocal() as db:
        db_user = db.get(User, user.id)
        db_user.hashed_password = None
        db.commit()

    from app.core.security import create_access_token
    access_token = create_access_token(user.id, "customer")

    response = set_password(client, access_token, PASSWORD)

    assert response.status_code == 200
    assert response.json() == {"message": "Password set successfully"}

    with SessionLocal() as db:
        updated_user = db.get(User, user.id)
        assert updated_user.hashed_password.startswith("$argon2id$")
        assert PASSWORD not in updated_user.hashed_password

    assert login("google@example.com").status_code == 200


def test_set_password_rejects_existing_password(
    client: TestClient, make_user, login
) -> None:
    make_user("asha@example.com")
    token = login("asha@example.com").json()["access_token"]

    response = set_password(client, token, "NewPassword99")

    assert response.status_code == 409
    assert response.json() == {"detail": "Password already set"}
    assert login("asha@example.com").status_code == 200
    assert login("asha@example.com", "NewPassword99").status_code == 401


def test_set_password_requires_authentication(client: TestClient) -> None:
    response = client.post(
        f"{API}/set-password",
        json={"password": PASSWORD},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "password",
    ["short1", "nodigitshere", "12345678", "Password123"],
)
def test_set_password_rejects_weak_password(
    client: TestClient, make_user, password: str
) -> None:
    user = make_user("google@example.com")

    with SessionLocal() as db:
        db_user = db.get(User, user.id)
        db_user.hashed_password = None
        db.commit()

    from app.core.security import create_access_token
    token = create_access_token(user.id, "customer")

    response = set_password(client, token, password)

    assert response.status_code == 422

    with SessionLocal() as db:
        assert db.get(User, user.id).hashed_password is None


def test_set_password_rejects_extra_fields(
    client: TestClient, make_user
) -> None:
    user = make_user("google@example.com")

    with SessionLocal() as db:
        db_user = db.get(User, user.id)
        db_user.hashed_password = None
        db.commit()

    from app.core.security import create_access_token
    token = create_access_token(user.id, "customer")

    response = set_password(
        client,
        token,
        PASSWORD,
        role="admin",
    )

    assert response.status_code == 422


# ------------------------------------------------------------------- logout
def test_logout_revokes_the_refresh_token(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    token = login("asha@example.com").json()["refresh_token"]

    response = logout(client, token)

    assert response.status_code == 204
    assert response.content == b""
    assert refresh(client, token).status_code == 401


def test_logout_is_idempotent_and_ignores_unknown_tokens(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    token = login("asha@example.com").json()["refresh_token"]

    assert logout(client, token).status_code == 204
    assert logout(client, token).status_code == 204
    assert logout(client, "never-issued").status_code == 204


def test_logout_only_ends_that_session(client: TestClient, login, make_user) -> None:
    make_user("asha@example.com")
    laptop = login("asha@example.com").json()
    phone = login("asha@example.com").json()

    logout(client, laptop["refresh_token"])

    assert refresh(client, phone["refresh_token"]).status_code == 200


def test_access_token_still_works_after_logout_until_it_expires(client: TestClient, login, make_user) -> None:
    """Documents a known limitation: stateless access tokens cannot be revoked."""
    make_user("asha@example.com")
    tokens = login("asha@example.com").json()
    logout(client, tokens["refresh_token"])

    response = client.get(f"{API}/me", headers=bearer(tokens["access_token"]))

    assert response.status_code == 200