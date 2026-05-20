"""Transient error classification + exponential-backoff helper.

Used by the router so a single 503 from OpenAI doesn't force-fall to the
fallback provider — we burn 1-2 cheap retries first.
"""

from __future__ import annotations

import asyncio
import os
import random
from typing import Awaitable, Callable, TypeVar

import httpx

T = TypeVar("T")


def is_transient(exc: BaseException) -> bool:
    """True if the exception looks like a network blip / rate limit / 5xx."""
    if isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException, httpx.NetworkError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        sc = exc.response.status_code
        return sc == 408 or sc == 425 or sc == 429 or 500 <= sc < 600
    msg = str(exc).lower()
    if any(s in msg for s in ("timeout", "timed out", "rate limit", "ratelimit", "rate_limited")):
        return True
    if any(s in msg for s in ("503", "502", "504", "overloaded", "temporarily unavailable")):
        return True
    return False


async def with_backoff(
    op: Callable[[], Awaitable[T]],
    *,
    max_retries: int | None = None,
    base_delay: float = 0.4,
    cap: float = 5.0,
) -> T:
    """Run `op()` with exponential + jittered backoff on transient failures.

    Permanent failures (auth, 400, etc.) propagate immediately.
    """
    if max_retries is None:
        try:
            max_retries = max(0, int(os.getenv("HAP_LLM_MAX_RETRIES", "2")))
        except ValueError:
            max_retries = 2
    attempt = 0
    last_exc: BaseException | None = None
    while attempt <= max_retries:
        try:
            return await op()
        except BaseException as exc:
            last_exc = exc
            if not is_transient(exc) or attempt >= max_retries:
                raise
            delay = min(cap, base_delay * (2 ** attempt))
            delay = delay * (0.5 + random.random() * 0.5)  # 50-100% jitter
            await asyncio.sleep(delay)
            attempt += 1
    # Unreachable; the loop either returns or re-raises above.
    assert last_exc is not None
    raise last_exc


__all__ = ["is_transient", "with_backoff"]
