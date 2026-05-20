"""Provider-agnostic tool definitions.

A `ToolDefinition` is the JSON schema of a function the model is allowed to
call. We expose three converters because each provider serialises tools
differently:

- OpenAI: top-level `tools` array of `{type:"function", function:{...}}`
- Anthropic: top-level `tools` array of `{name, description, input_schema}`
- Ollama: top-level `tools` array of `{type:"function", function:{...}}` (since 0.3.x)

Tool *responses* (the agent's reply after running the tool) are added to
`messages` with role `tool`. We keep that convention identical to OpenAI
and rewrite when sending to Anthropic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)
    """JSON Schema for the function arguments (object). Should at minimum
    declare `type: "object"` and `properties: {...}`.
    """

    def __post_init__(self) -> None:
        if not isinstance(self.parameters, dict):
            raise TypeError("tool parameters must be a JSON-Schema dict")
        self.parameters.setdefault("type", "object")
        self.parameters.setdefault("properties", {})


@dataclass(slots=True)
class ToolCall:
    """A model-emitted tool call we'll dispatch to the executor."""
    id: str
    name: str
    args: dict[str, Any]


# ── Provider-format converters ────────────────────────────────────────────
def to_openai(tools: list[ToolDefinition]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            },
        }
        for t in tools
    ]


def to_anthropic(tools: list[ToolDefinition]) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "input_schema": t.parameters,
        }
        for t in tools
    ]


def to_ollama(tools: list[ToolDefinition]) -> list[dict[str, Any]]:
    # Ollama mirrors OpenAI's shape since 0.3.x.
    return to_openai(tools)


def parse_openai_tool_call(item: dict[str, Any]) -> ToolCall | None:
    """Parse a non-streaming OpenAI tool_call entry."""
    import json as _json

    if item.get("type") and item.get("type") != "function":
        return None
    fn = item.get("function") or item
    name = fn.get("name")
    if not name:
        return None
    raw_args = fn.get("arguments") or "{}"
    if isinstance(raw_args, str):
        try:
            args = _json.loads(raw_args)
        except _json.JSONDecodeError:
            args = {"_raw": raw_args}
    else:
        args = raw_args
    return ToolCall(id=item.get("id") or name, name=name, args=args)


def parse_anthropic_tool_use(content_block: dict[str, Any]) -> ToolCall | None:
    if content_block.get("type") != "tool_use":
        return None
    return ToolCall(
        id=content_block.get("id", content_block.get("name", "tool")),
        name=content_block["name"],
        args=dict(content_block.get("input") or {}),
    )


__all__ = [
    "ToolCall",
    "ToolDefinition",
    "parse_anthropic_tool_use",
    "parse_openai_tool_call",
    "to_anthropic",
    "to_ollama",
    "to_openai",
]
