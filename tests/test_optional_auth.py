from collections.abc import Generator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.dependencies.auth import OptionalUser

# Throwaway app: exercises the dependency over real HTTP without touching production routes.
probe = FastAPI()


@probe.get("/whoami")
def whoami(user: OptionalUser) -> dict[str, int | None]:
    return {"id": user.id if user else None}


@pytest.fixture
def probe_client(clean_db: None) -> Generator[TestClient, None, None]:
    with TestClient(probe) as client:
        yield client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_no_header_is_anonymous(probe_client: TestClient) -> None:
    response = probe_client.get("/whoami")

    assert response.status_code == 200
    assert response.json() == {"id": None}


def test_non_bearer_scheme_is_anonymous(probe_client: TestClient) -> None:
    response = probe_client.get("/whoami", headers={"Authorization": "Basic abc123"})

    assert response.json() == {"id": None}


def test_valid_token_returns_the_user(probe_client: TestClient, make_user) -> None:
    user = make_user("asha@example.com")
    token = create_access_token(user.id, user.role)

    response = probe_client.get("/whoami", headers=bearer(token))

    assert response.status_code == 200
    assert response.json() == {"id": user.id}


def test_expired_token_is_rejected_not_treated_as_anonymous(probe_client: TestClient, make_user) -> None:
    user = make_user("asha@example.com")
    token = create_access_token(user.id, user.role, expires_delta=timedelta(seconds=-1))

    response = probe_client.get("/whoami", headers=bearer(token))

    assert response.status_code == 401
    assert response.json() == {"detail": "Token expired"}


def test_garbage_token_is_rejected_not_treated_as_anonymous(probe_client: TestClient) -> None:
    response = probe_client.get("/whoami", headers=bearer("not.a.jwt"))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}


def test_inactive_user_is_rejected(probe_client: TestClient, make_user) -> None:
    user = make_user("asha@example.com", is_active=False)
    token = create_access_token(user.id, user.role)

    response = probe_client.get("/whoami", headers=bearer(token))

    assert response.status_code == 403
    assert response.json() == {"detail": "Account is disabled"}