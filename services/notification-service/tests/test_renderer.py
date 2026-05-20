"""Template renderer — verifies our shipped templates render and the
discovery API enumerates them correctly."""

from __future__ import annotations

import pytest

from app.renderer import TemplateRenderer


@pytest.fixture
def renderer():
    return TemplateRenderer()


def test_lists_all_shipped_events(renderer):
    events = set(renderer.list_events())
    expected = {
        "approval.requested",
        "approval.decided",
        "task.completed",
        "task.failed",
        "alert.critical",
    }
    missing = expected - events
    assert not missing, f"templates missing for events: {missing}"


def test_render_approval_requested(renderer):
    msg = renderer.render(
        "approval.requested",
        {
            "capability": "execution:k8s.write",
            "approval_id": "ap-123",
            "two_person": True,
            "assessment": {
                "level": "destructive",
                "score": 65,
                "target_env": "prod",
                "reasons": ["targets production environment", "blast radius medium"],
            },
            "diff_preview": {"command": "kubectl scale deploy x --replicas=0"},
        },
    )
    assert "Approval needed" in msg.subject
    assert "execution:k8s.write" in msg.subject
    assert "destructive" in msg.body_text
    assert "65" in msg.body_text
    assert "prod" in msg.body_text
    assert "targets production environment" in msg.body_text
    assert "kubectl scale deploy x --replicas=0" in msg.body_text
    assert "two-person rule" in msg.body_text.lower()
    assert msg.body_html is not None
    assert "execution:k8s.write" in msg.body_html


def test_render_falls_back_when_event_unknown(renderer):
    msg = renderer.render("alert.unknown", {"any": "context"})
    # Subject falls back to the event name; bodies are empty.
    assert msg.subject == "alert.unknown"
    assert msg.body_text == ""
    assert msg.body_html is None


def test_render_task_failed_includes_reason(renderer):
    msg = renderer.render(
        "task.failed",
        {"task_id": "t-1", "title": "Deploy v1.4", "role": "devops", "reason": "kubectl timeout"},
    )
    assert "Deploy v1.4" in msg.subject
    assert "kubectl timeout" in msg.body_text


def test_html_template_is_autoescaped(renderer):
    msg = renderer.render(
        "approval.requested",
        {
            "capability": "<script>alert(1)</script>",
            "approval_id": "ap-x",
            "assessment": {"level": "caution", "score": 25, "target_env": "dev"},
        },
    )
    assert msg.body_html is not None
    assert "<script>" not in msg.body_html, "HTML output must be autoescaped"
    assert "&lt;script&gt;" in msg.body_html
