import itertools

import pytest

from app.models.event import EventStatus
from app.services.event_status import (
    DELETABLE_STATUSES,
    EDITABLE_STATUSES,
    TRANSITIONS,
    Actor,
    InvalidTransitionError,
    allowed_targets,
    can_transition,
    ensure_transition,
)

DRAFT, PENDING, PUBLISHED = EventStatus.DRAFT, EventStatus.PENDING_APPROVAL, EventStatus.PUBLISHED
REJECTED, CANCELLED, COMPLETED = EventStatus.REJECTED, EventStatus.CANCELLED, EventStatus.COMPLETED
OWNER, ADMIN, SYSTEM = Actor.OWNER, Actor.ADMIN, Actor.SYSTEM

# Written out independently of the implementation, so the test is not a copy of the code.
ALLOWED = {
    (DRAFT, PENDING, OWNER),
    (REJECTED, PENDING, OWNER),
    (PENDING, PUBLISHED, ADMIN),
    (PENDING, REJECTED, ADMIN),
    (DRAFT, CANCELLED, OWNER), (DRAFT, CANCELLED, ADMIN),
    (PENDING, CANCELLED, OWNER), (PENDING, CANCELLED, ADMIN),
    (REJECTED, CANCELLED, OWNER), (REJECTED, CANCELLED, ADMIN),
    (PUBLISHED, CANCELLED, OWNER), (PUBLISHED, CANCELLED, ADMIN),
    (PUBLISHED, COMPLETED, SYSTEM),
}


def test_status_values_match_the_database_contract() -> None:
    assert {s.value for s in EventStatus} == {
        "draft", "pending_approval", "published", "rejected", "cancelled", "completed",
    }


@pytest.mark.parametrize(("current", "target"), list(itertools.product(EventStatus, EventStatus)))
def test_every_transition_and_actor_matches_the_table(current, target) -> None:
    for actor in Actor:
        expected = (current, target, actor) in ALLOWED
        assert can_transition(current, target, actor) is expected, (current, target, actor)


def test_an_owner_cannot_publish_their_own_event() -> None:
    assert not can_transition(DRAFT, PUBLISHED, OWNER)
    assert not can_transition(PENDING, PUBLISHED, OWNER)


def test_a_draft_cannot_skip_approval_even_for_an_admin() -> None:
    assert not can_transition(DRAFT, PUBLISHED, ADMIN)


@pytest.mark.parametrize("terminal", [CANCELLED, COMPLETED])
def test_terminal_states_have_no_way_out(terminal) -> None:
    for actor in Actor:
        assert allowed_targets(terminal, actor) == set()


@pytest.mark.parametrize("status", list(EventStatus))
def test_no_self_transitions(status) -> None:
    assert (status, status) not in TRANSITIONS


def test_only_admins_review_submissions() -> None:
    assert allowed_targets(PENDING, OWNER) == {CANCELLED}
    assert allowed_targets(PENDING, ADMIN) == {PUBLISHED, REJECTED, CANCELLED}


def test_ensure_transition_passes_silently_when_allowed() -> None:
    ensure_transition(DRAFT, PENDING, OWNER)


def test_ensure_transition_raises_with_details() -> None:
    with pytest.raises(InvalidTransitionError) as exc_info:
        ensure_transition(PUBLISHED, PENDING, OWNER)

    assert exc_info.value.current == PUBLISHED
    assert exc_info.value.target == PENDING
    assert "published" in str(exc_info.value)


def test_editable_and_deletable_statuses() -> None:
    assert EDITABLE_STATUSES == {DRAFT, REJECTED}
    assert DELETABLE_STATUSES == {DRAFT, REJECTED}