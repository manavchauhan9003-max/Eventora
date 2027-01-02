from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response, status, BackgroundTasks,Depends

from app.database.session import DbSession
from app.schemas.common import PathId, PageNumber, PageSize
from app.dependencies.auth import CustomerUser, require_verified_email
from app.schemas.booking import BookingCreate, BookingRead
from app.schemas.common import Page, PathId 
from app.services import booking_service, idempotency, refund_service
from app.services.booking_service import HoldExpiredError 
from app.services.booking_status import InvalidBookingTransitionError
from app.services import ticket_service
from app.utils.http import pdf_attachment
from datetime import UTC, datetime
from app.dependencies.rate_limit import limit_by_user


router = APIRouter(prefix="/bookings", tags=["Bookings"])


IdempotencyKey = Annotated[
    str | None,
    Header(
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="Unique per booking attempt. Retrying with the same key returns the same booking.",
    ),
]


@router.post("",response_model=BookingRead,status_code=status.HTTP_201_CREATED,dependencies=[limit_by_user("booking"), Depends(require_verified_email)],)
def create_booking(
    payload: BookingCreate,
    customer: CustomerUser,
    db: DbSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
):
    """Hold tickets for a published event. The server computes prices and the total."""
    try:
        booking, replayed = booking_service.create_booking_idempotent(
            db, customer, payload, idempotency_key
        )
    except idempotency.IdempotencyConflictError:
        raise HTTPException(
            status_code=422,
            detail="This Idempotency-Key was already used with a different request",
        )
    except idempotency.RequestInProgressError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A request with this Idempotency-Key is still being processed",
        )
    except (
        booking_service.TicketTypeDoesNotExistError,
        booking_service.BookingValidationError,
    ) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except (
        booking_service.EventNotBookableError,
        booking_service.TicketsNotOnSaleError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except booking_service.TooManyPendingBookingsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except booking_service.InsufficientInventoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "shortages": exc.shortages},
        )

    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replay"] = "true"
    return BookingRead.model_validate(booking)


@router.get("", response_model=Page[BookingRead])
def list_my_bookings(
    customer: CustomerUser,
    db: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
):
    """Your own bookings, newest first."""
    bookings, total = booking_service.list_customer_bookings(db, customer, page, page_size)
    return Page[BookingRead](
        items=[BookingRead.model_validate(b) for b in bookings],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{booking_id}", response_model=BookingRead)
def get_booking(booking_id: PathId, customer: CustomerUser, db: DbSession):
    try:
        booking = booking_service.get_customer_booking(db, customer, booking_id)
    except booking_service.BookingNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return BookingRead.model_validate(booking)


@router.get(
    "/{booking_id}/tickets/download",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def download_booking_tickets(booking_id: PathId, customer: CustomerUser, db: DbSession):
    """Every usable ticket of your booking in one PDF (one page per ticket)."""
    try:
        document = ticket_service.render_booking_pdf(db, customer, booking_id, datetime.now(UTC))
    except ticket_service.TicketNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    except ticket_service.TicketNotDownloadableError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This booking has no downloadable tickets (it is unpaid, cancelled or expired)",
        )
    return pdf_attachment(document.content, document.filename)


@router.post("/{booking_id}/cancel", response_model=BookingRead)
def cancel_booking(booking_id: PathId, customer: CustomerUser, db: DbSession, background_tasks: BackgroundTasks):
    """Cancel your own booking. A paid booking is refunded in full until its event starts."""
    try:
        booking = booking_service.cancel_booking(db, customer, booking_id)
    except booking_service.BookingNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    except InvalidBookingTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except booking_service.TicketAlreadyUsedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A ticket from this booking has already been used; it can no longer be cancelled",
        )
    except booking_service.CancellationWindowClosedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The event has already started; this booking can no longer be cancelled",
        )
    background_tasks.add_task(refund_service.process_pending_refunds_task)
    return BookingRead.model_validate(booking)

@router.post("/{booking_id}/confirm-free", response_model=BookingRead)
def confirm_free_booking(booking_id: PathId, customer: CustomerUser, db: DbSession):
    """Confirm a pending booking whose total is 0 (no payment needed)."""
    try:
        booking = booking_service.confirm_free_booking(db, customer, booking_id)
    except booking_service.BookingNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    except booking_service.BookingValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except booking_service.HoldExpiredError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The hold on these tickets has expired")
    except InvalidBookingTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return BookingRead.model_validate(booking)