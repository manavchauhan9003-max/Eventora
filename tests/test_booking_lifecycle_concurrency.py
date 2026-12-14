import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, text

from app.database.session import SessionLocal
from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.ticket_type import TicketType
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service, event_service
from app.services.booking_status import InvalidBookingTransitionError

ATTEMPTS = range(5)  # race tests are probabilistic: repeat them


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def run_two(first, second):
    barrier = threading.Barrier(2)

    def wrapped(fn):
        barrier.wait(timeout=15)
        return fn()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(wrapped, first), pool.submit(wrapped, second)]
        return [f.result(timeout=60) for f in futures]


@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_expiry_and_cancel_racing_release_the_hold_exactly_once(attempt, make_event, make_ticket_type, make_user) -> None:
    customer = make_user("buyer@example.com")
    ticket_type = make_ticket_type(make_event(status=EventStatus.PUBLISHED), quantity_total=5)
    with SessionLocal() as db:
        booking = booking_service.create_booking(
            db, customer, BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket_type.id, quantity=3)])
        )
        booking_id = booking.id
        db.execute(text("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": booking_id})
        db.commit()

    def sweep() -> int:
        with SessionLocal() as db:
            return booking_service.expire_stale_bookings(db)

    def cancel() -> str:
        with SessionLocal() as db:
            try:
                booking_service.cancel_booking(db, customer, booking_id)
                return "cancelled"
            except InvalidBookingTransitionError:
                return "too_late"

    swept, outcome = run_two(sweep, cancel)

    assert swept + (outcome == "cancelled") == 1  # exactly one of them won
    assert state(ticket_type.id) == (0, 0)  # released once: a double release would go negative and fail the CHECK
    with SessionLocal() as db:
        assert db.get(Booking, booking_id).status in {BookingStatus.EXPIRED, BookingStatus.CANCELLED}


@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_a_booking_racing_an_event_cancel_never_strands_tickets(attempt, make_user, make_event, make_ticket_type) -> None:
    organizer = make_user(f"org{attempt}@example.com", role="organizer")
    customer = make_user(f"buyer{attempt}@example.com")
    event = make_event(organizer=organizer, status=EventStatus.PUBLISHED)
    ticket_type = make_ticket_type(event, quantity_total=5)

    def buy() -> str:
        with SessionLocal() as db:
            try:
                booking_service.create_booking(
                    db, customer, BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket_type.id, quantity=2)])
                )
                return "booked"
            except booking_service.BookingError:
                return "rejected"

    def cancel_event() -> str:
        with SessionLocal() as db:
            event_service.cancel_event(db, organizer, event.id)
            return "cancelled"

    run_two(buy, cancel_event)

    with SessionLocal() as db:
        assert db.get(Event, event.id).status == EventStatus.CANCELLED
        live = db.scalar(
            select(func.count()).select_from(Booking).where(
                Booking.event_id == event.id, Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED])
            )
        )
    assert live == 0  # no live booking may outlive its cancelled event
    assert state(ticket_type.id) == (0, 0)