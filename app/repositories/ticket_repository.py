from datetime import datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.ticket import ScanResult, Ticket, TicketScanLog, TicketStatus
from app.models.ticket_type import TicketType
from app.models.user import User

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

def has_checked_in(db: Session, booking_id: int) -> bool:
    """Locks the booking's tickets first, so a scan running right now cannot slip past."""
    statuses = db.scalars(
        select(Ticket.status).where(Ticket.booking_id == booking_id).order_by(Ticket.id).with_for_update()
    ).all()
    return TicketStatus.CHECKED_IN in statuses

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

def get_by_token_hash(db: Session, token_hash: str, *, for_update: bool = False) -> Ticket | None:
    """Find a ticket by the SHA-256 of its QR token (a unique index makes this one lookup).

    for_update=True locks THIS ticket row until the transaction ends: a second scanner asking
    for the same ticket waits here, then sees the first scanner's result."""
    stmt = (
        select(Ticket)
        .where(Ticket.qr_token_hash == token_hash)
        .options(joinedload(Ticket.event), joinedload(Ticket.ticket_type))
    )
    if for_update:
        # of=Ticket: lock only the ticket (PostgreSQL cannot lock the outer-joined rows).
        stmt = stmt.with_for_update(of=Ticket).execution_options(populate_existing=True)
    return db.scalar(stmt)


def add_scan_log(
    db: Session, *, ticket_id: int | None, event_id: int | None, scanned_by_id: int, result: ScanResult
) -> TicketScanLog:
    log = TicketScanLog(ticket_id=ticket_id, event_id=event_id, scanned_by_id=scanned_by_id, result=result)
    db.add(log)
    db.flush()  # runs the INSERT now, so the partial unique index is checked here
    return log

def list_for_event(
    db: Session, event_id: int, *, stored_status: TicketStatus | None, offset: int, limit: int
) -> tuple[list[Ticket], int]:
    conditions = [Ticket.event_id == event_id]
    if stored_status is not None:
        conditions.append(Ticket.status == stored_status)
    total = db.scalar(select(func.count()).select_from(Ticket).where(*conditions)) or 0
    items = db.scalars(
        select(Ticket)
        .where(*conditions)
        .options(joinedload(Ticket.ticket_type), joinedload(Ticket.event))  # no N+1 when the schema reads them
        .order_by(Ticket.id)  # stable pages
        .offset(offset)
        .limit(limit)
    )
    return list(items), total


def counts_by_type_and_status(db: Session, event_id: int) -> list[tuple[int, str, TicketStatus, int]]:
    """(ticket_type_id, type name, stored status, how many) for one event. One grouped query."""
    rows = db.execute(
        select(Ticket.ticket_type_id, TicketType.name, Ticket.status, func.count())
        .join(TicketType, TicketType.id == Ticket.ticket_type_id)
        .where(Ticket.event_id == event_id)
        .group_by(Ticket.ticket_type_id, TicketType.name, Ticket.status)
        .order_by(Ticket.ticket_type_id)
    )
    return [(row[0], row[1], row[2], row[3]) for row in rows]


def list_scans_for_event(
    db: Session, event_id: int, *, offset: int, limit: int
) -> tuple[list[tuple[TicketScanLog, str | None, str]], int]:
    """Scan history, newest first, with the ticket code and the scanner's name.

    Scans of unknown tokens have no event, so they never appear in an event's history."""
    total = db.scalar(
        select(func.count()).select_from(TicketScanLog).where(TicketScanLog.event_id == event_id)
    ) or 0
    rows = db.execute(
        select(TicketScanLog, Ticket.ticket_code, User.full_name)
        .outerjoin(Ticket, Ticket.id == TicketScanLog.ticket_id)
        .join(User, User.id == TicketScanLog.scanned_by_id)
        .where(TicketScanLog.event_id == event_id)
        .order_by(TicketScanLog.scanned_at.desc(), TicketScanLog.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [(row[0], row[1], row[2]) for row in rows], total


def global_ticket_counts(db: Session, now: datetime) -> dict[str, int]:
    """System-wide totals. 'expired' = valid tickets whose event has ended (derived, as everywhere)."""
    ended = or_(Event.end_datetime <= now, Event.status == EventStatus.COMPLETED)
    row = db.execute(
        select(
            func.count().label("total"),
            func.count().filter(Ticket.status == TicketStatus.VALID, ~ended).label("valid"),
            func.count().filter(Ticket.status == TicketStatus.VALID, ended).label("expired"),
            func.count().filter(Ticket.status == TicketStatus.CHECKED_IN).label("checked_in"),
            func.count().filter(Ticket.status == TicketStatus.CANCELLED).label("cancelled"),
        )
        .select_from(Ticket)
        .join(Event, Event.id == Ticket.event_id)
    ).one()
    return dict(row._mapping)


def global_scan_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(TicketScanLog.result, func.count()).group_by(TicketScanLog.result))
    return {row[0].value: row[1] for row in rows}