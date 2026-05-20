"""Verifies signed ExecutionTickets issued by security-service.

Pulls the public key once at startup (cached, refreshed on signature failure).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from hap_shared.config import get_settings
from hap_shared.errors import AuthorizationError
from hap_shared.logging import get_logger

_log = get_logger("hap.execution.ticket")


@dataclass(slots=True)
class VerifiedTicket:
    ticket_id: str
    capability: str
    args_hash: str
    approvers: list[str]
    expires_at: int


class TicketVerifier:
    def __init__(self) -> None:
        self._key: VerifyKey | None = None
        self._fetched_at: float = 0.0
        self._used_nonces: dict[str, float] = {}

    async def _refresh(self) -> None:
        s = get_settings()
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{s.security_service_url}/public-key")
            r.raise_for_status()
            self._key = VerifyKey(bytes.fromhex(r.json()["public_key_hex"]))
            self._fetched_at = time.time()
            _log.info("ticket.verifier.public_key_loaded")

    async def verify(self, ticket: dict, *, expected_args_hash: str) -> VerifiedTicket:
        import json as _json

        if self._key is None or (time.time() - self._fetched_at) > 3600:
            await self._refresh()
        assert self._key is not None

        # Reject expired and replayed tickets.
        now = int(time.time())
        if ticket["expires_at"] < now:
            raise AuthorizationError("Execution ticket expired")
        nonce = ticket["nonce"]
        cleaned = time.time() - 3600
        self._used_nonces = {n: t for n, t in self._used_nonces.items() if t > cleaned}
        if nonce in self._used_nonces:
            raise AuthorizationError("Execution ticket nonce reused")

        if ticket["args_hash"] != expected_args_hash:
            raise AuthorizationError("Execution ticket args mismatch")

        payload = {
            "ticket_id": ticket["ticket_id"],
            "task_step_id": ticket["task_step_id"],
            "capability": ticket["capability"],
            "args_hash": ticket["args_hash"],
            "approvers": sorted(ticket["approvers"]),
            "iat": ticket["issued_at"],
            "exp": ticket["expires_at"],
            "nonce": ticket["nonce"],
        }
        msg = _json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        try:
            for sig_hex in ticket["signatures"]:
                self._key.verify(msg, bytes.fromhex(sig_hex))
        except BadSignatureError as exc:
            raise AuthorizationError("Invalid ticket signature") from exc

        self._used_nonces[nonce] = time.time()
        return VerifiedTicket(
            ticket_id=ticket["ticket_id"],
            capability=ticket["capability"],
            args_hash=ticket["args_hash"],
            approvers=ticket["approvers"],
            expires_at=ticket["expires_at"],
        )
