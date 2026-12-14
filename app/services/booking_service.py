from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.booking import Booking, BookingItem
from app.models.event import EventStatus
from app.models.ticket_type import TicketType
from app.models.user import User
from app.repositories import booking_repository, event_repository, ticket_type_repository
from app.schemas.booking import BookingCreate
from app.utils.reference import generate_booking_reference

_REFERENCE_ATTEMPTS = 3


class BookingError(Exception):
    """Base class for every expected booking failure (the router maps each to a status)."""


class TicketTypeDoesNotExistError(BookingError):
    pass


class BookingValidationError(BookingError):
    pass


class EventNotBookableError(BookingError):
    pass


class TicketsNotOnSaleError(BookingError):
    def __init__(self, names: list[str]) -> None:
        super().__init__("Not on sale: " + ", ".join(names))


class InsufficientInventoryError(BookingError):
    def __init__(self, shortages: list[dict]) -> None:
        super().__init__("Not enough tickets available")
        self.shortages = shortages


class BookingNotFoundError(Exception):
    """Missing, or belongs to another customer (deliberately the same)."""


def _now() -> datetime:
    return datetime.now(UTC)


def _violated_constraint(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None)


def _check_limits(data: BookingCreate, max_items: int, max_quantity: int) -> None:
    if len(data.items) > max_items:
        raise BookingValidationError(f"A booking can contain at most {max_items} ticket types")
    if any(item.quantity > max_quantity for item in data.items):
        raise BookingValidationError(f"At most {max_quantity} tickets of one type per booking")


def _lock_and_validate(
    db: Session, requested: dict[int, int], ids: list[int]
) -> tuple[int, list[TicketType], datetime]:
    """Take the locks in the global order, then validate against the locked, fresh rows."""
    event_ids = ticket_type_repository.get_event_ids(db, ids)
    if len(event_ids) != len(ids):
        raise TicketTypeDoesNotExistError("Ticket type does not exist")
    if len(set(event_ids.values())) != 1:
        raise BookingValidationError("All tickets in one booking must be for the same event")
    event_id = next(iter(event_ids.values()))

    event = event_repository.get_for_share(db, event_id)             # lock 1: the event
    ticket_types = ticket_type_repository.lock_many(db, ids)         # locks 2..n: by ascending id
    if event is None or len(ticket_types) != len(ids):
        raise TicketTypeDoesNotExistError("Ticket type does not exist")

    now = _now()  # taken after the locks: waiting for them must not shorten the hold
    if event.status != EventStatus.PUBLISHED or event.end_datetime <= now:
        raise EventNotBookableError("This event is not open for booking")

    closed = [t.name for t in ticket_types if not t.is_sales_open(now)]
    if closed:
        raise TicketsNotOnSaleError(closed)

    shortages = [
        {
            "ticket_type_id": t.id,
            "name": t.name,
            "requested": requested[t.id],
            "available": t.quantity_available,
        }
        for t in ticket_types
        if t.quantity_available < requested[t.id]
    ]
    if shortages:
        raise InsufficientInventoryError(shortages)
    return event_id, ticket_types, now


def create_booking(db: Session, customer: User, data: BookingCreate) -> Booking:
    settings = get_settings()
    _check_limits(data, settings.booking_max_items, settings.booking_max_quantity_per_item)

    customer_id = customer.id  # read once: a rollback below expires loaded objects
    requested = {item.ticket_type_id: item.quantity for item in data.items}
    ids = sorted(requested)  # the global lock order
    hold = timedelta(minutes=settings.booking_hold_minutes)

    for _ in range(_REFERENCE_ATTEMPTS):
        try:
            event_id, ticket_types, now = _lock_and_validate(db, requested, ids)
        except BookingError:
            db.rollback()  # release every lock immediately
            raise

        items = [
            BookingItem(
                ticket_type=t,
                quantity=requested[t.id],
                unit_price_paise=t.price_paise,  # snapshot: the client never supplies a price
                line_total_paise=t.price_paise * requested[t.id],
            )
            for t in ticket_types
        ]
        booking = Booking(
            reference=generate_booking_reference(),
            customer_id=customer_id,
            event_id=event_id,
            total_paise=sum(item.line_total_paise for item in items),
            expires_at=now + hold,
            items=items,
        )
        try:
            booking_repository.add(db, booking)
        except IntegrityError as exc:
            db.rollback()
            if _violated_constraint(exc) != "uq_bookings_reference":
                raise
            continue  # reference collision: start over with a new one

        for ticket_type in ticket_types:
            ticket_type.quantity_reserved += requested[ticket_type.id]  # safe: rows are locked
        db.commit()  # if reserved + sold ever exceeded total, the CHECK constraint fails here
        return booking

    raise RuntimeError("Could not generate a unique booking reference")


def get_customer_booking(db: Session, customer: User, booking_id: int) -> Booking:
    booking = booking_repository.get_by_id(db, booking_id)
    if booking is None or booking.customer_id != customer.id:
        raise BookingNotFoundError
    return booking


def list_customer_bookings(
    db: Session, customer: User, page: int, page_size: int
) -> tuple[list[Booking], int]:
    return booking_repository.list_by_customer(
        db, customer.id, offset=(page - 1) * page_size, limit=page_size
    )