"""LLM provider interface + 4 implementations.

Default selection (`select_default_provider`):
  - If `LLM_DEFAULT_PROVIDER` is set to a configured backend, that wins.
  - Else: OpenAI -> Anthropic -> OpenRouter -> Ollama (reachable) -> rule fallback.

Router chain (`build_default_chain`) lists every configured provider; optional
`LLM_DEFAULT_PROVIDER` moves one provider to the front of the chain.

Every provider implements both:
  - complete(messages, json_mode, tools) -> str  (single-shot text reply)
  - complete_stream(...) -> AsyncIterator[LLMChunk]  (token-level streaming)

The fallback produces realistic, demo-quality plans so the platform works
out of the box with zero API keys.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass
from typing import Any, AsyncIterator, Protocol

from app.domain.agents import resolve_agent
from app.domain.llm.streaming import LLMChunk
from app.domain.llm.tools import (
    ToolDefinition,
    to_anthropic,
    to_ollama,
    to_openai,
)


@dataclass(slots=True)
class LLMMessage:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    tool_call_id: str | None = None
    name: str | None = None


# Shared with `health.py` — must match exactly so OpenRouter can swap models on pings only.
LLM_HEALTH_PING_USER = "__hap_llm_health_ping__"


class BaseLLMProvider(Protocol):
    name: str

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> str: ...

    def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]: ...


# ─── OpenAI ──────────────────────────────────────────────────────────────
class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        # Prefix before ``/chat/completions`` (same shape as OpenAI SDK / OpenRouter).
        b = (base_url or "https://api.openai.com/v1").strip().rstrip("/")
        self._base = b

    def _body(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool,
        tools: list[ToolDefinition] | None,
        stream: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [_msg_to_openai(m) for m in messages],
            "temperature": 0.2,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if tools:
            body["tools"] = to_openai(tools)
            body["tool_choice"] = "auto"
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        return body

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> str:
        import httpx

        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{self._base}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=self._body(messages, json_mode=json_mode, tools=tools, stream=False),
            )
            r.raise_for_status()
            data = r.json()
        return (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""

    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        import httpx

        body = self._body(messages, json_mode=json_mode, tools=tools, stream=True)
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=None)) as client:
            async with client.stream(
                "POST",
                f"{self._base}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=body,
            ) as resp:
                resp.raise_for_status()
                # Per-tool-call accumulators keyed by index.
                tool_acc: dict[int, dict[str, str]] = {}
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        for idx, acc in tool_acc.items():
                            yield LLMChunk(
                                kind="tool_call",
                                tool_call_id=acc.get("id") or f"tool_{idx}",
                                tool_call_name=acc.get("name", ""),
                                tool_call_args_json=acc.get("args", ""),
                            )
                        yield LLMChunk(kind="stop", finish_reason="stop")
                        return
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    choice = (obj.get("choices") or [{}])[0]
                    delta = choice.get("delta") or {}
                    if (txt := delta.get("content")):
                        yield LLMChunk(kind="text", text=txt)
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        acc = tool_acc.setdefault(idx, {"id": "", "name": "", "args": ""})
                        if tc.get("id"):
                            acc["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            acc["name"] = fn["name"]
                        if fn.get("arguments"):
                            acc["args"] += fn["arguments"]
                            yield LLMChunk(
                                kind="tool_call_delta",
                                tool_call_id=acc["id"] or f"tool_{idx}",
                                tool_call_name=acc.get("name") or "",
                                tool_call_args_json=fn["arguments"],
                            )
                    if choice.get("finish_reason"):
                        # Some providers send final usage in the same frame; emit any
                        # complete tool calls now so consumers see them before stop.
                        for idx, acc in tool_acc.items():
                            yield LLMChunk(
                                kind="tool_call",
                                tool_call_id=acc.get("id") or f"tool_{idx}",
                                tool_call_name=acc.get("name", ""),
                                tool_call_args_json=acc.get("args", ""),
                            )
                        tool_acc.clear()
                        yield LLMChunk(kind="stop", finish_reason=choice["finish_reason"])


def _msg_to_openai(m: LLMMessage) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_call_id:
        out["tool_call_id"] = m.tool_call_id
    if m.name:
        out["name"] = m.name
    return out


# ─── OpenRouter ──────────────────────────────────────────────────────────
class OpenRouterProvider(OpenAIProvider):
    """OpenAI-compatible facade in front of 100+ models via openrouter.ai.

    OpenRouter accepts the standard OpenAI Chat Completions request shape, so
    we subclass `OpenAIProvider` and override only the endpoint + headers.
    Two optional headers (`HTTP-Referer`, `X-Title`) are passed through for
    OpenRouter's app-attribution / leaderboard features.

    Env:
        OPENROUTER_API_KEY      required to activate
        OPENROUTER_MODEL        default "openrouter/auto" (model picker)
        OPENROUTER_HEALTH_MODEL optional; default `openai/gpt-4o-mini` for internal
                                health pings only (magic user message). Set `off`
                                to use OPENROUTER_MODEL for pings too.
        OPENROUTER_BASE_URL     default https://openrouter.ai/api/v1
        OPENROUTER_SITE_URL     optional, sent as HTTP-Referer
        OPENROUTER_APP_NAME     optional, sent as X-Title (default "HAP")
    """

    name = "openrouter"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "openrouter/auto",
        base_url: str = "https://openrouter.ai/api/v1",
        site_url: str | None = None,
        app_name: str | None = "HAP",
    ) -> None:
        super().__init__(api_key=api_key, model=model)
        self._base = base_url.rstrip("/")
        self._site_url = site_url
        self._app_name = app_name

    def _body(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool,
        tools: list[ToolDefinition] | None,
        stream: bool,
    ) -> dict[str, Any]:
        body = super()._body(messages, json_mode=json_mode, tools=tools, stream=stream)
        # OpenRouter expects an explicit cap for many routes; keeps health pings fast.
        if not stream and "max_tokens" not in body:
            body["max_tokens"] = min(512, int(os.getenv("OPENROUTER_MAX_TOKENS", "256")))
        elif stream and "max_tokens" not in body:
            body["max_tokens"] = min(4096, int(os.getenv("OPENROUTER_MAX_TOKENS_STREAM", "2048")))
        return body

    def _headers(self) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self._api_key}"}
        if self._site_url:
            h["HTTP-Referer"] = self._site_url
        if self._app_name:
            h["X-Title"] = self._app_name
        return h

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> str:
        import httpx

        model_save: str | None = None
        raw_hm = (os.getenv("OPENROUTER_HEALTH_MODEL") or "openai/gpt-4o-mini").strip()
        if raw_hm.lower() in {"off", "none", "false", "0"}:
            raw_hm = ""
        if (
            len(messages) == 1
            and messages[0].role == "user"
            and messages[0].content == LLM_HEALTH_PING_USER
            and raw_hm
        ):
            model_save = self._model
            self._model = raw_hm

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                r = await client.post(
                    f"{self._base}/chat/completions",
                    headers=self._headers(),
                    json=self._body(messages, json_mode=json_mode, tools=tools, stream=False),
                )
                r.raise_for_status()
                data = r.json()
            return (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        finally:
            if model_save is not None:
                self._model = model_save

    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        import httpx

        body = self._body(messages, json_mode=json_mode, tools=tools, stream=True)
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=None)) as client:
            async with client.stream(
                "POST",
                f"{self._base}/chat/completions",
                headers=self._headers(),
                json=body,
            ) as resp:
                resp.raise_for_status()
                tool_acc: dict[int, dict[str, str]] = {}
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        for idx, acc in tool_acc.items():
                            yield LLMChunk(
                                kind="tool_call",
                                tool_call_id=acc.get("id") or f"tool_{idx}",
                                tool_call_name=acc.get("name", ""),
                                tool_call_args_json=acc.get("args", ""),
                            )
                        yield LLMChunk(kind="stop", finish_reason="stop")
                        return
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    choice = (obj.get("choices") or [{}])[0]
                    delta = choice.get("delta") or {}
                    if (txt := delta.get("content")):
                        yield LLMChunk(kind="text", text=txt)
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        acc = tool_acc.setdefault(idx, {"id": "", "name": "", "args": ""})
                        if tc.get("id"):
                            acc["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            acc["name"] = fn["name"]
                        if fn.get("arguments"):
                            acc["args"] += fn["arguments"]
                            yield LLMChunk(
                                kind="tool_call_delta",
                                tool_call_id=acc["id"] or f"tool_{idx}",
                                tool_call_name=acc.get("name") or "",
                                tool_call_args_json=fn["arguments"],
                            )
                    if choice.get("finish_reason"):
                        for idx, acc in tool_acc.items():
                            yield LLMChunk(
                                kind="tool_call",
                                tool_call_id=acc.get("id") or f"tool_{idx}",
                                tool_call_name=acc.get("name", ""),
                                tool_call_args_json=acc.get("args", ""),
                            )
                        tool_acc.clear()
                        yield LLMChunk(kind="stop", finish_reason=choice["finish_reason"])


# ─── Anthropic ───────────────────────────────────────────────────────────
class AnthropicProvider:
    name = "anthropic"

    def __init__(self, *, api_key: str, model: str = "claude-3-5-sonnet-latest") -> None:
        self._api_key = api_key
        self._model = model

    def _split(self, messages: list[LLMMessage]) -> tuple[str, list[dict[str, Any]]]:
        system = next((m.content for m in messages if m.role == "system"), "")
        rest: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            if m.role == "tool":
                rest.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": m.tool_call_id or m.name or "tool",
                        "content": m.content,
                    }],
                })
            else:
                rest.append({"role": m.role, "content": m.content})
        return system, rest

    def _body(
        self,
        messages: list[LLMMessage],
        *,
        tools: list[ToolDefinition] | None,
        stream: bool,
    ) -> dict[str, Any]:
        system, rest = self._split(messages)
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": 2048,
            "system": system,
            "messages": rest,
            "temperature": 0.2,
        }
        if tools:
            body["tools"] = to_anthropic(tools)
        if stream:
            body["stream"] = True
        return body

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> str:
        import httpx

        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self._api_key,
                    "anthropic-version": "2023-06-01",
                },
                json=self._body(messages, tools=tools, stream=False),
            )
            r.raise_for_status()
            data = r.json()
        # Concatenate all text blocks (a single assistant turn can have several).
        text_blocks = [c.get("text", "") for c in (data.get("content") or []) if c.get("type") == "text"]
        return "".join(text_blocks)

    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        import httpx

        body = self._body(messages, tools=tools, stream=True)
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=None)) as client:
            async with client.stream(
                "POST",
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self._api_key,
                    "anthropic-version": "2023-06-01",
                    "accept": "text/event-stream",
                },
                json=body,
            ) as resp:
                resp.raise_for_status()
                tool_acc: dict[int, dict[str, str]] = {}
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    et = obj.get("type")
                    if et == "content_block_start":
                        block = obj.get("content_block") or {}
                        if block.get("type") == "tool_use":
                            idx = obj.get("index", 0)
                            tool_acc[idx] = {
                                "id": block.get("id") or block.get("name", ""),
                                "name": block.get("name", ""),
                                "args": "",
                            }
                    elif et == "content_block_delta":
                        delta = obj.get("delta") or {}
                        if delta.get("type") == "text_delta":
                            yield LLMChunk(kind="text", text=delta.get("text", ""))
                        elif delta.get("type") == "input_json_delta":
                            idx = obj.get("index", 0)
                            acc = tool_acc.get(idx)
                            if acc is not None:
                                piece = delta.get("partial_json", "")
                                acc["args"] += piece
                                yield LLMChunk(
                                    kind="tool_call_delta",
                                    tool_call_id=acc["id"],
                                    tool_call_name=acc["name"],
                                    tool_call_args_json=piece,
                                )
                    elif et == "content_block_stop":
                        idx = obj.get("index", 0)
                        acc = tool_acc.pop(idx, None)
                        if acc:
                            yield LLMChunk(
                                kind="tool_call",
                                tool_call_id=acc["id"],
                                tool_call_name=acc["name"],
                                tool_call_args_json=acc["args"],
                            )
                    elif et == "message_stop":
                        yield LLMChunk(kind="stop", finish_reason="stop")
                        return


# ─── Ollama (local) ──────────────────────────────────────────────────────
class OllamaProvider:
    name = "ollama"

    def __init__(self, *, base_url: str, model: str = "llama3.1:8b") -> None:
        self._base = base_url.rstrip("/")
        self._model = model

    def _body(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool,
        tools: list[ToolDefinition] | None,
        stream: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": stream,
            "options": {"temperature": 0.2},
        }
        if json_mode:
            body["format"] = "json"
        if tools:
            body["tools"] = to_ollama(tools)
        return body

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> str:
        import httpx

        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(
                f"{self._base}/api/chat",
                json=self._body(messages, json_mode=json_mode, tools=tools, stream=False),
            )
            r.raise_for_status()
            data = r.json()
        return ((data.get("message") or {}).get("content")) or ""

    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        import httpx

        body = self._body(messages, json_mode=json_mode, tools=tools, stream=True)
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, read=None)) as client:
            async with client.stream("POST", f"{self._base}/api/chat", json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    msg = obj.get("message") or {}
                    if (txt := msg.get("content")):
                        yield LLMChunk(kind="text", text=txt)
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        args_obj = fn.get("arguments")
                        args_json = json.dumps(args_obj) if not isinstance(args_obj, str) else args_obj
                        yield LLMChunk(
                            kind="tool_call",
                            tool_call_id=tc.get("id") or fn.get("name", "tool"),
                            tool_call_name=fn.get("name", ""),
                            tool_call_args_json=args_json or "",
                        )
                    if obj.get("done"):
                        yield LLMChunk(kind="stop", finish_reason=obj.get("done_reason", "stop"))
                        return


def _is_rule_fallback_chat_session(messages: list[LLMMessage]) -> bool:
    """True when the Live Agent Console (or compatible) sends a normal chat turn."""
    if not any(m.role == "system" and m.content and "HumynX" in m.content for m in messages):
        return False
    user_last = next((m.content for m in reversed(messages) if m.role == "user"), "")
    s = (user_last or "").strip()
    if not s:
        return False
    if s.startswith("{") and '"goal"' in s:
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            return True
        return not (isinstance(obj, dict) and "goal" in obj)
    return True


def _rule_fallback_chat_answer(user_q: str) -> str:
    """Short markdown answers when no LLM key is configured (Chat mode)."""
    q = user_q.lower()
    parts: list[str] = []

    if "docker" in q and "socket" in q:
        parts.extend([
            "### Docker socket with Docker Desktop (Windows/Linux containers)\n\n",
            "- **Security:** exposing `/var/run/docker.sock` gives that container full access to the host Docker API — only use trusted images.\n",
            "- **Typical bind mount:** map the engine socket into the container:\n",
            "  ```yaml\n  volumes:\n    - /var/run/docker.sock:/var/run/docker.sock\n  ```\n",
            "  or `docker run -v /var/run/docker.sock:/var/run/docker.sock ...`\n",
            "- **Docker Desktop (Windows):** Linux containers still use the Unix socket path *inside the Linux VM*; your Windows Docker CLI talks to the same engine.\n",
            "- If a client does not auto-detect the socket, set `DOCKER_HOST=unix:///var/run/docker.sock`.\n\n",
        ])

    if "deployment" in q and "statefulset" in q:
        parts.extend([
            "### Deployment vs StatefulSet\n\n",
            "- **Deployment:** for stateless apps; ReplicaSet manages replicas; pod names are disposable; rolling updates.\n",
            "- **StatefulSet:** stable identity per replica, ordered rolling deploy/scale, and usually one **PersistentVolumeClaim** per pod — common for databases and clustered stateful systems.\n\n",
        ])

    if any(k in q for k in ("hap", "humynx", "humanoid agent platform")):
        parts.extend([
            "### HumynX / HAP (sketch)\n\n",
            "- Core pieces include **agent-service** (LLM + planning), **orchestrator**, **execution-service** (shell/k8s), **tool-connector-service** (Git/Jira/etc.), and supporting data/audit services.\n",
            "- For natural-language answers like a real model, set `OPENAI_API_KEY` (and optional `OPENAI_BASE_URL` for an OpenAI-compatible hub), `ANTHROPIC_API_KEY`, or `OPENROUTER_API_KEY` in `infrastructure/docker/.env` and recreate **agent-service**.\n\n",
        ])

    if not parts:
        parts.append(
            "This reply is from the **offline rule-based** path (no LLM API key in **agent-service**). "
            "Add `OPENAI_API_KEY` (optional `OPENAI_BASE_URL` for OpenAI-compatible gateways), `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, or point **Ollama** at `OLLAMA_BASE_URL`, "
            "then restart **agent-service** for full answers.\n\n",
        )
        snippet = user_q.strip()[:2000]
        parts.append(f"**You asked:** {snippet}\n\n")
        parts.append(
            "**Chat** mode here only calls the configured LLM — it does not run agent tools. "
            "Switch to **Agent task** when you want tool-using runs.\n",
        )
    else:
        parts.append(
            "\n---\n_Offline fallback answer; configure an LLM key in `.env` for richer responses._\n",
        )

    return "".join(parts)


# ─── Rule-based fallback ─────────────────────────────────────────────────
class RuleBasedFallbackProvider:
    """Deterministic, demo-quality 'planner brain' that runs without any API key.

    Pattern-matches the goal against a library of realistic engineering tasks
    and emits a JSON plan that has the right shape and capability mix —
    including read-only steps + at least one risky step so the safety pipeline
    visibly engages.

    When the system prompt identifies **HumynX** chat (same as the Live Agent
    Console) and the last user message is not agent JSON, returns markdown
    prose instead of a planner JSON blob.
    """

    name = "rule_fallback"

    async def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> str:
        user_msg = next((m.content for m in reversed(messages) if m.role == "user"), "")
        if _is_rule_fallback_chat_session(messages):
            return _rule_fallback_chat_answer(user_msg)
        try:
            payload = json.loads(user_msg)
        except json.JSONDecodeError:
            payload = {"goal": user_msg, "role": "engineer"}
        plan = _craft_plan(
            payload.get("goal", ""),
            payload.get("role", "engineer"),
            client_hints=payload.get("client_hints"),
        )
        return json.dumps(plan)

    async def complete_stream(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        tools: list[ToolDefinition] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        full = await self.complete(messages, json_mode=json_mode, tools=tools)
        # Slice into ~30-char pieces with a short sleep so the SSE consumer
        # sees something that looks like real streaming during demos.
        for i in range(0, len(full), 30):
            yield LLMChunk(kind="text", text=full[i : i + 30])
            await asyncio.sleep(0.02)
        yield LLMChunk(kind="stop", finish_reason="stop")


def _hints_windows(client_hints: Any) -> bool:
    if not isinstance(client_hints, dict):
        return False
    os_raw = str(client_hints.get("os") or "").strip().lower()
    return "windows" in os_raw or os_raw in ("win32",)


def _hints_macos(client_hints: Any) -> bool:
    if not isinstance(client_hints, dict):
        return False
    os_raw = str(client_hints.get("os") or "").strip().lower()
    return os_raw in ("macos", "darwin", "mac") or "mac os" in os_raw


def _extract_github_repo_slug(goal: str) -> str | None:
    """Pick out `owner/name` from URLs or `owner/name` tokens."""
    g = goal.strip()
    # https://github.com/org/repo or github.com/org/repo
    m = re.search(r"github\.com/([\w.-]+)/([\w.-]+)(?:\s|/|\?|#|$|\.git)", g, re.I)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    #Bare owner/name (avoid matching "role/steps" noise: require github or repo-ish context)
    if re.search(r"\bgithub\b", g, re.I):
        m = re.search(r"\b([\w.-]+)/([\w.-]+)\b", g)
        if m and m.group(1).lower() not in {"http", "https", "ftp"}:
            return f"{m.group(1)}/{m.group(2)}"
    # Explicit "org/repo" near repo / read / architecture words
    if re.search(r"\b(repo|repository|readme|architecture)\b", g, re.I):
        m = re.search(r"\b([\w][\w.-]*)/([\w][\w.-]*)\b", g)
        if m and m.group(1).lower() not in {"http", "https"}:
            left, right = m.group(1), m.group(2)
            # Skip common false positives
            if left.isdigit() or (left.lower() == "http" and right.lower() == "www"):
                return None
            return f"{left}/{right}"
        # "Read the JainVerse repo" → try owner/repo = name/name (user can correct if wrong)
        m = re.search(r"\bthe\s+([\w][\w.-]{1,})\s+repo(sitory)?\b", g, re.I)
        if m:
            name = m.group(1)
            if name.lower() not in {"my", "a", "an", "this", "that", "your", "our", "same", "entire", "whole"}:
                return f"{name}/{name}"
    return None


def _wants_github_repo_summary(goal: str) -> bool:
    g = goal.lower()
    return bool(
        re.search(
            r"\b(architecture|architectural|summar(y|ise|ize)|overview|structure|"
            r"layout|readme|inspect|analyze|analyse|explain|describe)\b",
            g,
        )
        or (
            re.search(r"\b(read|review|scan|explore)\b", g)
            and re.search(r"\b(repo|repository)\b", g)
        )
    )


def _wants_operator_local_folder(goal: str) -> bool:
    g = goal.lower()
    return bool(
        re.search(r"\b(mkdir|create|make|add)\b.*\b(folder|directory|dir)\b", g)
        or re.search(r"\b(folder|directory|dir)\b.*\b(desktop|windows|my pc|local machine)\b", g)
        or re.search(r"\b(desktop|windows|my pc)\b.*\b(folder|directory|mkdir|create)\b", g)
    )


def _desktop_folder_relative(goal: str) -> str:
    """Path under OS user profile (Desktop/...); bridge rejects ``..``."""
    m = re.search(
        r"(?:folder|directory|dir)\s+(?:named|called)?\s*[\"']?([A-Za-z0-9_.-]{1,64})[\"']?",
        goal,
        re.I,
    )
    if m:
        return f"Desktop/{m.group(1)}"
    m = re.search(r"[\"']([A-Za-z0-9_.-]{1,64})[\"']\s+(?:folder|directory)", goal, re.I)
    if m:
        return f"Desktop/{m.group(1)}"
    return "Desktop/hap-desktop-folder"


def _wants_operator_local_text_file(goal: str) -> bool:
    """Create/write a small text file on the operator machine (not the Linux sandbox)."""
    g = goal.lower()
    if not (re.search(r"\b(create|write|save)\b", g) and re.search(r"\bfile\b", g)):
        return False
    return bool(
        re.search(r"\b(desktop|documents|downloads|profile|my pc|workstation)\b", g)
        or re.search(r"\b(on|under)\s+(?:my\s+)?(?:windows|mac|machine)\b", g)
    )


def _default_desktop_file_body(goal: str) -> str:
    m = re.search(r"\b(?:content|text)\s*(?:is|:)\s*[`\"']([^`\"']{1,800})[`\"']", goal, re.I)
    if m:
        return m.group(1).strip() + "\n"
    snippet = goal.strip().replace("\r", " ")
    if len(snippet) > 400:
        snippet = snippet[:397] + "..."
    return f"# Written via HumynX desktop bridge\n# Goal: {snippet}\n"


def _desktop_text_file_relative(goal: str) -> tuple[str, str]:
    """``(profile-relative path, utf-8 body)`` for write_text_under_profile."""
    m = re.search(
        r"\b([\w.-]{1,80}\.(?:txt|md|markdown|log|json|ya?ml|csv|env))\b",
        goal,
        re.I,
    )
    if m:
        return f"Desktop/{m.group(1)}", _default_desktop_file_body(goal)
    m = re.search(
        r"\bfile\s+(?:named|called)\s*[`\"']?([\w.-]{1,64})(?:[`\"'.\s]|$)",
        goal,
        re.I,
    )
    if m:
        name = m.group(1)
        if "." not in name:
            name = f"{name}.txt"
        return f"Desktop/{name}", _default_desktop_file_body(goal)
    return "Desktop/hap-note.txt", _default_desktop_file_body(goal)


def _extract_url_from_goal(goal: str) -> str | None:
    m = re.search(r"(https?://[^\s\])}'\"<>]+)", goal, re.I)
    if not m:
        return None
    return m.group(1).rstrip(".,);")


def _wants_desktop_browser(goal: str) -> bool:
    g = goal.lower()
    url = _extract_url_from_goal(goal)
    # Jira Cloud backlog/board links + create wording → use Jira API (connector:jira.write), not open_url.
    if url and "atlassian.net" in url.lower() and "/jira" in url.lower():
        if _wants_jira_create_issue(goal):
            return False
        if re.search(r"\b(create|add|new|submit|raise|file|log)\b", g) and re.search(
            r"\b(ticket|issue|story|task|bug|backlog|sprint|item)\b",
            g,
        ):
            return False
    if url:
        return bool(re.search(r"\b(open|launch|show|browse|visit|go\s+to)\b", g))
    return bool(re.search(r"\b(open|launch)\b.*\b(chrome|browser)\b", g) or re.search(r"\bchrome\b.*\b(open|launch)\b", g))


def _wants_file_manager(goal: str) -> bool:
    g = goal.lower()
    return bool(
        re.search(r"\b(open|show)\s+(?:windows\s+)?explorer\b", g)
        or re.search(r"\b(open|show)\s+finder\b", g)
        or re.search(r"\bfile\s+manager\b", g)
    )


def _wants_jira_github_crew_read(goal: str) -> bool:
    """Read-only goals that explicitly combine Jira work tracking and GitHub (CrewAI-style)."""
    g = goal.lower()
    j = bool(re.search(r"\b(jira|tickets?|sprint)\b", g))
    gh = bool(re.search(r"\b(github|repos?|pull requests?|prs?)\b", g))
    if not j or not gh:
        return False
    if "jira" not in g or "github" not in g:
        return False
    return bool(
        re.search(r"\b(both|together|across|combined|overview|snapshot|status|pulse|dashboard)\b", g)
        or re.search(r"\bjira\b.*\bgithub\b", g)
        or re.search(r"\bgithub\b.*\bjira\b", g)
    )


def _plan_desktop_host(goal: str, role: str, client_hints: Any) -> dict[str, Any] | None:
    """Host PC actions via ``connector:desktop.write`` + local bridge (Docker → host.docker.internal)."""
    allowed = set(resolve_agent(role).tool_allowlist)
    if "connector:desktop.write" not in allowed:
        return None

    if _wants_desktop_browser(goal):
        url = _extract_url_from_goal(goal)
        if not url and re.search(r"\b(chrome|browser)\b", goal.lower()):
            url = "https://www.google.com"
        if url:
            chrome = bool(re.search(r"\bchrome\b", goal.lower()))
            ba = "open_url_chrome" if chrome else "open_url"
            return {
                "title": "Open browser on your machine (desktop bridge)",
                "rationale": (
                    "Uses connector:desktop.write to reach the HumynX Desktop Bridge on the host PC. "
                    "Requires DESKTOP_BRIDGE_URL and the bridge process running locally; "
                    "DESKTOP_BRIDGE_TOKEN optional on loopback (set on both sides for auth)."
                ),
                "steps": [
                    {
                        "action": "connector:desktop.write",
                        "args": {"action": ba, "url": url},
                        "rationale": "Open URL via host OS default browser or Chrome.",
                    },
                ],
            }

    if _wants_file_manager(goal):
        rel = "Desktop"
        return {
            "title": "Open file manager (desktop bridge)",
            "rationale": "Opens Explorer / Finder at a folder under your user profile.",
            "steps": [
                {
                    "action": "connector:desktop.write",
                    "args": {"action": "open_explorer", "relative_path": rel},
                    "rationale": "Launch host file manager at Desktop.",
                },
            ],
        }

    if _wants_operator_local_text_file(goal):
        rel_path, body = _desktop_text_file_relative(goal)
        return {
            "title": "Create text file on your workstation (desktop bridge)",
            "rationale": (
                "Writes a UTF-8 file under your user profile via the Desktop Bridge "
                "(same class of capability as Open Interpreter file edits — bounded and path-scoped here)."
            ),
            "steps": [
                {
                    "action": "connector:desktop.write",
                    "args": {
                        "action": "write_text_under_profile",
                        "relative_path": rel_path,
                        "content": body,
                    },
                    "rationale": f"Create {rel_path} on the host",
                },
            ],
        }

    return None


def _plan_windows_manual_folder(goal: str, role: str) -> dict[str, Any]:
    """Never schedule misleading mkdir in Linux sandbox when UI says Windows."""
    allowed = set(resolve_agent(role).tool_allowlist)
    body = (
        "Browser client_hints report Windows. "
        "HAP execution:shell.run runs only inside the Linux execution sandbox — "
        "it cannot create a folder on your Windows Desktop.\n\n"
        "On your PC, open PowerShell and run:\n"
        '  New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\\Desktop\\desktop-demo-folder"\n\n'
        "Or Command Prompt:\n"
        '  mkdir "%USERPROFILE%\\Desktop\\desktop-demo-folder"\n\n'
        f"(Goal: {goal[:280]})"
    )
    if "memory:write" in allowed:
        return {
            "title": "Windows Desktop folder (manual — your PC)",
            "rationale": (
                "client_hints.os is Windows — do not run mkdir in the remote Linux sandbox for Desktop paths; "
                "record local commands instead."
            ),
            "steps": [
                {
                    "action": "memory:write",
                    "args": {
                        "kind": "task",
                        "content": body,
                        "metadata": {"manual_windows": True, "planner": "rule_fallback"},
                        "source": "hap.planner.windows_manual",
                    },
                    "rationale": "Persist instructions for the operator; sandbox shell cannot reach Windows.",
                },
            ],
        }
    script = (
        "cat <<'EOF'\n"
        "[HAP] Browser reports Windows - this shell is Linux-only and cannot touch your Desktop.\n\n"
        "On your PC run PowerShell:\n"
        '  New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\\Desktop\\desktop-demo-folder"\n'
        "EOF"
    )
    return {
        "title": "Windows Desktop folder (see stdout — run on your PC)",
        "rationale": (
            "Role lacks memory:write — printing instructions via sandbox stdout. "
            "Still not creating anything on your Windows machine."
        ),
        "steps": [
            {
                "action": "execution:shell.run",
                "args": {"command": script, "session_id": "demo"},
                "rationale": "Echo operator-local PowerShell; sandbox cannot create your Desktop folder.",
            },
        ],
    }


def _plan_macos_manual_folder(goal: str, role: str) -> dict[str, Any]:
    allowed = set(resolve_agent(role).tool_allowlist)
    body = (
        "Browser client_hints report macOS. "
        "HAP execution:shell.run runs only inside the Linux sandbox — "
        "it cannot create a folder in Finder on your Mac.\n\n"
        "On your Mac Terminal:\n"
        '  mkdir -p "$HOME/Desktop/desktop-demo-folder"\n\n'
        f"(Goal: {goal[:280]})"
    )
    if "memory:write" in allowed:
        return {
            "title": "macOS Desktop folder (manual — your Mac)",
            "rationale": "client_hints.os is macOS — record local commands instead of sandbox mkdir.",
            "steps": [
                {
                    "action": "memory:write",
                    "args": {
                        "kind": "task",
                        "content": body,
                        "metadata": {"manual_macos": True, "planner": "rule_fallback"},
                        "source": "hap.planner.macos_manual",
                    },
                    "rationale": "Persist macOS Terminal instructions.",
                },
            ],
        }
    script = (
        "cat <<'EOF'\n"
        "[HAP] Browser reports macOS - this shell is Linux-only.\n\n"
        "On your Mac run:\n"
        '  mkdir -p "$HOME/Desktop/desktop-demo-folder"\n'
        "EOF"
    )
    return {
        "title": "macOS Desktop folder (see stdout — run on your Mac)",
        "rationale": "Role lacks memory:write — printing macOS instructions to stdout.",
        "steps": [
            {
                "action": "execution:shell.run",
                "args": {"command": script, "session_id": "demo"},
                "rationale": "Echo operator-local commands for Finder/Desktop.",
            },
        ],
    }


def _wants_jira_create_issue(goal: str) -> bool:
    """True when the goal is to open a new Jira work item (not sprint/search read)."""
    g = goal.strip().lower()
    if re.search(
        r"\b(?:create|add|file|open|log|raise|submit)\s+(?:an?\s+)?(?:new\s+)?(?:jira\s+)?"
        r"(?:ticket|issue|story|task|bug)\b",
        g,
    ):
        return True
    if re.search(r"\bcreate\s+(?:an?\s+)?(?:new\s+)?issue\b", g) and re.search(
        r"\b(jira|ticket|board|sprint|story|epic|project|backlog)\b",
        g,
    ):
        return True
    if re.search(r"\b(create|add|new|put|submit|raise|file)\b", g) and re.search(r"\bbacklog\b", g):
        if re.search(r"\b(jira|ticket|issue|story|task|bug|item)\b", g):
            return True
    return False


def _plan_jira_create_issue_rule(goal: str, role: str) -> dict[str, Any] | None:
    """Rule-based plan: file an issue via Jira REST (not desktop browser)."""
    jira_allow = set(resolve_agent(role).tool_allowlist)
    if not _wants_jira_create_issue(goal) or "connector:jira.write" not in jira_allow:
        return None
    proj = _extract_jira_project_key(goal) or "PROJ"
    summary = _jira_issue_summary_from_goal(goal)
    write_steps: list[dict[str, Any]] = []
    if "memory:read" in jira_allow:
        write_steps.append(
            {"action": "memory:read", "args": {"query": goal}, "rationale": "Optional context before filing."},
        )
    write_steps.append(
        {
            "action": "connector:jira.write",
            "args": {
                "action": "create_issue",
                "project": proj,
                "summary": summary,
                "description": "",
                "issuetype": "Task",
            },
            "rationale": "Create the Jira issue via API (not desktop open_url). Set JIRA_* on tool-connector.",
        },
    )
    return {
        "title": f"Jira: {goal[:70]}",
        "rationale": "File a new issue via Jira REST (project inferred from goal or defaults to PROJ).",
        "steps": write_steps,
    }


def _extract_jira_project_key(goal: str) -> str | None:
    """Best-effort Jira project **key** (not space name): /projects/SCRUM/ wins; PROJ-123 → PROJ; ``in SCRUM``."""
    m = re.search(r"/projects/([A-Za-z][A-Za-z0-9_]{1,19})/", goal)
    if m:
        return m.group(1).upper()
    m = re.search(r"[?&]projectKey=([A-Za-z][A-Za-z0-9_]{1,19})\b", goal, re.I)
    if m:
        return m.group(1).upper()
    m = re.search(r"\b([A-Z][A-Z0-9]{1,9})-\d+\b", goal)
    if m:
        return m.group(1)
    m = re.search(r"\b(?:project|in|to|for)\s+([A-Z][A-Z0-9]{1,9})\b", goal)
    if m:
        return m.group(1).upper()
    return None


def _jira_issue_summary_from_goal(goal: str) -> str:
    t = goal.strip()
    if not t:
        return "HAP: new issue"
    if len(t) > 180:
        return t[:177].rstrip() + "..."
    return t


def _craft_plan(goal: str, role: str, client_hints: Any = None) -> dict[str, Any]:
    g = goal.lower()

    jira_create_plan = _plan_jira_create_issue_rule(goal, role)
    if jira_create_plan is not None:
        return jira_create_plan

    host_plan = _plan_desktop_host(goal, role, client_hints)
    if host_plan is not None:
        return host_plan

    if re.search(r"\b(delete|destroy|drop|wipe|nuke|terminate)\b", g) and "prod" in g:
        return {
            "title": f"DevOps remediation: {goal[:70]}",
            "rationale": "Goal touches production destructive operations. Read first, dry-run, then propose change.",
            "steps": [
                {"action": "execution:k8s.read", "args": {"command": "kubectl get pods -n prod -o wide", "session_id": "demo"}, "rationale": "Snapshot current prod pod state"},
                {"action": "memory:read", "args": {"query": f"runbook for: {goal}"}, "rationale": "Check for an existing playbook"},
                {"action": "execution:k8s.delete:prod", "args": {"command": f"kubectl delete pod -n prod {_pod_from(goal)}", "session_id": "demo"}, "env": "prod", "rationale": "Targeted pod removal"},
            ],
        }
    if re.search(r"\b(deploy|rollout|release|ship)\b", g):
        return {
            "title": f"Deployment: {goal[:70]}",
            "rationale": "Standard deploy path: validate → dry-run → apply (non-prod).",
            "steps": [
                {"action": "execution:git.read", "args": {"repo": "<inferred>", "path": "."}, "rationale": "Inspect target repo"},
                {"action": "execution:k8s.read", "args": {"command": "kubectl get deployments", "session_id": "demo"}, "rationale": "List current deployments"},
                {"action": "execution:k8s.apply:non-prod", "args": {"command": "kubectl apply -f deploy.yaml --dry-run=server", "session_id": "demo"}, "env": "staging", "rationale": "Dry-run server-side validation"},
            ],
        }
    if re.search(r"\b(test|qa|regression|coverage)\b", g):
        return {
            "title": f"QA: {goal[:70]}",
            "rationale": "Run scoped tests in the sandbox; report failures.",
            "steps": [
                {"action": "execution:git.read", "args": {"repo": "<inferred>", "path": "tests"}, "rationale": "Find test layout"},
                {"action": "execution:shell.run", "args": {"command": "pytest -q", "session_id": "demo"}, "rationale": "Run full suite"},
            ],
        }
    crew_allow = set(resolve_agent(role).tool_allowlist)
    if (
        _wants_jira_github_crew_read(goal)
        and "connector:jira.read" in crew_allow
        and "connector:github.read" in crew_allow
    ):
        return {
            "title": f"Jira + GitHub read: {goal[:70]}",
            "rationale": (
                "Multi-step read-only workflow across ticketing and code hosting "
                "(CrewAI-style handoff pattern; no writes)."
            ),
            "steps": [
                {
                    "action": "connector:jira.read",
                    "args": {
                        "action": "search",
                        "jql": "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC",
                    },
                    "rationale": "Open Jira work for the authenticated user",
                },
                {
                    "action": "connector:github.read",
                    "args": {"action": "list_my_repos", "limit": 30},
                    "rationale": "Repositories visible to GITHUB_TOKEN",
                },
            ],
        }
    if re.search(r"\b(pr|pull request|review|merge)\b", g):
        pr_allow = set(resolve_agent(role).tool_allowlist)
        steps: list[dict[str, Any]] = []
        if re.search(r"\bjira\b", g) and "connector:jira.read" in pr_allow:
            steps.append(
                {
                    "action": "connector:jira.read",
                    "args": {
                        "action": "search",
                        "jql": "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC",
                    },
                    "rationale": "Open Jira work for reviewer context (multi-agent / crew-style read)",
                },
            )
        steps.extend(
            [
                {"action": "connector:github.read", "args": {"action": "list_prs"}, "rationale": "List open PRs"},
                {"action": "execution:git.read", "args": {"repo": "<inferred>", "path": "."}, "rationale": "Diff inspection"},
            ],
        )
        title = f"Code review (+ Jira): {goal[:70]}" if len(steps) > 2 else f"Code review: {goal[:70]}"
        return {
            "title": title,
            "rationale": "Read-only PR review path (optionally layered with Jira when the goal names both).",
            "steps": steps,
        }
    if re.search(r"\b(jira|ticket|sprint|standup|blocker)\b", g):
        return {
            "title": f"Scrum: {goal[:70]}",
            "rationale": "Read-only Jira aggregation.",
            "steps": [
                {"action": "memory:read", "args": {"query": goal}, "rationale": "Pull related context"},
                {
                    "action": "connector:jira.read",
                    "args": {"action": "search", "jql": "assignee = currentUser() AND sprint in openSprints()"},
                    "rationale": "Pull active sprint tickets",
                },
            ],
        }

    gh_slug = _extract_github_repo_slug(goal)
    if gh_slug and _wants_github_repo_summary(goal):
        return {
            "title": f"GitHub repo overview: {gh_slug}",
            "rationale": (
                "Use GitHub API via connector:github.read (repo_architecture_scan) — "
                "needs GITHUB_TOKEN with repo read access. Execution:git.read cannot "
                "clone remote repos by slug alone."
            ),
            "steps": [
                {
                    "action": "connector:github.read",
                    "args": {"action": "repo_architecture_scan", "repo": gh_slug},
                    "rationale": "Metadata + README + shallow tree into one outline.",
                },
            ],
        }

    if (
        re.search(r"\bgithub\b", g)
        and re.search(r"\b(repo|repos|repositor)", g)
        and re.search(r"\b(list|what|which|show|available|see|tell)\b", g)
    ):
        return {
            "title": f"GitHub repositories: {goal[:70]}",
            "rationale": (
                "Use connector:github.read (GitHub API), not shell docker/gh — "
                "listing GitHub repos is not a Docker operation."
            ),
            "steps": [
                {
                    "action": "connector:github.read",
                    "args": {"action": "list_my_repos", "limit": 50},
                    "rationale": "Repositories visible to GITHUB_TOKEN (configure in tool-connector env).",
                },
            ],
        }
    # Folder on operator machine vs Linux sandbox — respect browser client_hints.os.
    if _wants_operator_local_folder(goal):
        allowed_fold = set(resolve_agent(role).tool_allowlist)
        if "connector:desktop.write" in allowed_fold:
            rel = _desktop_folder_relative(goal)
            return {
                "title": f"Desktop folder on your workstation (desktop bridge)",
                "rationale": (
                    "Create a folder under your user profile via HumynX Desktop Bridge. "
                    "DESKTOP_BRIDGE_URL defaults in Compose for tool-connector-service; "
                    "token optional on loopback (see contrib/desktop-bridge)."
                ),
                "steps": [
                    {
                        "action": "connector:desktop.write",
                        "args": {"action": "mkdir_under_profile", "relative_path": rel},
                        "rationale": f"Mkdir profile-relative path {rel}",
                    },
                ],
            }
        if _hints_windows(client_hints):
            return _plan_windows_manual_folder(goal, role)
        if _hints_macos(client_hints):
            return _plan_macos_manual_folder(goal, role)
        return {
            "title": f"Sandbox folder: {goal[:70]}",
            "rationale": (
                "No OS hint from browser — assuming folder should be created in the Linux execution sandbox "
                "(not your physical Desktop). HOME is the session workspace."
            ),
            "steps": [
                {"action": "memory:read", "args": {"query": goal}, "rationale": "Anchor context"},
                {
                    "action": "execution:shell.run",
                    "args": {"command": 'mkdir -p "$HOME/desktop-demo-folder"', "session_id": "demo"},
                    "rationale": (
                        "Create a directory under the sandbox workspace ($HOME). "
                        "Send client_hints from the UI if this should target your Windows/macOS machine instead."
                    ),
                },
            ],
        }
    return {
        "title": f"{role.title()}: {goal[:80]}",
        "rationale": "Generic two-step plan — context retrieval then read-only inspection.",
        "steps": [
            {"action": "memory:read", "args": {"query": goal}, "rationale": "Retrieve relevant memory"},
            {"action": "execution:git.read", "args": {"repo": "<inferred>", "path": "."}, "rationale": "Repo overview"},
        ],
    }


def _pod_from(goal: str) -> str:
    m = re.search(r"\b(payments|orders|users|auth|billing|gateway|api)[-_a-z0-9]*", goal.lower())
    return f"{m.group(0)}-failing-abc123" if m else "failing-pod-abc123"


def _build_openai_from_env() -> OpenAIProvider | None:
    key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not key:
        return None
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    base = (os.getenv("OPENAI_BASE_URL") or "").strip()
    if base:
        return OpenAIProvider(api_key=key, model=model, base_url=base)
    return OpenAIProvider(api_key=key, model=model)


def _build_openrouter_from_env() -> "OpenRouterProvider | None":
    key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    if not key:
        return None
    return OpenRouterProvider(
        api_key=key,
        model=os.getenv("OPENROUTER_MODEL", "openrouter/auto"),
        base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        site_url=os.getenv("OPENROUTER_SITE_URL"),
        app_name=os.getenv("OPENROUTER_APP_NAME", "HAP"),
    )


# Matches docker `.env` key `LLM_DEFAULT_PROVIDER` (openai | anthropic | openrouter | ollama).
_VALID_LLM_DEFAULT = frozenset({"openai", "anthropic", "openrouter", "ollama"})


def select_default_provider() -> BaseLLMProvider:
    pref = (os.getenv("LLM_DEFAULT_PROVIDER") or "").strip().lower()
    if pref in _VALID_LLM_DEFAULT:
        if pref == "openai" and (oa := _build_openai_from_env()) is not None:
            return oa
        if pref == "anthropic" and (k := (os.getenv("ANTHROPIC_API_KEY") or "").strip()):
            return AnthropicProvider(api_key=k, model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest"))
        if pref == "openrouter" and (orp := _build_openrouter_from_env()) is not None:
            return orp
        if pref == "ollama":
            ollama_url = os.getenv("OLLAMA_BASE_URL")
            if ollama_url and _ollama_reachable(ollama_url):
                return OllamaProvider(base_url=ollama_url, model=os.getenv("OLLAMA_MODEL", "llama3.1:8b"))
    if (oa := _build_openai_from_env()) is not None:
        return oa
    if (k := (os.getenv("ANTHROPIC_API_KEY") or "").strip()):
        return AnthropicProvider(api_key=k, model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest"))
    if (orp := _build_openrouter_from_env()) is not None:
        return orp
    ollama_url = os.getenv("OLLAMA_BASE_URL")
    if ollama_url and _ollama_reachable(ollama_url):
        return OllamaProvider(base_url=ollama_url, model=os.getenv("OLLAMA_MODEL", "llama3.1:8b"))
    return RuleBasedFallbackProvider()


def _ollama_reachable(url: str) -> bool:
    try:
        import socket
        from urllib.parse import urlparse

        u = urlparse(url)
        host = u.hostname or "localhost"
        port = u.port or 11434
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False
