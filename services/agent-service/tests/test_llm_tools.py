"""ToolDefinition + provider-format shaping invariants."""

from __future__ import annotations

import pytest

from app.domain.llm.tools import (
    ToolCall,
    ToolDefinition,
    parse_anthropic_tool_use,
    parse_openai_tool_call,
    to_anthropic,
    to_ollama,
    to_openai,
)


def _tool() -> ToolDefinition:
    return ToolDefinition(
        name="get_weather",
        description="Look up the current weather for a city.",
        parameters={
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    )


def test_default_parameters_dict_is_object_with_properties():
    t = ToolDefinition(name="x", description="d")
    assert t.parameters["type"] == "object"
    assert "properties" in t.parameters


def test_non_dict_parameters_rejected():
    with pytest.raises(TypeError):
        ToolDefinition(name="x", description="d", parameters="not a dict")  # type: ignore[arg-type]


def test_to_openai_shape():
    out = to_openai([_tool()])
    assert out[0]["type"] == "function"
    assert out[0]["function"]["name"] == "get_weather"
    assert "city" in out[0]["function"]["parameters"]["properties"]


def test_to_anthropic_shape():
    out = to_anthropic([_tool()])
    assert out[0]["name"] == "get_weather"
    assert "input_schema" in out[0]
    assert out[0]["input_schema"]["properties"]["city"]["type"] == "string"


def test_to_ollama_matches_openai():
    assert to_ollama([_tool()]) == to_openai([_tool()])


def test_parse_openai_tool_call_string_args():
    item = {"id": "call_1", "type": "function", "function": {"name": "x", "arguments": '{"a": 1}'}}
    tc = parse_openai_tool_call(item)
    assert isinstance(tc, ToolCall)
    assert tc.name == "x" and tc.args == {"a": 1}


def test_parse_openai_tool_call_falls_back_on_invalid_json():
    item = {"id": "c2", "type": "function", "function": {"name": "x", "arguments": "{not-json"}}
    tc = parse_openai_tool_call(item)
    assert tc is not None
    assert tc.args == {"_raw": "{not-json"}


def test_parse_openai_tool_call_returns_none_for_unknown_type():
    assert parse_openai_tool_call({"type": "image", "function": {"name": "x"}}) is None


def test_parse_anthropic_tool_use():
    block = {"type": "tool_use", "id": "tu_1", "name": "search", "input": {"q": "hello"}}
    tc = parse_anthropic_tool_use(block)
    assert isinstance(tc, ToolCall)
    assert tc.id == "tu_1" and tc.name == "search" and tc.args == {"q": "hello"}


def test_parse_anthropic_ignores_text_blocks():
    assert parse_anthropic_tool_use({"type": "text", "text": "hi"}) is None
