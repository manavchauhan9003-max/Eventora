import logging
import time
from functools import lru_cache

import redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)

BREAKER_SECONDS = 30.0
_down_until = 0.0  # time.monotonic() value until which Redis is skipped


@lru_cache
def _client() -> redis.Redis:
    """One shared client. It owns a thread-safe connection pool and connects lazily."""
    settings = get_settings()
    password = settings.redis_password.get_secret_value() if settings.redis_password else None
    return redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        password=password or None,  # an empty string means "no password"
        socket_connect_timeout=1,   # a dead Redis must never hang a request
        socket_timeout=1,
        decode_responses=True,
        ssl=settings.redis_ssl,
    )


def get_redis() -> redis.Redis | None:
    """The client, or None when Redis is disabled or recently failed (callers fail open)."""
    if not get_settings().redis_enabled:
        return None
    if time.monotonic() < _down_until:
        return None
    return _client()


def mark_redis_failure(exc: Exception) -> None:
    """Open the breaker: skip Redis for BREAKER_SECONDS. Logs the error type, never any data."""
    global _down_until
    _down_until = time.monotonic() + BREAKER_SECONDS
    logger.warning(
        "Redis unavailable; skipping it for %.0f seconds (%s)", BREAKER_SECONDS, type(exc).__name__
    )


def reset_breaker() -> None:
    global _down_until
    _down_until = 0.0