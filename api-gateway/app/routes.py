"""Route registry mapping public API prefixes to upstream services."""

from __future__ import annotations

from dataclasses import dataclass

from hap_shared.config import get_settings


@dataclass(frozen=True, slots=True)
class Route:
    prefix: str
    upstream_name: str
    upstream_base_url: str


def build_routes() -> list[Route]:
    s = get_settings()
    return [
        Route("/api/auth",       "auth-service",            s.auth_service_url),
        Route("/api/agent",      "agent-service",           s.agent_service_url),
        Route("/api/execution",  "execution-service",       s.execution_service_url),
        Route("/api/security",   "security-service",        s.security_service_url),
        Route("/api/memory",     "memory-service",          s.memory_service_url),
        Route("/api/voice",      "voice-service",           s.voice_service_url),
        Route("/api/audit",      "audit-service",           s.audit_service_url),
        Route("/api/notify",     "notification-service",    s.notification_service_url),
        Route("/api/connectors", "tool-connector-service",  s.tool_connector_service_url),
    ]


def match_route(path: str, routes: list[Route]) -> tuple[Route, str] | None:
    for route in routes:
        if path == route.prefix or path.startswith(route.prefix + "/"):
            sub = path[len(route.prefix) :]
            return route, sub or "/"
    return None
