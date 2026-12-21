from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.category import Category
from app.models.user import User


class EventStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    PUBLISHED = "published"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


# Built from the enum so the database check can never drift from the Python values.
_STATUS_VALUES = ", ".join(f"'{status.value}'" for status in EventStatus)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("end_datetime > start_datetime", name="end_after_start"),
        CheckConstraint(f"status IN ({_STATUS_VALUES})", name="status_valid"),
        CheckConstraint(
            "status <> 'rejected' "
            "OR (rejection_reason IS NOT NULL AND length(btrim(rejection_reason)) > 0)",
            name="rejection_reason_required",
        ),
        CheckConstraint(
            "status <> 'published' OR published_at IS NOT NULL",
            name="published_at_set",
        ),
        # Serves the public listing (published + upcoming) and the admin pending queue.
        Index("ix_events_status_start_datetime", "status", "start_datetime"),
        # Serves case-insensitive city filtering.
        Index("ix_events_city_lower", func.lower(column("city"))),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    organizer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )

    title: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(220), unique=True)
    description: Mapped[str] = mapped_column(Text)

    venue_name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str] = mapped_column(String(300))
    city: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(100))

    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    banner_image_url: Mapped[str | None] = mapped_column(String(500))
    # IANA name. The instants are stored unambiguously; this says how to SHOW them.
    timezone: Mapped[str] = mapped_column(
        String(64), default="Asia/Kolkata", server_default="Asia/Kolkata"
    )

    status: Mapped[EventStatus] = mapped_column(
        Enum(
            EventStatus,
            native_enum=False,
            length=20,
            create_constraint=False,  # explicit CHECK above
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        default=EventStatus.DRAFT,
        server_default=EventStatus.DRAFT.value,
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)

    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    organizer: Mapped[User] = relationship(foreign_keys=[organizer_id])
    category: Mapped[Category] = relationship()

    def __repr__(self) -> str:
        return f"<Event id={self.id} status={self.status} title={self.title!r}>"