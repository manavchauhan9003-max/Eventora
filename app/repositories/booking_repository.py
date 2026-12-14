from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.booking import Booking, BookingItem

_LOAD_ITEMS = selectinload(Booking.items).joinedload(BookingItem.ticket_type)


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