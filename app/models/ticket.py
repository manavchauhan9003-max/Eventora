from datetime import UTC,datetime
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.booking import Booking, BookingItem
from app.models.event import Event
from app.models.ticket_type import TicketType
from app.models.user import User


class TicketStatus(StrEnum):
    VALID = "valid"
    CHECKED_IN = "checked_in"
    CANCELLED = "cancelled"
    # There is deliberately NO stored "expired" status: nothing marks events as finished
    # until Phase 7 (Celery), so a ticket is "expired" when its event's end time has passed.
    # That is derived at read time (see ticket_service), never written to the database.

class TicketDisplayStatus(StrEnum):
    """What the API shows: the stored statuses plus 'expired', which is derived, never stored."""

    VALID = "valid"
    CHECKED_IN = "checked_in"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ScanResult(StrEnum):
    """The outcome of one check-in attempt, kept for audit."""

    CHECKED_IN = "checked_in"
    ALREADY_CHECKED_IN = "already_checked_in"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    EVENT_MISMATCH = "event_mismatch"
    UNAUTHORIZED = "unauthorized"
    INVALID = "invalid"  # the QR token matched no ticket


def _in_list(enum_cls: type[StrEnum]) -> str:
    """'a', 'b', 'c': built from the enum so the database check never drifts from Python."""
    return ", ".join(f"'{member.value}'" for member in enum_cls)


def _enum_column(enum_cls: type[StrEnum], default: StrEnum | None = None):
    kwargs = {}
    if default is not None:
        kwargs = {"default": default, "server_default": default.value}
    return mapped_column(
        Enum(
            enum_cls,
            native_enum=False,
            length=20,
            create_constraint=False,  # explicit CHECKs below
            values_callable=lambda cls: [m.value for m in cls],
        ),
        **kwargs,
    )


class Ticket(Base):
    """One admission. A booking of 3 tickets produces 3 rows, each with its own QR token."""

    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint(f"status IN ({_in_list(TicketStatus)})", name="status_valid"),
        CheckConstraint("sequence_no > 0", name="sequence_no_positive"),
        # SHA-256 hex digest: always exactly 64 characters.
        CheckConstraint("length(qr_token_hash) = 64", name="qr_token_hash_length"),
        CheckConstraint(
            "status <> 'checked_in' OR (checked_in_at IS NOT NULL AND checked_in_by_id IS NOT NULL)",
            name="checked_in_fields_set",
        ),
        CheckConstraint("status <> 'cancelled' OR cancelled_at IS NOT NULL", name="cancelled_at_set"),
        # Idempotent issuance backstop: ticket N of a booking line can exist only once.
        UniqueConstraint("booking_item_id", "sequence_no", name="uq_tickets_booking_item_sequence"),
        # "My tickets, newest first". Its leading column also serves customer_id lookups.
        Index("ix_tickets_customer_id_issued_at", "customer_id", "issued_at"),
        # Organizer views and check-in statistics: WHERE event_id = ? [AND status = ?].
        Index("ix_tickets_event_id_status", "event_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="RESTRICT"), index=True
    )
    booking_item_id: Mapped[int] = mapped_column(ForeignKey("booking_items.id", ondelete="RESTRICT"))
    ticket_type_id: Mapped[int] = mapped_column(ForeignKey("ticket_types.id", ondelete="RESTRICT"))
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="RESTRICT"))
    # Denormalized from the booking (the service sets it): one query for "my tickets".
    customer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))

    # Printed on the ticket for humans. NOT a credential: every endpoint checks ownership.
    ticket_code: Mapped[str] = mapped_column(String(20), unique=True)
    sequence_no: Mapped[int] = mapped_column()  # 1..quantity within its booking item
    # SHA-256 of the QR token. The raw token is never stored. Unique = the lookup index.
    qr_token_hash: Mapped[str] = mapped_column(String(64), unique=True)

    status: Mapped[TicketStatus] = _enum_column(TicketStatus, TicketStatus.VALID)

    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_in_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    booking: Mapped[Booking] = relationship()
    booking_item: Mapped[BookingItem] = relationship()
    ticket_type: Mapped[TicketType] = relationship()
    event: Mapped[Event] = relationship()
    customer: Mapped[User] = relationship(foreign_keys=[customer_id])
    checked_in_by: Mapped[User | None] = relationship(foreign_keys=[checked_in_by_id])

    def __repr__(self) -> str:
        # The token hash is deliberately left out of logs.
        return f"<Ticket id={self.id} code={self.ticket_code!r} status={self.status}>"
    
    def display_status_at(self, now: datetime) -> TicketDisplayStatus:
        """A valid ticket whose event has ended is 'expired'. Everything else shows as stored."""
        if self.status == TicketStatus.VALID and self.event.end_datetime <= now:
            return TicketDisplayStatus.EXPIRED
        return TicketDisplayStatus(self.status.value)

    # Read-only helpers so response schemas can read plain names straight off the ticket
    # (the same trick as BookingItem.ticket_type_name).
    @property
    def display_status(self) -> TicketDisplayStatus:
        return self.display_status_at(datetime.now(UTC))

    @property
    def booking_reference(self) -> str:
        return self.booking.reference

    @property
    def ticket_type_name(self) -> str:
        return self.ticket_type.name

    @property
    def event_title(self) -> str:
        return self.event.title

    @property
    def event_start_datetime(self) -> datetime:
        return self.event.start_datetime

    @property
    def event_end_datetime(self) -> datetime:
        return self.event.end_datetime

    @property
    def venue_name(self) -> str:
        return self.event.venue_name


class TicketScanLog(Base):
    """Append-only audit of check-in attempts, successful or not. Never updated or deleted."""

    __tablename__ = "ticket_scan_logs"
    __table_args__ = (
        CheckConstraint(f"result IN ({_in_list(ScanResult)})", name="result_valid"),
        # The database itself guarantees ONE successful check-in per ticket, even if the
        # application logic had a bug.
        Index(
            "uq_ticket_scan_logs_ticket_checked_in",
            "ticket_id",
            unique=True,
            postgresql_where=text("result = 'checked_in'"),
        ),
        # Organizer history: "scans for event N, newest first".
        Index("ix_ticket_scan_logs_event_id_scanned_at", "event_id", "scanned_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # NULL when the QR token matched no ticket.
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id", ondelete="RESTRICT"))
    # The event of the ticket (NULL for an unknown token). Not the scanner's selected event.
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="RESTRICT"))
    scanned_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))

    result: Mapped[ScanResult] = _enum_column(ScanResult)
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        return f"<TicketScanLog id={self.id} ticket_id={self.ticket_id} result={self.result}>"