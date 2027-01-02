import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.ticket_type import TicketType
from app.services import booking_service
from app.services.booking_status import InvalidBookingTransitionError

API = "/api/v1"
PUBLISHED = EventStatus.PUBLISHED


def book(client: TestClient, account, ticket_type, quantity: int) -> dict:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    response = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert response.status_code == 201, response.text
    return response.json()


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def age(booking_id: int) -> None:
    """Pretend the hold ran out a minute ago."""
    with SessionLocal() as db:
        db.execute(text("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": booking_id})
        db.commit()


def run(fn, *args):
    with SessionLocal() as db:
        return fn(db, *args)


def fetch(client: TestClient, account, booking_id: int) -> dict:
    return client.get(f"{API}/bookings/{booking_id}", headers=account.headers).json()


@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=PUBLISHED)


@pytest.fixture
def ticket(event, make_ticket_type):
    return make_ticket_type(event, name="General", price_paise=10_000, quantity_total=4)


# ------------------------------------------------------------------- cancel
def test_cancelling_a_pending_booking_releases_the_tickets(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 3)
    assert state(ticket.id) == (3, 0)

    response = client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["cancelled_at"] is not None
    assert state(ticket.id) == (0, 0)


def test_released_tickets_can_be_booked_again(client: TestClient, customer, other_customer, ticket) -> None:
    booking = book(client, customer, ticket, 4)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert book(client, other_customer, ticket, 4)["status"] == "pending"


def test_cancelling_twice_returns_409_and_releases_once(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 2)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    response = client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert response.status_code == 409
    assert state(ticket.id) == (0, 0)  # not negative: the second call changed nothing


def test_cancelling_a_confirmed_booking_returns_sold_tickets(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 2)
    run(booking_service.confirm_booking, booking["id"])
    assert state(ticket.id) == (0, 2)

    response = client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert response.status_code == 200
    assert state(ticket.id) == (0, 0)


def test_a_cancelled_booking_can_still_be_read(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 1)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert fetch(client, customer, booking["id"])["status"] == "cancelled"


def test_another_customer_cannot_cancel(client: TestClient, customer, other_customer, ticket) -> None:
    booking = book(client, customer, ticket, 2)

    response = client.post(f"{API}/bookings/{booking['id']}/cancel", headers=other_customer.headers)

    assert response.status_code == 404
    assert fetch(client, customer, booking["id"])["status"] == "pending"
    assert state(ticket.id) == (2, 0)


def test_cancel_needs_the_customer_role(client: TestClient, customer, org, admin, ticket) -> None:
    booking = book(client, customer, ticket, 1)
    path = f"{API}/bookings/{booking['id']}/cancel"

    assert client.post(path).status_code == 401
    assert client.post(path, headers=org.headers).status_code == 403
    assert client.post(path, headers=admin.headers).status_code == 403


def test_cancelling_an_unknown_booking_returns_404(client: TestClient, customer) -> None:
    assert client.post(f"{API}/bookings/9999/cancel", headers=customer.headers).status_code == 404


def test_there_is_no_public_confirm_endpoint(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 1)

    response = client.post(f"{API}/bookings/{booking['id']}/confirm", headers=customer.headers)

    assert response.status_code in {404, 405}
    assert fetch(client, customer, booking["id"])["status"] == "pending"


# ------------------------------------------------------------------ confirm
def test_confirm_moves_tickets_from_reserved_to_sold(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 3)

    run(booking_service.confirm_booking, booking["id"])

    assert state(ticket.id) == (0, 3)
    stored = fetch(client, customer, booking["id"])
    assert stored["status"] == "confirmed"
    assert stored["confirmed_at"] is not None


def test_confirming_twice_is_refused_and_counts_once(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 3)
    run(booking_service.confirm_booking, booking["id"])

    with pytest.raises(InvalidBookingTransitionError):
        run(booking_service.confirm_booking, booking["id"])

    assert state(ticket.id) == (0, 3)


def test_a_cancelled_booking_cannot_be_confirmed(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 1)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    with pytest.raises(InvalidBookingTransitionError):
        run(booking_service.confirm_booking, booking["id"])


def test_confirming_after_the_hold_ran_out_expires_the_booking(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 2)
    age(booking["id"])

    with pytest.raises(booking_service.HoldExpiredError):
        run(booking_service.confirm_booking, booking["id"])

    assert fetch(client, customer, booking["id"])["status"] == "expired"
    assert state(ticket.id) == (0, 0)


def test_confirming_an_unknown_booking_raises(client: TestClient) -> None:
    with pytest.raises(booking_service.BookingNotFoundError):
        run(booking_service.confirm_booking, 9999)


# ------------------------------------------------------------------- expiry
def test_the_sweeper_expires_only_overdue_pending_holds(client: TestClient, customer, other_customer, ticket) -> None:
    overdue = book(client, customer, ticket, 2)
    fresh = book(client, other_customer, ticket, 1)
    age(overdue["id"])

    released = run(booking_service.expire_stale_bookings)

    assert released == 1
    expired = fetch(client, customer, overdue["id"])
    assert expired["status"] == "expired"
    assert expired["expired_at"] is not None
    assert fetch(client, other_customer, fresh["id"])["status"] == "pending"
    assert state(ticket.id) == (1, 0)


