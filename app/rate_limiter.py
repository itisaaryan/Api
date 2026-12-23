"""In-memory sliding-window rate limiter and ASGI middleware."""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from dataclasses import dataclass

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import Settings


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of evaluating a request against a rate-limit bucket."""

    allowed: bool
    limit: int
    remaining: int
    reset_seconds: int
    retry_after_seconds: int


class SlidingWindowRateLimiter:
    """Thread/async-safe per-key sliding-window rate limiter."""

    def __init__(self, window_seconds: int = 60, max_keys: int = 10_000) -> None:
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._buckets: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str, limit: int, now: float | None = None) -> RateLimitDecision:
        """Record a request if under `limit` within the sliding window."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds

        async with self._lock:
            self._evict_stale_if_needed(cutoff)
            timestamps = self._buckets.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil(oldest + self.window_seconds - current))
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    reset_seconds=retry_after,
                    retry_after_seconds=retry_after,
                )

            timestamps.append(current)
            remaining = max(0, limit - len(timestamps))
            oldest = timestamps[0]
            reset_seconds = max(1, math.ceil(oldest + self.window_seconds - current))
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=remaining,
                reset_seconds=reset_seconds,
                retry_after_seconds=0,
            )

    def _evict_stale_if_needed(self, cutoff: float) -> None:
        if len(self._buckets) < self.max_keys:
            return
        empty_keys = [
            bucket_key
            for bucket_key, dq in self._buckets.items()
            if not dq or dq[-1] <= cutoff
        ]
        for bucket_key in empty_keys:
            del self._buckets[bucket_key]


def extract_client_ip(request: Request, trust_proxy: bool) -> str:
    """Identify the caller IP safely, optionally honoring X-Forwarded-For."""
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            first_ip = forwarded.split(",", 1)[0].strip()
            if first_ip:
                return first_ip
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    return request.client.host if request.client else "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-endpoint sliding-window rate-limiting middleware for Starlette."""

    def __init__(self, app, settings: Settings, limiter: SlidingWindowRateLimiter | None = None) -> None:
        super().__init__(app)
        self.settings = settings
        self.limiter = limiter or SlidingWindowRateLimiter(window_seconds=settings.rate_limit_window_seconds)

    def _resolve_bucket(self, path: str) -> tuple[str, int] | None:
        if not path.startswith("/api/"):
            return None
        if path == "/api/health":
            return None
        if path in {"/api/convert", "/api/batch"}:
            return ("convert", self.settings.rate_limit_convert_requests)
        if path == "/api/info":
            return ("info", self.settings.rate_limit_info_requests)
        return ("general", self.settings.rate_limit_general_requests)

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.settings.rate_limit_enabled:
            return await call_next(request)

        bucket_info = self._resolve_bucket(request.url.path)
        if bucket_info is None:
            return await call_next(request)

        bucket_name, limit = bucket_info
        client_ip = extract_client_ip(request, self.settings.trust_proxy)
        decision = await self.limiter.check(f"{bucket_name}:{client_ip}", limit)

        headers = {
            "X-RateLimit-Limit": str(decision.limit),
            "X-RateLimit-Remaining": str(decision.remaining),
            "X-RateLimit-Reset": str(decision.reset_seconds),
        }

        if not decision.allowed:
            headers["Retry-After"] = str(decision.retry_after_seconds)
            return JSONResponse(
                status_code=429,
                content={
                    "status": "error",
                    "message": f"Rate limit exceeded. Try again in {decision.retry_after_seconds} seconds.",
                    "code": "RATE_LIMIT_EXCEEDED",
                },
                headers=headers,
            )

        response = await call_next(request)
        for key, value in headers.items():
            response.headers[key] = value
        return response
