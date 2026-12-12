from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from app.models.event import Event, EventStatus


def violated(exc_info: pytest.ExceptionInfo) -> str | None:
    return getattr(getattr(exc_info.value.orig, "diag", None), "constraint_name", None)


def run_sql(sql: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(sql), params)
        db.commit()


def test_new_ticket_type_gets_safe_defaults(make_ticket_type) -> None:
    ticket_type = make_ticket_type(quantity_total=10)

    assert ticket_type.quantity_reserved == 0
    assert ticket_type.quantity_sold == 0
    assert ticket_type.is_active is True
    assert ticket_type.quantity_available == 10
    assert ticket_type.created_at.tzinfo is not None


def test_reserved_plus_sold_cannot_exceed_total(make_ticket_type) -> None:
    ticket_type = make_ticket_type(quantity_total=10)

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE ticket_types SET quantity_reserved = 6, quantity_sold = 5 WHERE id = :id", id=ticket_type.id)

    assert violated(exc_info) == "ck_ticket_types_inventory_within_total"


def test_filling_inventory_exactly_is_allowed(make_ticket_type) -> None:
    ticket_type = make_ticket_type(quantity_total=10)

    run_sql("UPDATE ticket_types SET quantity_reserved = 6, quantity_sold = 4 WHERE id = :id", id=ticket_type.id)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"price_paise": -1}, "ck_ticket_types_price_non_negative"),
        ({"quantity_reserved": -1}, "ck_ticket_types_quantity_reserved_non_negative"),
        ({"quantity_sold": -1}, "ck_ticket_types_quantity_sold_non_negative"),
    ],
)
def test_negative_numbers_are_refused(make_ticket_type, overrides, constraint) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_ticket_type(**overrides)

    assert violated(exc_info) == constraint


def test_sale_window_must_be_ordered(make_ticket_type) -> None:
    start = datetime.now(UTC) + timedelta(days=1)

    with pytest.raises(IntegrityError) as exc_info:
        make_ticket_type(sale_starts_at=start, sale_ends_at=start)

    assert violated(exc_info) == "ck_ticket_types_sale_window_valid"


def test_open_ended_sale_windows_are_allowed(make_ticket_type) -> None:
    make_ticket_type(sale_starts_at=datetime.now(UTC))
    make_ticket_type(sale_ends_at=datetime.now(UTC) + timedelta(days=1))


def test_names_are_unique_per_event_case_insensitively(make_ticket_type) -> None:
    first = make_ticket_type(name="VIP")

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            from app.models.ticket_type import TicketType

            db.add(TicketType(event_id=first.event_id, name="vip", price_paise=1, quantity_total=1))
            db.commit()

    assert violated(exc_info) == "uq_ticket_types_event_name_lower"


def test_the_same_name_is_fine_on_another_event(make_ticket_type, make_event) -> None:
    make_ticket_type(name="VIP")
    other_event = make_event(status=EventStatus.PUBLISHED)

    make_ticket_type(other_event, name="VIP")


def test_an_event_with_ticket_types_cannot_be_deleted(make_ticket_type) -> None:
    ticket_type = make_ticket_type()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(Event).where(Event.id == ticket_type.event_id))
            db.commit()

    assert violated(exc_info) == "fk_ticket_types_event_id_events"


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, True),
        ({"is_active": False}, False),
        ({"quantity_total": 5, "quantity_sold": 5}, False),
        ({"quantity_total": 5, "quantity_reserved": 5}, False),
        ({"sale_starts_at": datetime.now(UTC) + timedelta(days=2)}, False),
        ({"sale_ends_at": datetime.now(UTC) - timedelta(days=2)}, False),
    ],
)
def test_is_on_sale(make_ticket_type, overrides, expected) -> None:
    ticket_type = make_ticket_type(**overrides)

    assert ticket_type.is_on_sale(datetime.now(UTC)) is expected