from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.event import Event


class TicketType(Base):
    __tablename__ = "ticket_types"
    __table_args__ = (
        CheckConstraint("price_paise >= 0", name="price_non_negative"),
        CheckConstraint("quantity_total >= 0", name="quantity_total_non_negative"),
        CheckConstraint("quantity_reserved >= 0", name="quantity_reserved_non_negative"),
        CheckConstraint("quantity_sold >= 0", name="quantity_sold_non_negative"),
        # The anti-overselling backstop: whatever the code does, this must hold.
        CheckConstraint(
            "quantity_reserved + quantity_sold <= quantity_total",
            name="inventory_within_total",
        ),
        CheckConstraint(
            "sale_starts_at IS NULL OR sale_ends_at IS NULL OR sale_ends_at > sale_starts_at",
            name="sale_window_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="RESTRICT"))

    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    # Integer paise (1 rupee = 100 paise): no floating point, matches Razorpay.
    price_paise: Mapped[int] = mapped_column()

    quantity_total: Mapped[int] = mapped_column()
    quantity_reserved: Mapped[int] = mapped_column(default=0, server_default="0")
    quantity_sold: Mapped[int] = mapped_column(default=0, server_default="0")

    sale_starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sale_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    event: Mapped[Event] = relationship()

    @property
    def quantity_available(self) -> int:
        return self.quantity_total - self.quantity_reserved - self.quantity_sold

    def is_sales_open(self, now: datetime) -> bool:
        """Active and inside its sale window. Stock is checked separately."""
        if not self.is_active:
            return False
        if self.sale_starts_at is not None and now < self.sale_starts_at:
            return False
        if self.sale_ends_at is not None and now >= self.sale_ends_at:
            return False
        return True

    def is_on_sale(self, now: datetime) -> bool:
        """Ticket-type-level check (the event itself is checked separately)."""
        return self.is_sales_open(now) and self.quantity_available > 0

    def __repr__(self) -> str:
        return f"<TicketType id={self.id} event_id={self.event_id} name={self.name!r}>"


# One name per event, case-insensitively. Its leading column (event_id) also serves
# "all ticket types of event N", so no separate index on event_id is needed.
Index(
    "uq_ticket_types_event_name_lower",
    TicketType.event_id,
    func.lower(TicketType.name),
    unique=True,
)