"""Tool Connector Service entrypoint."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import Depends
from pydantic import BaseModel, Field

from hap_shared.config import get_settings
from hap_shared.errors import AuthorizationError, NotFoundError, ValidationError
from hap_shared.fastapi import create_app, get_principal
from hap_shared.security.principal import Principal

from app.env_resolve import clear_connector, set_connector_values
from app.registry import ExecCtx, _connector_live, registry
from app.setup_hints import env_vars_for_connector, setup_hint_for_connector

app = create_app(
    service_name="tool-connector-service",
    version="0.2.0",
    description="Pluggable connectors to external SaaS and infra.",
)


class ExecRequest(BaseModel):
    action: str
    args: dict[str, Any] = Field(default_factory=dict)


class ConfigureBody(BaseModel):
    """ENV-style keys (e.g. GITHUB_TOKEN) and secret values."""

    values: dict[str, str] = Field(default_factory=dict)


def _require_configure(principal: Principal) -> None:
    settings = get_settings()
    if settings.env == "prod" and not principal.has_role("admin"):
        raise AuthorizationError(
            "Only admins can save connector secrets from the UI in production",
            details={"user_id": principal.user_id},
        )


def _serialize_action(a: Any) -> dict[str, Any]:
    d = asdict(a)
    d["risk_hint"] = a.risk_hint
    return d


@app.delete("/connectors/{name}/configure")
async def clear_connector_configuration(
    name: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Remove UI-persisted secrets for this connector (OS env still applies)."""
    _require_configure(principal)
    if registry.is_stub_connector(name):
        raise ValidationError(f"Connector '{name}' is a roadmap stub", details={"name": name})
    clear_connector(name)
    connector = registry.get(name)
    if not connector:
        raise NotFoundError(f"Connector not found: {name}")
    live = _connector_live(connector)
    return {
        "ok": True,
        "name": name,
        "live": live,
        "setup": setup_hint_for_connector(name, live=live),
    }


@app.post("/connectors/{name}/configure")
async def configure_connector(
    name: str,
    body: ConfigureBody,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Persist UI-supplied secrets for a connector (merged with OS env)."""
    _require_configure(principal)
    if registry.is_stub_connector(name):
        raise ValidationError(f"Connector '{name}' is a roadmap stub", details={"name": name})
    allowed = list(env_vars_for_connector(name))
    if not allowed:
        raise ValidationError(f"No configurable keys for connector '{name}'", details={"name": name})
    allowed_set = set(allowed)
    unknown = set(body.values.keys()) - allowed_set
    if unknown:
        raise ValidationError(
            f"Unknown keys: {sorted(unknown)}",
            details={"allowed": sorted(allowed_set)},
        )
    set_connector_values(name, body.values)
    connector = registry.get(name)
    if not connector:
        raise NotFoundError(f"Connector not found: {name}")
    live = _connector_live(connector)
    return {
        "ok": True,
        "name": name,
        "live": live,
        "setup": setup_hint_for_connector(name, live=live),
    }


@app.get("/connectors")
async def list_connectors(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    return {
        "connectors": [
            {
                "name": c.name,
                "live": (live := _connector_live(c)),
                "setup": setup_hint_for_connector(c.name, live=live),
                "capabilities": list(c.capabilities),
                "actions": [_serialize_action(a) for a in c.actions()],
            }
            for c in registry.all()
        ]
    }


@app.get("/connectors/{name}/actions")
async def list_actions(
    name: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    connector = registry.get(name)
    if not connector:
        raise NotFoundError(f"Connector not found: {name}")
    live = _connector_live(connector)
    return {
        "name": connector.name,
        "live": live,
        "setup": setup_hint_for_connector(connector.name, live=live),
        "capabilities": list(connector.capabilities),
        "actions": [_serialize_action(a) for a in connector.actions()],
    }


@app.post("/connectors/{name}/execute")
async def execute(
    name: str,
    body: ExecRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    connector = registry.get(name)
    if not connector:
        raise NotFoundError(f"Connector not found: {name}")
    return await connector.execute(
        body.action,
        body.args,
        ExecCtx(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            request_id=principal.request_id or "",
        ),
    )
