"""Unit tests for Redis cache, distributed lock, and rate limiter primitives."""

from __future__ import annotations

import pytest

from difflore.core.redis_client import (
    CacheStore,
    DistributedLock,
    RateLimiter,
    check_redis_health,
)
from tests.conftest import FakeRedis

pytestmark = pytest.mark.unit


def test_cache_store_roundtrip() -> None:
    redis = FakeRedis()
    assert check_redis_health(redis) is True

    cache = CacheStore(redis)
    assert cache.get_json("missing") is None

    cache.set_json("repo:1", {"name": "difflore", "stars": 42}, ttl_seconds=60)
    assert cache.get_json("repo:1") == {"name": "difflore", "stars": 42}

    assert cache.delete("repo:1") is True
    assert cache.get_json("repo:1") is None


def test_distributed_lock_exclusivity_and_owner_release() -> None:
    redis = FakeRedis()
    lock_a = DistributedLock(redis, "job:42", ttl_seconds=10)
    lock_b = DistributedLock(redis, "job:42", ttl_seconds=10)

    assert lock_a.acquire() is True
    assert lock_b.acquire() is False
    assert lock_b.release() is False

    assert lock_a.release() is True
    assert lock_b.acquire() is True
    assert lock_b.release() is True


def test_rate_limiter_enforces_limit() -> None:
    redis = FakeRedis()
    limiter = RateLimiter(redis, limit=2, window_seconds=60)

    first = limiter.check("client-1")
    second = limiter.check("client-1")
    third = limiter.check("client-1")

    assert first.allowed is True
    assert first.remaining == 1
    assert second.allowed is True
    assert second.remaining == 0
    assert third.allowed is False
    assert third.remaining == 0
