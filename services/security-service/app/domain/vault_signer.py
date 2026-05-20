"""Vault Transit-backed signer for ExecutionTickets.

Strategy:
- At startup, ensure the `transit` secret engine is mounted at `transit/`.
- Ensure a key called `hap-execution-ticket` exists (Ed25519). Create if missing.
- Sign payloads via `POST /v1/transit/sign/hap-execution-ticket`.
- Verify locally using the public key fetched from Vault.

If Vault is unreachable or `HAP_USE_VAULT_TRANSIT=0`, we transparently fall
back to the deterministic signer (`signing_key_from_secret`) — which is what
the rest of the codebase already uses today.
"""

from __future__ import annotations

import base64
import os

import httpx
from nacl.signing import SigningKey, VerifyKey

from hap_shared.logging import get_logger

from app.domain.signing import signing_key_from_secret

_log = get_logger("hap.security.vault_signer")

_KEY_NAME = "hap-execution-ticket"
_TRANSIT_PATH = "transit"


class VaultTransitError(Exception):
    pass


class VaultTransitSigner:
    """Thin Vault Transit client used in place of an in-process SigningKey."""

    def __init__(self, *, addr: str, token: str, key_name: str = _KEY_NAME) -> None:
        self._addr = addr.rstrip("/")
        self._token = token
        self._key_name = key_name
        self._verify_key: VerifyKey | None = None
        self._client = httpx.Client(timeout=10.0)

    @property
    def verify_key(self) -> VerifyKey:
        if self._verify_key is None:
            raise VaultTransitError("verify_key not loaded; call ensure() first")
        return self._verify_key

    def ensure(self) -> None:
        """Mount transit (if missing), create key (if missing), cache public key."""
        self._ensure_transit_mounted()
        self._ensure_key_exists()
        self._verify_key = self._fetch_public_key()
        _log.info("vault.transit.ready", key=self._key_name, addr=self._addr)

    def sign(self, payload: bytes) -> bytes:
        b64 = base64.b64encode(payload).decode("ascii")
        r = self._client.post(
            f"{self._addr}/v1/{_TRANSIT_PATH}/sign/{self._key_name}",
            headers={"X-Vault-Token": self._token},
            json={"input": b64, "marshaling_algorithm": "asn1"},
        )
        if r.status_code != 200:
            raise VaultTransitError(f"vault sign failed: {r.status_code} {r.text}")
        # Format: "vault:v1:<base64-sig>" — strip prefix.
        sig_field: str = r.json()["data"]["signature"]
        b64sig = sig_field.split(":", 2)[-1]
        return base64.b64decode(b64sig)

    def _ensure_transit_mounted(self) -> None:
        # /sys/mounts returns 200 with the map; mount via PUT if missing.
        r = self._client.get(
            f"{self._addr}/v1/sys/mounts", headers={"X-Vault-Token": self._token}
        )
        if r.status_code != 200:
            raise VaultTransitError(f"vault mounts inaccessible: {r.status_code}")
        if any(k.startswith(f"{_TRANSIT_PATH}/") for k in r.json().keys()):
            return
        m = self._client.post(
            f"{self._addr}/v1/sys/mounts/{_TRANSIT_PATH}",
            headers={"X-Vault-Token": self._token},
            json={"type": "transit"},
        )
        if m.status_code not in (200, 204):
            raise VaultTransitError(f"vault mount transit failed: {m.status_code} {m.text}")

    def _ensure_key_exists(self) -> None:
        r = self._client.get(
            f"{self._addr}/v1/{_TRANSIT_PATH}/keys/{self._key_name}",
            headers={"X-Vault-Token": self._token},
        )
        if r.status_code == 200:
            return
        if r.status_code != 404:
            raise VaultTransitError(f"vault key check failed: {r.status_code} {r.text}")
        c = self._client.post(
            f"{self._addr}/v1/{_TRANSIT_PATH}/keys/{self._key_name}",
            headers={"X-Vault-Token": self._token},
            json={"type": "ed25519", "exportable": False, "derived": False},
        )
        if c.status_code not in (200, 204):
            raise VaultTransitError(f"vault create key failed: {c.status_code} {c.text}")

    def _fetch_public_key(self) -> VerifyKey:
        r = self._client.get(
            f"{self._addr}/v1/{_TRANSIT_PATH}/keys/{self._key_name}",
            headers={"X-Vault-Token": self._token},
        )
        if r.status_code != 200:
            raise VaultTransitError(f"vault read key failed: {r.status_code}")
        keys = r.json()["data"]["keys"]
        latest = max(int(v) for v in keys.keys())
        pem_or_b64 = keys[str(latest)]["public_key"]
        # Vault returns Ed25519 pubkey as PEM (BEGIN PUBLIC KEY) — we extract
        # the raw 32-byte key from the DER body.
        if "BEGIN PUBLIC KEY" in pem_or_b64:
            from cryptography.hazmat.primitives import serialization

            pub = serialization.load_pem_public_key(pem_or_b64.encode())
            raw = pub.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )
            return VerifyKey(raw)
        # Fallback — assume base64 raw 32 bytes.
        return VerifyKey(base64.b64decode(pem_or_b64))


# ─── Adapter that lets TicketIssuer.use whatever signer is selected ──────
class _LocalSignerAdapter:
    """Wraps a local SigningKey to look like VaultTransitSigner."""

    def __init__(self, sk: SigningKey) -> None:
        self._sk = sk

    @property
    def verify_key(self) -> VerifyKey:
        return self._sk.verify_key

    def ensure(self) -> None:
        return None

    def sign(self, payload: bytes) -> bytes:
        return self._sk.sign(payload).signature


def select_signer(*, secret: str) -> tuple[object, str]:
    """Return (signer, mode) where signer.sign(payload) -> bytes."""
    use_vault = os.getenv("HAP_USE_VAULT_TRANSIT", "auto").lower()
    addr = os.getenv("VAULT_ADDR")
    token = os.getenv("VAULT_TOKEN")
    if use_vault in {"1", "true", "yes", "auto"} and addr and token:
        try:
            v = VaultTransitSigner(addr=addr, token=token)
            v.ensure()
            return v, "vault-transit"
        except Exception as exc:
            _log.warning("vault.transit.unavailable_falling_back", error=str(exc))
            if use_vault in {"1", "true", "yes"}:
                # Hard requirement — re-raise so the operator sees it.
                raise
    return _LocalSignerAdapter(signing_key_from_secret(secret)), "local-derived"
