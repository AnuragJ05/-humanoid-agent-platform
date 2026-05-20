"""Delivery orchestration.

Responsibilities:
- Run the channel.send() with bounded retries (transient failures only).
- Append every attempt to the in-memory delivery log (ring buffer).
- Best-effort POST a copy of each delivery into audit-service so the
  hash-chained audit log captures them.

Audit POSTs are intentionally fire-and-forget. A notification is a side
effect of an already-audited event (approval requested, task failed, etc),
so failing to audit it must NOT cancel delivery — it's logged and moves on.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import httpx

from app.channels.base import Channel, DeliveryResult, NotificationEnvelope

if TYPE_CHECKING:  # pragma: no cover
    from hap_shared.security.principal import Principal


def _get_logger(name: str):
    """Use structlog when hap_shared is on the path, plain logging otherwise.

    Lets unit tests import this module without the full service runtime.
    """
    try:
        from hap_shared.logging import get_logger  # type: ignore[import-not-found]

        return get_logger(name)
    except Exception:
        return logging.getLogger(name)


_log = _get_logger("hap.notify.delivery")


@dataclass(slots=True)
class DeliveryRecord:
    id: str
    at: str
    channel: str
    target: str
    event: str
    severity: str
    subject: str
    ok: bool
    detail: str
    attempts: int
    request_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class DeliveryRecorder:
    def __init__(
        self,
        *,
        max_records: int = 1000,
        audit_client: "AuditClient | None" = None,
    ) -> None:
        self._records: deque[DeliveryRecord] = deque(maxlen=max_records)
        self._audit = audit_client

    def list(self, *, limit: int = 100) -> list[dict[str, Any]]:
        # Newest first.
        return [asdict(r) for r in list(self._records)[-limit:][::-1]]

    def record(
        self,
        *,
        envelope: NotificationEnvelope,
        result: DeliveryResult,
        attempts: int,
        principal: "Principal | None",
    ) -> DeliveryRecord:
        import uuid

        rec = DeliveryRecord(
            id=str(uuid.uuid4()),
            at=datetime.now(tz=timezone.utc).isoformat(),
            channel=result.channel,
            target=result.target,
            event=envelope.event,
            severity=envelope.severity,
            subject=envelope.subject,
            ok=result.ok,
            detail=result.detail or ("ok" if result.ok else ""),
            attempts=attempts,
            request_id=envelope.request_id,
            extra=result.extra,
        )
        self._records.append(rec)
        if self._audit and principal is not None:
            asyncio.create_task(self._audit.audit_delivery(principal, rec))
        return rec


class AuditClient:
    """Best-effort sender of delivery events into audit-service."""

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(timeout=5.0)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def audit_delivery(self, principal: "Principal", rec: DeliveryRecord) -> None:
        try:
            from hap_shared.config import get_settings  # type: ignore[import-not-found]
            from hap_shared.security.jwt import mint_internal_jwt  # type: ignore[import-not-found]

            s = get_settings()
            token = mint_internal_jwt(
                secret=s.internal_jwt_secret,
                alg=s.internal_jwt_alg,
                sub=principal.user_id,
                tenant_id=principal.tenant_id,
                roles=list(principal.roles),
                permissions=list(principal.permissions),
                issuer=f"hap://{s.service_name}",
                audience="audit-service",
                request_id=rec.request_id or "",
                ttl_seconds=s.internal_jwt_ttl_seconds,
            )
            await self._http.post(
                f"{s.audit_service_url}/events",
                json={
                    "actor_kind": "system",
                    "action": "notify.delivered" if rec.ok else "notify.failed",
                    "target": f"{rec.channel}:{rec.target}",
                    "payload": {
                        "event": rec.event,
                        "severity": rec.severity,
                        "subject": rec.subject,
                        "detail": rec.detail,
                        "attempts": rec.attempts,
                    },
                    "request_id": rec.request_id,
                },
                headers={"X-Internal-Token": token},
            )
        except Exception as exc:
            _log.warning("notify.audit_post_failed", error=str(exc), record=rec.id)


async def deliver(
    *,
    channel: Channel,
    envelope: NotificationEnvelope,
    max_retries: int = 2,
    base_backoff: float = 0.2,
) -> tuple[DeliveryResult, int]:
    """Attempt `channel.send(envelope)` up to (1 + max_retries) times.

    Only transient failures are retried (network, 5xx, 429). Permanent
    failures bail immediately. Returns the final result + the number of
    attempts made.
    """
    attempt = 0
    last: DeliveryResult | None = None
    while attempt <= max_retries:
        attempt += 1
        try:
            res = await channel.send(envelope)
        except Exception as exc:
            res = DeliveryResult(
                ok=False, channel=channel.name, target=envelope.target,
                detail=f"channel.send raised: {exc}", transient=True,
            )
        last = res
        if res.ok or not res.transient:
            return res, attempt
        if attempt <= max_retries:
            await asyncio.sleep(base_backoff * (2 ** (attempt - 1)))
    assert last is not None
    return last, attempt


def max_retries_from_env() -> int:
    try:
        return max(0, int(os.getenv("HAP_NOTIFY_MAX_RETRIES", "2")))
    except ValueError:
        return 2


__all__ = ["AuditClient", "DeliveryRecord", "DeliveryRecorder", "deliver", "max_retries_from_env"]
