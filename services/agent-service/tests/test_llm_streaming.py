"""Streaming chunk collectors + rule-based provider streaming."""

from __future__ import annotations

import json
from typing import AsyncIterator

import pytest

from app.domain.llm.providers import LLMMessage, RuleBasedFallbackProvider
from app.domain.llm.streaming import LLMChunk, collect_text, collect_tool_calls


async def _stream(chunks: list[LLMChunk]) -> AsyncIterator[LLMChunk]:
    for c in chunks:
        yield c


@pytest.mark.asyncio
async def test_collect_text_concatenates_text_chunks():
    out = await collect_text(_stream([
        LLMChunk(kind="text", text="Hel"),
        LLMChunk(kind="text", text="lo "),
        LLMChunk(kind="text", text="world"),
        LLMChunk(kind="stop", finish_reason="stop"),
    ]))
    assert out == "Hello world"


@pytest.mark.asyncio
async def test_collect_text_raises_on_error_chunk():
    with pytest.raises(RuntimeError, match="boom"):
        await collect_text(_stream([
            LLMChunk(kind="text", text="x"),
            LLMChunk(kind="error", detail="boom"),
        ]))


@pytest.mark.asyncio
async def test_collect_tool_calls_assembles_complete_call():
    text, calls = await collect_tool_calls(_stream([
        LLMChunk(kind="text", text="Looking up"),
        LLMChunk(kind="tool_call", tool_call_id="t1", tool_call_name="search",
                 tool_call_args_json='{"q": "hello"}'),
        LLMChunk(kind="stop"),
    ]))
    assert text == "Looking up"
    assert len(calls) == 1
    assert calls[0]["id"] == "t1"
    assert calls[0]["name"] == "search"
    assert calls[0]["args"] == {"q": "hello"}


@pytest.mark.asyncio
async def test_collect_tool_calls_assembles_streamed_deltas():
    text, calls = await collect_tool_calls(_stream([
        LLMChunk(kind="tool_call_delta", tool_call_id="t1", tool_call_name="search",
                 tool_call_args_json='{"q":'),
        LLMChunk(kind="tool_call_delta", tool_call_id="t1",
                 tool_call_args_json='"hi"'),
        LLMChunk(kind="tool_call_delta", tool_call_id="t1",
                 tool_call_args_json='}'),
        LLMChunk(kind="stop"),
    ]))
    assert calls[0]["name"] == "search"
    assert calls[0]["args"] == {"q": "hi"}


@pytest.mark.asyncio
async def test_collect_tool_calls_falls_back_for_invalid_json():
    text, calls = await collect_tool_calls(_stream([
        LLMChunk(kind="tool_call_delta", tool_call_id="t1", tool_call_name="x",
                 tool_call_args_json="{not json"),
        LLMChunk(kind="stop"),
    ]))
    assert calls[0]["args"]["_raw"] == "{not json"


@pytest.mark.asyncio
async def test_rule_based_fallback_streams_chunks_then_stop():
    p = RuleBasedFallbackProvider()
    chunks: list[LLMChunk] = []
    async for c in p.complete_stream([
        LLMMessage(role="user", content=json.dumps({"goal": "deploy v1.4", "role": "devops"})),
    ]):
        chunks.append(c)
    assert chunks[-1].kind == "stop"
    text_chunks = [c.text for c in chunks if c.kind == "text"]
    assert "".join(text_chunks)  # non-empty plan JSON


@pytest.mark.asyncio
async def test_rule_based_streamed_text_matches_complete():
    p = RuleBasedFallbackProvider()
    msgs = [LLMMessage(role="user", content=json.dumps({"goal": "merge PR", "role": "engineer"}))]
    full = await p.complete(msgs)
    streamed = await collect_text(p.complete_stream(msgs))
    assert streamed == full


@pytest.mark.asyncio
async def test_rule_based_chat_mode_returns_markdown():
    p = RuleBasedFallbackProvider()
    msgs = [
        LLMMessage(role="system", content="You are HumynX, a concise technical copilot."),
        LLMMessage(role="user", content="How do I mount the Docker socket on Windows?"),
    ]
    out = await p.complete(msgs)
    assert "###" in out
    assert "docker.sock" in out.lower() or "socket" in out.lower()
    assert not out.lstrip().startswith("{")


@pytest.mark.asyncio
async def test_rule_based_planner_json_with_humynx_system_stays_json_plan():
    p = RuleBasedFallbackProvider()
    msgs = [
        LLMMessage(role="system", content="You are HumynX."),
        LLMMessage(role="user", content=json.dumps({"goal": "deploy v1.4", "role": "devops"})),
    ]
    out = await p.complete(msgs)
    parsed = json.loads(out)
    assert "steps" in parsed


