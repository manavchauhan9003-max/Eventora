"""Event lifecycle rules. Pure logic: no database, no HTTP."""
from enum import StrEnum

from app.models.event import EventStatus

S = EventStatus


class Actor(StrEnum):
    OWNER = "owner"    # the organizer who created the event
    ADMIN = "admin"
    SYSTEM = "system"  # scheduled jobs (arrives with Celery in Phase 7)


_OWNER_OR_ADMIN = frozenset({Actor.OWNER, Actor.ADMIN})

# (from, to) -> actors allowed to perform it. Anything absent is forbidden.
TRANSITIONS: dict[tuple[EventStatus, EventStatus], frozenset[Actor]] = {
    (S.DRAFT, S.PENDING_APPROVAL): frozenset({Actor.OWNER}),
    (S.REJECTED, S.PENDING_APPROVAL): frozenset({Actor.OWNER}),  # edit, then resubmit
    (S.PENDING_APPROVAL, S.PUBLISHED): frozenset({Actor.ADMIN}),
    (S.PENDING_APPROVAL, S.REJECTED): frozenset({Actor.ADMIN}),
    (S.DRAFT, S.CANCELLED): _OWNER_OR_ADMIN,
    (S.PENDING_APPROVAL, S.CANCELLED): _OWNER_OR_ADMIN,
    (S.REJECTED, S.CANCELLED): _OWNER_OR_ADMIN,
    (S.PUBLISHED, S.CANCELLED): _OWNER_OR_ADMIN,
    (S.PUBLISHED, S.COMPLETED): frozenset({Actor.SYSTEM}),
}

# Content may change only while nobody is reviewing it and nothing is public.
EDITABLE_STATUSES = frozenset({S.DRAFT, S.REJECTED})
# Hard delete only when nothing public or financial can depend on the event.
DELETABLE_STATUSES = frozenset({S.DRAFT, S.REJECTED})


class InvalidTransitionError(Exception):
    def __init__(self, current: EventStatus, target: EventStatus, actor: Actor) -> None:
        super().__init__(f"Cannot move an event from '{current}' to '{target}'")
        self.current = current
        self.target = target
        self.actor = actor


def can_transition(current: EventStatus, target: EventStatus, actor: Actor) -> bool:
    return actor in TRANSITIONS.get((current, target), frozenset())


def ensure_transition(current: EventStatus, target: EventStatus, actor: Actor) -> None:
    """Raise InvalidTransitionError unless this actor may make this move."""
    if not can_transition(current, target, actor):
        raise InvalidTransitionError(current, target, actor)


def allowed_targets(current: EventStatus, actor: Actor) -> set[EventStatus]:
    return {to for (frm, to), actors in TRANSITIONS.items() if frm == current and actor in actors}