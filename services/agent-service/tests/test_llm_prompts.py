"""Versioned prompt registry."""

from __future__ import annotations

import pytest

from app.domain.llm.prompts import PromptRegistry, PromptTemplate, build_default_registry


def test_default_registry_has_expected_prompts():
    reg = build_default_registry()
    ids = set(reg.list_ids())
    assert {"planner.system.v1", "planner.user.v1", "summarize.system.v1"}.issubset(ids)


def test_get_latest_returns_highest_version():
    reg = PromptRegistry()
    reg.add(PromptTemplate(name="x", version="v1", template="A"))
    reg.add(PromptTemplate(name="x", version="v3", template="C"))
    reg.add(PromptTemplate(name="x", version="v2", template="B"))
    assert reg.get("x.latest").version == "v3"


def test_render_substitutes_format_keys():
    reg = build_default_registry()
    out = reg.render("planner.system.latest", {"role_system_prompt": "be terse"})
    assert "be terse" in out


def test_render_raises_with_missing_key():
    reg = build_default_registry()
    with pytest.raises(KeyError):
        reg.render("planner.system.latest", {})
    with pytest.raises(KeyError):
        reg.render(
            "planner.user.latest",
            {"goal": "x", "role": "engineer", "tool_allowlist_json": "[]"},
        )


def test_unknown_id_raises():
    reg = PromptRegistry()
    with pytest.raises(KeyError):
        reg.get("nope.latest")


def test_planner_user_template_renders_with_typical_inputs():
    reg = build_default_registry()
    out = reg.render(
        "planner.user.latest",
        {
            "goal": "do x",
            "role": "engineer",
            "tool_allowlist_json": "[\"a\",\"b\"]",
            "client_hints_json": "null",
        },
    )
    assert "\"goal\": \"do x\"" in out
    assert "\"role\": \"engineer\"" in out
    assert "\"a\"" in out
    assert "\"client_hints\": null" in out
