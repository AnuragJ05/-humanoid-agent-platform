"""Routing strategy ordering."""

from __future__ import annotations

from app.domain.llm.strategy import (
    StrategyState,
    is_valid_strategy,
    normalise_strategy,
    order_indices,
    select_strategy,
)


NAMES = ["openai", "anthropic", "ollama", "rule_fallback"]
COSTS = {"openai": 0.000150, "anthropic": 0.003000, "ollama": 0.0, "rule_fallback": 0.0}
LATENCY = {"openai": 800, "anthropic": 600, "ollama": 1200, "rule_fallback": 5}
HEALTHY = {n: "ok" for n in NAMES}


def test_fallback_preserves_declared_order():
    out = order_indices(
        strategy="fallback", n=4, provider_names=NAMES,
        cost_per_1k=COSTS, latency_p50_ms=LATENCY, health=HEALTHY,
        state=StrategyState(),
    )
    assert out == [0, 1, 2, 3]


def test_cheapest_orders_by_cost():
    out = order_indices(
        strategy="cheapest", n=4, provider_names=NAMES,
        cost_per_1k=COSTS, latency_p50_ms=LATENCY, health=HEALTHY,
        state=StrategyState(),
    )
    # ollama and rule_fallback share cost 0; either may come first. openai then anthropic.
    assert NAMES[out[-1]] == "anthropic"


def test_fastest_orders_by_p50_latency():
    out = order_indices(
        strategy="fastest", n=4, provider_names=NAMES,
        cost_per_1k=COSTS, latency_p50_ms=LATENCY, health=HEALTHY,
        state=StrategyState(),
    )
    assert NAMES[out[0]] == "rule_fallback"
    assert NAMES[out[1]] == "anthropic"


def test_round_robin_rotates_each_call():
    state = StrategyState()
    seen_starts = []
    for _ in range(3):
        out = order_indices(
            strategy="round_robin", n=3, provider_names=NAMES[:3],
            cost_per_1k=COSTS, latency_p50_ms=LATENCY, health=HEALTHY,
            state=state,
        )
        seen_starts.append(out[0])
    assert len(set(seen_starts)) == 3, "round robin should visit every starting index"


def test_degraded_providers_pushed_to_back():
    health = {**HEALTHY, "openai": "down", "anthropic": "degraded"}
    out = order_indices(
        strategy="fallback", n=4, provider_names=NAMES,
        cost_per_1k=COSTS, latency_p50_ms=LATENCY, health=health,
        state=StrategyState(),
    )
    healthy_in_order = [i for i in out if health[NAMES[i]] == "ok"]
    unhealthy_in_order = [i for i in out if health[NAMES[i]] != "ok"]
    assert out == healthy_in_order + unhealthy_in_order
    assert set(out) == {0, 1, 2, 3}, "no provider should be dropped"


def test_unknown_strategy_falls_back():
    assert normalise_strategy("magic") == "fallback"
    assert is_valid_strategy("magic") is False
    assert is_valid_strategy("cheapest") is True


def test_select_strategy_reads_env(monkeypatch):
    monkeypatch.setenv("HAP_LLM_STRATEGY", "fastest")
    assert select_strategy() == "fastest"
    monkeypatch.setenv("HAP_LLM_STRATEGY", "garbage")
    assert select_strategy() == "fallback"


def test_empty_chain_returns_empty():
    out = order_indices(
        strategy="fallback", n=0, provider_names=[],
        cost_per_1k={}, latency_p50_ms={}, health={},
        state=StrategyState(),
    )
    assert out == []
