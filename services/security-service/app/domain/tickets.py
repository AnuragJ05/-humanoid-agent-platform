"""Signed execution tickets — the only thing execution-service trusts.

Approvers' signatures over a canonical payload (capability + args_hash +
nonce + ttl) are required before the runner accepts a request.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass

from nacl.signing import SigningKey, VerifyKey


def args_hash(args: dict) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def canonical_ticket_payload(
    *,
    ticket_id: str,
    task_step_id: str,
    capability: str,
    args_hash_hex: str,
    approver_ids: list[str],
    issued_at: int,
    expires_at: int,
    nonce: str,
) -> bytes:
    payload = {
        "ticket_id": ticket_id,
        "task_step_id": task_step_id,
        "capability": capability,
        "args_hash": args_hash_hex,
        "approvers": sorted(approver_ids),
        "iat": issued_at,
        "exp": expires_at,
        "nonce": nonce,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass(slots=True)
class IssuedTicket:
    ticket_id: str
    task_step_id: str
    capability: str
    args_hash: str
    approvers: list[str]
    signatures: list[str]
    issued_at: int
    expires_at: int
    nonce: str


class TicketIssuer:
    """Issues signed ExecutionTickets.

    Accepts either:
      * a `nacl.signing.SigningKey` (in-process signing), or
      * any object exposing `sign(payload: bytes) -> bytes` and a
        `verify_key: VerifyKey` property (e.g. VaultTransitSigner).
    """

    def __init__(self, signer: SigningKey | object, *, ttl_seconds: int = 60) -> None:
        self._signer = signer
        self._ttl = ttl_seconds

    @property
    def public_key(self) -> VerifyKey:
        return self._signer.verify_key  # type: ignore[union-attr]

    def _sign(self, payload: bytes) -> bytes:
        if isinstance(self._signer, SigningKey):
            return self._signer.sign(payload).signature
        return self._signer.sign(payload)  # type: ignore[union-attr]

    def issue(
        self,
        *,
        task_step_id: str,
        capability: str,
        args: dict,
        approver_ids: list[str],
    ) -> IssuedTicket:
        now = int(time.time())
        ticket_id = str(uuid.uuid4())
        nonce = str(uuid.uuid4())
        ah = args_hash(args)
        payload = canonical_ticket_payload(
            ticket_id=ticket_id,
            task_step_id=task_step_id,
            capability=capability,
            args_hash_hex=ah,
            approver_ids=approver_ids,
            issued_at=now,
            expires_at=now + self._ttl,
            nonce=nonce,
        )
        signature = self._sign(payload).hex()
        return IssuedTicket(
            ticket_id=ticket_id,
            task_step_id=task_step_id,
            capability=capability,
            args_hash=ah,
            approvers=approver_ids,
            signatures=[signature],
            issued_at=now,
            expires_at=now + self._ttl,
            nonce=nonce,
        )
