"""Routing strategies.

Given the chain of providers + their rolling stats, pick the order in which
they should be tried for the next call.

    fallback     primary first, then declared chain order on failure (default)
    cheapest     order by USD cost / 1K tokens, ascending
    fastest      order by p50 latency over recent calls; unseen providers first
    round_robin  rotate through providers; falls back to declared order on errors
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from itertools import cycle
from typing import Iterable, Iterator


VALID_STRATEGIES = ("fallback", "cheapest", "fastest", "round_robin")


@dataclass
class StrategyState:
    """Per-router mutable state used by stateful strategies (round_robin)."""
    rr_iter: Iterator[int] = field(default_factory=lambda: cycle([0]))
    initialised_for: int = 0  # number of providers when rr_iter was built

    def ensure_round_robin(self, n: int) -> None:
        if self.initialised_for != n:
            self.rr_iter = cycle(range(n))
            self.initialised_for = n


def select_strategy() -> str:
    s = (os.getenv("HAP_LLM_STRATEGY") or "fallback").strip().lower()
    return s if s in VALID_STRATEGIES else "fallback"


def order_indices(
    *,
    strategy: str,
    n: int,
    provider_names: list[str],
    cost_per_1k: dict[str, float],
    latency_p50_ms: dict[str, int],
    health: dict[str, str],
    state: StrategyState,
) -> list[int]:
    """Return the ordering of provider indices to try for the next call.

    Degraded providers are pushed to the back; we never drop them entirely
    so the chain still has a fallback path if every healthy provider fails.
    """
    if n <= 0:
        return []

    base = list(range(n))

    if strategy == "cheapest":
        ordered = sorted(base, key=lambda i: cost_per_1k.get(provider_names[i], 0.0))
    elif strategy == "fastest":
        ordered = sorted(
            base,
            key=lambda i: latency_p50_ms.get(provider_names[i], 10**9),
        )
    elif strategy == "round_robin":
        state.ensure_round_robin(n)
        start = next(state.rr_iter)
        ordered = list(range(start, n)) + list(range(0, start))
    else:  # fallback / default
        ordered = base

    # Stable sort by health: healthy first, then degraded, never dropping any.
    ordered.sort(key=lambda i: 0 if health.get(provider_names[i], "ok") == "ok" else 1)
    return ordered


def health_summary(health: dict[str, str]) -> dict[str, int]:
    """Quick counts useful for the dashboard."""
    counts: dict[str, int] = {}
    for status in health.values():
        counts[status] = counts.get(status, 0) + 1
    return counts


def normalise_strategy(name: str | None) -> str:
    s = (name or "").strip().lower()
    return s if s in VALID_STRATEGIES else "fallback"


def is_valid_strategy(name: str | None) -> bool:
    return (name or "").strip().lower() in VALID_STRATEGIES


__all__ = [
    "StrategyState",
    "VALID_STRATEGIES",
    "health_summary",
    "is_valid_strategy",
    "normalise_strategy",
    "order_indices",
    "select_strategy",
]


def iter_chunks(seq: Iterable[int], size: int) -> Iterable[list[int]]:
    buf: list[int] = []
    for x in seq:
        buf.append(x)
        if len(buf) == size:
            yield buf
            buf = []
    if buf:
        yield buf
