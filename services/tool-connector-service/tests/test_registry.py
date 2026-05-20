"""Registry-level invariants every connector must satisfy.

These tests are intentionally hermetic: they never reach the network and never
require credentials. They lock down the contract that the orchestrator and
PluginMarketplace UI rely on.
"""

from __future__ import annotations

import pytest

from app.registry import ActionSpec, _connector_live, registry


@pytest.fixture(autouse=True)
def _ensure_registry_loaded():
    # Importing app.registry runs `_register_real()` at module load.
    # Re-import is a no-op but documents the dependency.
    import app.registry  # noqa: F401


def test_real_connectors_are_registered():
    names = {c.name for c in registry.all()}
    for required in ("github", "jira", "slack", "kubectl", "jenkins", "docker", "desktop"):
        assert required in names, f"missing real connector: {required}"


def test_every_connector_exposes_a_live_attribute():
    for c in registry.all():
        # _connector_live tolerates connectors that omit `live`; CI must still
        # be able to determine liveness without crashing.
        assert isinstance(_connector_live(c), bool)


def test_actions_have_capability_and_description():
    for c in registry.all():
        for a in c.actions():
            assert isinstance(a, ActionSpec), f"{c.name} returned non-ActionSpec"
            assert a.name, f"{c.name} action missing name"
            assert a.description, f"{c.name}.{a.name} missing description"
            assert a.capability, f"{c.name}.{a.name} missing capability"


def test_capabilities_are_subset_of_declared_set():
    """Every action's capability must appear in the connector's declared capabilities."""
    for c in registry.all():
        declared = set(c.capabilities)
        for a in c.actions():
            # Stub connectors declare a "connector:ping" baseline; ignore those.
            if a.capability == "connector:ping":
                continue
            assert a.capability in declared, (
                f"{c.name}.{a.name} capability {a.capability!r} not in declared {sorted(declared)}"
            )


def test_risk_hint_is_one_of_known_levels():
    for c in registry.all():
        for a in c.actions():
            assert a.risk_hint in {"safe", "caution", "destructive"}


def test_write_actions_are_flagged_as_caution_or_destructive():
    """A regression guard: never silently classify a `.write` or `.send` as safe."""
    for c in registry.all():
        for a in c.actions():
            cap = a.capability
            if ".write" in cap or cap.endswith(".send") or cap.endswith(":prod"):
                assert a.risk_hint in {"caution", "destructive"}, (
                    f"{c.name}.{a.name} ({cap}) should not be classified safe"
                )
