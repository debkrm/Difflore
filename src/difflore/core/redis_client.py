"""Redis client utilities: health checks, caching, distributed locks, and rate limiting."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from redis import Redis

from difflore.core.config import get_settings

_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
end
return 0
"""

_RATE_LIMIT_LUA = """
local current = redis.call("incr", KEYS[1])
if current == 1 then
    redis.call("expire", KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call("ttl", KEYS[1])
return {current, ttl}
"""


def get_redis_client(
    redis_url: str | None = None,
    *,
    decode_responses: bool = False,
) -> Redis:
    """Create a Redis client configured from settings or an explicit URL."""
    url = redis_url or get_settings().redis_url
    return Redis.from_url(url, decode_responses=decode_responses)


def check_redis_health(client: Redis) -> bool:
    """Return True when Redis responds to PING."""
    return bool(client.ping())


class CacheStore:
    """JSON key-value cache backed by Redis."""

    def __init__(self, client: Redis, prefix: str = "difflore:cache:") -> None:
        self.client = client
        self.prefix = prefix

    def _key(self, key: str) -> str:
        return f"{self.prefix}{key}"

    def get_json(self, key: str) -> Any | None:
        raw = self.client.get(self._key(key))
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)

    def set_json(self, key: str, value: Any, *, ttl_seconds: int = 300) -> None:
        payload = json.dumps(value)
        self.client.set(self._key(key), payload, ex=ttl_seconds)

    def delete(self, key: str) -> bool:
        return bool(self.client.delete(self._key(key)))


class DistributedLock:
    """Owner-verified distributed lock backed by Redis SET NX PX + Lua release."""

    def __init__(
        self,
        client: Redis,
        name: str,
        *,
        ttl_seconds: int = 30,
        prefix: str = "difflore:lock:",
    ) -> None:
        self.client = client
        self.key = f"{prefix}{name}"
        self.ttl_ms = max(1, int(ttl_seconds * 1000))
        self.token = uuid.uuid4().hex
        self.acquired = False

    def acquire(self) -> bool:
        result = self.client.set(self.key, self.token, nx=True, px=self.ttl_ms)
        self.acquired = bool(result)
        return self.acquired

    def release(self) -> bool:
        if not self.acquired:
            return False
        released = self.client.eval(_RELEASE_LOCK_LUA, 1, self.key, self.token)
        self.acquired = False
        return bool(released)

    def __enter__(self) -> DistributedLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


@dataclass(frozen=True)
class RateLimitResult:
    """Result of a rate-limit evaluation."""

    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int


class RateLimiter:
    """Fixed-window counter rate limiter backed by Redis."""

    def __init__(
        self,
        client: Redis,
        *,
        limit: int = 120,
        window_seconds: int = 60,
        prefix: str = "difflore:ratelimit:",
    ) -> None:
        self.client = client
        self.limit = limit
        self.window_seconds = window_seconds
        self.prefix = prefix

    def check(self, subject_key: str) -> RateLimitResult:
        key = f"{self.prefix}{subject_key}"
        raw_result = self.client.eval(_RATE_LIMIT_LUA, 1, key, str(self.window_seconds))
        count = int(raw_result[0])
        ttl = max(0, int(raw_result[1]))
        allowed = count <= self.limit
        remaining = max(0, self.limit - count)
        return RateLimitResult(
            allowed=allowed,
            limit=self.limit,
            remaining=remaining,
            reset_after_seconds=ttl if ttl > 0 else self.window_seconds,
        )
