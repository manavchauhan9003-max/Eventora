from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.models.booking import BookingStatus

MAX_DB_INT = 2_147_483_647  # PostgreSQL integer column limit


class BookingItemCreate(BaseModel):
    """No price: the server reads it from the ticket type."""

    model_config = ConfigDict(extra="forbid")

    ticket_type_id: int = Field(gt=0, le=MAX_DB_INT)
    quantity: int = Field(ge=1, le=MAX_DB_INT)  # the configured maximum is enforced in the service


class BookingCreate(BaseModel):
    """No status, customer_id, total or reference: the server decides those."""

    model_config = ConfigDict(extra="forbid")

    items: list[BookingItemCreate] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _no_duplicate_ticket_types(self) -> "BookingCreate":
        ids = [item.ticket_type_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each ticket type may appear only once; combine the quantities")
        return self


class BookingItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticket_type_id: int
    ticket_type_name: str
    quantity: int
    unit_price_paise: int
    line_total_paise: int


class BookingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reference: str
    event_id: int
    status: BookingStatus
    total_paise: int
    expires_at: AwareDatetime
    confirmed_at: AwareDatetime | None
    cancelled_at: AwareDatetime | None
    expired_at: AwareDatetime | None
    created_at: AwareDatetime
    items: list[BookingItemRead]