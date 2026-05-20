"""Desktop bridge connector — calls a small HTTP service on the operator's machine.

Configure ``DESKTOP_BRIDGE_URL`` (Compose may set it; when unset or empty **inside a
container**, this module defaults to ``http://host.docker.internal:18795``). On the
host with no URL, the connector stays inactive until you set
``http://127.0.0.1:18795``. ``DESKTOP_BRIDGE_TOKEN`` is optional for **loopback-only**
dev (unset on both the bridge and HAP = unsigned ``/v1/run``). Set the same token on
the bridge and in HAP for stricter auth.

This is the supported way to perform **host desktop** actions (folders under the
user profile, open browser or file manager, read/write small UTF-8 text files there,
and optional allowlisted subprocess ``run_allowed_command`` — bounded host automation;
``DESKTOP_BRIDGE_CMD_ALLOWLIST`` gates argv execution on the bridge). The Linux execution sandbox cannot
do that by itself.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx

_READ = "connector:desktop.read"
_WRITE = "connector:desktop.write"

_DESKTOP_BRIDGE_HINT = (
    "On the Docker host, run: cd contrib/desktop-bridge && pip install -r requirements.txt && python main.py "
    "(listen on 0.0.0.0:18795). For containers, DESKTOP_BRIDGE_URL defaults to http://host.docker.internal:18795; "
    "recreate tool-connector-service after changing .env. Optional: set DESKTOP_BRIDGE_TOKEN on bridge and in HAP."
)


def _format_desktop_bridge_http_error(exc: BaseException, base: str) -> tuple[str, str]:
    """Map httpx errors to operator-friendly text; return (error, hint)."""
    if isinstance(exc, httpx.ConnectError):
        return (
            f"Cannot reach the desktop bridge at {base} (TCP connect failed). "
            "The bridge process is probably not running on the host, or the URL/firewall blocks access.",
            _DESKTOP_BRIDGE_HINT,
        )
    if isinstance(exc, httpx.TimeoutException):
        return (
            f"Desktop bridge at {base} timed out ({type(exc).__name__}).",
            "Check that the bridge is running and not overloaded; increase timeouts only if needed.",
        )
    msg = str(exc).strip() or type(exc).__name__
    return msg, _DESKTOP_BRIDGE_HINT


def _running_in_docker_container() -> bool:
    """True when this process runs inside a typical Linux container (see /.dockerenv)."""
    try:
        return os.path.isfile("/.dockerenv")
    except OSError:
        return False


def _desktop_bridge_base_url() -> str:
    """Resolve bridge base URL: explicit env wins; empty in Docker defaults to host gateway."""
    raw = (os.getenv("DESKTOP_BRIDGE_URL") or "").strip().rstrip("/")
    if raw:
        return raw
    if _running_in_docker_container():
        return "http://host.docker.internal:18795"
    return ""


class DesktopBridgeConnector:
    name = "desktop"
    capabilities = (_READ, _WRITE)

    def __init__(self) -> None:
        self._base = _desktop_bridge_base_url()

    @property
    def live(self) -> bool:
        return bool(self._base)

    def _token(self) -> str | None:
        tok = getenv_for_connector("desktop", "DESKTOP_BRIDGE_TOKEN")
        if tok:
            return tok.strip()
        t = (os.getenv("DESKTOP_BRIDGE_TOKEN") or "").strip()
        return t or None

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec(
                name="bridge_status",
                description="Read-only: ping the desktop bridge /healthz and report connector configuration",
                capability=_READ,
                args_schema={},
            ),
            ActionSpec(
                name="read_text_under_profile",
                description="Read a UTF-8 text file under the operator profile (size-capped; no .. in path)",
                capability=_READ,
                args_schema={
                    "relative_path": {"type": "string", "required": True},
                    "max_bytes": {"type": "integer", "required": False},
                },
            ),
            ActionSpec(
                name="mkdir_under_profile",
                description="Create a directory under the operator user profile (relative path, no ..)",
                capability=_WRITE,
                args_schema={
                    "relative_path": {"type": "string", "required": True},
                },
            ),
            ActionSpec(
                name="open_url",
                description="Open an https URL in the default browser",
                capability=_WRITE,
                args_schema={"url": {"type": "string", "required": True}},
            ),
            ActionSpec(
                name="open_url_chrome",
                description="Try to open an https URL in Google Chrome (falls back on failure)",
                capability=_WRITE,
                args_schema={"url": {"type": "string", "required": True}},
            ),
            ActionSpec(
                name="open_explorer",
                description="Open Explorer / Finder / file manager under a profile-relative folder (default Desktop)",
                capability=_WRITE,
                args_schema={
                    "relative_path": {"type": "string", "required": False},
                },
            ),
            ActionSpec(
                name="write_text_under_profile",
                description=(
                    "Create/overwrite a UTF-8 file under the operator profile (parents created; "
                    "size capped on the bridge via DESKTOP_BRIDGE_MAX_WRITE_BYTES)."
                ),
                capability=_WRITE,
                args_schema={
                    "relative_path": {"type": "string", "required": True},
                    "content": {"type": "string", "required": False},
                },
            ),
            ActionSpec(
                name="run_allowed_command",
                description=(
                    "Run argv on the host with no shell — only if the bridge process sets "
                    "DESKTOP_BRIDGE_CMD_ALLOWLIST (comma-separated executable names, e.g. echo,where)."
                ),
                capability=_WRITE,
                args_schema={
                    "argv": {"type": "array", "required": True},
                },
            ),
        ]

    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        if action == "bridge_status":
            tok = self._token()
            if not self._base:
                return {
                    "ok": False,
                    "reachable": False,
                    "live": False,
                    "reason": "DESKTOP_BRIDGE_URL is not set on tool-connector-service",
                    "connector_token_configured": bool(tok),
                }
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    r = await client.get(f"{self._base}/healthz")
                    body = r.json() if r.content else {}
                    ok = r.status_code == 200 and isinstance(body, dict) and body.get("status") == "ok"
                    return {
                        "ok": ok,
                        "reachable": ok,
                        "live": True,
                        "http_status": r.status_code,
                        "bridge": body if isinstance(body, dict) else {},
                        "connector_token_configured": bool(tok),
                        "desktop_bridge_url": self._base,
                    }
            except Exception as exc:
                err, hint = _format_desktop_bridge_http_error(exc, self._base)
                return {
                    "ok": False,
                    "reachable": False,
                    "live": True,
                    "error": err,
                    "hint": hint,
                    "connector_token_configured": bool(tok),
                    "desktop_bridge_url": self._base,
                }

        if action == "read_text_under_profile":
            if not self.live:
                return _mock(action, args, "DESKTOP_BRIDGE_URL is not set on tool-connector-service")
            tok = self._token()
            headers: dict[str, str] = {}
            if tok:
                headers["Authorization"] = f"Bearer {tok}"
            rp = str(args.get("relative_path") or "").strip()
            if not rp:
                return {"ok": False, "error": "relative_path_required", "action": action}
            payload: dict[str, Any] = {
                "action": "read_text_under_profile",
                "relative_path": rp,
            }
            mb = args.get("max_bytes")
            if mb is not None:
                try:
                    payload["max_bytes"] = int(mb)
                except (TypeError, ValueError):
                    pass
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    r = await client.post(
                        f"{self._base}/v1/run",
                        json=payload,
                        headers=headers,
                    )
                    data = r.json() if r.content else {}
                    if r.status_code >= 400:
                        return {
                            "ok": False,
                            "live": True,
                            "status_code": r.status_code,
                            "detail": data.get("detail") if isinstance(data, dict) else r.text,
                            "action": action,
                        }
                    return {"ok": True, "live": True, **(data if isinstance(data, dict) else {})}
            except Exception as exc:
                err, hint = _format_desktop_bridge_http_error(exc, self._base)
                return {
                    "ok": False,
                    "live": True,
                    "error": err,
                    "hint": hint,
                    "action": action,
                }

        if not self.live:
            return _mock(action, args, "DESKTOP_BRIDGE_URL is not set on tool-connector-service")

        tok = self._token()
        headers: dict[str, str] = {}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

        payload: dict[str, Any] = {"action": action}
        if action == "mkdir_under_profile":
            payload["relative_path"] = str(args.get("relative_path") or "")
        elif action in ("open_url", "open_url_chrome"):
            payload["url"] = str(args.get("url") or "")
        elif action == "open_explorer":
            rp = args.get("relative_path")
            if rp:
                payload["relative_path"] = str(rp)
        elif action == "run_allowed_command":
            argv = args.get("argv")
            if not isinstance(argv, list) or not argv:
                return {"ok": False, "error": "argv_required_non_empty_list", "action": action}
            payload["argv"] = [str(x) for x in argv]
        elif action == "write_text_under_profile":
            rp = str(args.get("relative_path") or "").strip()
            if not rp:
                return {"ok": False, "error": "relative_path_required", "action": action}
            payload["relative_path"] = rp
            payload["content"] = args.get("content") if args.get("content") is not None else ""
        else:
            return {"ok": False, "error": "unknown_action", "action": action}

        try:
            timeout_sec = 20.0
            if action == "run_allowed_command":
                try:
                    timeout_sec = float(os.getenv("DESKTOP_BRIDGE_CMD_HTTP_TIMEOUT", "130"))
                except ValueError:
                    timeout_sec = 130.0
                timeout_sec = min(max(timeout_sec, 30.0), 620.0)
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                r = await client.post(
                    f"{self._base}/v1/run",
                    json=payload,
                    headers=headers,
                )
                data = r.json() if r.content else {}
                if r.status_code >= 400:
                    return {
                        "ok": False,
                        "live": True,
                        "status_code": r.status_code,
                        "detail": data.get("detail") if isinstance(data, dict) else r.text,
                        "action": action,
                    }
                return {"ok": True, "live": True, **(data if isinstance(data, dict) else {})}
        except Exception as exc:
            err, hint = _format_desktop_bridge_http_error(exc, self._base)
            return {
                "ok": False,
                "live": True,
                "error": err,
                "hint": hint,
                "action": action,
            }


def _mock(action: str, args: dict, reason: str) -> dict[str, Any]:
    return {
        "ok": False,
        "live": False,
        "mock": True,
        "reason": reason,
        "action": action,
        "args": args,
        "setup": (
            "On your PC: cd contrib/desktop-bridge && pip install -r requirements.txt && python main.py "
            "(optional: set DESKTOP_BRIDGE_TOKEN on the bridge and the same value in HAP .env for auth). "
            "For HAP in Docker, DESKTOP_BRIDGE_URL defaults to http://host.docker.internal:18795 "
            "(see docker-compose); restart tool-connector-service after changing .env."
        ),
    }


__all__ = ["DesktopBridgeConnector"]
