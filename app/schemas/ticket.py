from enum import StrEnum
from pydantic import AwareDatetime, BaseModel,  ConfigDict, Field
from typing import Literal
from app.schemas.common import MAX_DB_INT
from app.models.ticket import ScanResult, TicketDisplayStatus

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

class OrganizerTicketRead(BaseModel):
    """One ticket as an organizer sees it: enough to run the event, nothing about the buyer."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_code: str
    sequence_no: int
    status: TicketDisplayStatus = Field(validation_alias="display_status")
    ticket_type_id: int
    ticket_type_name: str
    issued_at: AwareDatetime
    checked_in_at: AwareDatetime | None


class TicketTypeStatsRead(BaseModel):
    ticket_type_id: int
    ticket_type_name: str
    issued: int
    checked_in: int


class CheckInStatsRead(BaseModel):
    event_id: int
    total_tickets: int
    valid: int
    checked_in: int
    cancelled: int
    expired: int
    attendance_rate: float  # checked_in / (total - cancelled), 0.0 when nothing is admissible
    by_ticket_type: list[TicketTypeStatsRead]


class ScanLogRead(BaseModel):
    id: int
    ticket_id: int | None
    ticket_code: str | None
    result: ScanResult
    scanned_by_id: int
    scanned_by_name: str
    scanned_at: AwareDatetime


class AdminTicketStatsRead(BaseModel):
    total_tickets: int
    valid: int
    checked_in: int
    cancelled: int
    expired: int
    scans_by_result: dict[str, int]