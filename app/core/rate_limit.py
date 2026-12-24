"""Sliding-window rate limiting: "at most N requests in any window of S seconds".

Redis holds the counts so every API process shares them. If Redis is disabled or down, each
process falls back to counting in its own memory: weaker, but never wide open and never a 500."""
import logging
import math
import threading
import time
import uuid
from collections import OrderedDict, deque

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
_LOCAL_SWEEP_INTERVAL_MS = 1_000
# Ordered from least-recently-used to most-recently-used.
# Each entry maps key -> (hit timestamps in ms, expiry timestamp in ms).
_local: OrderedDict[str, tuple[deque[int], int]] = OrderedDict()
_last_sweep_ms = 0
_lock = threading.Lock()


def reset_local() -> None:
    global _last_sweep_ms
    with _lock:
        _local.clear()
        _last_sweep_ms = 0


def _purge_expired_local(now: int, *, force: bool = False) -> None:
    """Remove expired keys (caller must hold _lock)."""
    global _last_sweep_ms
    if not force and now - _last_sweep_ms < _LOCAL_SWEEP_INTERVAL_MS:
        return
    _last_sweep_ms = now
    expired_keys = [k for k, (hits, expires_at) in _local.items() if not hits or expires_at <= now]
    for k in expired_keys:
        del _local[k]


def _evict_for_capacity(now: int) -> None:
    """Keep _local strictly below _MAX_LOCAL_KEYS without wiping active counters."""
    _purge_expired_local(now, force=True)
    while len(_local) >= _MAX_LOCAL_KEYS:
        _local.popitem(last=False)


def _local_wait(key: str, now: int, window: int, limit: int) -> int:
    with _lock:
        entry = _local.get(key)
        if entry is not None:
            hits, _ = entry
            while hits and hits[0] <= now - window:
                hits.popleft()
            if not hits:
                del _local[key]
                entry = None

        if entry is None:
            _purge_expired_local(now)
            if len(_local) >= _MAX_LOCAL_KEYS:
                _evict_for_capacity(now)
            hits = deque()
            if limit > 0:
                hits.append(now)
                _local[key] = (hits, now + window)
                return 0
            return window

        hits, _ = entry
        _local.move_to_end(key)
        if len(hits) < limit:
            hits.append(now)
            _local[key] = (hits, now + window)
            return 0
        _local[key] = (hits, hits[-1] + window)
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