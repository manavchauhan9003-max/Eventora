import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.payment import Refund
from app.models.ticket_type import TicketType
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service, payment_service


def prepare(customer, ticket, fake_gateway) -> int:
    with SessionLocal() as db:
        booking = booking_service.create_booking(
            db, customer, BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket.id, quantity=3)])
        )
        return payment_service.create_payment_order(db, fake_gateway, customer, booking.id).payment.id


@pytest.mark.parametrize("attempt", range(3))
def test_simultaneous_settlements_confirm_exactly_once(attempt, make_user, make_event, make_ticket_type, fake_gateway) -> None:
    customer = make_user(f"buyer{attempt}@example.com")
    ticket = make_ticket_type(make_event(status=EventStatus.PUBLISHED), price_paise=20_000, quantity_total=10)
    payment_id = prepare(customer, ticket, fake_gateway)
    barrier = threading.Barrier(2)

    def settle() -> str:
        barrier.wait(timeout=15)
        with SessionLocal() as db:
            return payment_service.settle_captured_payment(db, payment_id, "pay_RACE0000000001").kind.value

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(settle), pool.submit(settle)])

    assert outcomes == {"confirmed": 1, "already_confirmed": 1}
    with SessionLocal() as db:
        t = db.get(TicketType, ticket.id)
        assert (t.quantity_reserved, t.quantity_sold) == (0, 3)  # sold once, not twice
        assert db.scalar(select(func.count()).select_from(Refund)) == 0


def test_a_mismatched_amount_changes_nothing(make_user, make_event, make_ticket_type, fake_gateway) -> None:
    customer = make_user("buyer@example.com")
    ticket = make_ticket_type(make_event(status=EventStatus.PUBLISHED), price_paise=20_000, quantity_total=10)
    payment_id = prepare(customer, ticket, fake_gateway)

    with SessionLocal() as db:
        with pytest.raises(payment_service.PaymentMismatchError):
            payment_service.settle_captured_payment(db, payment_id, "pay_X0000000001", amount_paise=1)

    with SessionLocal() as db:
        t = db.get(TicketType, ticket.id)
        assert (t.quantity_reserved, t.quantity_sold) == (3, 0)