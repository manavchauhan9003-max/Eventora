from enum import StrEnum

from pydantic import AwareDatetime, BaseModel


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