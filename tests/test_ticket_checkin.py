import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.database.session import SessionLocal
from app.models.booking import BookingStatus
from app.models.event import EventStatus
from app.models.ticket import ScanResult, Ticket, TicketScanLog, TicketStatus
from app.repositories import ticket_repository
from app.schemas.ticket import TicketScanRead
from app.services import checkin_service, ticket_qr
from app.utils.reference import generate_ticket_code

API = "/api/v1"
NOW = datetime.now(UTC)
UNKNOWN_TOKEN = "EVT1." + "A" * 43  # well-formed, but no ticket has it


# ------------------------------------------------------------------ helpers
def validate(client: TestClient, account, token: str, **extra):
    return client.post(
        f"{API}/tickets/validate", json={"qr_token": token, **extra}, headers=account.headers if account else {}
    )


def check_in(client: TestClient, account, token: str, **extra):
    return client.post(
        f"{API}/tickets/check-in", json={"qr_token": token, **extra}, headers=account.headers if account else {}
    )


def code_of(response) -> str:
    return response.json()["detail"]["code"]


def fresh(ticket_id: int) -> Ticket:
    with SessionLocal() as db:
        return db.get(Ticket, ticket_id)


def logs() -> list[TicketScanLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(TicketScanLog).order_by(TicketScanLog.id)))


@pytest.fixture
def build(make_event, make_ticket_type, make_booking, make_ticket):
    """Create one ticket and the real QR token that opens it."""

    def _build(organizer, buyer, event=None, event_status=EventStatus.PUBLISHED, event_args=None, **ticket_overrides):
        event = event or make_event(organizer=organizer.user, status=event_status, **(event_args or {}))
        ticket_type = make_ticket_type(event, name="General")
        booking = make_booking(customer=buyer.user, items=[(ticket_type, 1)], status=BookingStatus.CONFIRMED)
        code = generate_ticket_code()
        token = ticket_qr.derive_qr_token(code)
        ticket = make_ticket(booking, token=token, ticket_code=code, **ticket_overrides)
        return SimpleNamespace(ticket=ticket, token=token, event=event, booking=booking)

    return _build


@pytest.fixture
def scene(build, org, customer):
    return build(org, customer)


# ============================================================== validate
def test_a_valid_ticket_validates_and_is_not_used_up(client, org, scene) -> None:
    first = validate(client, org, scene.token)
    second = validate(client, org, scene.token)  # validating twice is harmless

    assert first.status_code == 200 and second.status_code == 200
    body = first.json()
    assert body["result"] == "valid" and body["status"] == "valid"
    assert body["ticket_code"] == scene.ticket.ticket_code
    assert body["event_id"] == scene.event.id and body["ticket_type_name"] == "General"
    assert fresh(scene.ticket.id).status == TicketStatus.VALID
    assert logs() == []  # validating is read-only


def test_the_response_shows_gate_staff_nothing_private(client, org, customer, scene) -> None:
    response = validate(client, org, scene.token)

    assert set(response.json()) == set(TicketScanRead.model_fields)
    assert customer.user.email not in response.text
    assert scene.token not in response.text and scene.ticket.qr_token_hash not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_a_scanner_newline_around_the_token_is_tolerated(client, org, scene) -> None:
    assert validate(client, org, f"{scene.token}\r\n").status_code == 200


def test_an_unknown_token_is_invalid(client, org) -> None:
    response = validate(client, org, UNKNOWN_TOKEN)

    assert response.status_code == 404 and code_of(response) == "invalid"


@pytest.mark.parametrize("garbage", ["garbage", "TKT-ABCDEFGHJK", "EVT1.short", "https://x.test/" + "A" * 48])
def test_a_malformed_token_is_invalid(client, org, garbage) -> None:
    response = validate(client, org, garbage)

    assert response.status_code == 404 and code_of(response) == "invalid"


def test_a_cancelled_ticket_is_rejected(client, org, customer, build) -> None:
    item = build(org, customer, status=TicketStatus.CANCELLED, cancelled_at=NOW)

    response = validate(client, org, item.token)

    assert response.status_code == 409 and code_of(response) == "cancelled"


def test_a_valid_ticket_of_a_cancelled_event_is_rejected(client, org, customer, build) -> None:
    item = build(org, customer, event_status=EventStatus.CANCELLED)

    assert code_of(validate(client, org, item.token)) == "cancelled"


def test_an_expired_ticket_is_rejected(client, org, customer, build) -> None:
    past = {"start_datetime": NOW - timedelta(days=2), "end_datetime": NOW - timedelta(days=1)}
    item = build(org, customer, event_args=past)

    response = validate(client, org, item.token)

    assert response.status_code == 409 and code_of(response) == "expired"
    assert fresh(item.ticket.id).status == TicketStatus.VALID  # expiry is derived, never written


