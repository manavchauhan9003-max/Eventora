from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.event import Event
from app.models.ticket_type import TicketType
from app.models.user import User


class BookingStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


# Built from the enum so the database check can never drift from the Python values.
_STATUS_VALUES = ", ".join(f"'{status.value}'" for status in BookingStatus)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint(f"status IN ({_STATUS_VALUES})", name="status_valid"),
        CheckConstraint("total_paise >= 0", name="total_non_negative"),
        CheckConstraint("status <> 'confirmed' OR confirmed_at IS NOT NULL", name="confirmed_at_set"),
        CheckConstraint("status <> 'cancelled' OR cancelled_at IS NOT NULL", name="cancelled_at_set"),
        CheckConstraint("status <> 'expired' OR expired_at IS NOT NULL", name="expired_at_set"),
        # "My bookings, newest first". Its leading column also serves customer_id lookups.
        Index("ix_bookings_customer_id_created_at", "customer_id", "created_at"),
        # The expiry sweep: WHERE status = 'pending' AND expires_at <= now().
        Index("ix_bookings_status_expires_at", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(20), unique=True)

    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="RESTRICT"), index=True
    )

    status: Mapped[BookingStatus] = mapped_column(
        Enum(
            BookingStatus,
            native_enum=False,
            length=20,
            create_constraint=False,  # explicit CHECK above
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        default=BookingStatus.PENDING,
        server_default=BookingStatus.PENDING.value,
    )
    total_paise: Mapped[int] = mapped_column()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped[User] = relationship()
    event: Mapped[Event] = relationship()
    items: Mapped[list["BookingItem"]] = relationship(
        back_populates="booking",
        cascade="all, delete-orphan",
        passive_deletes=True,  # let PostgreSQL's ON DELETE CASCADE do the deleting
        order_by="BookingItem.id",
    )

    def __repr__(self) -> str:
        return f"<Booking id={self.id} reference={self.reference!r} status={self.status}>"


class BookingItem(Base):
    __tablename__ = "booking_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_paise >= 0", name="unit_price_non_negative"),
        CheckConstraint("line_total_paise = unit_price_paise * quantity", name="line_total_matches"),
        # One line per ticket type per booking. Its leading column (booking_id)
        # also serves "all items of booking N", so no separate index on booking_id.
        UniqueConstraint("booking_id", "ticket_type_id", name="uq_booking_items_booking_ticket_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"))
    ticket_type_id: Mapped[int] = mapped_column(
        ForeignKey("ticket_types.id", ondelete="RESTRICT"), index=True
    )

    quantity: Mapped[int] = mapped_column()
    # Snapshot taken at booking time: later price changes must not rewrite history.
    unit_price_paise: Mapped[int] = mapped_column()
    line_total_paise: Mapped[int] = mapped_column()

    booking: Mapped[Booking] = relationship(back_populates="items")
    ticket_type: Mapped[TicketType] = relationship()

    def __repr__(self) -> str:
        return f"<BookingItem id={self.id} ticket_type_id={self.ticket_type_id} qty={self.quantity}>"

    @property
    def ticket_type_name(self) -> str:
        """Lets response schemas read the name straight off the item."""
        return self.ticket_type.name
    