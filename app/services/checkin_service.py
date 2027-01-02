"""QR validation and check-in. The database is the source of truth; Redis is never consulted.

check_in() locks the ticket row (SELECT ... FOR UPDATE), re-checks it, changes it and writes the
audit row in ONE transaction, so two scanners can never both succeed on the same ticket.
Lock order: this module only ever locks a single ticket row, which is last in the global order
(ticket types -> booking -> payment -> ticket), so it cannot deadlock with payments or cancellation."""
import logging
from datetime import UTC, datetime, timedelta
from app.core.config import get_settings

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.event import EventStatus
from app.models.ticket import ScanResult, Ticket, TicketStatus
from app.models.user import User, UserRole
from app.repositories import ticket_repository
from app.services import ticket_qr

logger = logging.getLogger(__name__)

MESSAGES: dict[ScanResult, str] = {
    ScanResult.INVALID: "This QR code is not recognised",
    ScanResult.UNAUTHORIZED: "This ticket is not for one of your events",
    ScanResult.EVENT_MISMATCH: "This ticket is for a different event",
    ScanResult.ALREADY_CHECKED_IN: "This ticket has already been used",
    ScanResult.CANCELLED: "This ticket has been cancelled",
    ScanResult.EXPIRED: "This ticket has expired",
}


class ScanRejectedError(Exception):
    """The scan was refused. `result` says why; the router maps it to a status code."""

    def __init__(
        self,
        result: ScanResult,
        *,
        ticket_id: int | None = None,
        event_id: int | None = None,
        record: bool = True,
    ) -> None:
        super().__init__(MESSAGES[result])
        self.result = result
        self.ticket_id = ticket_id
        self.event_id = event_id
        self.record = record  # False for garbage input: nothing worth auditing

class CheckInNotOpenError(Exception):
    """Too early to admit anyone. The ticket itself is fine, so nothing is logged against it."""

def _now() -> datetime:
    return datetime.now(UTC)


def _may_scan(staff: User, ticket: Ticket) -> bool:
    """Admins may scan any event. Organizers only their own."""
    return staff.role == UserRole.ADMIN or ticket.event.organizer_id == staff.id


def _ineligible(ticket: Ticket, now: datetime) -> ScanResult | None:
    """Why this ticket cannot enter right now, or None if it can. Pure logic."""
    if ticket.status == TicketStatus.CANCELLED or ticket.event.status == EventStatus.CANCELLED:
        return ScanResult.CANCELLED
    if ticket.status == TicketStatus.CHECKED_IN:
        return ScanResult.ALREADY_CHECKED_IN
    if ticket.event.status == EventStatus.COMPLETED or ticket.event.end_datetime <= now:
        return ScanResult.EXPIRED  # derived: nothing marks events finished until Phase 7
    return None


def _resolve(db: Session, staff: User, raw: str, event_id: int | None, *, lock: bool) -> Ticket:
    """Find the ticket and run every check. Raises ScanRejectedError; never writes anything."""
    token = ticket_qr.parse_scanned_payload(raw)
    if token is None:
        raise ScanRejectedError(ScanResult.INVALID, record=False)  # not even shaped like a token

    ticket = ticket_repository.get_by_token_hash(db, ticket_qr.hash_qr_token(token), for_update=lock)
    if ticket is None or not ticket_qr.token_matches_hash(token, ticket.qr_token_hash):
        raise ScanRejectedError(ScanResult.INVALID)

    ids = {"ticket_id": ticket.id, "event_id": ticket.event_id}
    if not _may_scan(staff, ticket):  # BEFORE anything else is revealed about the ticket
        raise ScanRejectedError(ScanResult.UNAUTHORIZED, **ids)
    if event_id is not None and event_id != ticket.event_id:
        raise ScanRejectedError(ScanResult.EVENT_MISMATCH, **ids)
    problem = _ineligible(ticket, _now())  # time is read AFTER the lock was taken
    if problem is not None:
        raise ScanRejectedError(problem, **ids)
    hours = get_settings().checkin_opens_hours_before
    if _now() < ticket.event.start_datetime - timedelta(hours=hours):
        raise CheckInNotOpenError(f"Check-in opens {hours} hour(s) before the event starts")
    return ticket


def validate(db: Session, staff: User, raw: str, event_id: int | None = None) -> Ticket:
    """Read-only: would this ticket be accepted right now? Changes nothing, locks nothing, logs nothing."""
    return _resolve(db, staff, raw, event_id, lock=False)


def _record_rejection(db: Session, exc: ScanRejectedError, staff_id: int) -> None:
    """Write the audit row for a refused scan. Best effort: it must never hide the real answer."""
    db.rollback()  # first release the ticket lock, so waiting scanners are not held up by the audit
    if not exc.record:
        return
    try:
        ticket_repository.add_scan_log(
            db, ticket_id=exc.ticket_id, event_id=exc.event_id, scanned_by_id=staff_id, result=exc.result
        )
        db.commit()
    except SQLAlchemyError:
        logger.exception("Could not record a rejected scan")
        db.rollback()


def check_in(db: Session, staff: User, raw: str, event_id: int | None = None) -> Ticket:
    """Atomically admit one ticket. Exactly one of any number of simultaneous scans succeeds."""
    staff_id = staff.id  # read once: a rollback below expires loaded objects
    ticket_id: int | None = None
    try:
        ticket = _resolve(db, staff, raw, event_id, lock=True)  # the row stays locked from here
        ticket_id = ticket.id
        ticket.status = TicketStatus.CHECKED_IN
        ticket.checked_in_at = _now()
        ticket.checked_in_by_id = staff_id
        ticket_repository.add_scan_log(
            db, ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff_id, result=ScanResult.CHECKED_IN
        )
        db.commit()  # ticket change + audit row together, then the lock is released
        return ticket
    except ScanRejectedError as exc:
        _record_rejection(db, exc, staff_id)
        raise
    except IntegrityError:
        # The partial unique index fired: someone else already checked this ticket in.
        db.rollback()
        rejected = ScanRejectedError(ScanResult.ALREADY_CHECKED_IN, ticket_id=ticket_id)
        _record_rejection(db, rejected, staff_id)
        raise rejected from None
    except Exception:
        db.rollback()  # nothing partial: the ticket stays valid and can be scanned again
        raise