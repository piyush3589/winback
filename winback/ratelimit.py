"""Distributed fixed-window rate limiter.

Uses Redis when reachable so the limit is shared across API replicas; falls
back to a per-process dict for offline/local runs.
"""
from __future__ import annotations

import time
from collections import defaultdict

from winback.config import settings


class RateLimiter:
    def __init__(self, limit_per_minute: int | None = None) -> None:
        self.limit = limit_per_minute or settings.rate_limit_per_minute
        self._local: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
        self._redis = self._connect()

    def _connect(self):
        try:
            import redis

            client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1)
            client.ping()
            return client
        except Exception:
            return None

    def allow(self, key: str) -> bool:
        window = int(time.time() // 60)
        if self._redis is not None:
            bucket = f"rl:{key}:{window}"
            try:
                pipe = self._redis.pipeline()
                pipe.incr(bucket)
                pipe.expire(bucket, 70)
                count, _ = pipe.execute()
                return int(count) <= self.limit
            except Exception:
                pass
        count, current_window = self._local[key]
        if current_window != window:
            count, current_window = 0, window
        count += 1
        self._local[key] = (count, current_window)
        return count <= self.limit


rate_limiter = RateLimiter()
