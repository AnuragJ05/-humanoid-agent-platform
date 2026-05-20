"""Pluggable LLM providers + planner + router + tools + cache + prompts."""

from app.domain.llm.cache import (
    CompletionCache,
    LRUCache,
    NoopCache,
    RedisCache,
    build_default_cache,
    cache_ttl_seconds,
    make_cache_key,
)
from app.domain.llm.health import HealthRegistry, ProviderHealth, health_loop
from app.domain.llm.planner import LLMPlanner, PlanStep, PlannedPlan
from app.domain.llm.prompts import PromptRegistry, PromptTemplate, build_default_registry
from app.domain.llm.providers import (
    AnthropicProvider,
    BaseLLMProvider,
    LLM_HEALTH_PING_USER,
    LLMMessage,
    OllamaProvider,
    OpenAIProvider,
    OpenRouterProvider,
    RuleBasedFallbackProvider,
    select_default_provider,
)
from app.domain.llm.retry import is_transient, with_backoff
from app.domain.llm.router import LLMRouter, build_default_chain
from app.domain.llm.streaming import LLMChunk, collect_text, collect_tool_calls
from app.domain.llm.strategy import (
    VALID_STRATEGIES,
    is_valid_strategy,
    normalise_strategy,
    select_strategy,
)
from app.domain.llm.tools import (
    ToolCall,
    ToolDefinition,
    parse_anthropic_tool_use,
    parse_openai_tool_call,
    to_anthropic,
    to_ollama,
    to_openai,
)

__all__ = [
    "AnthropicProvider",
    "BaseLLMProvider",
    "CompletionCache",
    "HealthRegistry",
    "LLMChunk",
    "LLM_HEALTH_PING_USER",
    "LLMMessage",
    "LLMPlanner",
    "LLMRouter",
    "LRUCache",
    "NoopCache",
    "OllamaProvider",
    "OpenAIProvider",
    "OpenRouterProvider",
    "PlanStep",
    "PlannedPlan",
    "PromptRegistry",
    "PromptTemplate",
    "ProviderHealth",
    "RedisCache",
    "RuleBasedFallbackProvider",
    "ToolCall",
    "ToolDefinition",
    "VALID_STRATEGIES",
    "build_default_cache",
    "build_default_chain",
    "build_default_registry",
    "cache_ttl_seconds",
    "collect_text",
    "collect_tool_calls",
    "health_loop",
    "is_transient",
    "is_valid_strategy",
    "make_cache_key",
    "normalise_strategy",
    "parse_anthropic_tool_use",
    "parse_openai_tool_call",
    "select_default_provider",
    "select_strategy",
    "to_anthropic",
    "to_ollama",
    "to_openai",
    "with_backoff",
]