def test_a_used_ticket_is_rejected(client, org, scene) -> None:
    check_in(client, org, scene.token)

    response = validate(client, org, scene.token)

    assert response.status_code == 409 and code_of(response) == "already_checked_in"


def test_another_organizers_ticket_is_unauthorized(client, other_org, scene) -> None:
    response = validate(client, other_org, scene.token)

    assert response.status_code == 403 and code_of(response) == "unauthorized"


def test_a_matching_event_id_is_accepted(client, org, scene) -> None:
    assert validate(client, org, scene.token, event_id=scene.event.id).status_code == 200


def test_a_ticket_for_a_different_event_is_a_mismatch(client, org, make_event, scene) -> None:
    other_event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)

    response = validate(client, org, scene.token, event_id=other_event.id)

    assert response.status_code == 422 and code_of(response) == "event_mismatch"


def test_unauthorized_wins_over_mismatch_so_nothing_leaks(client, other_org, make_event, scene) -> None:
    own_event = make_event(organizer=other_org.user, status=EventStatus.PUBLISHED)

    response = validate(client, other_org, scene.token, event_id=own_event.id)

    assert response.status_code == 403 and code_of(response) == "unauthorized"


def test_an_admin_may_validate_any_ticket(client, admin, scene) -> None:
    assert validate(client, admin, scene.token).status_code == 200


def test_a_customer_cannot_validate(client, customer, scene) -> None:
    response = validate(client, customer, scene.token)

    assert response.status_code == 403 and response.json()["detail"] == "Insufficient permissions"


def test_anonymous_callers_cannot_validate(client, scene) -> None:
    assert validate(client, None, scene.token).status_code == 401


@pytest.mark.parametrize(
    "body",
    [{}, {"qr_token": ""}, {"qr_token": "x" * 201}, {"qr_token": UNKNOWN_TOKEN, "event_id": 0},
     {"qr_token": UNKNOWN_TOKEN, "extra": 1}, {"qr_token": 123}],
)
def test_bad_request_bodies_are_rejected(client, org, body) -> None:
    response = client.post(f"{API}/tickets/validate", json=body, headers=org.headers)

    assert response.status_code == 422
    assert UNKNOWN_TOKEN not in response.text  # validation errors never echo the input


# ============================================================== check-in
def test_a_valid_ticket_can_be_checked_in(client, org, scene) -> None:
    response = check_in(client, org, scene.token)

    assert response.status_code == 200
    body = response.json()
    assert body["result"] == "checked_in" and body["status"] == "checked_in" and body["checked_in_at"]
    stored = fresh(scene.ticket.id)
    assert stored.status == TicketStatus.CHECKED_IN
    assert stored.checked_in_at is not None and stored.checked_in_by_id == org.user.id
    (log,) = logs()
    assert (log.ticket_id, log.event_id, log.scanned_by_id, log.result) == (
        scene.ticket.id, scene.event.id, org.user.id, ScanResult.CHECKED_IN,
    )


def test_the_second_check_in_is_rejected_and_audited(client, org, scene) -> None:
    check_in(client, org, scene.token)
    first_time = fresh(scene.ticket.id).checked_in_at

    again = check_in(client, org, scene.token)

    assert again.status_code == 409 and code_of(again) == "already_checked_in"
    assert fresh(scene.ticket.id).checked_in_at == first_time  # the first scan stands untouched
    assert [log.result for log in logs()] == [ScanResult.CHECKED_IN, ScanResult.ALREADY_CHECKED_IN]


def test_a_cancelled_ticket_cannot_be_checked_in(client, org, customer, build) -> None:
    item = build(org, customer, status=TicketStatus.CANCELLED, cancelled_at=NOW)

    response = check_in(client, org, item.token)

    assert response.status_code == 409 and code_of(response) == "cancelled"
    assert fresh(item.ticket.id).status == TicketStatus.CANCELLED
    assert [log.result for log in logs()] == [ScanResult.CANCELLED]


def test_an_expired_ticket_cannot_be_checked_in(client, org, customer, build) -> None:
    past = {"start_datetime": NOW - timedelta(days=2), "end_datetime": NOW - timedelta(days=1)}
    item = build(org, customer, event_args=past)

    response = check_in(client, org, item.token)

    assert response.status_code == 409 and code_of(response) == "expired"
    assert fresh(item.ticket.id).status == TicketStatus.VALID and fresh(item.ticket.id).checked_in_at is None
    assert [log.result for log in logs()] == [ScanResult.EXPIRED]


def test_an_unknown_token_is_audited_without_a_ticket(client, org) -> None:
    response = check_in(client, org, UNKNOWN_TOKEN)

    assert response.status_code == 404 and code_of(response) == "invalid"
    (log,) = logs()
    assert (log.ticket_id, log.event_id, log.scanned_by_id, log.result) == (None, None, org.user.id, ScanResult.INVALID)


def test_garbage_is_rejected_without_filling_the_audit_log(client, org) -> None:
    assert check_in(client, org, "garbage").status_code == 404

    assert logs() == []


