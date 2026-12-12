"""Booking lifecycle rules. Pure logic: no database, no HTTP."""
from enum import StrEnum

from app.models.booking import BookingStatus

S = BookingStatus


class BookingActor(StrEnum):
    CUSTOMER = "customer"  # the booking's owner
    ADMIN = "admin"
    SYSTEM = "system"      # payment flow, expiry sweeper, event cancellation


_ALL_ACTORS = frozenset(BookingActor)
_HUMANS = frozenset({BookingActor.CUSTOMER, BookingActor.ADMIN, BookingActor.SYSTEM})

# (from, to) -> actors allowed to perform it. Anything absent is forbidden.
TRANSITIONS: dict[tuple[BookingStatus, BookingStatus], frozenset[BookingActor]] = {
    (S.PENDING, S.CONFIRMED): frozenset({BookingActor.SYSTEM}),  # never the customer
    (S.PENDING, S.CANCELLED): _HUMANS,
    (S.PENDING, S.EXPIRED): frozenset({BookingActor.SYSTEM}),
    (S.CONFIRMED, S.CANCELLED): _HUMANS,
}

# (from, to) -> (change to quantity_reserved, change to quantity_sold), per ticket.
# Multiply by the item quantity. Creating a booking adds +1 reserved (done in Step 4).
INVENTORY_EFFECT: dict[tuple[BookingStatus, BookingStatus], tuple[int, int]] = {
    (S.PENDING, S.CONFIRMED): (-1, +1),
    (S.PENDING, S.CANCELLED): (-1, 0),
    (S.PENDING, S.EXPIRED): (-1, 0),
    (S.CONFIRMED, S.CANCELLED): (0, -1),
}


class InvalidBookingTransitionError(Exception):
    def __init__(self, current: BookingStatus, target: BookingStatus, actor: BookingActor) -> None:
        super().__init__(f"Cannot move a booking from '{current}' to '{target}'")
        self.current = current
        self.target = target
        self.actor = actor


def can_transition(current: BookingStatus, target: BookingStatus, actor: BookingActor) -> bool:
    return actor in TRANSITIONS.get((current, target), frozenset())


def ensure_transition(current: BookingStatus, target: BookingStatus, actor: BookingActor) -> None:
    """Raise InvalidBookingTransitionError unless this actor may make this move."""
    if not can_transition(current, target, actor):
        raise InvalidBookingTransitionError(current, target, actor)


def allowed_targets(current: BookingStatus, actor: BookingActor) -> set[BookingStatus]:
    return {to for (frm, to), actors in TRANSITIONS.items() if frm == current and actor in actors}


def inventory_effect(current: BookingStatus, target: BookingStatus) -> tuple[int, int]:
    """(reserved, sold) multipliers for a transition. ValueError if it is not a transition."""
    try:
        return INVENTORY_EFFECT[(current, target)]
    except KeyError:
        raise ValueError(f"No inventory effect defined for '{current}' -> '{target}'") from None
