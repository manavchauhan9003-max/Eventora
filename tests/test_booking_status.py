import itertools

import pytest

from app.models.booking import BookingStatus
from app.services.booking_status import (
    INVENTORY_EFFECT,
    TRANSITIONS,
    BookingActor,
    InvalidBookingTransitionError,
    allowed_targets,
    can_transition,
    ensure_transition,
    inventory_effect,
)

PENDING, CONFIRMED = BookingStatus.PENDING, BookingStatus.CONFIRMED
CANCELLED, EXPIRED = BookingStatus.CANCELLED, BookingStatus.EXPIRED
CUSTOMER, ADMIN, SYSTEM = BookingActor.CUSTOMER, BookingActor.ADMIN, BookingActor.SYSTEM

# Written out independently of the implementation, so the test is not a copy of the code.
ALLOWED = {
    (PENDING, CONFIRMED, SYSTEM),
    (PENDING, CANCELLED, CUSTOMER), (PENDING, CANCELLED, ADMIN), (PENDING, CANCELLED, SYSTEM),
    (PENDING, EXPIRED, SYSTEM),
    (CONFIRMED, CANCELLED, CUSTOMER), (CONFIRMED, CANCELLED, ADMIN), (CONFIRMED, CANCELLED, SYSTEM),
}


def test_status_values_match_the_database_contract() -> None:
    assert {s.value for s in BookingStatus} == {"pending", "confirmed", "cancelled", "expired"}


@pytest.mark.parametrize(("current", "target"), list(itertools.product(BookingStatus, BookingStatus)))
def test_every_transition_and_actor_matches_the_table(current, target) -> None:
    for actor in BookingActor:
        assert can_transition(current, target, actor) is ((current, target, actor) in ALLOWED), (current, target, actor)


def test_a_customer_can_never_confirm_their_own_booking() -> None:
    assert not can_transition(PENDING, CONFIRMED, CUSTOMER)
    assert not can_transition(PENDING, CONFIRMED, ADMIN)


def test_only_the_system_expires_a_hold() -> None:
    assert allowed_targets(PENDING, CUSTOMER) == {CANCELLED}
    assert allowed_targets(PENDING, SYSTEM) == {CONFIRMED, CANCELLED, EXPIRED}


@pytest.mark.parametrize("terminal", [CANCELLED, EXPIRED])
def test_terminal_states_have_no_way_out(terminal) -> None:
    for actor in BookingActor:
        assert allowed_targets(terminal, actor) == set()


@pytest.mark.parametrize("status", list(BookingStatus))
def test_no_self_transitions(status) -> None:
    assert (status, status) not in TRANSITIONS


def test_a_confirmed_booking_cannot_go_back_to_pending() -> None:
    for actor in BookingActor:
        assert not can_transition(CONFIRMED, PENDING, actor)


def test_ensure_transition_passes_silently_when_allowed() -> None:
    ensure_transition(PENDING, CANCELLED, CUSTOMER)


def test_ensure_transition_raises_with_details() -> None:
    with pytest.raises(InvalidBookingTransitionError) as exc_info:
        ensure_transition(EXPIRED, CONFIRMED, SYSTEM)

    assert exc_info.value.current == EXPIRED
    assert exc_info.value.target == CONFIRMED
    assert "expired" in str(exc_info.value)


def test_every_transition_has_an_inventory_effect_and_vice_versa() -> None:
    assert set(INVENTORY_EFFECT) == set(TRANSITIONS)


def test_inventory_effect_for_an_unknown_transition_raises() -> None:
    with pytest.raises(ValueError):
        inventory_effect(EXPIRED, PENDING)


@pytest.mark.parametrize(
    ("path", "expected_reserved", "expected_sold"),
    [
        ([CANCELLED], 0, 0),                 # hold released
        ([EXPIRED], 0, 0),                   # hold released
        ([CONFIRMED], 0, 1),                 # paid: moved from reserved to sold
        ([CONFIRMED, CANCELLED], 0, 0),      # paid then cancelled: sold released
    ],
)
def test_inventory_returns_to_a_consistent_state_along_every_path(path, expected_reserved, expected_sold) -> None:
    reserved, sold = 5, 0  # a new booking of 5 tickets starts as 5 reserved
    current = PENDING
    for target in path:
        d_reserved, d_sold = inventory_effect(current, target)
        reserved += d_reserved * 5
        sold += d_sold * 5
        current = target

    assert (reserved, sold) == (expected_reserved, expected_sold * 5)