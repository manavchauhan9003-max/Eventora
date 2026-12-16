from pydantic import AwareDatetime, BaseModel

from app.models.payment import PaymentStatus


class PaymentOrderRead(BaseModel):
    """What the browser needs to open Razorpay Checkout. Contains no secrets."""

    payment_id: int
    booking_id: int
    booking_reference: str
    status: PaymentStatus
    amount_paise: int
    currency: str
    razorpay_key_id: str       # public identifier, safe for the frontend
    razorpay_order_id: str
    hold_expires_at: AwareDatetime