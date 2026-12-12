from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from app.models.booking import Booking, BookingItem, BookingStatus
from app.models.event import Event
from app.models.ticket_type import TicketType
from app.models.user import User


def violated(exc_info: pytest.ExceptionInfo) -> str | None:
    return getattr(getattr(exc_info.value.orig, "diag", None), "constraint_name", None)


def run_sql(sql: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(sql), params)
        db.commit()


def count(model) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


def test_new_booking_defaults_and_items(make_booking, make_ticket_type) -> None:
    vip = make_ticket_type(name="VIP", price_paise=100_000)
    general = make_ticket_type(vip_event := None, name="General", price_paise=20_000) if False else None
    booking = make_booking(items=[(vip, 2)])

    with SessionLocal() as db:
        stored = db.get(Booking, booking.id)
        assert stored.status == BookingStatus.PENDING
        assert stored.total_paise == 200_000
        assert stored.created_at.tzinfo is not None
        assert [(i.quantity, i.unit_price_paise, i.line_total_paise) for i in stored.items] == [(2, 100_000, 200_000)]


@pytest.mark.parametrize("status", list(BookingStatus))
def test_every_status_can_be_stored(make_booking, status) -> None:
    assert make_booking(status=status).status == status


def test_unknown_status_is_rejected(make_booking) -> None:
    booking = make_booking()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE bookings SET status = 'paid' WHERE id = :id", id=booking.id)

    assert violated(exc_info) == "ck_bookings_status_valid"


@pytest.mark.parametrize(
    ("status", "constraint"),
    [
        ("confirmed", "ck_bookings_confirmed_at_set"),
        ("cancelled", "ck_bookings_cancelled_at_set"),
        ("expired", "ck_bookings_expired_at_set"),
    ],
)
def test_a_status_requires_its_timestamp(make_booking, status, constraint) -> None:
    booking = make_booking()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql(f"UPDATE bookings SET status = '{status}' WHERE id = :id", id=booking.id)

    assert violated(exc_info) == constraint


def test_negative_total_is_rejected(make_booking) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_booking(total_paise=-1)

    assert violated(exc_info) == "ck_bookings_total_non_negative"


def test_reference_must_be_unique(make_booking) -> None:
    make_booking(reference="EVT-DUPLICATE")

    with pytest.raises(IntegrityError) as exc_info:
        make_booking(reference="EVT-DUPLICATE")

    assert violated(exc_info) == "uq_bookings_reference"


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"quantity": 0, "unit_price_paise": 100, "line_total_paise": 0}, "ck_booking_items_quantity_positive"),
        ({"quantity": -1, "unit_price_paise": 100, "line_total_paise": -100}, "ck_booking_items_quantity_positive"),
        ({"quantity": 1, "unit_price_paise": -5, "line_total_paise": -5}, "ck_booking_items_unit_price_non_negative"),
        ({"quantity": 2, "unit_price_paise": 100, "line_total_paise": 150}, "ck_booking_items_line_total_matches"),
    ],
)
def test_item_numbers_must_be_consistent(make_booking, make_ticket_type, values, constraint) -> None:
    booking = make_booking()
    other_type = make_ticket_type()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.add(BookingItem(booking_id=booking.id, ticket_type_id=other_type.id, **values))
            db.commit()

    assert violated(exc_info) == constraint


def test_a_ticket_type_appears_once_per_booking(make_booking, make_ticket_type) -> None:
    ticket_type = make_ticket_type()
    booking = make_booking(items=[(ticket_type, 1)])

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.add(BookingItem(booking_id=booking.id, ticket_type_id=ticket_type.id,
                               quantity=1, unit_price_paise=1, line_total_paise=1))
            db.commit()

    assert violated(exc_info) == "uq_booking_items_booking_ticket_type"


def test_deleting_a_booking_deletes_its_items(make_booking) -> None:
    booking = make_booking()
    assert count(BookingItem) == 1

    with SessionLocal() as db:
        db.execute(delete(Booking).where(Booking.id == booking.id))
        db.commit()

    assert count(BookingItem) == 0


def test_a_booked_ticket_type_cannot_be_deleted(make_booking) -> None:
    booking = make_booking()
    ticket_type_id = booking.items[0].ticket_type_id

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(TicketType).where(TicketType.id == ticket_type_id))
            db.commit()

    assert violated(exc_info) == "fk_booking_items_ticket_type_id_ticket_types"


def test_a_customer_with_bookings_cannot_be_deleted(make_booking) -> None:
    booking = make_booking()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.id == booking.customer_id))
            db.commit()

    assert violated(exc_info) == "fk_bookings_customer_id_users"


def test_an_event_with_bookings_cannot_be_deleted(make_booking) -> None:
    booking = make_booking()

    with pytest.raises(IntegrityError):
        with SessionLocal() as db:
            db.execute(delete(Event).where(Event.id == booking.event_id))
            db.commit()


def test_updated_at_changes_when_the_orm_updates_a_booking(make_booking) -> None:
    booking = make_booking()

    with SessionLocal() as db:
        row = db.get(Booking, booking.id)
        row.status = BookingStatus.CANCELLED
        row.cancelled_at = datetime.now(UTC)
        db.commit()

    with SessionLocal() as db:
        assert db.get(Booking, booking.id).updated_at > booking.created_at