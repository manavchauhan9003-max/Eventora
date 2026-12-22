import json
import logging
import re
import sys
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import get_settings
from app.core.logging import SafeFormatter, scrub
from app.core.request_context import request_id_var
from app.main import app
from app.models.outbox import NotificationOutbox, OutboxStatus
from app.database.session import SessionLocal
from app.services import system_status_service
from app.tasks import cleanup_tasks, system_tasks

STATUS = "/api/v1/admin/system/status"
SECRET = "hunter2-very-secret-value"


@pytest.fixture(autouse=True)
def clean_heartbeat():
    def delete():
        client = system_status_service.get_redis()
        if client is not None:
            client.delete(system_status_service.HEARTBEAT_KEY)

    delete()
    yield
    delete()


def record(message="m", exc_info=None):
    made = logging.LogRecord("t", logging.ERROR, __file__, 1, message, (), exc_info)
    made.request_id = "req-1"
    return made


def test_every_response_has_a_request_id(client):
    first = client.get("/health").headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert client.get("/health").headers["X-Request-ID"] != first


def test_a_sensible_incoming_id_is_kept_and_a_hostile_one_is_replaced(client):
    kept = client.get("/health", headers={"X-Request-ID": "trace-abc-12345"})
    assert kept.headers["X-Request-ID"] == "trace-abc-12345"
    for bad in ["short", "has spaces in it!!", "x" * 200, "a" * 8 + "<script>"]:
        replaced = client.get("/health", headers={"X-Request-ID": bad})
        assert replaced.headers["X-Request-ID"] != bad


def test_access_log_uses_the_route_and_never_the_query_string(client, caplog):
    caplog.set_level(logging.INFO)
    response = client.get("/api/v1/events?search=" + SECRET)
    lines = [r for r in caplog.records if r.name == "app.request"]
    assert lines and lines[0].request_id == response.headers["X-Request-ID"]
    assert "GET /api/v1/events -> 200" in lines[0].getMessage()
    assert all(SECRET not in r.getMessage() for r in lines)  # (the test client logs its own URL)


def test_probes_are_not_logged_at_info(client, caplog):
    caplog.set_level(logging.INFO)
    client.get("/health")
    assert not [r for r in caplog.records if r.name == "app.request"]


def test_secrets_are_masked():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"
    text = scrub(f"Bearer {jwt} key rzp_test_AbC123 password={SECRET} fine")
    assert text == "Bearer *** key *** password=*** fine"
    assert jwt not in text and "AbC123" not in text and SECRET not in text


@pytest.mark.parametrize("as_json", [True, False])
def test_exception_messages_are_withheld_outside_development(as_json):
    try:
        raise ValueError(f"INSERT INTO users VALUES ('{SECRET}')")
    except ValueError:
        info = sys.exc_info()
    hidden = SafeFormatter(as_json=as_json, show_exception_text=False).format(record(exc_info=info))
    shown = SafeFormatter(as_json=as_json, show_exception_text=True).format(record(exc_info=info))
    assert "ValueError" in hidden and SECRET not in hidden and "test_observability" in hidden
    assert SECRET in shown


def test_json_lines_are_valid_and_carry_the_id():
    line = json.loads(SafeFormatter(as_json=True, show_exception_text=False).format(record("hi")))
    assert line["request_id"] == "req-1" and line["message"] == "hi" and line["level"] == "ERROR"


def test_an_unhandled_error_is_a_generic_500_with_the_request_id(client, caplog):
    def boom():
        raise RuntimeError(SECRET)

    app.add_api_route("/__boom", boom)
    try:
        response = client.get("/__boom")
    finally:
        app.router.routes.pop()

    assert response.status_code == 500
    body = response.json()
    assert body == {"detail": "Internal server error", "request_id": response.headers["X-Request-ID"]}
    assert response.headers["X-Content-Type-Options"] == "nosniff"  # still passes the other middleware
    assert any("Unhandled RuntimeError" in r.getMessage() for r in caplog.records)
    assert SECRET not in response.text


def test_task_logs_carry_the_task_id(caplog):
    caplog.set_level(logging.INFO)
    result = cleanup_tasks.complete_events.apply()
    logged = [r for r in caplog.records if "completed" in r.getMessage()]
    assert logged and logged[0].request_id == result.id
    assert request_id_var.get() == "-"  # released afterwards


def test_status_is_for_administrators_only(client, customer, org):
    assert client.get(STATUS).status_code == 401
    assert client.get(STATUS, headers=customer.headers).status_code == 403
    assert client.get(STATUS, headers=org.headers).status_code == 403


def test_status_reports_the_worker_and_the_outbox(client, admin, make_user):
    unknown = client.get(STATUS, headers=admin.headers).json()
    assert unknown["background_jobs"] == {"status": "unknown", "heartbeat_age_seconds": None}
    assert unknown["database"] == "up" and unknown["redis"] == "up"

    assert system_tasks.heartbeat.apply().get() is True
    assert client.get(STATUS, headers=admin.headers).json()["background_jobs"]["status"] == "ok"

    old = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    system_status_service.get_redis().set(system_status_service.HEARTBEAT_KEY, old)
    assert client.get(STATUS, headers=admin.headers).json()["background_jobs"]["status"] == "stale"

    user = make_user()
    with SessionLocal() as db:
        db.add_all([
            NotificationOutbox(email_type="welcome", dedupe_key="a", user_id=user.id, context={},
                               created_at=datetime.now(UTC) - timedelta(hours=1),
                               next_attempt_at=datetime.now(UTC) - timedelta(hours=1)),
            NotificationOutbox(email_type="welcome", dedupe_key="b", user_id=user.id, context={},
                               status=OutboxStatus.FAILED),
        ])
        db.commit()
    box = client.get(STATUS, headers=admin.headers).json()["email_outbox"]
    assert (box["pending"], box["overdue"], box["failed"]) == (1, 1, 1)
    assert box["oldest_pending_age_seconds"] >= 3600


def test_status_never_contains_configuration_secrets(client, admin):
    text = client.get(STATUS, headers=admin.headers).text
    settings = get_settings()
    for secret in (settings.postgres_password.get_secret_value(), settings.secret_key.get_secret_value()):
        assert secret not in text


def test_ids_in_paths_are_not_logged(client, caplog):
    caplog.set_level(logging.INFO)
    client.get("/api/v1/events/12345")
    assert [r.getMessage() for r in caplog.records if r.name == "app.request"][0].startswith(
        "GET /api/v1/events/{id} -> "
    )