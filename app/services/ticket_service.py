"""Ticket issuance and lifecycle. Called from booking_service INSIDE its locked transaction.

This module must never import booking_service (that would be a circular import)."""
import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.booking import Booking, BookingStatus
from app.models.user import User
from app.models.ticket import Ticket, TicketStatus
from app.repositories import booking_repository, ticket_repository
from app.schemas.ticket import TicketDisplayStatus, TicketEventSummary, TicketRead
from app.services import ticket_pdf, ticket_qr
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

def effective_status(ticket: Ticket, now: datetime) -> TicketDisplayStatus:
    """The status a client should see. `expired` is derived, never stored.

    Precedence: a used ticket stays "checked_in" and a cancelled one stays "cancelled" forever;
    only an unused (valid) ticket whose event has ended becomes "expired"."""
    if ticket.status == TicketStatus.CHECKED_IN:
        return TicketDisplayStatus.CHECKED_IN
    if ticket.status == TicketStatus.CANCELLED:
        return TicketDisplayStatus.CANCELLED
    if ticket.event.end_datetime <= now:
        return TicketDisplayStatus.EXPIRED
    return TicketDisplayStatus.VALID


def to_read_schema(ticket: Ticket, now: datetime) -> TicketRead:
    """Build the owner-facing response by hand, so a new column can never leak by accident."""
    event = ticket.event
    return TicketRead(
        id=ticket.id,
        ticket_code=ticket.ticket_code,
        booking_id=ticket.booking_id,
        booking_reference=ticket.booking.reference,
        status=effective_status(ticket, now),
        ticket_type_id=ticket.ticket_type_id,
        ticket_type_name=ticket.ticket_type.name,
        event=TicketEventSummary(
            id=event.id,
            title=event.title,
            venue_name=event.venue_name,
            city=event.city,
            start_datetime=event.start_datetime,
            end_datetime=event.end_datetime,
        ),
        issued_at=ticket.issued_at,
        checked_in_at=ticket.checked_in_at,
    )

# --------------------------------------------------------------------------- customer reads
class TicketNotFoundError(Exception):
    """No such ticket, OR it belongs to someone else. Deliberately the same error: a 404 for
    both means an attacker cannot learn which ticket ids exist (IDOR protection)."""


class TicketNotDownloadableError(Exception):
    """The ticket exists and is yours, but a PDF would be meaningless (it was cancelled)."""


@dataclass(frozen=True)
class TicketPdf:
    content: bytes
    filename: str


def get_customer_ticket(db: Session, customer: User, ticket_id: int) -> Ticket:
    ticket = ticket_repository.get_by_id(db, ticket_id)
    if ticket is None or ticket.customer_id != customer.id:
        raise TicketNotFoundError
    return ticket


def list_customer_tickets(
    db: Session, customer: User, page: int, page_size: int, booking_id: int | None = None
) -> tuple[list[Ticket], int]:
    return ticket_repository.list_for_customer(db, customer.id, (page - 1) * page_size, page_size, booking_id)


_STATUS_LABELS = {
    TicketDisplayStatus.VALID: "VALID",
    TicketDisplayStatus.CHECKED_IN: "USED",
    TicketDisplayStatus.EXPIRED: "EXPIRED",
}


def _pdf_data(ticket: Ticket, now: datetime) -> ticket_pdf.TicketPdfData:
    event = ticket.event
    return ticket_pdf.TicketPdfData(
        ticket_code=ticket.ticket_code,
        ticket_type_name=ticket.ticket_type.name,
        booking_reference=ticket.booking.reference,
        status_label=_STATUS_LABELS[effective_status(ticket, now)],
        event_title=event.title,
        venue_name=event.venue_name,
        address=event.address,
        city=event.city,
        starts_at=event.start_datetime,
        ends_at=event.end_datetime,
        # Rebuilt from the ticket code each time; the raw token is never stored anywhere.
        qr_png=ticket_qr.ticket_qr_png(ticket.ticket_code),
    )


def render_ticket_pdf(db: Session, customer: User, ticket_id: int, now: datetime) -> TicketPdf:
    ticket = get_customer_ticket(db, customer, ticket_id)
    if ticket.status == TicketStatus.CANCELLED:
        raise TicketNotDownloadableError
    return TicketPdf(
        content=ticket_pdf.render_tickets_pdf([_pdf_data(ticket, now)]),
        filename=f"ticket-{ticket.ticket_code}.pdf",
    )


def render_ticket_qr_png(db: Session, customer: User, ticket_id: int) -> bytes:
    """Pure QR image bytes for one customer-owned, non-cancelled ticket."""
    ticket = get_customer_ticket(db, customer, ticket_id)
    if ticket.status == TicketStatus.CANCELLED:
        raise TicketNotDownloadableError
    return ticket_qr.ticket_qr_png(ticket.ticket_code)


def render_booking_pdf(db: Session, customer: User, booking_id: int, now: datetime) -> TicketPdf:
    """All of one booking's usable tickets in a single PDF, one page each."""
    booking = booking_repository.get_by_id(db, booking_id)
    if booking is None or booking.customer_id != customer.id:
        raise TicketNotFoundError
    tickets = [t for t in ticket_repository.list_for_booking(db, booking_id) if t.status != TicketStatus.CANCELLED]
    if not tickets:  # still pending/unpaid, cancelled, or expired: there is nothing to download
        raise TicketNotDownloadableError
    return TicketPdf(
        content=ticket_pdf.render_tickets_pdf([_pdf_data(t, now) for t in tickets]),
        filename=f"tickets-{booking.reference}.pdf",
    )