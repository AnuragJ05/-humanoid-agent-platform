"""Multi-LLM router.

Holds a chain of providers and dispatches each call through:

  cache lookup  ->  strategy ordering  ->  retry-with-backoff per provider
                                        ->  on transient failure: next provider
                                        ->  on success: cache + record stats

Streaming has the same flow minus caching (we don't cache streams).

Health checking runs in the background and decisions are merged into the
ordering layer so a degraded provider sinks to the back of the queue.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from prometheus_client import Counter, Histogram

from app.domain.llm.cache import (
    CompletionCache,
    build_default_cache,
    cache_ttl_seconds,
    make_cache_key,
)
from app.domain.llm.health import HealthRegistry
from app.domain.llm.providers import (
    AnthropicProvider,
    BaseLLMProvider,
    LLMMessage,
    OllamaProvider,
    OpenRouterProvider,
    RuleBasedFallbackProvider,
    _build_openai_from_env,
)
from app.domain.llm.retry import is_transient, with_backoff
from app.domain.llm.streaming import LLMChunk
from app.domain.llm.strategy import (
    StrategyState,
    is_valid_strategy,
    normalise_strategy,
    order_indices,
    select_strategy,
)
from app.domain.llm.tools import ToolDefinition

_VALID_LLM_DEFAULT = frozenset({"openai", "anthropic", "openrouter", "ollama"})


def _get_logger(name: str):
    try:
        from hap_shared.logging import get_logger as _gl  # type: ignore[import-not-found]

        return _gl(name)
    except Exception:
        import logging

        return logging.getLogger(name)


_log = _get_logger("hap.agent.llm_router")


# USD per 1K tokens (very rough — overrides via env: HAP_COST_OPENAI=0.0001 …).
_COSTS_PER_1K_TOK: dict[str, float] = {
    "openai":        float(os.getenv("HAP_COST_OPENAI",        "0.000150")),
    "anthropic":     float(os.getenv("HAP_COST_ANTHROPIC",     "0.003000")),
    "openrouter":    float(os.getenv("HAP_COST_OPENROUTER",    "0.000500")),
    "ollama":        float(os.getenv("HAP_COST_OLLAMA",        "0.000000")),
    "rule_fallback": 0.0,
}


# Prometheus metrics ───────────────────────────────────────────────────────
llm_calls_total = Counter(
    "hap_llm_calls_total",
    "LLM calls by provider and outcome",
    ["provider", "outcome"],
)
llm_latency_seconds = Histogram(
    "hap_llm_latency_seconds",
    "LLM call latency in seconds",
    ["provider"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 60),
)
llm_tokens_total = Counter(
    "hap_llm_tokens_total",
    "Approx token count handled per provider",
    ["provider", "kind"],
)
llm_cost_usd_total = Counter(
    "hap_llm_cost_usd_total",
    "Estimated USD cost per provider",
    ["provider"],
)
llm_cache_total = Counter(
    "hap_llm_cache_total",
    "LLM cache outcomes",
    ["outcome"],
)


@dataclass
class CallStats:
    provider: str
    duration_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    error: str | None = None


@dataclass
class RouterStats:
    """In-memory rolling stats (last 100 calls per provider)."""
    by_provider: dict[str, list[CallStats]] = field(default_factory=dict)

    def record(self, s: CallStats) -> None:
        bucket = self.by_provider.setdefault(s.provider, [])
        bucket.append(s)
        if len(bucket) > 100:
            del bucket[: len(bucket) - 100]

    def latency_p50(self) -> dict[str, int]:
        return {p: _p([c.duration_ms for c in calls if not c.error], 0.50)
                for p, calls in self.by_provider.items()}

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for prov, calls in self.by_provider.items():
            ok = [c for c in calls if not c.error]
            errs = [c for c in calls if c.error]
            durs = [c.duration_ms for c in ok]
            tot_in = sum(c.input_tokens for c in calls)
            tot_out = sum(c.output_tokens for c in calls)
            tot_cost = sum(c.cost_usd for c in calls)
            out[prov] = {
                "calls": len(calls),
                "ok": len(ok),
                "errors": len(errs),
                "p50_ms": _p(durs, 0.50),
                "p95_ms": _p(durs, 0.95),
                "tokens_in": tot_in,
                "tokens_out": tot_out,
                "cost_usd": round(tot_cost, 6),
            }
        return out


def _p(xs: list[int], q: float) -> int:
    if not xs:
        return 0
    sxs = sorted(xs)
    idx = min(len(sxs) - 1, int(q * (len(sxs) - 1)))
    return sxs[idx]


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class LLMRouter:
    """Tries providers per the configured strategy. Caches + retries + stats."""

    def __init__(
        self,
        providers: list[BaseLLMProvider],
        *,
        cache: CompletionCache | None = None,
        strategy: str | None = None,
        health: HealthRegistry | None = None,
    ) -> None:
        if not providers:
            providers = [RuleBasedFallbackProvider()]
        self._chain = providers
        self._cache = cache or build_default_cache()
        self._strategy = normalise_strategy(strategy or select_strategy())
        self._strategy_state = StrategyState()
        self.health = health or HealthRegistry()
        self.stats = RouterStats()
        self.name = self.primary_name

    # ── Inspection ─────────────────────────────────────────────────────
    @property
    def primary_name(self) -> str:
        return getattr(self._chain[0], "name", "unknown")

    @property
    def chain_names(self) -> list[str]:
        return [getattr(p, "name", "unknown") for p in self._chain]

    @property
    def cache_name(self) -> str:
        return getattr(self._cache, "name", "unknown")

    @property
    def strategy(self) -> str:
        return self._strategy

    def set_strategy(self, name: str) -> None:
        if not is_valid_strategy(name):
            raise ValueError(f"unknown strategy: {name}")
        self._strategy = normalise_strategy(name)

    def cache_stats(self) -> dict[str, Any]:
        s = self._cache.stats
        return {
            "backend": self.cache_name,
            "hits": s.hits,
            "misses": s.misses,
            "sets": s.sets,
            "hit_rate": round(s.hit_rate(), 4),
        }

    def health_summary(self) -> dict[str, Any]:
        return self.health.snapshot()

    async def clear_cache(self) -> int:
        return await self._cache.clear()

    # ── Internal: provider order ───────────────────────────────────────
    def _ordered_indices(self) -> list[int]:
        return order_indices(
            strategy=self._strategy,
            n=len(self._chain),
            provider_names=self.chain_names,
            cost_per_1k=_COSTS_PER_1K_TOK,
            latency_p50_ms=self.stats.latency_p50(),
            health=self.health.state_map(),
            state=self._strategy_state,
        )

    # ── Synchronous completion ─────────────────────────────────────────
    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
        use_cache: bool = True,
    ) -> str:
        order = self._ordered_indices()
        cache_key: str | None = None
        if use_cache and not tools:
            payload_messages = [{"role": m.role, "content": m.content} for m in messages]
            primary_model = self.chain_names[order[0]] if order else "unknown"
            cache_key = make_cache_key(
                model=primary_model,
                messages=payload_messages,
                json_mode=json_mode,
            )
            hit = await self._cache.get(cache_key)
            if hit is not None:
                llm_cache_total.labels(outcome="hit").inc()
                _log.info("llm.cache.hit", key=cache_key[:12])
                return hit
            llm_cache_total.labels(outcome="miss").inc()

        last_err: BaseException | None = None
        for i in order:
            p = self._chain[i]
            name = getattr(p, "name", "unknown")
            t0 = time.perf_counter()
            try:
                async def _call() -> str:
                    return await p.complete(messages, json_mode=json_mode, tools=tools)

                out = await with_backoff(_call)
                dur_ms = int((time.perf_counter() - t0) * 1000)
                self._record_ok(name, dur_ms, messages, out)
                if cache_key is not None:
                    await self._cache.put(cache_key, out, cache_ttl_seconds())
                self.health.record_ok(name, dur_ms)
                return out
            except BaseException as exc:
                dur_ms = int((time.perf_counter() - t0) * 1000)
                last_err = exc
                self._record_err(name, dur_ms, str(exc))
                self.health.record_fail(name, str(exc)[:200])
                if not is_transient(exc) and len(order) > 1 and order.index(i) < len(order) - 1:
                    # Permanent on this provider — try the next one.
                    continue
                if not is_transient(exc):
                    continue
                continue
        raise RuntimeError(f"All LLM providers in chain failed: {last_err}")

    # ── Streaming completion ───────────────────────────────────────────
    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        order = self._ordered_indices()
        last_err: BaseException | None = None
        for i in order:
            p = self._chain[i]
            name = getattr(p, "name", "unknown")
            t0 = time.perf_counter()
            in_chars = 0
            out_chars = 0
            try:
                started = False
                had_tool_output = False
                buffered: list[LLMChunk] = []
                async for chunk in p.complete_stream(messages, json_mode=json_mode, tools=tools):
                    if not started:
                        started = True
                    if chunk.text:
                        out_chars += len(chunk.text)
                    if chunk.kind in {"tool_call", "tool_call_delta"}:
                        had_tool_output = True
                    buffered.append(chunk)
                    if chunk.kind == "stop":
                        break
                if not started:
                    raise RuntimeError(f"{name} produced no chunks")
                if out_chars == 0 and not had_tool_output:
                    raise RuntimeError(f"{name} produced empty text stream")
                for c in buffered:
                    yield c
                dur_ms = int((time.perf_counter() - t0) * 1000)
                self.health.record_ok(name, dur_ms)
                in_chars = sum(len(m.content) for m in messages)
                self._record_ok_chars(name, dur_ms, in_chars, out_chars)
                return
            except BaseException as exc:
                dur_ms = int((time.perf_counter() - t0) * 1000)
                last_err = exc
                self._record_err(name, dur_ms, str(exc))
                self.health.record_fail(name, str(exc)[:200])
                continue
        raise RuntimeError(f"All LLM providers in chain failed (stream): {last_err}")

    # ── Stats helpers ──────────────────────────────────────────────────
    def _record_ok(self, name: str, dur_ms: int, messages: list[LLMMessage], out: str) -> None:
        in_tok = _approx_tokens(" ".join(m.content for m in messages))
        out_tok = _approx_tokens(out)
        cost = _COSTS_PER_1K_TOK.get(name, 0.0) * (in_tok + out_tok) / 1000.0
        self.stats.record(CallStats(name, dur_ms, in_tok, out_tok, cost))
        llm_calls_total.labels(provider=name, outcome="ok").inc()
        llm_latency_seconds.labels(provider=name).observe(dur_ms / 1000.0)
        llm_tokens_total.labels(provider=name, kind="in").inc(in_tok)
        llm_tokens_total.labels(provider=name, kind="out").inc(out_tok)
        llm_cost_usd_total.labels(provider=name).inc(cost)
        _log.info("llm.ok", provider=name, ms=dur_ms, in_tok=in_tok, out_tok=out_tok, cost=cost)

    def _record_ok_chars(self, name: str, dur_ms: int, in_chars: int, out_chars: int) -> None:
        in_tok = _approx_tokens("." * in_chars)
        out_tok = _approx_tokens("." * out_chars)
        cost = _COSTS_PER_1K_TOK.get(name, 0.0) * (in_tok + out_tok) / 1000.0
        self.stats.record(CallStats(name, dur_ms, in_tok, out_tok, cost))
        llm_calls_total.labels(provider=name, outcome="ok").inc()
        llm_latency_seconds.labels(provider=name).observe(dur_ms / 1000.0)
        llm_tokens_total.labels(provider=name, kind="in").inc(in_tok)
        llm_tokens_total.labels(provider=name, kind="out").inc(out_tok)
        llm_cost_usd_total.labels(provider=name).inc(cost)

    def _record_err(self, name: str, dur_ms: int, err: str) -> None:
        self.stats.record(CallStats(name, dur_ms, 0, 0, 0.0, error=err))
        llm_calls_total.labels(provider=name, outcome="error").inc()
        llm_latency_seconds.labels(provider=name).observe(dur_ms / 1000.0)
        _log.warning("llm.failed", provider=name, ms=dur_ms, error=err)


def build_default_chain() -> list[BaseLLMProvider]:
    """Build provider chain. Order is controlled by `LLM_DEFAULT_PROVIDER` when set."""
    slots: dict[str, BaseLLMProvider] = {}
    if (oa := _build_openai_from_env()) is not None:
        slots["openai"] = oa
    if (k := (os.getenv("ANTHROPIC_API_KEY") or "").strip()):
        slots["anthropic"] = AnthropicProvider(api_key=k, model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest"))
    if (k := (os.getenv("OPENROUTER_API_KEY") or "").strip()):
        slots["openrouter"] = OpenRouterProvider(
            api_key=k,
            model=os.getenv("OPENROUTER_MODEL", "openrouter/auto"),
            base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            site_url=os.getenv("OPENROUTER_SITE_URL"),
            app_name=os.getenv("OPENROUTER_APP_NAME", "HAP"),
        )

    ollama_url = os.getenv("OLLAMA_BASE_URL")
    if ollama_url and _is_reachable(ollama_url):
        slots["ollama"] = OllamaProvider(base_url=ollama_url, model=os.getenv("OLLAMA_MODEL", "llama3.1:8b"))

    default_order = ["openai", "anthropic", "openrouter", "ollama"]
    pref = (os.getenv("LLM_DEFAULT_PROVIDER") or "").strip().lower()
    chain: list[BaseLLMProvider] = []
    if pref in _VALID_LLM_DEFAULT and pref in slots:
        chain.append(slots.pop(pref))
    for name in default_order:
        if name in slots:
            chain.append(slots.pop(name))

    chain.append(RuleBasedFallbackProvider())
    return chain


def _is_reachable(url: str) -> bool:
    try:
        import socket
        from urllib.parse import urlparse

        u = urlparse(url)
        host = u.hostname or "localhost"
        port = u.port or 80
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


__all__ = [
    "CallStats",
    "LLMRouter",
    "RouterStats",
    "build_default_chain",
]
