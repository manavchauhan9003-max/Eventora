import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service, payment_service

THREADS = 5


@pytest.mark.parametrize("attempt", range(3))
def test_simultaneous_requests_create_exactly_one_order(attempt, make_user, make_event, make_ticket_type, fake_gateway) -> None:
    customer = make_user(f"buyer{attempt}@example.com")
    ticket = make_ticket_type(make_event(status=EventStatus.PUBLISHED), price_paise=20_000, quantity_total=5)
    with SessionLocal() as db:
        booking_id = booking_service.create_booking(
            db, customer, BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket.id, quantity=1)])
        ).id
    fake_gateway.delay = 0.5  # keeps the winner inside the Razorpay call while the others arrive
    barrier = threading.Barrier(THREADS)

    def go() -> str:
        barrier.wait(timeout=15)
        with SessionLocal() as db:
            try:
                result = payment_service.create_payment_order(db, fake_gateway, customer, booking_id)
            except payment_service.PaymentInProgressError:
                return "in_progress"
        return "replayed" if result.replayed else "created"

    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(go) for _ in range(THREADS)])

    assert outcomes["created"] == 1
    # If the gateway call happened while holding the booking lock, nobody could ever see the
    # 'initiated' row and this would be 0: that is what this assertion protects.
    assert outcomes["in_progress"] >= 1
    assert sum(outcomes.values()) == THREADS
    assert len(fake_gateway.orders) == 1
    with SessionLocal() as db:
        rows = list(db.scalars(select(Payment)))
    assert [p.status for p in rows] == [PaymentStatus.CREATED]