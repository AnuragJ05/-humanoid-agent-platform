"""Vault dynamic secrets + lease management.

Three backend families are supported behind a uniform interface:

    db.<role>      → Vault `database/creds/<role>` — short-lived DB creds
    aws.<role>     → Vault `aws/creds/<role>` — short-lived AWS keys
    kv.<path>      → Vault `kv/data/<path>` — static KV (no lease)

When Vault is disabled or unreachable, every backend returns deterministic
mock data so demos and unit tests work offline. The mock data is clearly
marked (`live=false, mock=true`) so the UI can warn the operator.

Lease bookkeeping lives next door in `lease_ledger.py` so callers can list
+ revoke leases without re-hitting Vault for every dashboard refresh.
"""

from __future__ import annotations

import logging
import os
import secrets as _stdlib_secrets
import time
from dataclasses import dataclass, field
from typing import Any

import httpx


def _get_logger(name: str):
    try:
        from hap_shared.logging import get_logger as _gl  # type: ignore[import-not-found]

        return _gl(name)
    except Exception:
        return logging.getLogger(name)


_log = _get_logger("hap.auth.secrets")


@dataclass(slots=True)
class IssuedLease:
    lease_id: str
    backend: str
    role: str
    ttl_seconds: int
    data: dict[str, Any]
    """Provider response payload (creds, host, port, etc)."""

    issued_at: float = field(default_factory=time.time)
    live: bool = True
    """False when the value came from the mock fallback."""

    def expires_at(self) -> float:
        return self.issued_at + self.ttl_seconds

    def as_dict(self, *, include_data: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "lease_id": self.lease_id,
            "backend": self.backend,
            "role": self.role,
            "ttl_seconds": self.ttl_seconds,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at(),
            "live": self.live,
        }
        if include_data:
            out["data"] = self.data
        return out


def _vault_enabled() -> bool:
    if (os.getenv("HAP_USE_VAULT_TRANSIT") or "").lower() in {"0", "false", "no"}:
        # Re-use the same kill switch the security-service signer uses.
        return False
    return bool(os.getenv("VAULT_ADDR") and os.getenv("VAULT_TOKEN"))


def _vault_addr() -> str:
    return (os.getenv("VAULT_ADDR") or "").rstrip("/")


def _vault_token() -> str:
    return os.getenv("VAULT_TOKEN") or ""


# ── Backend declarations ──────────────────────────────────────────────────
@dataclass(slots=True)
class BackendDeclaration:
    """Operator-declared Vault role surfaced in `/secrets/backends`."""

    family: str            # "db" | "aws" | "kv"
    role: str
    description: str = ""
    requires_perm: str = "secrets.read"


def declared_backends() -> list[BackendDeclaration]:
    """Read `HAP_VAULT_BACKENDS_JSON` for the live list, else a sensible default.

    Format:
        HAP_VAULT_BACKENDS_JSON='[{"family":"db","role":"app-readonly"},
                                  {"family":"aws","role":"deploy"}]'
    """
    import json

    raw = os.getenv("HAP_VAULT_BACKENDS_JSON")
    if raw:
        try:
            data = json.loads(raw)
            return [BackendDeclaration(**b) for b in data]
        except Exception:
            pass
    return [
        BackendDeclaration(family="db", role="app-readonly",
                           description="Read-only Postgres role for dashboards"),
        BackendDeclaration(family="db", role="app-readwrite",
                           description="Application Postgres role for migrations + writes",
                           requires_perm="secrets.write"),
        BackendDeclaration(family="aws", role="deploy",
                           description="Short-lived AWS deploy keys (S3 + ECS)",
                           requires_perm="secrets.write"),
        BackendDeclaration(family="kv", role="github-app/private-key",
                           description="GitHub App private key for the bot account"),
    ]


