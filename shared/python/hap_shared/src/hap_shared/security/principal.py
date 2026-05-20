"""Authenticated principal that flows through every service via FastAPI deps."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated identity for the current request."""

    user_id: str
    tenant_id: str
    email: str | None = None
    display_name: str | None = None
    roles: tuple[str, ...] = ()
    permissions: frozenset[str] = field(default_factory=frozenset)
    request_id: str | None = None
    parent_trace_id: str | None = None

    def has_role(self, role: str) -> bool:
        return role in self.roles or "admin" in self.roles

    def has_permission(self, capability: str) -> bool:
        if "admin" in self.roles:
            return True
        if "*" in self.permissions:
            return True
        return capability in self.permissions

    def require_permission(self, capability: str) -> None:
        from hap_shared.errors import AuthorizationError

        if not self.has_permission(capability):
            raise AuthorizationError(
                f"Missing capability: {capability}",
                details={"required": capability, "user_id": self.user_id},
            )
