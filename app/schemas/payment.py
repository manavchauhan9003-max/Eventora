from pydantic import AwareDatetime, BaseModel

from app.models.payment import PaymentStatus

from pydantic import BaseModel, ConfigDict, Field  # extend the existing import
from app.models.booking import BookingStatus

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



class PaymentVerifyRequest(BaseModel):
    """The three values Razorpay Checkout returns to the browser."""

    model_config = ConfigDict(extra="forbid")

    razorpay_order_id: str = Field(pattern=r"^order_[A-Za-z0-9]{1,50}$")
    razorpay_payment_id: str = Field(pattern=r"^pay_[A-Za-z0-9]{1,50}$")
    razorpay_signature: str = Field(pattern=r"^[0-9a-fA-F]{64}$")  # SHA-256 hex


class PaymentVerifyRead(BaseModel):
    payment_id: int
    booking_id: int
    booking_reference: str
    payment_status: PaymentStatus
    booking_status: BookingStatus

from app.models.payment import RefundReason, RefundStatus


class RefundRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    payment_id: int
    amount_paise: int
    reason: RefundReason
    status: RefundStatus
    provider_refund_id: str | None
    failure_reason: str | None
    attempts: int
    created_at: AwareDatetime
    processed_at: AwareDatetime | None