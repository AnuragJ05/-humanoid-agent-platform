"""HumynX Chat live-hint triggers."""

from __future__ import annotations

import pytest

from app.application.chat_llm_hints import (
    augment_chat_messages_with_live_hints,
    user_wants_desktop_bridge_facts,
    user_wants_docker_facts,
    user_wants_github_repo_architecture_summary,
    user_wants_github_repo_facts,
)
from app.domain.llm import LLMMessage
from hap_shared.security.principal import Principal


def test_user_wants_docker_facts_how_many():
    assert user_wants_docker_facts("How many docker containers are running?")


def test_user_wants_docker_facts_negative():
    assert not user_wants_docker_facts("How do I write a Dockerfile?")


def test_user_wants_docker_ps_equivalent():
    assert user_wants_docker_facts("docker ps")


def test_user_wants_github_repo_facts():
    assert user_wants_github_repo_facts("What GitHub repos can I see?")
    assert user_wants_github_repo_facts("list my repositories")


def test_user_wants_github_repo_facts_negative():
    assert not user_wants_github_repo_facts("How do I write a Dockerfile?")


def test_user_wants_github_repo_architecture_jainverse():
    q = "Read the JainVerse repo in github and summarize its architecture."
    assert user_wants_github_repo_architecture_summary(q)


def test_user_wants_github_repo_architecture_requires_slug():
    assert not user_wants_github_repo_architecture_summary("Summarize GitHub architecture in general")


def test_user_wants_desktop_bridge_facts():
    assert user_wants_desktop_bridge_facts("Is the desktop bridge up?")
    assert user_wants_desktop_bridge_facts("desktop bridge status")


@pytest.mark.asyncio
async def test_augment_injects_github_and_desktop():
    class FakeOrch:
        async def invoke_readonly_execution(self, *a, **k):
            raise AssertionError("docker not requested")

        async def invoke_readonly_connector(self, principal, **kwargs):
            if kwargs["capability"] == "connector:github.read":
                assert kwargs["connector_action"] == "list_my_repos"
                return {
                    "live": True,
                    "repos": [{"full_name": "acme/demo", "private": False, "description": "x", "html_url": "https://x", "default_branch": "main"}],
                    "count": 1,
                }
            if kwargs["capability"] == "connector:desktop.read":
                assert kwargs["connector_action"] == "bridge_status"
                return {"ok": True, "reachable": True, "live": True, "bridge": {"status": "ok"}}
            raise AssertionError(kwargs)

    perms = frozenset({"connector:github.read", "connector:desktop.read"})
    principal = Principal(user_id="u", tenant_id="t", permissions=perms)
    messages = [
        LLMMessage(role="system", content="You are helpful."),
        LLMMessage(role="user", content="What GitHub repos can I see? Also is the desktop bridge up?"),
    ]
    out = await augment_chat_messages_with_live_hints(
        orch=FakeOrch(),  # type: ignore[arg-type]
        principal=principal,
        messages=messages,
        hints_enabled=True,
    )
    assert out[0].role == "system"
    assert out[1].role == "system"
    assert "GitHub" in out[1].content
    assert out[2].role == "system"
    assert "desktop bridge" in out[2].content.lower()
    assert out[3].role == "user"


@pytest.mark.asyncio
async def test_augment_injects_github_repo_architecture_scan():
    class FakeOrch:
        async def invoke_readonly_execution(self, *a, **k):
            raise AssertionError("docker not requested")

        async def invoke_readonly_connector(self, principal, **kwargs):
            if kwargs["connector_action"] == "repo_architecture_scan":
                assert kwargs["args"]["repo"] == "JainVerse/JainVerse"
                return {
                    "live": True,
                    "mock": False,
                    "repo": "JainVerse/JainVerse",
                    "outline": "Repository: JainVerse/JainVerse\nDefault branch: main\n\n--- README ---\n# Hi\n",
                    "tree_entry_count": 3,
                }
            raise AssertionError(kwargs)

    perms = frozenset({"connector:github.read"})
    principal = Principal(user_id="u", tenant_id="t", permissions=perms)
    messages = [
        LLMMessage(role="system", content="You are helpful."),
        LLMMessage(
            role="user",
            content="Read the JainVerse repo in github and summarize its architecture.",
        ),
    ]
    out = await augment_chat_messages_with_live_hints(
        orch=FakeOrch(),  # type: ignore[arg-type]
        principal=principal,
        messages=messages,
        hints_enabled=True,
    )
    assert out[0].role == "system"
    assert out[1].role == "system"
    assert "repo_architecture_scan" in out[1].content
    assert "JainVerse/JainVerse" in out[1].content
    assert out[2].role == "user"
