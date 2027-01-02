from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload
from datetime import datetime
from app.models.user import User
from app.models.booking import Booking, BookingItem, BookingStatus
from app.models.ticket_type import TicketType

_LOAD_ITEMS = selectinload(Booking.items).joinedload(BookingItem.ticket_type)

def lock_customer(db: Session, customer_id: int) -> None:
    """Makes one customer's booking requests run one at a time (FOR NO KEY UPDATE)."""
    db.execute(select(User.id).where(User.id == customer_id).with_for_update(key_share=True))


def count_open_holds(db: Session, customer_id: int, event_id: int, now: datetime) -> int:
    return db.scalar(
        select(func.count(Booking.id)).where(
            Booking.customer_id == customer_id,
            Booking.event_id == event_id,
            Booking.status == BookingStatus.PENDING,
            Booking.expires_at > now,
        )
    )

def add(db: Session, booking: Booking) -> Booking:
    db.add(booking)
    db.flush()  # runs the INSERTs now, so the unique reference is checked here
    return booking


def get_by_id(db: Session, booking_id: int) -> Booking | None:
    return db.scalar(select(Booking).where(Booking.id == booking_id).options(_LOAD_ITEMS))


def list_by_customer(
    db: Session, customer_id: int, offset: int, limit: int
) -> tuple[list[Booking], int]:
    total = db.scalar(
        select(func.count()).select_from(Booking).where(Booking.customer_id == customer_id)
    ) or 0
    items = db.scalars(
        select(Booking)
        .where(Booking.customer_id == customer_id)
        .options(_LOAD_ITEMS)
        .order_by(Booking.created_at.desc(), Booking.id.desc())  # id: stable pages
        .offset(offset)
        .limit(limit)
    )
    return list(items), total

def ticket_type_ids(db: Session, booking_id: int) -> list[int]:
    """Unlocked read. Safe: a booking's items never change after creation."""
    return list(
        db.scalars(select(BookingItem.ticket_type_id).where(BookingItem.booking_id == booking_id))
    )


def get_for_update(db: Session, booking_id: int) -> Booking | None:
    return db.scalar(
        select(Booking)
        .where(Booking.id == booking_id)
        .options(_LOAD_ITEMS)
        .with_for_update(of=Booking)
        .execution_options(populate_existing=True)  # never trust a stale cached copy
    )


def expired_pending_ids(
    db: Session, now: datetime, limit: int, ticket_type_ids: list[int] | None = None
) -> list[int]:
    stmt = select(Booking.id).where(
        Booking.status == BookingStatus.PENDING, Booking.expires_at <= now
    )
    if ticket_type_ids:
        stmt = stmt.where(
            Booking.id.in_(
                select(BookingItem.booking_id).where(BookingItem.ticket_type_id.in_(ticket_type_ids))
            )
        )
    return list(db.scalars(stmt.order_by(Booking.id).limit(limit)))


def lock_live_for_event(db: Session, event_id: int) -> list[Booking]:
    """Pending and confirmed bookings of an event, locked in ascending id order."""
    return list(
        db.scalars(
            select(Booking)
            .where(
                Booking.event_id == event_id,
                Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
            )
            .options(_LOAD_ITEMS)
            .order_by(Booking.id)
            .with_for_update(of=Booking)
            .execution_options(populate_existing=True)
        )
    )

def inventory_discrepancies(db: Session) -> list[dict]:
    """Ticket types whose counters disagree with their bookings. Healthy data returns []."""
    pending = func.coalesce(
        func.sum(BookingItem.quantity).filter(Booking.status == BookingStatus.PENDING), 0
    )
    confirmed = func.coalesce(
        func.sum(BookingItem.quantity).filter(Booking.status == BookingStatus.CONFIRMED), 0
    )
    rows = db.execute(
        select(
            TicketType.id,
            TicketType.quantity_reserved,
            TicketType.quantity_sold,
            pending.label("pending_quantity"),
            confirmed.label("confirmed_quantity"),
        )
        .select_from(TicketType)
        .outerjoin(BookingItem, BookingItem.ticket_type_id == TicketType.id)
        .outerjoin(Booking, Booking.id == BookingItem.booking_id)
        .group_by(TicketType.id)
        .having(or_(TicketType.quantity_reserved != pending, TicketType.quantity_sold != confirmed))
        .order_by(TicketType.id)
    )
    return [dict(row._mapping) for row in rows]