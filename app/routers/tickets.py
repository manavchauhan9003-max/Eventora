from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.dependencies.auth import CustomerUser
from app.database.session import DbSession
from app.schemas.common import MAX_DB_INT, Page, PathId, PageNumber, PageSize
from app.schemas.ticket import TicketRead
from app.services import ticket_service
from app.utils.http import pdf_attachment, png_inline

router = APIRouter(prefix="/tickets", tags=["Tickets"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
_NOT_DOWNLOADABLE = HTTPException(
    status_code=status.HTTP_409_CONFLICT, detail="This ticket was cancelled and cannot be downloaded"
)


# NOTE: "/me" must be declared before "/{ticket_id}", or "me" would be parsed as an id.
@router.get("/me", response_model=Page[TicketRead])
def list_my_tickets(
    customer: CustomerUser,
    db: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    booking_id: Annotated[int | None, Query(gt=0, le=MAX_DB_INT)] = None,
):
    """Your own tickets, newest booking first. Optionally only those of one booking."""
    now = datetime.now(UTC)
    tickets, total = ticket_service.list_customer_tickets(db, customer, page, page_size, booking_id)
    return Page[TicketRead](
        items=[ticket_service.to_read_schema(t, now) for t in tickets],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{ticket_id}", response_model=TicketRead)
def get_my_ticket(ticket_id: PathId, customer: CustomerUser, db: DbSession):
    try:
        ticket = ticket_service.get_customer_ticket(db, customer, ticket_id)
    except ticket_service.TicketNotFoundError:
        raise _NOT_FOUND
    return ticket_service.to_read_schema(ticket, datetime.now(UTC))


@router.get("/{ticket_id}/qr", response_class=Response, responses={200: {"content": {"image/png": {}}}})
def get_my_ticket_qr(ticket_id: PathId, customer: CustomerUser, db: DbSession):
    """Your ticket's signed QR code as a PNG image for quick gate scanning."""
    try:
        content = ticket_service.render_ticket_qr_png(db, customer, ticket_id)
    except ticket_service.TicketNotFoundError:
        raise _NOT_FOUND
    except ticket_service.TicketNotDownloadableError:
        raise _NOT_DOWNLOADABLE
    return png_inline(content)


@router.get("/{ticket_id}/download", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def download_my_ticket(ticket_id: PathId, customer: CustomerUser, db: DbSession):
    """Your ticket as a PDF, with its QR code."""
    try:
        document = ticket_service.render_ticket_pdf(db, customer, ticket_id, datetime.now(UTC))
    except ticket_service.TicketNotFoundError:
        raise _NOT_FOUND
    except ticket_service.TicketNotDownloadableError:
        raise _NOT_DOWNLOADABLE
    return pdf_attachment(document.content, document.filename)