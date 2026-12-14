from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.database.session import DbSession
from app.dependencies.auth import CustomerUser
from app.schemas.booking import BookingCreate, BookingRead
from app.schemas.common import Page
from app.services import booking_service

from app.services.booking_status import InvalidBookingTransitionError

router = APIRouter(prefix="/bookings", tags=["Bookings"])


@router.post("", response_model=BookingRead, status_code=status.HTTP_201_CREATED)
def create_booking(payload: BookingCreate, customer: CustomerUser, db: DbSession):
    """Hold tickets for a published event. The server computes prices and the total."""
    try:
        booking = booking_service.create_booking(db, customer, payload)
    except (
        booking_service.TicketTypeDoesNotExistError,
        booking_service.BookingValidationError,
    ) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except booking_service.EventNotBookableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except booking_service.TicketsNotOnSaleError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except booking_service.InsufficientInventoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "shortages": exc.shortages},
        )
    return BookingRead.model_validate(booking)


@router.get("", response_model=Page[BookingRead])
def list_my_bookings(
    customer: CustomerUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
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
def get_booking(booking_id: int, customer: CustomerUser, db: DbSession):
    try:
        booking = booking_service.get_customer_booking(db, customer, booking_id)
    except booking_service.BookingNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return BookingRead.model_validate(booking)

@router.post("/{booking_id}/cancel", response_model=BookingRead)
def cancel_booking(booking_id: int, customer: CustomerUser, db: DbSession):
    """Cancel your own pending or confirmed booking and release its tickets."""
    try:
        booking = booking_service.cancel_booking(db, customer, booking_id)
    except booking_service.BookingNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    except InvalidBookingTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return BookingRead.model_validate(booking)