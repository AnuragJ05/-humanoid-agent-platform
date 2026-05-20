"""Orchestrator interprets downstream ``ok`` flags (connectors, execution)."""

from __future__ import annotations

from app.application.orchestrator import (
    _execute_result_ok,
    _failure_reason_from_downstream,
    _normalize_connector_args,
)
from app.domain.llm.providers import _extract_jira_project_key


def test_extract_jira_project_key_prefers_url_over_space_name():
    goal = (
        "Create user for app in HumynX "
        "https://jainanurag424-0511.atlassian.net/jira/software/projects/SCRUM/boards/1"
    )
    assert _extract_jira_project_key(goal) == "SCRUM"


def test_failure_reason_prefers_error_string():
    assert _failure_reason_from_downstream({"ok": False, "error": "Jira 400 bad"}) == "Jira 400 bad"


def test_failure_reason_empty_error_uses_debug_keys():
    out = _failure_reason_from_downstream({"ok": False, "live": False, "mock": True, "foo": 1})
    assert "live=False" in out
    assert "mock=True" in out
    assert "foo" in out


def test_execute_result_ok_false_on_connector_mock():
    assert _execute_result_ok({"ok": False, "mock": True, "reason": "no bridge"}) is False


def test_execute_result_ok_true_when_ok_explicit():
    assert _execute_result_ok({"ok": True, "path": "C:\\Users\\x\\Desktop\\y"}) is True


def test_execute_result_ok_true_when_ok_key_absent():
    assert _execute_result_ok({"repos": [], "count": 0}) is True


def test_execute_result_ok_non_dict():
    assert _execute_result_ok(None) is True


def test_normalize_desktop_write_missing_action_uses_mkdir_when_relative_path():
    a = _normalize_connector_args(
        "connector:desktop.write",
        {"relative_path": "Desktop/test"},
    )
    assert a["action"] == "mkdir_under_profile"
    assert a["relative_path"] == "Desktop/test"


def test_normalize_desktop_write_write_fallback_infer_mkdir():
    """Mimics LLM/planner omitting args.action so orchestrator would use suffix ``write``."""
    a = _normalize_connector_args(
        "connector:desktop.write",
        {"action": "write", "relative_path": "Desktop/x"},
    )
    assert a["action"] == "mkdir_under_profile"


def test_normalize_desktop_write_write_fallback_default_folder():
    a = _normalize_connector_args("connector:desktop.write", {"action": "write"})
    assert a["action"] == "mkdir_under_profile"
    assert "relative_path" in a


def test_normalize_desktop_read_read_fallback_bridge_status():
    a = _normalize_connector_args("connector:desktop.read", {"action": "read"})
    assert a["action"] == "bridge_status"


def test_normalize_desktop_write_mkdir_without_relative_path_gets_default():
    a = _normalize_connector_args(
        "connector:desktop.write",
        {"action": "mkdir_under_profile"},
    )
    assert a["action"] == "mkdir_under_profile"
    assert a["relative_path"] == "Desktop/hap-desktop-folder"


def test_normalize_desktop_write_folder_key_coalesced():
    a = _normalize_connector_args(
        "connector:desktop.write",
        {"action": "mkdir_under_profile", "folder": "test"},
    )
    assert a["relative_path"] == "Desktop/test"


def test_normalize_desktop_read_read_with_path():
    a = _normalize_connector_args(
        "connector:desktop.read",
        {"action": "read", "relative_path": "Desktop/a.txt"},
    )
    assert a["action"] == "read_text_under_profile"
