import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.database.session import SessionLocal
from app.models.booking import Booking, BookingItem, BookingStatus
from app.models.event import EventStatus
from app.models.ticket_type import TicketType
from app.models.user import UserRole
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service

THREADS = 10  # must stay below the pool limit (5 + 10 overflow)


@pytest.fixture
def buyers(make_user):
    return [make_user(f"buyer{i}@example.com", role=UserRole.CUSTOMER) for i in range(THREADS)]


def attempt(customer, wanted: list[tuple[int, int]], barrier: threading.Barrier) -> str:
    payload = BookingCreate(
        items=[BookingItemCreate(ticket_type_id=tid, quantity=qty) for tid, qty in wanted]
    )
    barrier.wait(timeout=15)  # every thread is released at the same instant
    with SessionLocal() as db:  # each thread gets its own session and transaction
        try:
            booking_service.create_booking(db, customer, payload)
        except booking_service.InsufficientInventoryError:
            return "sold_out"
    return "booked"


def run_concurrently(customers, wanted_for) -> Counter:
    barrier = threading.Barrier(len(customers))
    with ThreadPoolExecutor(max_workers=len(customers)) as pool:
        futures = [pool.submit(attempt, c, wanted_for(i), barrier) for i, c in enumerate(customers)]
        # result() re-raises any exception from a thread, so a deadlock or crash fails the test
        return Counter(f.result(timeout=60) for f in futures)


def ticket_state(ticket_type_id: int) -> tuple[int, int, int]:
    """(reserved, sold, quantity held by pending bookings): reserved must equal the third."""
    with SessionLocal() as db:
        ticket_type = db.get(TicketType, ticket_type_id)
        pending = db.scalar(
            select(func.coalesce(func.sum(BookingItem.quantity), 0))
            .select_from(BookingItem)
            .join(Booking, Booking.id == BookingItem.booking_id)
            .where(BookingItem.ticket_type_id == ticket_type_id, Booking.status == BookingStatus.PENDING)
        )
        return ticket_type.quantity_reserved, ticket_type.quantity_sold, int(pending)


def test_the_last_tickets_are_never_oversold(buyers, make_event, make_ticket_type) -> None:
    ticket_type = make_ticket_type(make_event(status=EventStatus.PUBLISHED), quantity_total=3)

    result = run_concurrently(buyers, lambda i: [(ticket_type.id, 1)])

    assert result == {"booked": 3, "sold_out": 7}
    assert ticket_state(ticket_type.id) == (3, 0, 3)


def test_larger_orders_race_correctly(buyers, make_event, make_ticket_type) -> None:
    ticket_type = make_ticket_type(make_event(status=EventStatus.PUBLISHED), quantity_total=7)

    result = run_concurrently(buyers, lambda i: [(ticket_type.id, 2)])  # 3 orders fit, 1 ticket left over

    assert result == {"booked": 3, "sold_out": 7}
    assert ticket_state(ticket_type.id) == (6, 0, 6)


def test_opposite_ticket_orders_do_not_deadlock(buyers, make_event, make_ticket_type) -> None:
    event = make_event(status=EventStatus.PUBLISHED)
    a = make_ticket_type(event, name="A", quantity_total=50)
    b = make_ticket_type(event, name="B", quantity_total=50)

    def wanted(i: int) -> list[tuple[int, int]]:
        pair = [(a.id, 1), (b.id, 1)]
        return pair if i % 2 == 0 else pair[::-1]  # half ask A,B and half ask B,A

    result = run_concurrently(buyers, wanted)

    assert result == {"booked": THREADS}
    assert ticket_state(a.id) == (THREADS, 0, THREADS)
    assert ticket_state(b.id) == (THREADS, 0, THREADS)