@pytest.mark.asyncio
async def test_rule_based_jira_github_crew_read_plan():
    p = RuleBasedFallbackProvider()
    msgs = [
        LLMMessage(
            role="user",
            content=json.dumps(
                {
                    "goal": "Give me a status overview of Jira and GitHub",
                    "role": "engineer",
                }
            ),
        ),
    ]
    out = await p.complete(msgs)
    plan = json.loads(out)
    assert len(plan["steps"]) == 2
    assert plan["steps"][0]["action"] == "connector:jira.read"
    assert plan["steps"][0]["args"].get("action") == "search"
    assert "jql" in plan["steps"][0]["args"]
    assert plan["steps"][1]["action"] == "connector:github.read"
    assert plan["steps"][1]["args"].get("action") == "list_my_repos"


@pytest.mark.asyncio
async def test_rule_based_desktop_write_text_file_plan():
    p = RuleBasedFallbackProvider()
    msgs = [
        LLMMessage(
            role="user",
            content=json.dumps(
                {
                    "goal": "Create file PLAN.md on my desktop",
                    "role": "engineer",
                }
            ),
        ),
    ]
    out = await p.complete(msgs)
    plan = json.loads(out)
    assert plan["steps"][0]["action"] == "connector:desktop.write"
    assert plan["steps"][0]["args"]["action"] == "write_text_under_profile"
    assert plan["steps"][0]["args"]["relative_path"] == "Desktop/PLAN.md"
    assert "content" in plan["steps"][0]["args"]


@pytest.mark.asyncio
async def test_rule_based_jira_create_issue_plan():
    p = RuleBasedFallbackProvider()
    msgs = [
        LLMMessage(
            role="user",
            content=json.dumps(
                {
                    "goal": "Create a Jira ticket in ENG for flaky payment webhook",
                    "role": "engineer",
                }
            ),
        ),
    ]
    out = await p.complete(msgs)
    plan = json.loads(out)
    assert any(s["action"] == "connector:jira.write" for s in plan["steps"])
    write = next(s for s in plan["steps"] if s["action"] == "connector:jira.write")
    assert write["args"].get("action") == "create_issue"
    assert write["args"].get("project") == "ENG"
    assert "webhook" in (write["args"].get("summary") or "").lower()


@pytest.mark.asyncio
async def test_rule_jira_create_beats_desktop_open_for_backlog_url():
    """Goals that mention open + Jira backlog URL + create must use Jira API, not desktop bridge."""
    p = RuleBasedFallbackProvider()
    goal = (
        "Open Jira backlog and create a ticket for flaky DNS "
        "https://jainanurag424-0511.atlassian.net/jira/software/projects/SCRUM/boards/1/backlog"
    )
    msgs = [LLMMessage(role="user", content=json.dumps({"goal": goal, "role": "devops"}))]
    out = await p.complete(msgs)
    plan = json.loads(out)
    actions = [s["action"] for s in plan["steps"]]
    assert "connector:jira.write" in actions
    assert "connector:desktop.write" not in actions


@pytest.mark.asyncio
async def test_rule_based_jira_create_issue_from_backlog_url_project():
    p = RuleBasedFallbackProvider()
    goal = (
        "Create a Jira ticket for flaky DNS on the backlog "
        "https://jainanurag424-0511.atlassian.net/jira/software/projects/SCRUM/boards/1/backlog"
    )
    msgs = [
        LLMMessage(
            role="user",
            content=json.dumps({"goal": goal, "role": "devops"}),
        ),
    ]
    out = await p.complete(msgs)
    plan = json.loads(out)
    write = next(s for s in plan["steps"] if s["action"] == "connector:jira.write")
    assert write["args"].get("project") == "SCRUM"
    assert write["args"].get("action") == "create_issue"


@pytest.mark.asyncio
async def test_rule_based_pr_review_prepends_jira_when_goal_names_jira():
    p = RuleBasedFallbackProvider()
    msgs = [
        LLMMessage(
            role="user",
            content=json.dumps(
                {
                    "goal": "merge pr with jira context for engineer review",
                    "role": "engineer",
                }
            ),
        ),
    ]
    out = await p.complete(msgs)
    plan = json.loads(out)
    assert len(plan["steps"]) == 3
    assert plan["steps"][0]["action"] == "connector:jira.read"
    assert plan["steps"][1]["args"].get("action") == "list_prs"
