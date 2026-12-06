# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixed-window rate limiters keyed by peer or principal.

Reads and state-changing writes have separate budgets. Writes are tighter and keyed by
principal, so a burst of order placement, key minting, approval decisions or backtest
runs is bounded before a handler can create rows.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from .config import Settings, get_settings
from .observability import READ_RATE_LIMITED

READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_MAX_KEYS = 10_000


@dataclass
class _Bucket:
    count: int = 0
    window_start: float = 0.0
    last_access: float = 0.0


class ReadRateLimiter:
    def __init__(self, settings: Settings, *, max_keys: int = _MAX_KEYS) -> None:
        self._settings = settings
        self._max_keys = max_keys
        self._buckets: dict[str, _Bucket] = {}

    @property
    def settings(self) -> Settings:
        return self._settings

    def allow(self, key: str) -> tuple[bool, int]:
        limit = self._settings.read_rate_limit_per_minute
        if limit <= 0:
            return True, 0
        now = time.monotonic()
        window = 60.0
        bucket = self._buckets.get(key)
        if bucket is None or now - bucket.window_start >= window:
            if bucket is None and len(self._buckets) >= self._max_keys:
                oldest_key = min(self._buckets.items(), key=lambda item: item[1].last_access)[0]
                del self._buckets[oldest_key]
            bucket = _Bucket(count=0, window_start=now, last_access=now)
            self._buckets[key] = bucket
        bucket.last_access = now
        if bucket.count >= limit:
            retry_after = max(1, int(window - (now - bucket.window_start) + 0.999))
            return False, retry_after
        bucket.count += 1
        return True, 0


class WriteRateLimiter:
    """A bounded write budget keyed by principal (or peer when auth is disabled)."""

    def __init__(self, settings: Settings, *, max_keys: int = _MAX_KEYS) -> None:
        self._settings = settings
        self._max_keys = max_keys
        self._buckets: dict[str, _Bucket] = {}

    @property
    def settings(self) -> Settings:
        return self._settings

    def allow(self, key: str, *, limit: int | None = None) -> tuple[bool, int]:
        """Count one write for ``key`` against ``limit`` or the deployment default.

        ``limit`` is the key's own budget when it has one; ``None`` keeps the deployment
        setting. Zero or less disables the budget for this caller.
        """
        if limit is None:
            limit = self._settings.write_rate_limit_per_minute
        if limit <= 0:
            return True, 0
        now = time.monotonic()
        window = 60.0
        bucket = self._buckets.get(key)
        if bucket is None or now - bucket.window_start >= window:
            if bucket is None and len(self._buckets) >= self._max_keys:
                oldest_key = min(self._buckets.items(), key=lambda item: item[1].last_access)[0]
                del self._buckets[oldest_key]
            bucket = _Bucket(count=0, window_start=now, last_access=now)
            self._buckets[key] = bucket
        bucket.last_access = now
        if bucket.count >= limit:
            retry_after = max(1, int(window - (now - bucket.window_start) + 0.999))
            return False, retry_after
        bucket.count += 1
        return True, 0


class ReadRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        settings: Settings | None = None,
        limiter: ReadRateLimiter | None = None,
        write_limiter: WriteRateLimiter | None = None,
        session_factory: Any = None,
    ) -> None:
        super().__init__(app)
        self._settings = settings if settings is not None else get_settings()
        self._limiter = limiter if limiter is not None else ReadRateLimiter(self._settings)
        self._write_limiter = (
            write_limiter if write_limiter is not None else WriteRateLimiter(self._settings)
        )

    @property
    def limiter(self) -> ReadRateLimiter:
        return self._limiter

    @property
    def write_limiter(self) -> WriteRateLimiter:
        return self._write_limiter

    async def dispatch(self, request: Any, call_next: RequestResponseEndpoint) -> Any:
        settings = self._settings
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        is_read = request.method.upper() in READ_METHODS
        principal = getattr(getattr(request, "state", None), "principal", None)
        per_key = None if principal is None else getattr(principal, "write_limit", None)
        if is_read:
            limit = settings.read_rate_limit_per_minute
        else:
            # A key's own budget replaces the deployment default when it has one; the
            # default applies to a key that has none.
            limit = settings.write_rate_limit_per_minute if per_key is None else per_key
        if limit <= 0:
            return await call_next(request)

        if principal is not None:
            identity = "principal:" + str(getattr(principal, "subject", principal))
            key_id = getattr(principal, "key_id", None)
            # A key's budget belongs to that key, not to every key its owner minted. Two
            # keys on one subject therefore keep separate buckets; the deployment token
            # has no id and falls back to the subject.
            write_identity = "key:" + str(key_id) if key_id is not None else identity
        else:
            from .auth import client_host

            identity = "peer:" + str(client_host(request, settings))
            write_identity = identity

        if is_read:
            allowed, retry_after = self._limiter.allow(identity)
        else:
            # Writes use their own bounded registry. The bucket is the key when one is
            # present, so a tighter key cannot spend a wider key's budget.
            allowed, retry_after = self._write_limiter.allow("write:" + write_identity, limit=limit)

        if not allowed:
            if is_read:
                READ_RATE_LIMITED.increment()
                detail: dict[str, Any] = {
                    "code": "RATE_LIMITED",
                    "message": "too many requests",
                    "retryable": True,
                }
            else:
                detail = {
                    "code": "WRITE_RATE_LIMITED",
                    "message": "too many state-changing requests",
                    "retryable": True,
                    "retry_after_seconds": retry_after,
                }
            return JSONResponse(
                status_code=429,
                content={"detail": detail},
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)


RateLimitMiddleware = ReadRateLimitMiddleware
RateLimiterMiddleware = ReadRateLimitMiddleware
LimiterMiddleware = ReadRateLimitMiddleware
WriteRateLimitMiddleware = ReadRateLimitMiddleware
