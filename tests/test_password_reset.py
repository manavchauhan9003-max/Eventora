
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.services import auth_service


API = "/api/v1/auth"
PASSWORD = "Sup3rSecret9"
NEW_PASSWORD = "N3wSup3rSecret9"


class FakeEmailProvider:
    def __init__(self):
        self.messages = []

    def send(self, email):
        self.messages.append(email)


def test_forgot_password_and_successful_reset(
    client: TestClient,
    monkeypatch,
):
    provider = FakeEmailProvider()

    # Create an account and an existing refresh session.
    assert client.post(
        f"{API}/register",
        json={
            "full_name": "Asha Patel",
            "email": "asha@example.com",
            "password": PASSWORD,
        },
    ).status_code == 201

    login = client.post(
        f"{API}/login",
        data={"username": "asha@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200
    old_refresh_token = login.json()["refresh_token"]
    monkeypatch.setattr(
        auth_service,
        "get_settings",
        lambda: SimpleNamespace(
            email_enabled=True,
            frontend_base_url="http://localhost:5173",
        ),
    )
    monkeypatch.setattr(
        auth_service.email_provider,
        "get_email_provider",
        lambda: provider,
    )

    # Request password reset.
    response = client.post(
        f"{API}/forgot-password",
        json={"email": "asha@example.com"},
    )

    assert response.status_code == 200
    assert len(provider.messages) == 1

    # Extract the token from the fake email.
    reset_link = next(
        line
        for line in provider.messages[0].text_body.splitlines()
        if "/reset-password?" in line
    )
    token = parse_qs(urlparse(reset_link).query)["token"][0]

    # Reset the password.
    response = client.post(
        f"{API}/reset-password",
        json={"token": token, "password": NEW_PASSWORD},
    )

    assert response.status_code == 200

    monkeypatch.undo()

    # The previous refresh session must no longer work.
    assert client.post(
        f"{API}/refresh",
        json={"refresh_token": old_refresh_token},
    ).status_code == 401

    # The new password must work.
    assert client.post(
        f"{API}/login",
        data={"username": "asha@example.com", "password": NEW_PASSWORD},
    ).status_code == 200

    # The same reset token cannot be reused.
    response = client.post(
        f"{API}/reset-password",
        json={"token": token, "password": PASSWORD},
    )
    assert response.status_code == 400


def test_forgot_password_unknown_email_returns_generic_response(
    client: TestClient,
):
    response = client.post(
        f"{API}/forgot-password",
        json={"email": "unknown@example.com"},
    )

    assert response.status_code == 200
    assert "If an account exists" in response.json()["message"]


def test_reset_password_invalid_token_returns_400(
    client: TestClient,
):
    response = client.post(
        f"{API}/reset-password",
        json={
            "token": "invalid-token",
            "password": NEW_PASSWORD,
        },
    )

    assert response.status_code == 400



def test_expired_reset_token_is_rejected(client: TestClient, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.database.session import SessionLocal
    from app.models.password_reset_token import PasswordResetToken

    from app.core.security import hash_password_reset_token

    raw_token = "expired-test-token"

    register_response = client.post(
        f"{API}/register",
        json={
            "full_name": "Expired User",
            "email": "expired@example.com",
            "password": PASSWORD,
        },
    )
    assert register_response.status_code == 201

    with SessionLocal() as db:
        from app.repositories.user_repository import get_by_email

        user = get_by_email(db, "expired@example.com")
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_password_reset_token(raw_token),
                expires_at=datetime.now(UTC) - timedelta(minutes=1),
            )
        )
        db.commit()

    response = client.post(
        f"{API}/reset-password",
        json={"token": raw_token, "password": NEW_PASSWORD},
    )
    assert response.status_code == 400


def test_smtp_failure_invalidates_reset_token(client: TestClient, monkeypatch):
    from types import SimpleNamespace

    from app.database.session import SessionLocal
    from app.models.password_reset_token import PasswordResetToken

    class FailingEmailProvider:
        def send(self, email):
            from app.services.email_provider import TemporaryEmailError
            raise TemporaryEmailError("SMTP unavailable")

    monkeypatch.setattr(
        auth_service,
        "get_settings",
        lambda: SimpleNamespace(
            email_enabled=True,
            frontend_base_url="http://localhost:5173",
        ),
    )
    monkeypatch.setattr(
        auth_service.email_provider,
        "get_email_provider",
        lambda: FailingEmailProvider(),
    )

    assert client.post(
        f"{API}/register",
        json={
            "full_name": "SMTP User",
            "email": "smtp@example.com",
            "password": PASSWORD,
        },
    ).status_code == 201

    response = client.post(
        f"{API}/forgot-password",
        json={"email": "smtp@example.com"},
    )
    assert response.status_code == 200

    with SessionLocal() as db:
        from app.repositories.user_repository import get_by_email

        user = get_by_email(db, "smtp@example.com")
        tokens = (
            db.query(PasswordResetToken)
            .filter(PasswordResetToken.user_id == user.id)
            .all()
        )
        assert len(tokens) == 1
        assert tokens[0].used_at is not None


def test_google_only_user_can_set_password_via_reset(client: TestClient, monkeypatch):
    from types import SimpleNamespace

    from app.database.session import SessionLocal
    from app.models.user import User

    provider = FakeEmailProvider()

    monkeypatch.setattr(
        auth_service,
        "get_settings",
        lambda: SimpleNamespace(
            email_enabled=True,
            frontend_base_url="http://localhost:5173",
        ),
    )
    monkeypatch.setattr(
        auth_service.email_provider,
        "get_email_provider",
        lambda: provider,
    )

    with SessionLocal() as db:
        user = User(
            full_name="Google User",
            email="google@example.com",
            hashed_password=None,
            role="customer",
            is_active=True,
        )
        db.add(user)
        db.commit()

    response = client.post(
        f"{API}/forgot-password",
        json={"email": "google@example.com"},
    )
    assert response.status_code == 200
    assert len(provider.messages) == 1

    reset_link = next(
        line
        for line in provider.messages[0].text_body.splitlines()
        if "/reset-password?" in line
    )
    token = parse_qs(urlparse(reset_link).query)["token"][0]

    response = client.post(
        f"{API}/reset-password",
        json={"token": token, "password": NEW_PASSWORD},
    )
    assert response.status_code == 200

    monkeypatch.undo()

    login = client.post(
        f"{API}/login",
        data={"username": "google@example.com", "password": NEW_PASSWORD},
    )
    assert login.status_code == 200
