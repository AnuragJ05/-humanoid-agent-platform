"""Risk classifier — these tests are the safety SLA. Treat as critical-path."""

from __future__ import annotations

import pytest

from app.domain.classifier import classify_action


def test_read_only_capability_is_safe():
    a = classify_action(capability="memory:read", args={"query": "anything"})
    assert a.level == "safe"
    assert a.score < 10
    assert a.reversibility == "reversible"


def test_kubectl_delete_in_prod_is_irreversible_and_two_person():
    a = classify_action(
        capability="execution:k8s.delete:prod",
        args={"command": "kubectl delete pod -n prod payments-abc"},
        target_env="prod",
        blast_radius=1,
        raw_command="kubectl delete pod -n prod payments-abc",
    )
    assert a.level == "irreversible"
    assert a.score >= 70
    assert a.requires_two_person is True
    assert a.reversibility in {"irreversible", "partial"}


def test_force_push_is_destructive():
    a = classify_action(
        capability="execution:git.force-push",
        args={"command": "git push --force origin main"},
        raw_command="git push --force origin main",
    )
    assert a.level in {"destructive", "irreversible"}
    assert a.score >= 40


def test_drop_table_blocked():
    a = classify_action(
        capability="execution:db.write",
        args={"command": "DROP TABLE users;"},
        target_env="staging",
        raw_command="DROP TABLE users;",
    )
    assert a.score >= 40


def test_secret_in_args_raises_score():
    a = classify_action(
        capability="execution:shell.run",
        args={"command": "echo sk-AAAAAAAAAAAAAAAAAAAAAAAAAA"},
        raw_command="echo sk-AAAAAAAAAAAAAAAAAAAAAAAAAA",
    )
    assert "possible secret leak in arguments" in a.reasons


def test_blast_radius_bumps_score():
    small = classify_action(
        capability="execution:k8s.apply:non-prod",
        args={}, blast_radius=1,
    )
    large = classify_action(
        capability="execution:k8s.apply:non-prod",
        args={}, blast_radius=200,
    )
    assert large.score > small.score


def test_prod_env_bumps_score():
    dev_score = classify_action(capability="execution:k8s.apply:non-prod", args={}, target_env="dev").score
    prod_score = classify_action(
        capability="execution:k8s.apply:prod", args={}, target_env="prod"
    ).score
    assert prod_score > dev_score


# ── connector write capabilities (Phase 12) ────────────────────────────────
def test_jenkins_trigger_build_is_caution_in_dev():
    a = classify_action(capability="connector:jenkins.write", args={"job": "x"}, target_env="dev")
    assert a.level in {"caution", "destructive"}
    assert a.score >= 10


def test_jenkins_trigger_build_in_prod_escalates():
    a = classify_action(capability="connector:jenkins.write", args={"job": "x"}, target_env="prod")
    assert a.level in {"destructive", "irreversible"}


def test_github_merge_pr_is_not_silently_safe():
    a = classify_action(capability="connector:github.write", args={"number": 1})
    assert a.level != "safe"


def test_classifier_desktop_write_is_not_safe():
    a = classify_action(capability="connector:desktop.write", args={"relative_path": "Desktop/x"})
    assert a.level != "safe"


def test_desktop_run_allowed_command_argv_scanned_for_destructive_verbs():
    a = classify_action(
        capability="connector:desktop.write",
        args={"action": "run_allowed_command", "argv": ["kubectl", "delete", "pod", "x", "-n", "prod"]},
    )
    assert any("destructive" in r for r in a.reasons)
    assert a.score >= 40


def test_desktop_write_text_content_scanned_for_secrets():
    a = classify_action(
        capability="connector:desktop.write",
        args={
            "action": "write_text_under_profile",
            "relative_path": "Desktop/x.txt",
            "content": "token ghp_abcdefghijklmnopqrstuvwxyz12",
        },
    )
    assert any("secret" in r.lower() for r in a.reasons)


def test_k8s_write_caps_are_not_safe():
    a = classify_action(capability="execution:k8s.write", args={"name": "x"})
    assert a.level != "safe"
    assert a.dry_run_supported is True


def test_docker_read_is_safe():
    a = classify_action(capability="execution:docker.read", args={})
    assert a.level == "safe"


def test_docker_write_is_caution_with_dry_run_support():
    a = classify_action(capability="execution:docker.write", args={"id": "abc"})
    assert a.level != "safe"
    assert a.dry_run_supported is True
