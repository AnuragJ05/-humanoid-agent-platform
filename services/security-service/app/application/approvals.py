"""Approval queue: persists pending approvals + publishes realtime events.

Concurrency model:
- Agent calls `request()` to create an approval row (status=pending) and emit a
  `approval.requested` event on the user's realtime channel.
- A human reviewer (UI) calls `decide()` to set decision=approved|rejected.
- On approve, security-service issues a signed ExecutionTicket and emits
  `approval.decided` carrying the ticket. The agent (subscribed via Redis)
  picks it up and proceeds.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db import Approval, IdentityResolver, TaskStep
from hap_shared.errors import ConflictError, NotFoundError, ValidationError
from hap_shared.realtime import RealtimeBus, channel_user
from hap_shared.security.principal import Principal

from app.domain.tickets import IssuedTicket, TicketIssuer


class ApprovalQueue:
    def __init__(
        self,
        *,
        sessionmaker: async_sessionmaker,
        bus: RealtimeBus,
        issuer: TicketIssuer,
        default_ttl_seconds: int = 900,
    ) -> None:
        self._sm = sessionmaker
        self._bus = bus
        self._issuer = issuer
        self._ttl = default_ttl_seconds
        self._identity = IdentityResolver(sessionmaker)

    async def request(
        self,
        *,
        principal: Principal,
        step_id: uuid.UUID,
        capability: str,
        args: dict[str, Any],
        assessment: dict[str, Any],
        diff_preview: dict[str, Any] | None = None,
        blast_radius: dict[str, Any] | None = None,
    ) -> Approval:
        _, requester_uuid = await self._identity.resolve(principal)

        async with self._sm() as session:
            step = await session.get(TaskStep, step_id)
            if step is None:
                raise NotFoundError(f"task_step {step_id} not found")

            existing = await session.scalar(
                select(Approval).where(Approval.step_id == step_id, Approval.decision.is_(None))
            )
            if existing:
                return existing

            approval = Approval(
                step_id=step_id,
                requested_by=requester_uuid,
                expires_at=datetime.now(tz=timezone.utc) + timedelta(seconds=self._ttl),
                two_person=bool(assessment.get("requires_two_person")),
                diff_preview=diff_preview,
                blast_radius=blast_radius or {"count": assessment.get("blast_radius", 1)},
            )
            session.add(approval)

            step.status = "awaiting_approval"
            step.risk_level = assessment.get("level")
            step.risk_score = assessment.get("score")
            step.risk_reasons = assessment.get("reasons", [])
            await session.commit()
            await session.refresh(approval)

        await self._bus.publish(
            channel_user(principal.tenant_id, principal.user_id),
            {
                "type": "approval.requested",
                "approval_id": str(approval.id),
                "step_id": str(step_id),
                "capability": capability,
                "args": args,
                "assessment": assessment,
                "diff_preview": diff_preview,
                "expires_at": approval.expires_at.isoformat(),
                "two_person": approval.two_person,
            },
        )
        return approval

    async def list_pending(self, *, principal: Principal, limit: int = 50) -> list[Approval]:
        async with self._sm() as session:
            rows = await session.scalars(
                select(Approval).where(Approval.decision.is_(None)).order_by(Approval.requested_at.desc()).limit(limit)
            )
            return list(rows)

    async def get(self, *, approval_id: uuid.UUID) -> Approval:
        async with self._sm() as session:
            ap = await session.get(Approval, approval_id)
            if ap is None:
                raise NotFoundError(f"approval {approval_id} not found")
            return ap

    async def decide(
        self,
        *,
        principal: Principal,
        approval_id: uuid.UUID,
        decision: str,
        capability: str,
        args: dict[str, Any],
    ) -> tuple[Approval, IssuedTicket | None]:
        if decision not in {"approved", "rejected"}:
            raise ValidationError(f"Invalid decision: {decision}")

        _, decider_id = await self._identity.resolve(principal)

        async with self._sm() as session:
            ap = await session.get(Approval, approval_id)
            if ap is None:
                raise NotFoundError(f"approval {approval_id} not found")
            if ap.decision is not None:
                raise ConflictError(f"approval already {ap.decision}")
            if ap.expires_at < datetime.now(tz=timezone.utc):
                ap.decision = "expired"
                await session.commit()
                raise ConflictError("approval expired")
            if ap.two_person and ap.requested_by == decider_id:
                raise ConflictError("two-person rule: requester cannot approve their own action")

            ticket: IssuedTicket | None = None
            if decision == "approved":
                approver_ids = [str(decider_id)]
                if ap.two_person:
                    cosigs = list(ap.cosignatures or [])
                    if not cosigs:
                        # First approval — record but don't issue ticket yet.
                        ap.cosignatures = [str(decider_id)]
                        await session.commit()
                        await self._publish_decided(principal, ap, decision="pending_cosign")
                        return ap, None
                    approver_ids = [*cosigs, str(decider_id)]

                ticket = self._issuer.issue(
                    task_step_id=str(ap.step_id),
                    capability=capability,
                    args=args,
                    approver_ids=approver_ids,
                )
                ap.signature = ticket.signatures[0]

            ap.decision = decision
            ap.decided_by = decider_id
            ap.decided_at = datetime.now(tz=timezone.utc)
            await session.commit()
            await session.refresh(ap)

        await self._publish_decided(principal, ap, ticket=ticket, decision=decision)
        return ap, ticket

    async def _publish_decided(
        self,
        principal: Principal,
        approval: Approval,
        *,
        decision: str | None = None,
        ticket: IssuedTicket | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "type": "approval.decided",
            "approval_id": str(approval.id),
            "step_id": str(approval.step_id),
            "decision": decision or approval.decision,
            "decided_by": str(approval.decided_by) if approval.decided_by else None,
        }
        if ticket is not None:
            payload["ticket"] = {
                "ticket_id": ticket.ticket_id,
                "task_step_id": ticket.task_step_id,
                "capability": ticket.capability,
                "args_hash": ticket.args_hash,
                "approvers": ticket.approvers,
                "signatures": ticket.signatures,
                "issued_at": ticket.issued_at,
                "expires_at": ticket.expires_at,
                "nonce": ticket.nonce,
            }
        await self._bus.publish(channel_user(principal.tenant_id, principal.user_id), payload)


def _is_uuid(s: str) -> bool:
    try:
        uuid.UUID(s)
        return True
    except (ValueError, TypeError, AttributeError):
        return False
