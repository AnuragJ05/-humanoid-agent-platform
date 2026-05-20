#!/usr/bin/env python3
"""Start the HumynX desktop bridge on the host if it is not already healthy.

Docker-based HAP calls the bridge at host.docker.internal:<port>. The bridge must
therefore listen on a non-loopback interface (typically 0.0.0.0) with a shared
``DESKTOP_BRIDGE_TOKEN`` for tool-connector-service. If the token is missing and the
bind is not loopback-only, this script generates ``secrets.token_urlsafe(32)`` and
writes ``DESKTOP_BRIDGE_TOKEN=...`` into the same ``--env-file`` so ``compose``
picks it up (no separate env var or manual copy).

Usage:
  python scripts/ensure_desktop_bridge.py --env-file infrastructure/docker/.env \\
      --prefer-docker-reachable

``make up`` runs this automatically before the container runtime's ``compose up``.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_MAIN = REPO_ROOT / "contrib" / "desktop-bridge" / "main.py"


def _parse_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip("'").strip('"')
        if key:
            out[key] = val
    return out


def _loopback_only(host: str) -> bool:
    h = (host or "").strip().lower()
    return h in ("127.0.0.1", "localhost", "::1", "")


def _persist_desktop_bridge_token(env_path: Path, token: str) -> None:
    """Insert or replace ``DESKTOP_BRIDGE_TOKEN=`` in ``env_path`` (atomic replace)."""
    raw = env_path.read_text(encoding="utf-8") if env_path.is_file() else ""
    lines = raw.splitlines()
    out_lines: list[str] = []
    replaced = False
    prefix = "DESKTOP_BRIDGE_TOKEN="
    for line in lines:
        head = line.split("#", 1)[0].strip()
        if head.startswith(prefix):
            out_lines.append(f"{prefix}{token}")
            replaced = True
        else:
            out_lines.append(line)
    if not replaced:
        if out_lines and out_lines[-1].strip():
            out_lines.append("")
        out_lines.append(f"{prefix}{token}")
    body = "\n".join(out_lines)
    if not body.endswith("\n"):
        body += "\n"
    env_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = env_path.with_name(env_path.name + ".tmp")
    tmp.write_text(body, encoding="utf-8", newline="\n")
    os.replace(tmp, env_path)


def _maybe_generate_and_persist_token(*, env_path: Path, host: str, merged: dict[str, str]) -> int:
    """Return 0 on success, 1 if a token was required but could not be written."""
    if _loopback_only(host):
        return 0
    if (merged.get("DESKTOP_BRIDGE_TOKEN") or "").strip():
        return 0
    tok = secrets.token_urlsafe(32)
    try:
        _persist_desktop_bridge_token(env_path, tok)
    except OSError as exc:
        print(
            f"ensure_desktop_bridge: could not write DESKTOP_BRIDGE_TOKEN to {env_path}: {exc}",
            file=sys.stderr,
        )
        return 1
    merged["DESKTOP_BRIDGE_TOKEN"] = tok
    print(
        f"ensure_desktop_bridge: generated and wrote DESKTOP_BRIDGE_TOKEN to {env_path} "
        "(same file `compose --env-file` uses).",
        file=sys.stderr,
    )
    return 0


def _healthz_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2.0) as r:
            if r.status != 200:
                return False
            body = json.loads(r.read().decode())
            return isinstance(body, dict) and body.get("status") == "ok"
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return False


def _popen_bridge(env: dict[str, str]) -> subprocess.Popen[str]:
    cmd = [sys.executable, str(BRIDGE_MAIN)]
    if sys.platform == "win32":
        # Detached child so this script can exit; no extra console window.
        DETACHED_PROCESS = 0x00000008
        CREATE_NO_WINDOW = 0x08000000
        creation = DETACHED_PROCESS | CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=False,
            creationflags=creation,
        )
    return subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Ensure desktop bridge is running on the host.")
    ap.add_argument(
        "--env-file",
        type=Path,
        default=REPO_ROOT / "infrastructure" / "docker" / ".env",
        help="Dotenv file (same as compose --env-file) for DESKTOP_BRIDGE_* vars",
    )
    ap.add_argument(
        "--prefer-docker-reachable",
        action="store_true",
        help="Default DESKTOP_BRIDGE_HOST to 0.0.0.0 so containers can reach the host bridge",
    )
    ap.add_argument(
        "--wait-seconds",
        type=float,
        default=8.0,
        help="Max time to wait for /healthz after starting the bridge",
    )
    args = ap.parse_args()

    if not BRIDGE_MAIN.is_file():
        print(f"ensure_desktop_bridge: missing {BRIDGE_MAIN}", file=sys.stderr)
        return 1

    file_env = _parse_dotenv(args.env_file.resolve())
    merged: dict[str, str] = {**os.environ, **{k: v for k, v in file_env.items() if v != ""}}

    if args.prefer_docker_reachable:
        merged.setdefault("DESKTOP_BRIDGE_HOST", "0.0.0.0")

    port_s = merged.get("DESKTOP_BRIDGE_PORT", "18795").strip() or "18795"
    try:
        port = int(port_s)
    except ValueError:
        print(f"ensure_desktop_bridge: invalid DESKTOP_BRIDGE_PORT={port_s!r}", file=sys.stderr)
        return 1

    host = (merged.get("DESKTOP_BRIDGE_HOST") or "127.0.0.1").strip() or "127.0.0.1"

    # /healthz is unauthenticated — if the bridge is already up, do not rotate .env tokens here
    # (a new file token would not match the still-running process).
    if _healthz_ok(port):
        if not _loopback_only(host) and not (merged.get("DESKTOP_BRIDGE_TOKEN") or "").strip():
            print(
                "ensure_desktop_bridge: bridge is healthy but DESKTOP_BRIDGE_TOKEN is absent from --env-file; "
                "tool-connector needs that value. Stop the bridge, re-run this script (it will generate one), "
                "or paste the bridge's token into the env file.",
                file=sys.stderr,
            )
        else:
            print(f"ensure_desktop_bridge: already healthy on 127.0.0.1:{port}/healthz")
        return 0

    if _maybe_generate_and_persist_token(env_path=args.env_file.resolve(), host=host, merged=merged):
        return 1
    if not _loopback_only(host) and not (merged.get("DESKTOP_BRIDGE_TOKEN") or "").strip():
        print(
            "ensure_desktop_bridge: DESKTOP_BRIDGE_TOKEN is still unset after generate step "
            "(non-loopback bind requires a token).",
            file=sys.stderr,
        )
        return 1

    print(
        f"ensure_desktop_bridge: starting bridge (host={host!r} port={port}) ...",
        file=sys.stderr,
    )
    proc = _popen_bridge({**os.environ, **merged})
    if proc.poll() is not None:
        print("ensure_desktop_bridge: bridge process exited immediately — check Python deps.", file=sys.stderr)
        return 1

    deadline = time.monotonic() + float(args.wait_seconds)
    while time.monotonic() < deadline:
        if _healthz_ok(port):
            print(f"ensure_desktop_bridge: ready on 127.0.0.1:{port}/healthz", file=sys.stderr)
            return 0
        time.sleep(0.25)

    print(
        f"ensure_desktop_bridge: timed out waiting for /healthz on port {port}. "
        "Install deps: pip install -r contrib/desktop-bridge/requirements.txt",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
