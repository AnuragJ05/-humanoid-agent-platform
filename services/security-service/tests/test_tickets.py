"""Execution ticket signing/verification round-trip."""

from __future__ import annotations

import json

import pytest
from nacl.signing import SigningKey

from app.domain.tickets import TicketIssuer, args_hash, canonical_ticket_payload


def test_args_hash_is_canonical_and_stable():
    a = {"b": 2, "a": 1}
    b = {"a": 1, "b": 2}
    assert args_hash(a) == args_hash(b)


def test_issued_ticket_signature_verifies():
    sk = SigningKey.generate()
    issuer = TicketIssuer(sk, ttl_seconds=60)
    ticket = issuer.issue(
        task_step_id="step-1",
        capability="execution:k8s.apply:prod",
        args={"manifest": "deploy.yaml"},
        approver_ids=["u-1", "u-2"],
    )
    payload = canonical_ticket_payload(
        ticket_id=ticket.ticket_id,
        task_step_id=ticket.task_step_id,
        capability=ticket.capability,
        args_hash_hex=ticket.args_hash,
        approver_ids=ticket.approvers,
        issued_at=ticket.issued_at,
        expires_at=ticket.expires_at,
        nonce=ticket.nonce,
    )
    sk.verify_key.verify(payload, bytes.fromhex(ticket.signatures[0]))


def test_tampered_args_invalidate_ticket():
    sk = SigningKey.generate()
    issuer = TicketIssuer(sk, ttl_seconds=60)
    ticket = issuer.issue(
        task_step_id="s", capability="x", args={"k": 1}, approver_ids=["u"]
    )
    tampered = canonical_ticket_payload(
        ticket_id=ticket.ticket_id,
        task_step_id=ticket.task_step_id,
        capability=ticket.capability,
        args_hash_hex=args_hash({"k": 2}),
        approver_ids=ticket.approvers,
        issued_at=ticket.issued_at,
        expires_at=ticket.expires_at,
        nonce=ticket.nonce,
    )
    from nacl.exceptions import BadSignatureError

    with pytest.raises(BadSignatureError):
        sk.verify_key.verify(tampered, bytes.fromhex(ticket.signatures[0]))
