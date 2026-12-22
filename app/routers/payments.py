from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from starlette.background import BackgroundTask
from app.core.config import get_settings
from app.database.session import DbSession
from app.dependencies.auth import CustomerUser
from app.schemas.common import PathId
from app.schemas.payment import PaymentOrderRead, PaymentVerifyRead, PaymentVerifyRequest
from app.services import booking_service, payment_gateway, payment_service, refund_service
from app.services.payment_service import SettleKind
from fastapi.responses import JSONResponse

from app.dependencies.rate_limit import limit_by_user

router = APIRouter(tags=["Payments"])

# The override key in tests is the ORIGINAL get_gateway function, so depend on it directly.
Gateway = Annotated[payment_gateway.PaymentGateway, Depends(payment_gateway.get_gateway)]


@router.post(
    "/bookings/{booking_id}/payments",
    response_model=PaymentOrderRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[limit_by_user("payment")],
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

@router.post("/payments/verify", response_model=PaymentVerifyRead)
def verify_payment(
    payload: PaymentVerifyRequest, customer: CustomerUser, db: DbSession, gateway: Gateway, response: Response
):
    """Confirm a Checkout payment. The booking is confirmed only after the signature AND the
    provider's own record say the money was captured."""
    try:
        settlement = payment_service.verify_payment(
            db, gateway, customer, payload.razorpay_order_id, payload.razorpay_payment_id,
            payload.razorpay_signature,
        )
    except payment_service.PaymentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    except payment_service.InvalidSignatureError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid payment signature")
    except payment_service.PaymentMismatchError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Payment does not match this order")
    except payment_service.PaymentNotCompletedError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The payment has not been completed")
    except payment_service.PaymentNotCapturedYetError:
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"detail": "Payment authorized; the booking confirms automatically once it is captured"},
        )
    except payment_gateway.GatewayError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The payment provider is unavailable. Please retry.")

    if settlement.kind == SettleKind.UNFULFILLED:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "Your payment was received but this booking could no longer be confirmed. A refund has been queued."},
            background=BackgroundTask(refund_service.process_pending_refunds_task),
        )
    response.headers["Cache-Control"] = "no-store"
    return PaymentVerifyRead(
        payment_id=settlement.payment.id,
        booking_id=settlement.booking.id,
        booking_reference=settlement.booking.reference,
        payment_status=settlement.payment.status,
        booking_status=settlement.booking.status,
    )