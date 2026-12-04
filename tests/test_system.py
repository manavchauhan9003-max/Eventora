from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.database.session import SessionLocal, engine, get_db
from app.main import app


def test_root_returns_welcome_payload(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Eventora API"
    assert body["docs_url"] == "/docs"


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_unknown_route_returns_404(client: TestClient) -> None:
    response = client.get("/does-not-exist")

    assert response.status_code == 404


def test_database_connection_works() -> None:
    """Integration: the engine can really talk to PostgreSQL."""
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1")).scalar_one()

    assert result == 1


def test_session_dependency_runs_a_query() -> None:
    """Integration: a session from the factory can execute a query."""
    with SessionLocal() as db:
        assert db.execute(text("SELECT current_database()")).scalar_one() is not None


def test_readiness_ok_when_database_is_up(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "up"}


def test_readiness_returns_503_when_database_is_down(client: TestClient) -> None:
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("simulated outage"))

    def broken_get_db() -> Generator[BrokenSession, None, None]:
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_get_db

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    # The client must never see internal error details.
    assert "simulated outage" not in response.text