from enum import StrEnum
from pydantic import AwareDatetime, BaseModel,  ConfigDict, Field
from typing import Literal
from app.schemas.common import MAX_DB_INT

class TicketDisplayStatus(StrEnum):
    """What clients see. Superset of the stored TicketStatus: adds the derived `expired`."""

    VALID = "valid"
    CHECKED_IN = "checked_in"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class TicketEventSummary(BaseModel):
    id: int
    title: str
    venue_name: str
    city: str
    start_datetime: AwareDatetime
    end_datetime: AwareDatetime


class TicketRead(BaseModel):
    """A ticket as its owner sees it.

    Deliberately absent: the QR token, its hash, customer details, internal row ids of other
    tables. The QR code is only delivered inside the PDF, never as JSON."""

    id: int
    ticket_code: str
    booking_id: int
    booking_reference: str
    status: TicketDisplayStatus
    ticket_type_id: int
    ticket_type_name: str
    event: TicketEventSummary
    issued_at: AwareDatetime
    checked_in_at: AwareDatetime | None

class TicketScanRequest(BaseModel):
    """What the scanner sends. The token travels in the BODY so it never lands in URLs or access logs."""

    model_config = ConfigDict(extra="forbid")

    qr_token: str = Field(min_length=1, max_length=200)  # generous: the shape check happens in the service
    event_id: int | None = Field(default=None, gt=0, le=MAX_DB_INT)  # pin the scanner to one event


class TicketScanRead(BaseModel):
    """What the gate staff see. No customer name or email, no token, no hash."""

    result: Literal["valid", "checked_in"]
    ticket_code: str
    ticket_type_name: str
    event_id: int
    event_title: str
    status: TicketDisplayStatus
    checked_in_at: AwareDatetime | None