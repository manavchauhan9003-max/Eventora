from typing import Annotated
from urllib.parse import urlparse

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.models.event import EventStatus
from app.schemas.category import CategoryRead
from app.schemas.common import MAX_DB_INT

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=5000)]
Venue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Locality = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


def _require_http_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Must be an http or https URL")
    return value

def _require_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("Unknown time zone; use a name such as Asia/Kolkata") from None
    return value


TimezoneName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    AfterValidator(_require_timezone),
]

BannerUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    AfterValidator(_require_http_url),
]


class EventCreate(BaseModel):
    """No status, organizer_id or slug: the server decides those."""

    model_config = ConfigDict(extra="forbid")

    title: Title
    description: Description
    category_id: int = Field(gt=0,le=MAX_DB_INT)
    venue_name: Venue
    address: Address
    city: Locality
    state: Locality
    country: Locality
    start_datetime: AwareDatetime
    end_datetime: AwareDatetime
    banner_image_url: BannerUrl | None = None
    timezone: TimezoneName = "Asia/Kolkata"

    @model_validator(mode="after")
    def _end_after_start(self) -> "EventCreate":
        if self.end_datetime <= self.start_datetime:
            raise ValueError("end_datetime must be after start_datetime")
        return self


class EventUpdate(BaseModel):
    """Partial update: only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    description: Description | None = None
    category_id: int | None = Field(default=None, gt=0,le=MAX_DB_INT)
    venue_name: Venue | None = None
    address: Address | None = None
    city: Locality | None = None
    state: Locality | None = None
    country: Locality | None = None
    start_datetime: AwareDatetime | None = None
    end_datetime: AwareDatetime | None = None
    banner_image_url: BannerUrl | None = None
    timezone: TimezoneName | None = None 

    @model_validator(mode="after")
    def _validate_sent_fields(self) -> "EventUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        # Only the banner may be cleared with null.
        for name in self.model_fields_set - {"banner_image_url"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class PublicEventRead(BaseModel):
    """What any visitor may see. No organizer ID, no review data."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category: CategoryRead
    title: str
    slug: str
    description: str
    venue_name: str
    address: str
    city: str
    state: str
    country: str
    start_datetime: AwareDatetime
    end_datetime: AwareDatetime
    banner_image_url: str | None
    status: EventStatus
    published_at: AwareDatetime | None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    timezone: str


class EventRead(PublicEventRead):
    """Owner and admin view: adds ownership and review fields."""

    organizer_id: int
    rejection_reason: str | None
    submitted_at: AwareDatetime | None

class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Stripped first, so a reason of only spaces fails min_length.
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]


class AdminEventRead(EventRead):
    """Adds review audit fields. Never returned by public or organizer routes."""

    reviewed_by_id: int | None
    reviewed_at: AwareDatetime | None

class EventBannerUpdate(BaseModel):
    """Update or clear only an event's banner image URL."""

    model_config = ConfigDict(extra="forbid")

    banner_image_url: BannerUrl | None


class EventReschedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_datetime: AwareDatetime
    end_datetime: AwareDatetime

    @model_validator(mode="after")
    def _end_after_start(self) -> "EventReschedule":
        if self.end_datetime <= self.start_datetime:
            raise ValueError("end_datetime must be after start_datetime")
        return self