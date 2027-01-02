from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.core.config import get_settings
from app.models.event import Event, EventStatus
from app.models.payment import Refund, RefundReason
from app.models.ticket_type import TicketType
from app.models.user import User
from app.repositories import booking_repository, event_repository, ticket_type_repository, payment_repository, ticket_repository
from app.schemas.booking import BookingCreate
from app.utils.reference import generate_booking_reference
from app.services import notification_service
from collections.abc import Iterator
from contextlib import contextmanager

from app.models.booking import Booking, BookingItem, BookingStatus
from app.services.booking_status import (
    BookingActor,
    ensure_transition,
    inventory_effect,
    InvalidBookingTransitionError,
)

from app.services import idempotency, ticket_service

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

class TooManyPendingBookingsError(BookingError):
    """The customer already holds the maximum number of unpaid bookings for this event."""


MAX_PENDING_BOOKINGS_PER_EVENT = 2

class BookingNotFoundError(Exception):
    """Missing, or belongs to another customer (deliberately the same)."""

class CancellationWindowClosedError(Exception):
    """A paid booking can only be cancelled until its event starts."""

class TicketAlreadyUsedError(Exception):
    """A booking with a checked-in ticket cannot be cancelled by the customer."""

def _queue_refund(db: Session, booking_id: int, reason: RefundReason) -> None:
    """Called inside the booking's locked transaction, so the refund is atomic with the cancel."""
    payment = payment_repository.get_captured_for_booking(db, booking_id)
    if payment is None or payment_repository.has_active_refund(db, payment.id):
        return  # a free booking, or a refund is already queued
    payment_repository.add_refund(
        db, Refund(payment_id=payment.id, amount_paise=payment.amount_paise, reason=reason)
    )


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
    expire_holds(db, _now(), ticket_type_ids=ids)  # lazy expiry: free dead holds first
    hold = timedelta(minutes=settings.booking_hold_minutes)

    for _ in range(_REFERENCE_ATTEMPTS):
        try:
            booking_repository.lock_customer(db, customer_id)
            event_id, ticket_types, now = _lock_and_validate(db, requested, ids)
            open_holds = booking_repository.count_open_holds(db, customer_id, event_id, now)
            if open_holds >= MAX_PENDING_BOOKINGS_PER_EVENT:
                raise TooManyPendingBookingsError(
                    "You already have unpaid bookings for this event. "
                    "Pay or cancel one from My Bookings first."
                )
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

class HoldExpiredError(Exception):
    """Confirmation arrived after the hold ran out; the booking was expired instead."""


_TIMESTAMP_FIELD = {
    BookingStatus.CONFIRMED: "confirmed_at",
    BookingStatus.CANCELLED: "cancelled_at",
    BookingStatus.EXPIRED: "expired_at",
}


def _apply_transition(
    booking: Booking,
    target: BookingStatus,
    actor: BookingActor,
    now: datetime,
    ticket_types: dict[int, TicketType],
) -> None:
    """The ONE place status and inventory change together. The caller holds the locks."""
    previous = booking.status
    ensure_transition(previous, target, actor)  # raises if this move is not allowed
    d_reserved, d_sold = inventory_effect(previous, target)
    for item in booking.items:
        ticket_type = ticket_types[item.ticket_type_id]
        ticket_type.quantity_reserved += d_reserved * item.quantity
        ticket_type.quantity_sold += d_sold * item.quantity
    booking.status = target
    setattr(booking, _TIMESTAMP_FIELD[target], now)
    # Tickets follow the booking inside this same transaction: if issuing fails, the confirmation
    # rolls back with it, so a confirmed booking can never exist without its tickets.
    if target == BookingStatus.CONFIRMED:
        ticket_service.issue_for_booking(object_session(booking), booking)
        notification_service.notify_booking_confirmed(object_session(booking), booking)
    elif target == BookingStatus.CANCELLED and previous == BookingStatus.CONFIRMED:
        ticket_service.cancel_for_booking(object_session(booking), booking.id, now)
    if target == BookingStatus.CANCELLED:
        notification_service.notify_booking_cancelled(object_session(booking), booking)
    if target in (BookingStatus.CANCELLED, BookingStatus.EXPIRED):
        # No tickets will come from this booking: retire its open payment order too.
        payment_repository.retire_open_orders(object_session(booking), booking.id)


@contextmanager
def _locked(db: Session, booking_id: int) -> Iterator[tuple[Booking, dict[int, TicketType]]]:
    """Lock ticket types (ascending id), then the booking, then re-read it fresh.

    Any exception rolls back, which releases every lock immediately."""
    try:
        ids = booking_repository.ticket_type_ids(db, booking_id)
        if not ids:
            raise BookingNotFoundError
        ticket_types = {
            t.id: t for t in ticket_type_repository.lock_many(db, sorted(ids))
        }
        booking = booking_repository.get_for_update(db, booking_id)
        if booking is None:
            raise BookingNotFoundError
        yield booking, ticket_types
    except Exception:
        db.rollback()
        raise


def cancel_booking(db: Session, customer: User, booking_id: int) -> Booking:
    get_customer_booking(db, customer, booking_id)  # 404 unless it is theirs
    now = _now()
    with _locked(db, booking_id) as (booking, ticket_types):
        was_confirmed = booking.status == BookingStatus.CONFIRMED
        if was_confirmed:
            event = db.get(Event, booking.event_id)
            if event.start_datetime <= now:
                raise CancellationWindowClosedError
            if ticket_repository.has_checked_in(db, booking.id):
                raise TicketAlreadyUsedError
        _apply_transition(booking, BookingStatus.CANCELLED, BookingActor.CUSTOMER, now, ticket_types)
        if was_confirmed:
            _queue_refund(db, booking.id, RefundReason.CUSTOMER_CANCEL)
        db.commit()
    return booking


