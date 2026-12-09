"""Keep LLM calls under a provider's requests-per-minute limit, and read its rate-limit errors."""
from __future__ import annotations

import asyncio
import re
import time


class RateLimiter:
    """Spaces calls evenly: at most `rpm` starts per minute. rpm <= 0 means no limit."""

    def __init__(self, rpm: int, clock=time.monotonic, sleep=asyncio.sleep):
        self.interval = 60.0 / rpm if rpm and rpm > 0 else 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()
        self._clock = clock
        self._sleep = sleep

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self._lock:
            now = self._clock()
            start = max(now, self._next)
            self._next = start + self.interval
        if start > now:
            await self._sleep(start - now)

    def pause(self, seconds: float) -> None:
        """After a 429: push every following call back, so the whole batch waits, not just one job."""
        self._next = max(self._next, self._clock() + seconds)


def is_rate_limited(e: Exception) -> bool:
    return getattr(e, "status_code", None) == 429


def is_daily_quota(msg: str) -> bool:
    """A per-day quota won't reset by waiting a minute: stop and continue on the next run."""
    m = msg.lower()
    return "per day" in m or "perday" in m or "daily" in m


def retry_after_seconds(e: Exception, msg: str, default: float = 60.0) -> float:
    resp = getattr(e, "response", None)
    header = resp.headers.get("retry-after") if resp is not None else None
    if header:
        try:
            return float(header) + 1
        except ValueError:
            pass
    found = re.search(r"retry in ([\d.]+)\s*s", msg, re.I)
    return float(found.group(1)) + 1 if found else default