def test_the_sweeper_is_idempotent(client: TestClient, customer, ticket) -> None:
    booking = book(client, customer, ticket, 2)
    age(booking["id"])

    assert run(booking_service.expire_stale_bookings) == 1
    assert run(booking_service.expire_stale_bookings) == 0
    assert state(ticket.id) == (0, 0)


def test_the_sweeper_never_touches_confirmed_or_cancelled_bookings(client: TestClient, customer, other_customer, ticket) -> None:
    confirmed = book(client, customer, ticket, 1)
    cancelled = book(client, other_customer, ticket, 1)
    run(booking_service.confirm_booking, confirmed["id"])
    client.post(f"{API}/bookings/{cancelled['id']}/cancel", headers=other_customer.headers)
    age(confirmed["id"])
    age(cancelled["id"])

    assert run(booking_service.expire_stale_bookings) == 0
    assert fetch(client, customer, confirmed["id"])["status"] == "confirmed"
    assert fetch(client, other_customer, cancelled["id"])["status"] == "cancelled"
    assert state(ticket.id) == (0, 1)


def test_the_sweeper_handles_more_holds_than_one_batch(client: TestClient, customer, event, make_ticket_type,monkeypatch) -> None:
    monkeypatch.setattr("app.services.booking_service.MAX_PENDING_BOOKINGS_PER_EVENT", 100)
    ticket_type = make_ticket_type(event, quantity_total=20)
    booking_ids = [book(client, customer, ticket_type, 1)["id"] for _ in range(5)]
    for booking_id in booking_ids:
        age(booking_id)  # only now do they all become overdue, so lazy expiry cannot have touched them

    released = run(lambda db: booking_service.expire_holds(db, booking_service._now(), batch_size=2))

    assert released == 5
    assert state(ticket_type.id) == (0, 0)


def test_an_unexpired_hold_still_blocks_other_customers(client: TestClient, customer, other_customer, ticket) -> None:
    book(client, customer, ticket, 4)

    response = client.post(
        f"{API}/bookings", json={"items": [{"ticket_type_id": ticket.id, "quantity": 1}]}, headers=other_customer.headers
    )

    assert response.status_code == 409


def test_lazy_expiry_frees_dead_holds_when_someone_books(client: TestClient, customer, other_customer, ticket) -> None:
    dead = book(client, customer, ticket, 4)  # sells the type out
    age(dead["id"])

    new = client.post(
        f"{API}/bookings", json={"items": [{"ticket_type_id": ticket.id, "quantity": 4}]}, headers=other_customer.headers
    )

    assert new.status_code == 201  # no sweeper ran: the booking request freed the dead hold itself
    assert fetch(client, customer, dead["id"])["status"] == "expired"
    assert state(ticket.id) == (4, 0)


def test_lazy_expiry_only_looks_at_the_requested_ticket_types(client: TestClient, customer, other_customer, event, make_ticket_type) -> None:
    a = make_ticket_type(event, name="A", quantity_total=5)
    b = make_ticket_type(event, name="B", quantity_total=5)
    dead_on_b = book(client, customer, b, 2)
    age(dead_on_b["id"])

    book(client, other_customer, a, 1)  # touches only ticket type A

    assert fetch(client, customer, dead_on_b["id"])["status"] == "pending"  # left for the sweeper


# --------------------------------------------------------- event cancellation
def test_cancelling_an_event_cancels_its_bookings_and_frees_inventory(client: TestClient, org, customer, other_customer, event, ticket) -> None:
    pending = book(client, customer, ticket, 2)
    paid = book(client, other_customer, ticket, 1)
    run(booking_service.confirm_booking, paid["id"])
    assert state(ticket.id) == (2, 1)

    response = client.post(f"{API}/events/{event.id}/cancel", headers=org.headers)

    assert response.status_code == 200
    assert fetch(client, customer, pending["id"])["status"] == "cancelled"
    assert fetch(client, other_customer, paid["id"])["status"] == "cancelled"
    assert state(ticket.id) == (0, 0)


def test_an_admin_cancelling_an_event_does_the_same(client: TestClient, admin, customer, ticket) -> None:
    booking = book(client, customer, ticket, 2)

    assert client.post(f"{API}/events/{ticket.event_id}/cancel", headers=admin.headers).status_code == 200

    assert fetch(client, customer, booking["id"])["status"] == "cancelled"
    assert state(ticket.id) == (0, 0)


def test_a_cancelled_event_cannot_be_booked(client: TestClient, org, customer, event, ticket) -> None:
    client.post(f"{API}/events/{event.id}/cancel", headers=org.headers)

    response = client.post(
        f"{API}/bookings", json={"items": [{"ticket_type_id": ticket.id, "quantity": 1}]}, headers=customer.headers
    )

    assert response.status_code == 409


def test_already_finished_bookings_are_left_alone_by_an_event_cancel(client: TestClient, org, customer, other_customer, event, ticket) -> None:
    cancelled = book(client, customer, ticket, 1)
    client.post(f"{API}/bookings/{cancelled['id']}/cancel", headers=customer.headers)
    expired = book(client, other_customer, ticket, 1)
    age(expired["id"])
    run(booking_service.expire_stale_bookings)

    client.post(f"{API}/events/{event.id}/cancel", headers=org.headers)

    assert fetch(client, other_customer, expired["id"])["status"] == "expired"
    assert state(ticket.id) == (0, 0)  # nothing released twice