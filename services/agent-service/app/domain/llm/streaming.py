"""Streaming chunk type + helpers.

Providers stream tokens (or finer pieces — partial tool calls, JSON deltas) as
`LLMChunk` instances. The router and SSE endpoint consume these uniformly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import AsyncIterator, Literal


ChunkKind = Literal["text", "tool_call", "tool_call_delta", "stop", "error"]


@dataclass(slots=True)
class LLMChunk:
    """One streaming chunk from a provider.

    `text` carries plain-text deltas. `tool_call` carries an accumulated tool
    call (id + name + args JSON). `tool_call_delta` carries partial JSON args
    streamed character-by-character (useful for showing the model "writing"
    tool args live on screen). `stop` signals end-of-stream; `error` carries
    a human-readable detail.
    """
    kind: ChunkKind
    text: str = ""
    tool_call_id: str | None = None
    tool_call_name: str | None = None
    tool_call_args_json: str = ""
    finish_reason: str | None = None
    detail: str | None = None
    raw: dict | None = field(default=None, repr=False)


async def collect_text(stream: AsyncIterator[LLMChunk]) -> str:
    """Drain a chunk stream into a single string. Errors raise."""
    pieces: list[str] = []
    async for c in stream:
        if c.kind == "text" and c.text:
            pieces.append(c.text)
        elif c.kind == "error":
            raise RuntimeError(c.detail or "stream error")
        elif c.kind == "stop":
            break
    return "".join(pieces)


async def collect_tool_calls(stream: AsyncIterator[LLMChunk]) -> tuple[str, list[dict]]:
    """Drain a stream collecting both text and any tool calls.

    Returns (text, tool_calls). Each tool call is `{id, name, args}` where
    `args` is the parsed JSON dict (best-effort).
    """
    import json as _json

    pieces: list[str] = []
    calls: dict[str, dict] = {}
    async for c in stream:
        if c.kind == "text" and c.text:
            pieces.append(c.text)
        elif c.kind == "tool_call":
            cid = c.tool_call_id or c.tool_call_name or str(len(calls))
            try:
                args = _json.loads(c.tool_call_args_json) if c.tool_call_args_json else {}
            except _json.JSONDecodeError:
                args = {"_raw": c.tool_call_args_json}
            calls[cid] = {"id": cid, "name": c.tool_call_name, "args": args}
        elif c.kind == "tool_call_delta":
            cid = c.tool_call_id or c.tool_call_name or "0"
            entry = calls.setdefault(cid, {"id": cid, "name": c.tool_call_name, "args_json": ""})
            entry["args_json"] = (entry.get("args_json") or "") + c.tool_call_args_json
            if c.tool_call_name and not entry.get("name"):
                entry["name"] = c.tool_call_name
        elif c.kind == "error":
            raise RuntimeError(c.detail or "stream error")
        elif c.kind == "stop":
            break

    # Finalise any tool_call_delta accumulators that never got a complete frame.
    for cid, entry in list(calls.items()):
        if "args" not in entry:
            try:
                entry["args"] = _json.loads(entry.get("args_json") or "{}")
            except _json.JSONDecodeError:
                entry["args"] = {"_raw": entry.get("args_json", "")}
            entry.pop("args_json", None)

    return "".join(pieces), list(calls.values())


__all__ = ["ChunkKind", "LLMChunk", "collect_text", "collect_tool_calls"]