def test_another_organizer_cannot_check_in_the_ticket(client, other_org, scene) -> None:
    response = check_in(client, other_org, scene.token)

    assert response.status_code == 403 and code_of(response) == "unauthorized"
    assert fresh(scene.ticket.id).status == TicketStatus.VALID
    (log,) = logs()
    assert (log.ticket_id, log.scanned_by_id, log.result) == (scene.ticket.id, other_org.user.id, ScanResult.UNAUTHORIZED)


def test_a_customer_cannot_check_in_even_their_own_ticket(client, customer, scene) -> None:
    response = check_in(client, customer, scene.token)

    assert response.status_code == 403
    assert fresh(scene.ticket.id).status == TicketStatus.VALID and logs() == []


def test_anonymous_callers_cannot_check_in(client, scene) -> None:
    assert check_in(client, None, scene.token).status_code == 401
    assert fresh(scene.ticket.id).status == TicketStatus.VALID


def test_an_event_mismatch_is_rejected_and_changes_nothing(client, org, make_event, scene) -> None:
    other_event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)

    response = check_in(client, org, scene.token, event_id=other_event.id)

    assert response.status_code == 422 and code_of(response) == "event_mismatch"
    assert fresh(scene.ticket.id).status == TicketStatus.VALID
    assert [log.result for log in logs()] == [ScanResult.EVENT_MISMATCH]


def test_an_admin_can_check_in_and_is_recorded_as_the_scanner(client, admin, scene) -> None:
    assert check_in(client, admin, scene.token).status_code == 200

    assert fresh(scene.ticket.id).checked_in_by_id == admin.user.id


def test_each_ticket_of_a_booking_is_checked_in_separately(client, org, customer, make_event, make_ticket_type,
                                                          make_booking, make_ticket) -> None:
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    booking = make_booking(customer=customer.user, items=[(make_ticket_type(event), 2)], status=BookingStatus.CONFIRMED)
    tokens = []
    for sequence_no in (1, 2):
        code = generate_ticket_code()
        tokens.append(ticket_qr.derive_qr_token(code))
        make_ticket(booking, token=tokens[-1], ticket_code=code, sequence_no=sequence_no)

    assert check_in(client, org, tokens[0]).status_code == 200

    assert validate(client, org, tokens[1]).status_code == 200  # the other seat is still valid
    assert check_in(client, org, tokens[0]).status_code == 409


# ======================================================== failure handling
def test_a_database_error_during_check_in_changes_nothing_and_a_retry_works(scene, org, monkeypatch) -> None:
    original = ticket_repository.add_scan_log

    def broken(*args, **kwargs):
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(ticket_repository, "add_scan_log", broken)
    with SessionLocal() as db:
        with pytest.raises(SQLAlchemyError):
            checkin_service.check_in(db, org.user, scene.token)

    stored = fresh(scene.ticket.id)  # rolled back: no half-finished check-in
    assert stored.status == TicketStatus.VALID and stored.checked_in_at is None and stored.checked_in_by_id is None
    assert logs() == []

    monkeypatch.setattr(ticket_repository, "add_scan_log", original)  # the database "recovers"
    with SessionLocal() as db:
        checkin_service.check_in(db, org.user, scene.token)
    assert fresh(scene.ticket.id).status == TicketStatus.CHECKED_IN


def test_a_failing_audit_write_never_hides_the_real_rejection(scene, org, monkeypatch) -> None:
    with SessionLocal() as db:
        checkin_service.check_in(db, org.user, scene.token)

    def broken(*args, **kwargs):
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(ticket_repository, "add_scan_log", broken)
    with SessionLocal() as db:
        with pytest.raises(checkin_service.ScanRejectedError) as exc_info:
            checkin_service.check_in(db, org.user, scene.token)

    assert exc_info.value.result == ScanResult.ALREADY_CHECKED_IN


# ============================================================= concurrency
@pytest.mark.parametrize("attempt", range(3))
def test_simultaneous_scans_admit_the_ticket_exactly_once(attempt, scene, org, admin) -> None:
    scanners = [org.user, admin.user, org.user, admin.user, org.user]
    barrier = threading.Barrier(len(scanners))

    def scan(staff) -> str:
        barrier.wait(timeout=15)  # everyone fires at the same moment
        with SessionLocal() as db:
            try:
                checkin_service.check_in(db, staff, scene.token)
                return "checked_in"
            except checkin_service.ScanRejectedError as exc:
                return exc.result.value

    with ThreadPoolExecutor(max_workers=len(scanners)) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(scan, s) for s in scanners])

    assert outcomes == {"checked_in": 1, "already_checked_in": 4}
    assert fresh(scene.ticket.id).status == TicketStatus.CHECKED_IN
    # One success record, and every refused attempt is on file too.
    assert Counter(log.result.value for log in logs()) == {"checked_in": 1, "already_checked_in": 4}