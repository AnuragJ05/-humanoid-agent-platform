"""Kill-switch middleware predicate.

The middleware is a closure over `app.state.incident`; we only assert the
pure predicate that decides whether a request is gated.
"""

from __future__ import annotations

from app.incident import is_new_task_post


def test_session_messages_post_is_gated():
    assert is_new_task_post("POST", "/sessions/abc/messages") is True


def test_scenario_run_post_is_gated():
    assert is_new_task_post("POST", "/scenarios/payments-incident/run") is True


def test_get_requests_never_gated():
    assert is_new_task_post("GET", "/sessions/abc/messages") is False
    assert is_new_task_post("GET", "/scenarios") is False


def test_admin_routes_never_match_predicate():
    # The middleware short-circuits anything starting with /admin/ separately;
    # the predicate itself should also return False for those.
    assert is_new_task_post("POST", "/admin/incident/resume") is False


def test_unrelated_post_routes_not_gated():
    assert is_new_task_post("POST", "/llm/complete") is False
    assert is_new_task_post("POST", "/sessions") is False  # session create, not message
