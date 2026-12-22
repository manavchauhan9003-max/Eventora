"""Sliding-window rate limiting: "at most N requests in any window of S seconds".

Redis holds the counts so every API process shares them. If Redis is disabled or down, each
process falls back to counting in its own memory: weaker, but never wide open and never a 500."""
import logging
import math
import threading
import time
import uuid
from collections import deque

import redis
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.redis_client import get_redis, mark_redis_failure

logger = logging.getLogger(__name__)

# One atomic step: forget old entries, count, and record this request only if it is allowed.
# Returns 0 if allowed, otherwise the milliseconds until a slot frees up.
_SCRIPT = """
local now, window, limit = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - window)
if redis.call('ZCARD', KEYS[1]) < limit then
    redis.call('ZADD', KEYS[1], now, ARGV[4])
    redis.call('PEXPIRE', KEYS[1], window)
    return 0
end
local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
return tonumber(oldest[2]) + window - now
"""

_MAX_LOCAL_KEYS = 10_000
_local: dict[str, deque[int]] = {}
_lock = threading.Lock()


def reset_local() -> None:
    with _lock:
        _local.clear()


def _local_wait(key: str, now: int, window: int, limit: int) -> int:
    with _lock:
        if len(_local) >= _MAX_LOCAL_KEYS and key not in _local:
            _local.clear()  # bounded memory matters more than perfect counting during an outage
        hits = _local.setdefault(key, deque())
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) < limit:
            hits.append(now)
            return 0
        return hits[0] + window - now


def seconds_to_wait(bucket: str, identity: str) -> int:
    """0 means the request is allowed (and has been counted)."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return 0
    limit, window_seconds = settings.rate_limit(bucket)
    key = f"ratelimit:{bucket}:{identity}"
    now, window = int(time.time() * 1000), window_seconds * 1000

    client = get_redis()
    wait = None
    if client is not None:
        try:
            wait = int(client.eval(_SCRIPT, 1, key, now, window, limit, uuid.uuid4().hex))
        except redis.RedisError as exc:
            mark_redis_failure(exc)
    if wait is None:
        wait = _local_wait(key, now, window, limit)
    return math.ceil(wait / 1000)


def enforce(bucket: str, identity: str) -> None:
    wait = seconds_to_wait(bucket, identity)
    if wait:
        logger.warning("Rate limit exceeded for '%s'", bucket)  # no identity in the log
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(wait)},
        )