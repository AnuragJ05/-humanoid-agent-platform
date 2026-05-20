"""Deterministic Ed25519 signing key derivation.

In dev we derive the key from `HAP_INTERNAL_JWT_SECRET` so it survives restarts
and is consistent across security-service replicas. In prod this comes from
Vault Transit and is rotated weekly.
"""

from __future__ import annotations

import hashlib

from nacl.signing import SigningKey


def signing_key_from_secret(secret: str, *, salt: str = "hap.security.signing.v1") -> SigningKey:
    seed = hashlib.sha256(f"{salt}|{secret}".encode("utf-8")).digest()
    return SigningKey(seed)