# ── Manager ───────────────────────────────────────────────────────────────
class VaultSecretsManager:
    """Issues dynamic credentials via Vault.

    Always returns an `IssuedLease`. `live=False` indicates the mock path
    was used (Vault disabled or unreachable).
    """

    DEFAULT_TTL_SECONDS = 900  # 15 min

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(timeout=15.0)

    async def aclose(self) -> None:
        await self._http.aclose()

    # public API
    async def issue(
        self,
        *,
        family: str,
        role: str,
        ttl_seconds: int | None = None,
    ) -> IssuedLease:
        family = (family or "").strip().lower()
        if family == "db":
            return await self._issue_db(role=role, ttl_seconds=ttl_seconds)
        if family == "aws":
            return await self._issue_aws(role=role, ttl_seconds=ttl_seconds)
        if family == "kv":
            return await self._read_kv(path=role)
        raise ValueError(f"unknown backend family: {family}")

    async def revoke(self, lease_id: str) -> bool:
        """Revoke a Vault lease. Returns True if Vault accepted the call.

        For mock leases (lease_id starts with `mock-`), pretend success so
        the ledger can drop the entry.
        """
        if lease_id.startswith("mock-"):
            return True
        if not _vault_enabled():
            return False
        try:
            r = await self._http.post(
                f"{_vault_addr()}/v1/sys/leases/revoke",
                headers={"X-Vault-Token": _vault_token()},
                json={"lease_id": lease_id},
            )
            return r.status_code in (200, 204)
        except Exception as exc:
            _log.warning("vault.revoke_failed", extra={"lease_id": lease_id, "error": str(exc)})
            return False

    # ── internals ────────────────────────────────────────────────────────
    async def _issue_db(self, *, role: str, ttl_seconds: int | None) -> IssuedLease:
        if not _vault_enabled():
            return _mock_db_lease(role=role, ttl=ttl_seconds or self.DEFAULT_TTL_SECONDS)
        try:
            r = await self._http.get(
                f"{_vault_addr()}/v1/database/creds/{role}",
                headers={"X-Vault-Token": _vault_token()},
            )
            r.raise_for_status()
            j = r.json()
        except Exception as exc:
            _log.warning("vault.db_creds_failed", extra={"role": role, "error": str(exc)})
            return _mock_db_lease(role=role, ttl=ttl_seconds or self.DEFAULT_TTL_SECONDS)
        return IssuedLease(
            lease_id=j.get("lease_id", _mock_lease_id("db", role)),
            backend="db",
            role=role,
            ttl_seconds=int(j.get("lease_duration") or ttl_seconds or self.DEFAULT_TTL_SECONDS),
            data=j.get("data") or {},
            live=True,
        )

    async def _issue_aws(self, *, role: str, ttl_seconds: int | None) -> IssuedLease:
        if not _vault_enabled():
            return _mock_aws_lease(role=role, ttl=ttl_seconds or self.DEFAULT_TTL_SECONDS)
        try:
            r = await self._http.get(
                f"{_vault_addr()}/v1/aws/creds/{role}",
                headers={"X-Vault-Token": _vault_token()},
            )
            r.raise_for_status()
            j = r.json()
        except Exception as exc:
            _log.warning("vault.aws_creds_failed", extra={"role": role, "error": str(exc)})
            return _mock_aws_lease(role=role, ttl=ttl_seconds or self.DEFAULT_TTL_SECONDS)
        return IssuedLease(
            lease_id=j.get("lease_id", _mock_lease_id("aws", role)),
            backend="aws",
            role=role,
            ttl_seconds=int(j.get("lease_duration") or ttl_seconds or self.DEFAULT_TTL_SECONDS),
            data=j.get("data") or {},
            live=True,
        )

    async def _read_kv(self, *, path: str) -> IssuedLease:
        # KV doesn't have a lease in the Vault sense — we mint a stable id
        # tied to (path, time-bucket) so the UI can still revoke (which on
        # KV just means "drop from the local ledger").
        if not _vault_enabled():
            return _mock_kv_lease(path=path)
        try:
            r = await self._http.get(
                f"{_vault_addr()}/v1/kv/data/{path}",
                headers={"X-Vault-Token": _vault_token()},
            )
            r.raise_for_status()
            j = r.json()
            data = ((j.get("data") or {}).get("data")) or {}
        except Exception as exc:
            _log.warning("vault.kv_read_failed", extra={"path": path, "error": str(exc)})
            return _mock_kv_lease(path=path)
        return IssuedLease(
            lease_id=_mock_lease_id("kv", path),
            backend="kv",
            role=path,
            ttl_seconds=300,
            data=data,
            live=True,
        )


# ── Mock generators ───────────────────────────────────────────────────────
def _mock_lease_id(family: str, role: str) -> str:
    """Stable-ish but unique enough id so the UI can show + revoke."""
    return f"mock-{family}-{role}-{_stdlib_secrets.token_hex(4)}"


def _mock_db_lease(*, role: str, ttl: int) -> IssuedLease:
    return IssuedLease(
        lease_id=_mock_lease_id("db", role),
        backend="db",
        role=role,
        ttl_seconds=ttl,
        live=False,
        data={
            "username": f"v-app-{role}-{_stdlib_secrets.token_hex(3)}",
            "password": _stdlib_secrets.token_urlsafe(18),
            "host": "postgres.demo.local",
            "port": 5432,
            "database": "hap",
        },
    )


def _mock_aws_lease(*, role: str, ttl: int) -> IssuedLease:
    return IssuedLease(
        lease_id=_mock_lease_id("aws", role),
        backend="aws",
        role=role,
        ttl_seconds=ttl,
        live=False,
        data={
            "access_key": "AKIA" + _stdlib_secrets.token_hex(8).upper(),
            "secret_key": _stdlib_secrets.token_urlsafe(28),
            "session_token": _stdlib_secrets.token_urlsafe(40),
            "region": "us-east-1",
        },
    )


def _mock_kv_lease(*, path: str) -> IssuedLease:
    return IssuedLease(
        lease_id=_mock_lease_id("kv", path),
        backend="kv",
        role=path,
        ttl_seconds=300,
        live=False,
        data={
            "_demo": True,
            "preview": "(mock) GitHub App private key would be here.",
        },
    )


__all__ = [
    "BackendDeclaration",
    "IssuedLease",
    "VaultSecretsManager",
    "declared_backends",
]
