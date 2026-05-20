"""Merge OS environment with UI-supplied connector secrets (persisted JSON).

UI saves call `set_connector_values`; connectors resolve variables with
`getenv_for_connector` so live/mock updates without a container restart.

Secrets file path: ``HAP_CONNECTOR_SECRETS_PATH`` (default ``/tmp/hap_connector_secrets.json``).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_store: dict[str, dict[str, str]] = {}
_loaded = False


def _path() -> Path:
    return Path(os.getenv("HAP_CONNECTOR_SECRETS_PATH", "/tmp/hap_connector_secrets.json"))


def _load_unlocked() -> None:
    global _store, _loaded
    path = _path()
    if not path.exists():
        _store = {}
        _loaded = True
        return
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _store = {}
        _loaded = True
        return
    out: dict[str, dict[str, str]] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(k, str) and isinstance(v, dict):
                out[k] = {ek: str(ev) for ek, ev in v.items() if isinstance(ek, str) and ev not in (None, "")}
    _store = out
    _loaded = True


def ensure_loaded() -> None:
    global _loaded
    with _lock:
        if not _loaded:
            _load_unlocked()


def getenv_for_connector(connector_name: str, key: str) -> str | None:
    """Return overlay value for this connector, else ``os.environ``."""
    ensure_loaded()
    with _lock:
        block = _store.get(connector_name, {})
        if key in block and block[key] != "":
            return block[key]
    val = os.getenv(key)
    return val if val not in (None, "") else None


def snapshot_overlay_for_connector(connector_name: str) -> dict[str, str]:
    """Return persisted UI secrets for a connector (may be empty)."""
    ensure_loaded()
    with _lock:
        return dict(_store.get(connector_name, {}))


def set_connector_values(connector_name: str, values: dict[str, str]) -> dict[str, Any]:
    """Merge non-empty values into the overlay and persist. Empty string removes a key."""
    ensure_loaded()
    with _lock:
        cur = dict(_store.get(connector_name, {}))
        for k, v in values.items():
            if v == "":
                cur.pop(k, None)
            else:
                cur[k] = v
        if cur:
            _store[connector_name] = cur
        else:
            _store.pop(connector_name, None)
        _persist_unlocked()
    return {"connector": connector_name, "keys_saved": sorted(cur.keys())}


def clear_connector(connector_name: str) -> None:
    """Remove all UI-supplied variables for a connector."""
    ensure_loaded()
    with _lock:
        _store.pop(connector_name, None)
        _persist_unlocked()


def _persist_unlocked() -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_store, indent=2, sort_keys=True), encoding="utf-8")


def reset_for_tests() -> None:
    """Clear overlay state (pytest only)."""
    global _store, _loaded
    with _lock:
        _store = {}
        _loaded = False
