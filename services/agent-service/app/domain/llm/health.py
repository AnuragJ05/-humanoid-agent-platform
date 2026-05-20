"""Background health checker.

Pings each provider once on a configurable interval (default 60 s) with a
trivial completion. Marks the provider `ok | degraded | down`. The router
reads this map every call so a provider that just failed its ping is
de-prioritised before the next user's request hits it.

Any provider exception during the ping moves the status one step worse;
two consecutive successes restore `ok`.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Any

from app.domain.llm.providers import BaseLLMProvider, LLMMessage, LLM_HEALTH_PING_USER


def _get_logger(name: str):
    """structlog when hap_shared is on the path, plain logging otherwise."""
    try:
        from hap_shared.logging import get_logger as _gl  # type: ignore[import-not-found]

        return _gl(name)
    except Exception:
        import logging

        return logging.getLogger(name)


_log = _get_logger("hap.agent.llm_health")


HealthState = str  # "ok" | "degraded" | "down"


@dataclass
class ProviderHealth:
    state: HealthState = "ok"
    last_checked_at: float = 0.0
    last_latency_ms: int | None = None
    last_error: str | None = None
    consecutive_ok: int = 0
    consecutive_fail: int = 0


@dataclass
class HealthRegistry:
    by_provider: dict[str, ProviderHealth] = field(default_factory=dict)

    def state_map(self) -> dict[str, HealthState]:
        return {n: h.state for n, h in self.by_provider.items()}

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            n: {
                "state": h.state,
                "last_checked_at": h.last_checked_at,
                "last_latency_ms": h.last_latency_ms,
                "last_error": h.last_error,
                "consecutive_ok": h.consecutive_ok,
                "consecutive_fail": h.consecutive_fail,
            }
            for n, h in self.by_provider.items()
        }

    def record_ok(self, name: str, latency_ms: int) -> None:
        h = self.by_provider.setdefault(name, ProviderHealth())
        h.last_checked_at = time.time()
        h.last_latency_ms = latency_ms
        h.last_error = None
        h.consecutive_ok += 1
        h.consecutive_fail = 0
        # Two consecutive successes restore "ok" from any state.
        if h.consecutive_ok >= 2 or h.state == "ok":
            h.state = "ok"

    def record_fail(self, name: str, error: str) -> None:
        h = self.by_provider.setdefault(name, ProviderHealth())
        h.last_checked_at = time.time()
        h.last_error = error
        h.consecutive_ok = 0
        h.consecutive_fail += 1
        # ok -> degraded -> down
        if h.state == "ok":
            h.state = "degraded"
        elif h.state == "degraded" and h.consecutive_fail >= 2:
            h.state = "down"


_PING_MESSAGES = [LLMMessage(role="user", content=LLM_HEALTH_PING_USER)]


async def _ping(provider: BaseLLMProvider, timeout_s: float) -> tuple[bool, int, str | None]:
    """Ping provider; OpenRouter gets a longer budget (openrouter/auto can be slow)."""
    name = getattr(provider, "name", "")
    eff_timeout = timeout_s
    if name == "openrouter":
        eff_timeout = float(
            os.getenv("HAP_LLM_HEALTH_TIMEOUT_OPENROUTER", str(max(timeout_s, 35.0)))
        )
    elif name == "openai" and (os.getenv("OPENAI_BASE_URL") or "").strip():
        # Custom OpenAI-compatible gateways (e.g. Azure Container Apps) may cold-start slowly.
        eff_timeout = max(eff_timeout, 45.0)
    start = time.perf_counter()
    try:
        await asyncio.wait_for(provider.complete(_PING_MESSAGES), timeout=eff_timeout)
        return True, int((time.perf_counter() - start) * 1000), None
    except Exception as exc:
        return False, int((time.perf_counter() - start) * 1000), str(exc)[:200]


async def health_loop(
    chain: list[BaseLLMProvider],
    registry: HealthRegistry,
    *,
    interval_s: float | None = None,
    timeout_s: float | None = None,
) -> None:
    """Run forever. Cancel via task.cancel()."""
    interval = interval_s or float(os.getenv("HAP_LLM_HEALTH_INTERVAL", "60"))
    timeout = timeout_s or float(os.getenv("HAP_LLM_HEALTH_TIMEOUT", "15"))
    # Initialise everyone as ok.
    for p in chain:
        registry.by_provider.setdefault(getattr(p, "name", "unknown"), ProviderHealth())
    while True:
        for p in chain:
            name = getattr(p, "name", "unknown")
            try:
                ok, latency_ms, err = await _ping(p, timeout)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                ok, latency_ms, err = False, 0, str(exc)[:200]
            if ok:
                registry.record_ok(name, latency_ms)
            else:
                registry.record_fail(name, err or "unknown error")
                _log.warning("llm.health.fail", provider=name, error=err)
        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return


__all__ = ["HealthRegistry", "ProviderHealth", "health_loop"]
