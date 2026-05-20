"""LLM router streaming — empty provider output must fall through."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.domain.llm.cache import NoopCache
from app.domain.llm.providers import LLMMessage, RuleBasedFallbackProvider
from app.domain.llm.router import LLMRouter
from app.domain.llm.streaming import LLMChunk


class _StopOnlyProvider:
    name = "stop_only"

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools=None,
    ) -> str:
        return ""

    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools=None,
    ) -> AsyncIterator[LLMChunk]:
        yield LLMChunk(kind="stop", finish_reason="stop")


@pytest.mark.asyncio
async def test_complete_stream_retries_when_first_emits_no_text():
    chain = [_StopOnlyProvider(), RuleBasedFallbackProvider()]
    r = LLMRouter(chain, cache=NoopCache(), strategy="fallback")
    msgs = [
        LLMMessage(role="system", content="You are HumynX."),
        LLMMessage(role="user", content="Say hi in one word."),
    ]
    out: list[str] = []
    async for c in r.complete_stream(msgs, json_mode=False, tools=None):
        if c.kind == "text" and c.text:
            out.append(c.text)
        elif c.kind == "stop":
            break
    text = "".join(out)
    assert len(text) > 0