def confirm_booking(db: Session, booking_id: int) -> Booking:
    """For the payment flow (Phase 6). Deliberately has no HTTP endpoint."""
    now = _now()
    with _locked(db, booking_id) as (booking, ticket_types):
        if booking.status == BookingStatus.PENDING and booking.expires_at <= now:
            _apply_transition(booking, BookingStatus.EXPIRED, BookingActor.SYSTEM, now, ticket_types)
            db.commit()
            raise HoldExpiredError
        _apply_transition(booking, BookingStatus.CONFIRMED, BookingActor.SYSTEM, now, ticket_types)
        notification_service.notify_booking_confirmed(db, booking)
        db.commit()
    return booking


def _expire_one(db: Session, booking_id: int, now: datetime) -> bool:
    try:
        with _locked(db, booking_id) as (booking, ticket_types):
            # Re-check under the lock: someone else may have cancelled or confirmed it.
            if booking.status != BookingStatus.PENDING or booking.expires_at > now:
                db.rollback()
                return False
            _apply_transition(booking, BookingStatus.EXPIRED, BookingActor.SYSTEM, now, ticket_types)
            db.commit()
            return True
    except BookingNotFoundError:
        return False


def expire_holds(
    db: Session,
    now: datetime,
    *,
    ticket_type_ids: list[int] | None = None,
    batch_size: int = 100,
) -> int:
    """Release overdue holds, one short transaction each. Returns how many were released."""
    total = 0
    while True:
        ids = booking_repository.expired_pending_ids(db, now, batch_size, ticket_type_ids)
        released = sum(_expire_one(db, booking_id, now) for booking_id in ids)
        total += released
        if released == 0:  # nothing left, or no progress: stop
            break
    db.rollback()  # end the read-only transaction opened by the last query
    return total


def expire_stale_bookings(db: Session) -> int:
    """Entry point for the sweeper script (and Celery beat in Phase 7)."""
    return expire_holds(db, _now())


def cancel_bookings_for_event(db: Session, event_id: int, now: datetime) -> int:
    """Cancel every live booking of an event. The CALLER holds the event row lock and commits,
    so the event status and all its bookings change in one transaction."""
    ticket_types = {
        t.id: t
        for t in ticket_type_repository.lock_many(
            db, ticket_type_repository.ids_for_event(db, event_id)
        )
    }
    bookings = booking_repository.lock_live_for_event(db, event_id)
    for booking in bookings:
        was_confirmed = booking.status == BookingStatus.CONFIRMED
        _apply_transition(booking, BookingStatus.CANCELLED, BookingActor.SYSTEM, now, ticket_types)
        if was_confirmed:
            _queue_refund(db, booking.id, RefundReason.EVENT_CANCELLED)
    return len(bookings)

def create_booking_idempotent(
    db: Session, customer: User, data: BookingCreate, key: str | None
) -> tuple[Booking, bool]:
    """create_booking plus Redis-backed idempotency. Returns (booking, was_replayed).

    No Redis call happens while row locks are held: the claim comes first, the result after commit."""
    customer_id = customer.id  # read once: a rollback inside create_booking expires loaded objects
    fp = idempotency.fingerprint([(i.ticket_type_id, i.quantity) for i in data.items])
    claim = idempotency.claim(customer_id, key, fp)

    if claim.replay_booking_id is not None:
        booking = booking_repository.get_by_id(db, claim.replay_booking_id)
        if booking is not None and booking.customer_id == customer_id:
            return booking, True
        # A pointer to a missing or foreign booking is never trusted: create normally.

    try:
        booking = create_booking(db, customer, data)
    except Exception:
        idempotency.release(claim)  # let the client retry with the same key
        raise
    idempotency.complete(claim, booking.id)
    return booking, False

def find_inventory_discrepancies(db: Session) -> list[dict]:
    """Read-only audit of the central invariant. Used by tests and scripts/check_inventory.py."""
    try:
        return booking_repository.inventory_discrepancies(db)
    finally:
        db.rollback()  # end the read-only transaction

# Public name for other services (payments) that must follow the same lock order.
locked_booking = _locked


def confirm_free_booking(db: Session, customer: User, booking_id: int) -> Booking:
    """Confirm a pending booking whose total is 0. Paid bookings go through payments instead."""
    booking = get_customer_booking(db, customer, booking_id)  # 404 unless it is theirs
    if booking.total_paise != 0:  # the total never changes after creation
        raise BookingValidationError("This booking is not free; it must be paid for")
    if booking.status == BookingStatus.CONFIRMED:
        return booking  # idempotent
    try:
        return confirm_booking(db, booking_id)
    except InvalidBookingTransitionError:
        db.rollback()
        booking = get_customer_booking(db, customer, booking_id)
        if booking.status == BookingStatus.CONFIRMED:  # a concurrent request won
            return booking
        raise

def confirm_locked(booking: Booking, ticket_types: dict[int, TicketType], now: datetime) -> None:
    """Confirm inside a transaction the CALLER already locked and will commit."""
    _apply_transition(booking, BookingStatus.CONFIRMED, BookingActor.SYSTEM, now, ticket_types)


def expire_locked(booking: Booking, ticket_types: dict[int, TicketType], now: datetime) -> None:
    """Release an overdue hold inside a transaction the caller locked and will commit."""
    _apply_transition(booking, BookingStatus.EXPIRED, BookingActor.SYSTEM, now, ticket_types)