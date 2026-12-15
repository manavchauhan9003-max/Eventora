import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.services import booking_service

API = "/api/v1"


def audit() -> list[dict]:
    with SessionLocal() as db:
        return booking_service.find_inventory_discrepancies(db)


def book(client: TestClient, account, *items) -> dict:
    payload = {"items": [{"ticket_type_id": tt.id, "quantity": qty} for tt, qty in items]}
    response = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert response.status_code == 201, response.text
    return response.json()


def sql(statement: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(statement), params)
        db.commit()


@pytest.fixture
def world(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return event, make_ticket_type(event, name="A", quantity_total=20), make_ticket_type(event, name="B", quantity_total=20)


def test_an_empty_system_is_consistent(client: TestClient) -> None:
    assert audit() == []


def test_a_busy_lifecycle_leaves_the_counters_exactly_right(
    client: TestClient, org, customer, other_customer, world
) -> None:
    event, a, b = world

    to_cancel = book(client, customer, (a, 3))
    to_confirm = book(client, other_customer, (a, 2), (b, 4))
    to_expire = book(client, customer, (b, 1))
    still_pending = book(client, other_customer, (a, 1), (b, 2))
    assert audit() == []  # after creates

    client.post(f"{API}/bookings/{to_cancel['id']}/cancel", headers=customer.headers)
    with SessionLocal() as db:
        booking_service.confirm_booking(db, to_confirm["id"])
    assert audit() == []  # after cancel and confirm

    sql("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id", id=to_expire["id"])
    with SessionLocal() as db:
        assert booking_service.expire_stale_bookings(db) == 1
    assert audit() == []  # after expiry

    client.post(f"{API}/bookings/{to_confirm['id']}/cancel", headers=other_customer.headers)  # a paid booking
    assert audit() == []  # after cancelling a confirmed booking

    client.post(f"{API}/events/{event.id}/cancel", headers=org.headers)  # releases what is left
    assert audit() == []
    assert client.get(f"{API}/bookings/{still_pending['id']}", headers=other_customer.headers).json()["status"] == "cancelled"


def test_the_audit_detects_a_corrupted_counter(client: TestClient, customer, world) -> None:
    _, a, _ = world
    book(client, customer, (a, 2))
    assert audit() == []

    # Still inside quantity_total, so the CHECK constraint is silent. Only the audit sees it.
    sql("UPDATE ticket_types SET quantity_reserved = quantity_reserved + 1 WHERE id = :id", id=a.id)

    problems = audit()
    assert [p["id"] for p in problems] == [a.id]
    assert problems[0]["quantity_reserved"] == 3
    assert problems[0]["pending_quantity"] == 2


def test_the_audit_detects_a_corrupted_sold_counter(client: TestClient, customer, world) -> None:
    _, a, _ = world
    book(client, customer, (a, 2))

    sql("UPDATE ticket_types SET quantity_reserved = 0, quantity_sold = 2 WHERE id = :id", id=a.id)  # looks paid

    assert [p["id"] for p in audit()] == [a.id]