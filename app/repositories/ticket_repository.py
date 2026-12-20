from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload

from app.models.booking import Booking, BookingStatus
from app.models.ticket import Ticket, TicketStatus

# Everything TicketRead and the PDF need, loaded in the same query (no N+1 lazy loads).
_LOAD_DETAILS = (joinedload(Ticket.booking), joinedload(Ticket.ticket_type), joinedload(Ticket.event))

def add_many(db: Session, tickets: list[Ticket]) -> list[Ticket]:
    db.add_all(tickets)
    db.flush()  # runs the INSERTs now, so every constraint is checked here
    return tickets


def count_for_booking(db: Session, booking_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Ticket).where(Ticket.booking_id == booking_id)) or 0


def list_for_booking(db: Session, booking_id: int) -> list[Ticket]:
    return list(
        db.scalars(
            select(Ticket)
            .where(Ticket.booking_id == booking_id)
            .options(*_LOAD_DETAILS)
            .order_by(Ticket.booking_item_id, Ticket.sequence_no)
        )
    )


def get_by_id(db: Session, ticket_id: int) -> Ticket | None:
    return db.scalar(select(Ticket).where(Ticket.id == ticket_id).options(*_LOAD_DETAILS))


def list_for_customer(
    db: Session, customer_id: int, offset: int, limit: int, booking_id: int | None = None
) -> tuple[list[Ticket], int]:
    """A customer's own tickets, newest booking first, seats of one booking in order."""
    condition = [Ticket.customer_id == customer_id]
    if booking_id is not None:
        condition.append(Ticket.booking_id == booking_id)
    total = db.scalar(select(func.count()).select_from(Ticket).where(*condition)) or 0
    rows = db.scalars(
        select(Ticket)
        .where(*condition)
        .options(*_LOAD_DETAILS)
        .order_by(Ticket.issued_at.desc(), Ticket.booking_id.desc(), Ticket.booking_item_id, Ticket.sequence_no)
        .offset(offset)
        .limit(limit)
    )
    return list(rows), total


def cancel_for_booking(db: Session, booking_id: int, now: datetime) -> int:
    """Cancel every ticket of a booking that is not cancelled yet. Returns how many changed.

    One UPDATE statement: PostgreSQL locks the rows it changes, so this is atomic by itself."""
    result = db.execute(
        update(Ticket)
        .where(Ticket.booking_id == booking_id, Ticket.status != TicketStatus.CANCELLED)
        .values(status=TicketStatus.CANCELLED, cancelled_at=now)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount


def confirmed_booking_ids_without_tickets(db: Session) -> list[int]:
    """Bookings confirmed before Phase 6 existed (or by a bug): the backfill script's worklist."""
    has_tickets = select(Ticket.id).where(Ticket.booking_id == Booking.id).exists()
    return list(
        db.scalars(
            select(Booking.id)
            .where(Booking.status == BookingStatus.CONFIRMED, ~has_tickets)
            .order_by(Booking.id)
        )
    )