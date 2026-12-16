from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.core.config import get_settings
from app.database.session import DbSession
from app.dependencies.auth import CustomerUser
from app.schemas.common import PathId
from app.schemas.payment import PaymentOrderRead
from app.services import booking_service, payment_gateway, payment_service

router = APIRouter(tags=["Payments"])

# The override key in tests is the ORIGINAL get_gateway function, so depend on it directly.
Gateway = Annotated[payment_gateway.PaymentGateway, Depends(payment_gateway.get_gateway)]


@router.post(
    "/bookings/{booking_id}/payments",
    response_model=PaymentOrderRead,
    status_code=status.HTTP_201_CREATED,
)
def create_payment_order(
    booking_id: PathId,
    customer: CustomerUser,
    db: DbSession,
    gateway: Gateway,
    response: Response,
):
    """Create (or return) the Razorpay order for your pending booking. Takes no body: the amount
    always comes from the booking."""
    try:
        result = payment_service.create_payment_order(db, gateway, customer, booking_id)
    except booking_service.BookingNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    except payment_service.BookingNotPayableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except payment_service.PaymentInProgressError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A payment for this booking is being set up. Retry in a few seconds.",
        )
    except payment_gateway.GatewayError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment provider is unavailable. Please try again.",
        )

    response.headers["Cache-Control"] = "no-store"
    if result.replayed:
        response.status_code = status.HTTP_200_OK
    payment, booking = result.payment, result.booking
    return PaymentOrderRead(
        payment_id=payment.id,
        booking_id=booking.id,
        booking_reference=booking.reference,
        status=payment.status,
        amount_paise=payment.amount_paise,
        currency=payment.currency,
        razorpay_key_id=get_settings().razorpay_key_id,
        razorpay_order_id=payment.provider_order_id,
        hold_expires_at=booking.expires_at,
    )