from fastapi import APIRouter, HTTPException, Response, status

from app.database.session import DbSession
from app.dependencies.auth import OrganizerOrAdminUser
from app.models.ticket import ScanResult, Ticket
from app.schemas.ticket import TicketScanRead, TicketScanRequest
from app.services import checkin_service

from app.dependencies.rate_limit import limit_by_user

router = APIRouter(prefix="/tickets", tags=["Ticket check-in"])

_STATUS_FOR: dict[ScanResult, int] = {
    ScanResult.INVALID: status.HTTP_404_NOT_FOUND,
    ScanResult.UNAUTHORIZED: status.HTTP_403_FORBIDDEN,
    ScanResult.EVENT_MISMATCH: 422,
    ScanResult.ALREADY_CHECKED_IN: status.HTTP_409_CONFLICT,
    ScanResult.CANCELLED: status.HTTP_409_CONFLICT,
    ScanResult.EXPIRED: status.HTTP_409_CONFLICT,
}


def _rejection(exc: checkin_service.ScanRejectedError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_FOR[exc.result],
        detail={"code": exc.result.value, "message": str(exc)},
    )

def _not_open(exc: checkin_service.CheckInNotOpenError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": "not_open_yet", "message": str(exc)},
    )

def _scan_read(ticket: Ticket, result: str) -> TicketScanRead:
    return TicketScanRead(
        result=result,
        ticket_code=ticket.ticket_code,
        ticket_type_name=ticket.ticket_type_name,
        event_id=ticket.event_id,
        event_title=ticket.event_title,
        status=ticket.display_status,
        checked_in_at=ticket.checked_in_at,
    )


@router.post("/validate", response_model=TicketScanRead, dependencies=[limit_by_user("scan")])
def validate_ticket(payload: TicketScanRequest, staff: OrganizerOrAdminUser, db: DbSession, response: Response):
    """Would this QR code be accepted? Read-only: the ticket is NOT used up."""
    response.headers["Cache-Control"] = "no-store"
    try:
        ticket = checkin_service.validate(db, staff, payload.qr_token, payload.event_id)
    except checkin_service.ScanRejectedError as exc:
        raise _rejection(exc)
    except checkin_service.CheckInNotOpenError as exc:
        raise _not_open(exc)
    return _scan_read(ticket, "valid")


@router.post("/check-in", response_model=TicketScanRead, dependencies=[limit_by_user("scan")])
def check_in_ticket(payload: TicketScanRequest, staff: OrganizerOrAdminUser, db: DbSession, response: Response):
    """Admit one ticket. Atomic: of any number of simultaneous scans, exactly one succeeds."""
    response.headers["Cache-Control"] = "no-store"
    try:
        ticket = checkin_service.check_in(db, staff, payload.qr_token, payload.event_id)
    except checkin_service.ScanRejectedError as exc:
        raise _rejection(exc)
    except checkin_service.CheckInNotOpenError as exc:
        raise _not_open(exc)
    return _scan_read(ticket, "checked_in")