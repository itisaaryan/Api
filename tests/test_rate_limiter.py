"""Tests for the sliding-window rate limiter."""

import asyncio

from app.rate_limiter import SlidingWindowRateLimiter


def test_sliding_window_rate_limiter_enforces_and_resets() -> None:
    async def _run() -> None:
        limiter = SlidingWindowRateLimiter(window_seconds=10)
        d1 = await limiter.check("convert:1.2.3.4", limit=2, now=100.0)
        d2 = await limiter.check("convert:1.2.3.4", limit=2, now=101.0)
        d3 = await limiter.check("convert:1.2.3.4", limit=2, now=102.0)
        other_ip = await limiter.check("convert:5.6.7.8", limit=2, now=102.0)

        assert d1.allowed is True
        assert d1.remaining == 1
        assert d2.allowed is True
        assert d2.remaining == 0
        assert d3.allowed is False
        assert d3.retry_after_seconds == 8
        assert other_ip.allowed is True

        # After window passes oldest timestamp (100.0 + 10.0 = 110.0)
        d4 = await limiter.check("convert:1.2.3.4", limit=2, now=110.5)
        assert d4.allowed is True

    asyncio.run(_run())
