"""Ticket issuance and lifecycle. Called from booking_service INSIDE its locked transaction.

This module must never import booking_service (that would be a circular import)."""
import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.booking import Booking, BookingStatus
from app.models.ticket import Ticket
from app.repositories import booking_repository, ticket_repository
from app.services import ticket_qr
from app.utils.reference import generate_ticket_code

logger = logging.getLogger(__name__)


class TicketIssuanceError(Exception):
    """Tickets were requested for a booking that is not confirmed."""


def issue_for_booking(db: Session, booking: Booking) -> int:
    """Create one Ticket per purchased seat. Returns how many were created.

    Idempotent: a booking that already has tickets gets none. The CALLER holds the booking lock
    and commits, so tickets and confirmation succeed or fail together."""
    if booking.status != BookingStatus.CONFIRMED:
        raise TicketIssuanceError("Tickets are issued only for confirmed bookings")
    if ticket_repository.count_for_booking(db, booking.id) > 0:
        return 0

    tickets: list[Ticket] = []
    used_codes: set[str] = set()
    for item in booking.items:
        for sequence_no in range(1, item.quantity + 1):
            code = generate_ticket_code()
            while code in used_codes:  # a clash inside one batch; the database also guards uniqueness
                code = generate_ticket_code()
            used_codes.add(code)
            tickets.append(
                Ticket(
                    booking_id=booking.id,
                    booking_item_id=item.id,
                    ticket_type_id=item.ticket_type_id,
                    event_id=booking.event_id,
                    customer_id=booking.customer_id,
                    ticket_code=code,
                    sequence_no=sequence_no,
                    qr_token_hash=ticket_qr.hash_qr_token(ticket_qr.derive_qr_token(code)),
                )
            )
    ticket_repository.add_many(db, tickets)
    logger.info("Issued %s ticket(s) for booking %s", len(tickets), booking.id)
    return len(tickets)


def cancel_for_booking(db: Session, booking_id: int, now: datetime) -> int:
    """Cancel the booking's tickets. Same transaction as the booking's own cancellation."""
    return ticket_repository.cancel_for_booking(db, booking_id, now)


def backfill_missing_tickets(db: Session) -> int:
    """Issue tickets for confirmed bookings that have none. Safe to run repeatedly.

    One short transaction per booking, locking only the booking row (a subset of the global
    lock order, so it cannot deadlock). Returns the number of tickets created."""
    created = 0
    try:
        for booking_id in ticket_repository.confirmed_booking_ids_without_tickets(db):
            booking = booking_repository.get_for_update(db, booking_id)
            if booking is not None and booking.status == BookingStatus.CONFIRMED:
                created += issue_for_booking(db, booking)
            db.commit()
    except Exception:
        db.rollback()
        raise
    db.rollback()  # end the read-only transaction opened by the last query
    return created