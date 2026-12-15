from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.booking import Booking


class PaymentStatus(StrEnum):
    INITIATED = "initiated"  # row written, Razorpay not called yet
    CREATED = "created"      # Razorpay order exists; the customer may pay (and retry)
    CAPTURED = "captured"    # money received
    REFUNDED = "refunded"    # fully refunded
    FAILED = "failed"        # the order could not be created
    CANCELLED = "cancelled"  # the booking ended before it was paid


class RefundStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"


class RefundReason(StrEnum):
    CUSTOMER_CANCEL = "customer_cancel"
    EVENT_CANCELLED = "event_cancelled"
    LATE_PAYMENT = "late_payment"


class WebhookEventStatus(StrEnum):
    RECEIVED = "received"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


def _in_list(enum_cls: type[StrEnum]) -> str:
    """'a', 'b', 'c': built from the enum so the database check never drifts from Python."""
    return ", ".join(f"'{member.value}'" for member in enum_cls)


def _enum_column(enum_cls: type[StrEnum], default: StrEnum):
    return mapped_column(
        Enum(
            enum_cls,
            native_enum=False,
            length=20,
            create_constraint=False,  # explicit CHECKs below
            values_callable=lambda cls: [m.value for m in cls],
        ),
        default=default,
        server_default=default.value,
    )


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint("currency = 'INR'", name="currency_inr"),
        CheckConstraint("provider = 'razorpay'", name="provider_valid"),
        CheckConstraint(f"status IN ({_in_list(PaymentStatus)})", name="status_valid"),
        CheckConstraint(
            "status NOT IN ('created', 'captured', 'refunded') OR provider_order_id IS NOT NULL",
            name="order_id_set",
        ),
        CheckConstraint(
            "status NOT IN ('captured', 'refunded') OR provider_payment_id IS NOT NULL",
            name="payment_id_set",
        ),
        CheckConstraint(
            "status NOT IN ('captured', 'refunded') OR captured_at IS NOT NULL",
            name="captured_at_set",
        ),
        # At most ONE live payment per booking. Dead attempts (failed, cancelled, ...) don't count.
        Index(
            "uq_payments_booking_live",
            "booking_id",
            unique=True,
            postgresql_where=text("status IN ('initiated', 'created')"),
        ),
        # "My payments, newest first". Its leading column also serves customer_id lookups.
        Index("ix_payments_customer_id_created_at", "customer_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="RESTRICT"), index=True
    )
    # Denormalized from the booking (the service sets it): one query for "my payments".
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))

    amount_paise: Mapped[int] = mapped_column()
    currency: Mapped[str] = mapped_column(String(3), default="INR", server_default="INR")
    provider: Mapped[str] = mapped_column(String(20), default="razorpay", server_default="razorpay")

    # NULL until Razorpay answers. A unique index never treats NULLs as equal.
    provider_order_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(64), unique=True)

    status: Mapped[PaymentStatus] = _enum_column(PaymentStatus, PaymentStatus.INITIATED)
    failure_reason: Mapped[str | None] = mapped_column(String(500))
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    booking: Mapped[Booking] = relationship()

    def __repr__(self) -> str:
        # Provider IDs are deliberately left out of logs.
        return f"<Payment id={self.id} booking_id={self.booking_id} status={self.status}>"


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint(f"status IN ({_in_list(RefundStatus)})", name="status_valid"),
        CheckConstraint(f"reason IN ({_in_list(RefundReason)})", name="reason_valid"),
        CheckConstraint(
            "status <> 'processed' "
            "OR (provider_refund_id IS NOT NULL AND processed_at IS NOT NULL)",
            name="processed_fields_set",
        ),
        # At most one refund that is pending or processed per payment (full refunds only).
        # A failed refund does not block a new attempt.
        Index(
            "uq_refunds_payment_active",
            "payment_id",
            unique=True,
            postgresql_where=text("status <> 'failed'"),
        ),
        # The refund processor's queue: WHERE status = 'pending' ORDER BY created_at.
        Index("ix_refunds_status_created_at", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"), index=True
    )
    amount_paise: Mapped[int] = mapped_column()  # equals the payment amount (service-enforced)
    reason: Mapped[RefundReason] = _enum_column(RefundReason, RefundReason.CUSTOMER_CANCEL)
    status: Mapped[RefundStatus] = _enum_column(RefundStatus, RefundStatus.PENDING)

    provider_refund_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    failure_reason: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    payment: Mapped[Payment] = relationship()

    def __repr__(self) -> str:
        return f"<Refund id={self.id} payment_id={self.payment_id} status={self.status}>"


class PaymentWebhookEvent(Base):
    """One row per Razorpay event. Stores a minimal extract, never the raw payload."""

    __tablename__ = "payment_webhook_events"
    __table_args__ = (
        CheckConstraint(f"status IN ({_in_list(WebhookEventStatus)})", name="status_valid"),
        CheckConstraint("attempts >= 1", name="attempts_positive"),
        CheckConstraint(
            "status NOT IN ('processed', 'ignored') OR processed_at IS NOT NULL",
            name="processed_at_set",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # From the x-razorpay-event-id header. The unique constraint IS the deduplication.
    provider_event_id: Mapped[str] = mapped_column(String(100), unique=True)
    event_type: Mapped[str] = mapped_column(String(100))
    provider_order_id: Mapped[str | None] = mapped_column(String(64))
    provider_payment_id: Mapped[str | None] = mapped_column(String(64))

    status: Mapped[WebhookEventStatus] = _enum_column(
        WebhookEventStatus, WebhookEventStatus.RECEIVED
    )
    error: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(default=1, server_default="1")  # deliveries seen

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"<PaymentWebhookEvent id={self.id} type={self.event_type!r} status={self.status}>"