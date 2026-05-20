"""OpenRouter provider — body shape, attribution headers, chain selection."""

from __future__ import annotations

import pytest

from app.domain.llm.providers import (
    AnthropicProvider,
    OpenAIProvider,
    OpenRouterProvider,
    LLMMessage,
    select_default_provider,
)
from app.domain.llm.router import build_default_chain
from app.domain.llm.tools import ToolDefinition


def _msgs() -> list[LLMMessage]:
    return [
        LLMMessage(role="system", content="be terse"),
        LLMMessage(role="user", content="ping"),
    ]


def test_constructed_with_defaults():
    p = OpenRouterProvider(api_key="k")
    assert p.name == "openrouter"
    assert p._model == "openrouter/auto"
    assert p._base == "https://openrouter.ai/api/v1"
    assert p._app_name == "HAP"


def test_body_uses_openai_chat_completions_shape():
    p = OpenRouterProvider(api_key="k", model="anthropic/claude-3.5-sonnet")
    body = p._body(_msgs(), json_mode=True, tools=None, stream=True)
    assert body["model"] == "anthropic/claude-3.5-sonnet"
    assert body["stream"] is True
    assert body["response_format"] == {"type": "json_object"}
    # System message preserved as the first entry.
    assert body["messages"][0] == {"role": "system", "content": "be terse"}


def test_body_includes_tools_when_provided():
    p = OpenRouterProvider(api_key="k")
    tools = [ToolDefinition(name="x", description="d", parameters={"type": "object"})]
    body = p._body(_msgs(), json_mode=False, tools=tools, stream=False)
    assert body["tool_choice"] == "auto"
    assert body["tools"][0]["function"]["name"] == "x"


def test_attribution_headers_present_when_set():
    p = OpenRouterProvider(
        api_key="sk-test",
        site_url="https://hap.local",
        app_name="HAP",
    )
    h = p._headers()
    assert h["Authorization"] == "Bearer sk-test"
    assert h["HTTP-Referer"] == "https://hap.local"
    assert h["X-Title"] == "HAP"


def test_attribution_headers_omitted_when_unset():
    p = OpenRouterProvider(api_key="sk-test", site_url=None, app_name=None)
    h = p._headers()
    assert "HTTP-Referer" not in h
    assert "X-Title" not in h


def test_base_url_override_is_respected():
    p = OpenRouterProvider(api_key="k", base_url="https://or.example.com/v2/")
    assert p._base == "https://or.example.com/v2"


def test_openai_provider_custom_base_url_strips_slash():
    p = OpenAIProvider(api_key="k", model="gpt-4o", base_url="https://proxy.example/v1/")
    assert p._base == "https://proxy.example/v1"


def test_chain_openai_respects_openai_base_url(monkeypatch):
    for env in (
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_BASE_URL", "OPENROUTER_API_KEY",
        "LLM_DEFAULT_PROVIDER", "OPENAI_BASE_URL",
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-hub")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://hub.example/v1")
    chain = build_default_chain()
    openai_p = next(p for p in chain if p.name == "openai")
    assert openai_p._base == "https://hub.example/v1"


def test_chain_includes_openrouter_when_key_set(monkeypatch):
    for env in (
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_BASE_URL", "OPENROUTER_API_KEY",
        "LLM_DEFAULT_PROVIDER",
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    chain = build_default_chain()
    names = [p.name for p in chain]
    assert "openrouter" in names
    assert names[-1] == "rule_fallback"


def test_select_default_prefers_openai_then_anthropic_then_openrouter(monkeypatch):
    for env in (
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_BASE_URL", "OPENROUTER_API_KEY",
        "LLM_DEFAULT_PROVIDER",
    ):
        monkeypatch.delenv(env, raising=False)

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    p = select_default_provider()
    assert isinstance(p, OpenRouterProvider)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-anthropic")
    p = select_default_provider()
    assert isinstance(p, AnthropicProvider)

    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    p = select_default_provider()
    assert isinstance(p, OpenAIProvider)
    # And it's specifically NOT the OpenRouter subclass.
    assert not isinstance(p, OpenRouterProvider)


def test_llm_default_provider_openrouter_prefers_over_openai(monkeypatch):
    for env in (
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_BASE_URL", "OPENROUTER_API_KEY",
        "LLM_DEFAULT_PROVIDER",
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("LLM_DEFAULT_PROVIDER", "openrouter")
    p = select_default_provider()
    assert isinstance(p, OpenRouterProvider)
    chain = build_default_chain()
    assert chain[0].name == "openrouter"
    assert chain[1].name == "openai"


def test_openrouter_appears_in_router_cost_map():
    from app.domain.llm.router import _COSTS_PER_1K_TOK

    assert "openrouter" in _COSTS_PER_1K_TOK
    assert _COSTS_PER_1K_TOK["openrouter"] >= 0.0
