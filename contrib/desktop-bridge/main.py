"""Local desktop bridge — run on the operator's Windows/macOS/Linux PC (not in Docker).

Listens on loopback by default, or on ``0.0.0.0`` when used with Docker Desktop so
``http://host.docker.internal:<port>`` can reach this process (requires
``DESKTOP_BRIDGE_TOKEN`` when not loopback-only). HAP's tool-connector-service calls
it so agent plans can create folders under your user profile, read/write UTF-8 text
files there (size-capped), open URLs in the default browser or Chrome, open Explorer
/ Finder, and run allowlisted host commands (no shell).

Auto-start: ``make up`` and ``infrastructure/docker/Start-HapWithBridge.ps1`` run
``scripts/ensure_desktop_bridge.py`` on the host before ``docker compose up``.

Environment:
  DESKTOP_BRIDGE_TOKEN   optional on loopback: if unset, /v1/run accepts unsigned requests
                         (dev convenience). Set the same value in HAP .env for defense in depth.
                         Required if DESKTOP_BRIDGE_HOST is not loopback-only.
  DESKTOP_BRIDGE_HOST    default 127.0.0.1
  DESKTOP_BRIDGE_PORT    default 18795
  DESKTOP_BRIDGE_CMD_ALLOWLIST  comma-separated executable names (OpenInterpreter-style opt-in),
                         e.g. "echo,where" on Windows — required for action run_allowed_command.
  DESKTOP_BRIDGE_CMD_TIMEOUT  max seconds for subprocess (default 120).
  DESKTOP_BRIDGE_MAX_WRITE_BYTES  max UTF-8 bytes for write_text_under_profile (default 65536).
  DESKTOP_BRIDGE_MAX_READ_BYTES   max bytes read for read_text_under_profile (default 262144, cap 1MiB).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

app = FastAPI(title="HAP Desktop Bridge", version="0.1.0")

ActionName = Literal[
    "mkdir_under_profile",
    "read_text_under_profile",
    "write_text_under_profile",
    "open_url",
    "open_url_chrome",
    "open_explorer",
    "run_allowed_command",
]


def _bind_host() -> str:
    return (os.getenv("DESKTOP_BRIDGE_HOST", "127.0.0.1") or "127.0.0.1").strip()


def _loopback_only_bind() -> bool:
    h = _bind_host().lower()
    return h in ("127.0.0.1", "localhost", "::1")


def _token_ok(request: Request) -> bool:
    expected = (os.getenv("DESKTOP_BRIDGE_TOKEN") or "").strip()
    if not expected:
        if not _loopback_only_bind():
            raise HTTPException(
                503,
                "DESKTOP_BRIDGE_TOKEN is required when DESKTOP_BRIDGE_HOST is not loopback-only",
            )
        return True
    auth = request.headers.get("authorization") or ""
    if auth.startswith("Bearer "):
        got = auth[7:].strip()
    else:
        got = (request.headers.get("x-desktop-bridge-token") or "").strip()
    if got != expected:
        raise HTTPException(401, "invalid token")
    return True


def _user_profile() -> Path:
    home = Path.home()
    if not home.exists():
        raise HTTPException(500, "cannot resolve user home directory")
    return home.resolve()


def _safe_rel_under_profile(relative_path: str) -> Path:
    """Resolve relative path strictly under the user profile (no ..)."""
    rel = (relative_path or "").strip().replace("/", os.sep)
    if not rel or rel.startswith(os.sep) or ".." in Path(rel).parts:
        raise HTTPException(400, "relative_path must be non-empty, relative, and must not contain '..'")
    base = _user_profile()
    target = (base / rel).resolve()
    base_s = str(base).lower()
    tgt_s = str(target).lower()
    if os.name == "nt":
        if not tgt_s.startswith(base_s):
            raise HTTPException(400, "path escapes user profile")
    else:
        if not str(target).startswith(str(base)):
            raise HTTPException(400, "path escapes user profile")
    return target


_URL_OK = re.compile(r"^https?://[^\s]+$", re.I)
_ARGV_FORBIDDEN = re.compile(r"[\n\r;|&`$()<>]")


def _cmd_allowlist_tokens() -> set[str]:
    raw = (os.getenv("DESKTOP_BRIDGE_CMD_ALLOWLIST") or "").strip()
    if not raw:
        return set()
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def _argv_executable_key(token: str) -> str:
    p = Path((token or "").strip())
    if sys.platform == "win32" and p.suffix.lower() == ".exe":
        return p.stem.lower()
    return p.name.lower()


def _max_write_bytes() -> int:
    try:
        n = int(os.getenv("DESKTOP_BRIDGE_MAX_WRITE_BYTES", "65536"))
    except ValueError:
        n = 65536
    return min(max(n, 256), 1_048_576)


def _max_read_bytes() -> int:
    try:
        n = int(os.getenv("DESKTOP_BRIDGE_MAX_READ_BYTES", "262144"))
    except ValueError:
        n = 262144
    return min(max(n, 1024), 1_048_576)


def _validate_argv(argv: list[str]) -> None:
    if len(argv) < 1 or len(argv) > 12:
        raise HTTPException(400, "argv must contain between 1 and 12 elements")
    for a in argv:
        if len(a) > 200:
            raise HTTPException(400, "argv element too long")
        if _ARGV_FORBIDDEN.search(a):
            raise HTTPException(400, "argv contains forbidden shell metacharacters")


class RunBody(BaseModel):
    action: ActionName
    relative_path: str | None = Field(
        default=None,
        description="Path under your user profile, e.g. Desktop\\\\hap-demo",
    )
    url: str | None = Field(default=None, description="http(s) URL to open")
    argv: list[str] | None = Field(default=None, description="For run_allowed_command: argv list, no shell")
    content: str | None = Field(default=None, description="For write_text_under_profile: UTF-8 body")
    max_bytes: int | None = Field(default=None, description="For read_text_under_profile: optional read cap")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "hap-desktop-bridge"}


@app.post("/v1/run")
def run_action(body: RunBody, request: Request) -> dict[str, Any]:
    _token_ok(request)

    if body.action == "mkdir_under_profile":
        if not body.relative_path:
            raise HTTPException(400, "relative_path required")
        path = _safe_rel_under_profile(body.relative_path)
        path.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "action": body.action, "path": str(path)}

    if body.action == "read_text_under_profile":
        if not body.relative_path:
            raise HTTPException(400, "relative_path required")
        path = _safe_rel_under_profile(body.relative_path)
        if not path.is_file():
            raise HTTPException(400, "path is not a regular file or does not exist")
        cap = body.max_bytes if body.max_bytes is not None else _max_read_bytes()
        cap = min(max(int(cap), 64), _max_read_bytes())
        raw = path.read_bytes()[:cap]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        return {
            "ok": True,
            "action": body.action,
            "path": str(path),
            "truncated": path.stat().st_size > cap,
            "content": text,
            "byte_length": len(raw),
        }

    if body.action == "write_text_under_profile":
        if not body.relative_path:
            raise HTTPException(400, "relative_path required")
        cap = _max_write_bytes()
        text = body.content if body.content is not None else ""
        data = text.encode("utf-8")
        if len(data) > cap:
            raise HTTPException(400, f"content exceeds DESKTOP_BRIDGE_MAX_WRITE_BYTES ({cap})")
        path = _safe_rel_under_profile(body.relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {
            "ok": True,
            "action": body.action,
            "path": str(path),
            "byte_length": len(data),
        }

    if body.action in ("open_url", "open_url_chrome"):
        url = (body.url or "").strip()
        if not url or not _URL_OK.match(url):
            raise HTTPException(400, "valid http(s) url required")
        if body.action == "open_url_chrome":
            if sys.platform == "win32":
                subprocess.run(["cmd", "/c", "start", "chrome", url], shell=False)
            else:
                try:
                    webbrowser.get("chrome").open(url)  # type: ignore[attr-defined]
                except Exception:
                    webbrowser.open(url)
        else:
            webbrowser.open(url)
        return {"ok": True, "action": body.action, "url": url}

    if body.action == "open_explorer":
        rel = (body.relative_path or "").strip() or "Desktop"
        path = _safe_rel_under_profile(rel)
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(path)], shell=False)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)], shell=False)
        else:
            subprocess.Popen(["xdg-open", str(path)], shell=False)
        return {"ok": True, "action": body.action, "path": str(path)}

    if body.action == "run_allowed_command":
        allow = _cmd_allowlist_tokens()
        if not allow:
            raise HTTPException(
                503,
                "run_allowed_command is disabled — set DESKTOP_BRIDGE_CMD_ALLOWLIST "
                "(comma-separated executables, e.g. echo,where on Windows)",
            )
        argv = body.argv or []
        _validate_argv(argv)
        exe_key = _argv_executable_key(argv[0])
        if exe_key not in allow and argv[0].lower() not in allow:
            raise HTTPException(
                403,
                f"executable {exe_key!r} not in DESKTOP_BRIDGE_CMD_ALLOWLIST",
            )
        timeout = min(max(int(os.getenv("DESKTOP_BRIDGE_CMD_TIMEOUT", "120")), 5), 600)
        tmp = tempfile.mkdtemp(prefix="hap-bridge-cmd-")
        try:
            proc = subprocess.run(
                argv,
                cwd=tmp,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
            )
            out = (proc.stdout or "")[:12000]
            err = (proc.stderr or "")[:12000]
            return {
                "ok": proc.returncode == 0,
                "action": body.action,
                "returncode": proc.returncode,
                "stdout": out,
                "stderr": err,
                "argv": argv,
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "action": body.action, "error": "command timed out", "argv": argv}

    raise HTTPException(400, "unknown action")


def main() -> None:
    import uvicorn

    host = _bind_host()
    port = int(os.getenv("DESKTOP_BRIDGE_PORT", "18795"))
    if not (os.getenv("DESKTOP_BRIDGE_TOKEN") or "").strip():
        if not _loopback_only_bind():
            print(
                "DESKTOP_BRIDGE_TOKEN is required when DESKTOP_BRIDGE_HOST is not loopback-only.",
                file=sys.stderr,
            )
            raise SystemExit(1)
        print(
            "WARNING: DESKTOP_BRIDGE_TOKEN unset — /v1/run accepts unsigned requests "
            "(loopback dev only). Set the same token in HAP and here for production-style auth.",
            file=sys.stderr,
        )
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
