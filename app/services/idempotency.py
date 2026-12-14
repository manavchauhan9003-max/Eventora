import hashlib
import json
import logging
from dataclasses import dataclass

import redis

from app.core.redis_client import get_redis, mark_redis_failure

logger = logging.getLogger(__name__)

PROCESSING_TTL_SECONDS = 60
RESULT_TTL_SECONDS = 24 * 60 * 60


class IdempotencyConflictError(Exception):
    """The key was already used with a different request."""


class RequestInProgressError(Exception):
    """A request with this key is still being processed."""


@dataclass(frozen=True)
class Claim:
    """What the caller must do next. The default means 'no idempotency: just proceed'."""

    redis_key: str | None = None            # set when WE own the key and must finish or release it
    fingerprint: str | None = None
    replay_booking_id: int | None = None    # set when an earlier request already finished


def fingerprint(items: list[tuple[int, int]]) -> str:
    """Hash of (ticket_type_id, quantity) pairs, independent of their order in the request."""
    canonical = json.dumps(sorted(items), separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _redis_key(customer_id: int, key: str) -> str:
    return f"idem:booking:{customer_id}:{key}"


def claim(customer_id: int, key: str | None, fp: str) -> Claim:
    if key is None:
        return Claim()
    client = get_redis()
    if client is None:
        return Claim()

    redis_key = _redis_key(customer_id, key)
    try:
        won = client.set(
            redis_key, json.dumps({"fp": fp, "booking_id": None}), nx=True, ex=PROCESSING_TTL_SECONDS
        )
        raw = None if won else client.get(redis_key)
    except redis.RedisError as exc:  # TimeoutError, ConnectionError, AuthenticationError ...
        mark_redis_failure(exc)
        return Claim()

    if won:
        return Claim(redis_key=redis_key, fingerprint=fp)

    try:
        stored = json.loads(raw)
        stored_fp, booking_id = stored["fp"], stored["booking_id"]
    except (TypeError, ValueError, KeyError):
        # The key expired a moment ago, or the value is corrupt: act as if Redis had no answer.
        logger.warning("Ignoring an unreadable idempotency record")
        return Claim()

    if stored_fp != fp:
        raise IdempotencyConflictError
    if booking_id is None:
        raise RequestInProgressError
    return Claim(replay_booking_id=booking_id)


def complete(claim_: Claim, booking_id: int) -> None:
    """Remember the outcome. Best effort: a failure here must never fail the booking."""
    if claim_.redis_key is None:
        return
    client = get_redis()
    if client is None:
        return
    try:
        client.set(
            claim_.redis_key,
            json.dumps({"fp": claim_.fingerprint, "booking_id": booking_id}),
            ex=RESULT_TTL_SECONDS,
        )
    except redis.RedisError as exc:
        mark_redis_failure(exc)


def release(claim_: Claim) -> None:
    """The booking failed: free the key so the client can retry. Best effort."""
    if claim_.redis_key is None:
        return
    client = get_redis()
    if client is None:
        return
    try:
        client.delete(claim_.redis_key)
    except redis.RedisError as exc:
        mark_redis_failure(exc)