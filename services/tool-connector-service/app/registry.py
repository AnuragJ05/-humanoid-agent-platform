"""Plugin registry — discovers connectors at startup.

Each connector implements:
    name: str
    capabilities: tuple[str, ...]
    live: bool                    (property, optional — defaults to False)
    def actions(self) -> list[ActionSpec]
    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(slots=True)
class ActionSpec:
    name: str
    description: str
    args_schema: dict[str, Any] = field(default_factory=dict)
    capability: str = ""

    @property
    def risk_hint(self) -> str:
        """UI hint — derived from the capability namespace.

        This is NOT the authoritative risk score (that comes from the
        security-service classifier at runtime); it's just a display badge so
        operators glance at an action and know what level of review it'll need.
        """
        cap = self.capability or ""
        if cap.endswith(":prod") or "delete" in cap:
            return "destructive"
        if ".write" in cap or cap.endswith(".send"):
            return "caution"
        if cap.startswith("execution:") and not cap.endswith(".read"):
            return "caution"
        return "safe"


@dataclass(slots=True)
class ExecCtx:
    tenant_id: str
    user_id: str
    request_id: str


class Connector(Protocol):
    name: str
    capabilities: tuple[str, ...]

    def actions(self) -> list[ActionSpec]: ...
    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict: ...


def _connector_live(c: Any) -> bool:
    """Best-effort liveness probe that survives connectors without a `live` attr."""
    try:
        return bool(getattr(c, "live", False))
    except Exception:
        return False


class _Registry:
    def __init__(self) -> None:
        self._by_name: dict[str, Connector] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            # Set the flag before calling so re-entrant register() calls don't recurse.
            self._loaded = True
            _bootstrap(self)

    def register(self, connector: Connector) -> None:
        self._by_name[connector.name] = connector

    def get(self, name: str) -> Connector | None:
        self._ensure_loaded()
        return self._by_name.get(name)

    def all(self) -> list[Connector]:
        self._ensure_loaded()
        return list(self._by_name.values())

    def is_stub_connector(self, name: str) -> bool:
        self._ensure_loaded()
        c = self._by_name.get(name)
        return isinstance(c, _StubConnector)


registry = _Registry()


# ─── Stub connector for everything we haven't implemented yet ──────────────
class _StubConnector:
    """Placeholder so the marketplace can show every planned integration."""

    live = False

    def __init__(self, name: str, capabilities: tuple[str, ...]) -> None:
        self.name = name
        self.capabilities = capabilities

    def actions(self) -> list[ActionSpec]:
        return [ActionSpec(name="ping", description=f"{self.name} ping", capability="connector:ping")]

    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict:
        return {"connector": self.name, "action": action, "args": args, "stub": True, "live": False}


def _bootstrap(reg: "_Registry") -> None:
    """Wire the real connectors + stubs.

    Called lazily from `registry.get()` / `registry.all()` to avoid the
    chicken-and-egg between `app.registry` and `app.connectors.*` (each
    connector imports symbols from this module).
    """
    # Import directly from each submodule, NOT from the package, to keep
    # initialization order independent of `app/connectors/__init__.py`.
    from app.connectors.desktop_bridge import DesktopBridgeConnector
    from app.connectors.docker import DockerConnector
    from app.connectors.github import GitHubConnector
    from app.connectors.jenkins import JenkinsConnector
    from app.connectors.jira import JiraConnector
    from app.connectors.kubernetes import KubernetesConnector
    from app.connectors.slack import SlackConnector

    reg.register(DesktopBridgeConnector())
    reg.register(GitHubConnector())
    reg.register(JiraConnector())
    reg.register(SlackConnector())
    reg.register(KubernetesConnector())
    reg.register(JenkinsConnector())
    reg.register(DockerConnector())

    for name, caps in [
        ("gitlab",     ("connector:gitlab.read", "connector:gitlab.write")),
        ("sonarqube",  ("connector:sonar.read",)),
        ("teams",      ("connector:teams.send",)),
        ("aws",        ("connector:aws.read",)),
        ("terraform",  ("execution:terraform.apply:non-prod",)),
        ("confluence", ("connector:confluence.read", "connector:confluence.write")),
        ("notion",     ("connector:notion.read", "connector:notion.write")),
        ("gdrive",     ("connector:gdrive.read",)),
        ("hr",         ("connector:hr.read",)),
    ]:
        if name not in reg._by_name:
            reg.register(_StubConnector(name, caps))
