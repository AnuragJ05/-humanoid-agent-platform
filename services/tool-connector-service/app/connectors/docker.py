"""Docker connector — uses docker-py if the daemon socket is reachable, else mock.

Safety stance: this connector is **read-biased**. It exposes inspection,
listing, log tailing, and stats. The single mutating action it offers
(`restart_container`) is gated behind `execution:docker.write` and intentionally
does NOT support `force=True`, image pulls, container creation, or `system prune`.

Anything destructive must go through the execution-service sandbox (where the
risk classifier and approval framework can require human approval first).
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx


_READ = "execution:docker.read"
_WRITE = "execution:docker.write"


class DockerConnector:
    name = "docker"
    capabilities = (_READ, _WRITE)

    def __init__(self) -> None:
        self._host_seen: str | None = None
        self._cli = None

    def _docker_client(self):
        host = getenv_for_connector("docker", "DOCKER_HOST") or _default_socket()
        if host != self._host_seen:
            self._host_seen = host
            self._cli = None
            try:
                import docker  # type: ignore[import-not-found]

                if host.startswith(("unix://", "tcp://", "npipe://")):
                    self._cli = docker.DockerClient(base_url=host, timeout=10)
                else:
                    self._cli = docker.from_env(timeout=10)
                self._cli.ping()
            except Exception:
                self._cli = None
        return self._cli

    @property
    def live(self) -> bool:
        return self._docker_client() is not None

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec(
                name="list_containers",
                description="List containers (running by default)",
                capability=_READ,
                args_schema={"all": {"type": "boolean", "required": False, "default": False}},
            ),
            ActionSpec(
                name="list_images",
                description="List local images",
                capability=_READ,
            ),
            ActionSpec(
                name="inspect_container",
                description="Inspect a container by id or name",
                capability=_READ,
                args_schema={"id": {"type": "string", "required": True}},
            ),
            ActionSpec(
                name="container_logs",
                description="Tail recent logs from a container (last N lines)",
                capability=_READ,
                args_schema={
                    "id": {"type": "string", "required": True},
                    "tail": {"type": "integer", "required": False, "default": 200},
                },
            ),
            ActionSpec(
                name="container_stats",
                description="Sample current CPU/memory/network for a container",
                capability=_READ,
                args_schema={"id": {"type": "string", "required": True}},
            ),
            ActionSpec(
                name="restart_container",
                description="Restart a container (graceful, no force)",
                capability=_WRITE,
                args_schema={
                    "id": {"type": "string", "required": True},
                    "timeout": {"type": "integer", "required": False, "default": 10},
                },
            ),
        ]

    # ── execute ────────────────────────────────────────────────────────────
    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        if action == "list_containers":
            return await self._list_containers(bool(args.get("all", False)))

        if action == "list_images":
            return await self._list_images()

        if action == "inspect_container":
            cid = _require(args, "id")
            return await self._inspect_container(cid)

        if action == "container_logs":
            cid = _require(args, "id")
            tail = max(1, min(int(args.get("tail", 200)), 5000))
            return await self._container_logs(cid, tail)

        if action == "container_stats":
            cid = _require(args, "id")
            return await self._container_stats(cid)

        if action == "restart_container":
            cid = _require(args, "id")
            timeout = max(1, min(int(args.get("timeout", 10)), 120))
            return await self._restart_container(cid, timeout)

        # Block by default — never silently route an unknown verb.
        return {"connector": self.name, "action": action, "args": args, "blocked": True}

    # ── live wrappers ──────────────────────────────────────────────────────
    async def _list_containers(self, show_all: bool) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_containers(show_all)}
        try:
            cs = await asyncio.to_thread(self._docker_client().containers.list, all=show_all)  # type: ignore[union-attr]
            return {
                "live": True,
                "containers": [
                    {
                        "id": c.short_id,
                        "name": c.name,
                        "image": _img_name(c),
                        "status": c.status,
                        "ports": list((c.attrs.get("NetworkSettings") or {}).get("Ports", {}).keys()),
                    }
                    for c in cs
                ],
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_containers(show_all)}

    async def _list_images(self) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_images()}
        try:
            imgs = await asyncio.to_thread(self._docker_client().images.list)  # type: ignore[union-attr]
            return {
                "live": True,
                "images": [
                    {
                        "id": i.short_id,
                        "tags": list(i.tags or []),
                        "size_mb": round((i.attrs.get("Size") or 0) / (1024 * 1024), 1),
                    }
                    for i in imgs
                ],
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_images()}

    async def _inspect_container(self, cid: str) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_inspect(cid)}
        try:
            c = await asyncio.to_thread(self._docker_client().containers.get, cid)  # type: ignore[union-attr]
            state = c.attrs.get("State") or {}
            return {
                "live": True,
                "id": c.short_id,
                "name": c.name,
                "image": _img_name(c),
                "status": c.status,
                "started_at": state.get("StartedAt"),
                "restart_count": (c.attrs.get("RestartCount") or 0),
                "command": c.attrs.get("Config", {}).get("Cmd"),
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_inspect(cid)}

    async def _container_logs(self, cid: str, tail: int) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_logs(cid, tail)}
        try:
            c = await asyncio.to_thread(self._docker_client().containers.get, cid)  # type: ignore[union-attr]
            raw = await asyncio.to_thread(c.logs, tail=tail, stdout=True, stderr=True)
            text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            return {"live": True, "id": cid, "tail": tail, "log": text}
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_logs(cid, tail)}

    async def _container_stats(self, cid: str) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_stats(cid)}
        try:
            c = await asyncio.to_thread(self._docker_client().containers.get, cid)  # type: ignore[union-attr]
            s = await asyncio.to_thread(c.stats, stream=False)
            cpu = (s.get("cpu_stats") or {}).get("cpu_usage", {}).get("total_usage", 0)
            mem = (s.get("memory_stats") or {}).get("usage", 0)
            mem_mb = round(mem / (1024 * 1024), 1) if mem else 0
            return {"live": True, "id": cid, "cpu_total": cpu, "memory_mb": mem_mb}
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_stats(cid)}

    async def _restart_container(self, cid: str, timeout: int) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, "ok": True, "id": cid, "timeout": timeout}
        try:
            c = await asyncio.to_thread(self._docker_client().containers.get, cid)  # type: ignore[union-attr]
            await asyncio.to_thread(c.restart, timeout=timeout)
            return {"live": True, "ok": True, "id": cid, "timeout": timeout}
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), "id": cid}


# ── helpers ────────────────────────────────────────────────────────────────
def _default_socket() -> str:
    if os.name == "nt":
        return "npipe:////./pipe/docker_engine"
    return "unix:///var/run/docker.sock"


def _require(args: dict, key: str) -> Any:
    if key not in args or args[key] in (None, ""):
        raise ValueError(f"missing required arg: {key}")
    return args[key]


def _img_name(c: Any) -> str:
    try:
        tags = c.image.tags
        return tags[0] if tags else (c.image.short_id or "unknown")
    except Exception:
        return "unknown"


def _mock_containers(show_all: bool) -> dict[str, Any]:
    base = [
        {"id": "9f2c1ab3", "name": "payments-svc",  "image": "hap/payments:1.4.2", "status": "running", "ports": ["8080/tcp"]},
        {"id": "5ee21fa9", "name": "orders-api",    "image": "hap/orders:0.9.7",   "status": "running", "ports": ["8081/tcp"]},
    ]
    if show_all:
        base.append({"id": "12abcdef", "name": "memory-migrate", "image": "hap/migrator:latest", "status": "exited", "ports": []})
    return {"containers": base}


def _mock_images() -> dict[str, Any]:
    return {
        "images": [
            {"id": "abc123de", "tags": ["hap/payments:1.4.2"], "size_mb": 188.4},
            {"id": "def456ab", "tags": ["hap/orders:0.9.7"],   "size_mb": 142.0},
            {"id": "fa11ba53", "tags": ["postgres:16"],         "size_mb": 421.7},
        ]
    }


def _mock_inspect(cid: str) -> dict[str, Any]:
    return {
        "id": cid,
        "name": "payments-svc",
        "image": "hap/payments:1.4.2",
        "status": "running",
        "started_at": "2026-05-10T22:12:00Z",
        "restart_count": 1,
        "command": ["uvicorn", "app.main:app"],
    }


def _mock_logs(cid: str, tail: int) -> dict[str, Any]:
    return {
        "id": cid,
        "tail": tail,
        "log": (
            "INFO Started server process [1]\n"
            "INFO Application startup complete.\n"
            "INFO 200 OK GET /healthz\n"
            "WARN slow query 412ms\n"
        ),
    }


def _mock_stats(cid: str) -> dict[str, Any]:
    return {"id": cid, "cpu_total": 1_234_567, "memory_mb": 217.4}
