from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

MAX_PRICE_PAISE = 100_000_000  # Rs 10,00,000
MAX_QUANTITY = 100_000

TicketName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
TicketDescription = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Price = Annotated[int, Field(ge=0, le=MAX_PRICE_PAISE)]
Quantity = Annotated[int, Field(ge=1, le=MAX_QUANTITY)]


class TicketTypeCreate(BaseModel):
    """No event_id, quantities sold/reserved, or is_active: the server decides those."""

    model_config = ConfigDict(extra="forbid")

    name: TicketName
    description: TicketDescription | None = None
    price_paise: Price
    quantity_total: Quantity
    sale_starts_at: AwareDatetime | None = None
    sale_ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _window_is_ordered(self) -> "TicketTypeCreate":
        if (
            self.sale_starts_at is not None
            and self.sale_ends_at is not None
            and self.sale_ends_at <= self.sale_starts_at
        ):
            raise ValueError("sale_ends_at must be after sale_starts_at")
        return self


class TicketTypeUpdate(BaseModel):
    """Partial update: only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    name: TicketName | None = None
    description: TicketDescription | None = None
    price_paise: Price | None = None
    quantity_total: Quantity | None = None
    sale_starts_at: AwareDatetime | None = None
    sale_ends_at: AwareDatetime | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _validate_sent_fields(self) -> "TicketTypeUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        # Only these may be cleared with null.
        for name in self.model_fields_set - {"description", "sale_starts_at", "sale_ends_at"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        if (
            self.sale_starts_at is not None
            and self.sale_ends_at is not None
            and self.sale_ends_at <= self.sale_starts_at
        ):
            raise ValueError("sale_ends_at must be after sale_starts_at")
        return self


class PublicTicketTypeRead(BaseModel):
    """What any visitor may see. No total, reserved or sold counts."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    name: str
    description: str | None
    price_paise: int
    quantity_available: int
    sale_starts_at: AwareDatetime | None
    sale_ends_at: AwareDatetime | None
    on_sale: bool = False  # filled in by the router (needs the clock and the event)


class OrganizerTicketTypeRead(PublicTicketTypeRead):
    """Owner view: adds the inventory counters."""

    quantity_total: int
    quantity_reserved: int
    quantity_sold: int
    is_active: bool
    created_at: AwareDatetime
    updated_at: AwareDatetime