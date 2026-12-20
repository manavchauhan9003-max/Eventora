"""Read-only ticket views for organizers and admins. Nothing here changes data.

Organizers get 404 (not 403) for events that are not theirs, like every other event route,
so event IDs cannot be enumerated."""
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.event import Event, EventStatus
from app.models.ticket import Ticket, TicketDisplayStatus, TicketStatus
from app.models.user import User, UserRole
from app.repositories import event_repository, ticket_repository
from app.schemas.ticket import ScanLogRead
from app.services.event_service import EventNotFoundError


def _now() -> datetime:
    return datetime.now(UTC)


def _ended(event: Event, now: datetime) -> bool:
    """Same rule as check-in: a finished event's valid tickets are 'expired'."""
    return event.status == EventStatus.COMPLETED or event.end_datetime <= now


def get_event_for_staff(db: Session, staff: User, event_id: int) -> Event:
    event = event_repository.get_by_id(db, event_id)
    if event is None or not (staff.role == UserRole.ADMIN or event.organizer_id == staff.id):
        raise EventNotFoundError  # missing and not-yours look identical
    return event


def list_event_tickets(
    db: Session, staff: User, event_id: int, status: TicketDisplayStatus | None, page: int, page_size: int
) -> tuple[list[Ticket], int]:
    event = get_event_for_staff(db, staff, event_id)
    ended = _ended(event, _now())

    stored: TicketStatus | None = None
    if status is not None:
        # 'valid' and 'expired' are both stored as valid; the event's end time tells them apart.
        if (status == TicketDisplayStatus.VALID and ended) or (status == TicketDisplayStatus.EXPIRED and not ended):
            return [], 0
        stored = TicketStatus.VALID if status == TicketDisplayStatus.EXPIRED else TicketStatus(status.value)
    return ticket_repository.list_for_event(
        db, event.id, stored_status=stored, offset=(page - 1) * page_size, limit=page_size
    )


def check_in_stats(db: Session, staff: User, event_id: int) -> dict:
    event = get_event_for_staff(db, staff, event_id)
    ended = _ended(event, _now())

    totals = {status: 0 for status in TicketStatus}
    per_type: dict[int, dict] = {}
    for type_id, name, status, count in ticket_repository.counts_by_type_and_status(db, event.id):
        totals[status] += count
        entry = per_type.setdefault(
            type_id, {"ticket_type_id": type_id, "ticket_type_name": name, "issued": 0, "checked_in": 0}
        )
        entry["issued"] += count
        if status == TicketStatus.CHECKED_IN:
            entry["checked_in"] += count

    total = sum(totals.values())
    admissible = total - totals[TicketStatus.CANCELLED]
    return {
        "event_id": event.id,
        "total_tickets": total,
        "valid": 0 if ended else totals[TicketStatus.VALID],
        "checked_in": totals[TicketStatus.CHECKED_IN],
        "cancelled": totals[TicketStatus.CANCELLED],
        "expired": totals[TicketStatus.VALID] if ended else 0,
        "attendance_rate": round(totals[TicketStatus.CHECKED_IN] / admissible, 4) if admissible else 0.0,
        "by_ticket_type": list(per_type.values()),
    }


def list_check_ins(
    db: Session, staff: User, event_id: int, page: int, page_size: int
) -> tuple[list[ScanLogRead], int]:
    event = get_event_for_staff(db, staff, event_id)
    rows, total = ticket_repository.list_scans_for_event(
        db, event.id, offset=(page - 1) * page_size, limit=page_size
    )
    return [
        ScanLogRead(
            id=log.id,
            ticket_id=log.ticket_id,
            ticket_code=code,
            result=log.result,
            scanned_by_id=log.scanned_by_id,
            scanned_by_name=name,
            scanned_at=log.scanned_at,
        )
        for log, code, name in rows
    ], total


def admin_stats(db: Session) -> dict:
    counts = ticket_repository.global_ticket_counts(db, _now())
    return {
        "total_tickets": counts["total"],
        "valid": counts["valid"],
        "checked_in": counts["checked_in"],
        "cancelled": counts["cancelled"],
        "expired": counts["expired"],
        "scans_by_result": ticket_repository.global_scan_counts(db),
    }