from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.database.session import DbSession
from app.dependencies.auth import OrganizerOrAdminUser
from app.models.ticket import TicketDisplayStatus
from app.schemas.common import Page, PathId
from app.schemas.ticket import CheckInStatsRead, OrganizerTicketRead, ScanLogRead
from app.services import ticket_report_service
from app.services.event_service import EventNotFoundError

router = APIRouter(prefix="/events", tags=["Event tickets (organizer)"])


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")


@router.get("/{event_id}/tickets", response_model=Page[OrganizerTicketRead])
def list_event_tickets(
    event_id: PathId,
    staff: OrganizerOrAdminUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[TicketDisplayStatus | None, Query(alias="status")] = None,
):
    """Tickets of your own event (admins: any event). Shows no buyer information."""
    try:
        tickets, total = ticket_report_service.list_event_tickets(db, staff, event_id, status_filter, page, page_size)
    except EventNotFoundError:
        raise _not_found()
    return Page[OrganizerTicketRead](
        items=[OrganizerTicketRead.model_validate(t) for t in tickets], total=total, page=page, page_size=page_size
    )


@router.get("/{event_id}/check-in-stats", response_model=CheckInStatsRead)
def event_check_in_stats(event_id: PathId, staff: OrganizerOrAdminUser, db: DbSession):
    """How many tickets are valid, checked in, cancelled or expired, in total and per ticket type."""
    try:
        stats = ticket_report_service.check_in_stats(db, staff, event_id)
    except EventNotFoundError:
        raise _not_found()
    return CheckInStatsRead.model_validate(stats)


@router.get("/{event_id}/check-ins", response_model=Page[ScanLogRead])
def event_check_in_history(
    event_id: PathId,
    staff: OrganizerOrAdminUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Every scan at this event, newest first: successful and refused."""
    try:
        scans, total = ticket_report_service.list_check_ins(db, staff, event_id, page, page_size)
    except EventNotFoundError:
        raise _not_found()
    return Page[ScanLogRead](items=scans, total=total, page=page, page_size=page_size)