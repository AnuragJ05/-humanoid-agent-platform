"""Jenkins connector — uses python-jenkins if creds set, else realistic mock.

Live mode requires:
    JENKINS_URL    e.g. https://jenkins.example.com
    JENKINS_USER   build user
    JENKINS_TOKEN  API token (do NOT use a real password)

Triggering builds and fetching logs are write-classified actions because they
consume executor capacity and may have side effects (deploys, notifications).
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx


_READ = "connector:jenkins.read"
_WRITE = "connector:jenkins.write"


class JenkinsConnector:
    name = "jenkins"
    capabilities = (_READ, _WRITE)

    def __init__(self) -> None:
        self._sig: tuple[str | None, str | None, str | None] | None = None
        self._cli = None

    def _jenkins(self):
        url = getenv_for_connector("jenkins", "JENKINS_URL")
        user = getenv_for_connector("jenkins", "JENKINS_USER")
        token = getenv_for_connector("jenkins", "JENKINS_TOKEN")
        sig = (url, user, token)
        if sig != self._sig:
            self._sig = sig
            self._cli = None
            if url and user and token:
                try:
                    import jenkins  # type: ignore[import-not-found]

                    self._cli = jenkins.Jenkins(url, username=user, password=token, timeout=15)
                except Exception:
                    self._cli = None
        return self._cli

    @property
    def live(self) -> bool:
        return self._jenkins() is not None

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec(
                name="list_jobs",
                description="List all jobs visible to the bot user",
                capability=_READ,
                args_schema={"folder": {"type": "string", "required": False}},
            ),
            ActionSpec(
                name="get_job",
                description="Fetch a job's metadata and last build summary",
                capability=_READ,
                args_schema={"job": {"type": "string", "required": True}},
            ),
            ActionSpec(
                name="trigger_build",
                description="Trigger a parameterised build",
                capability=_WRITE,
                args_schema={
                    "job": {"type": "string", "required": True},
                    "parameters": {"type": "object", "required": False},
                },
            ),
            ActionSpec(
                name="get_build_status",
                description="Get build result + duration + URL",
                capability=_READ,
                args_schema={
                    "job": {"type": "string", "required": True},
                    "build_number": {"type": "integer", "required": True},
                },
            ),
            ActionSpec(
                name="get_build_log",
                description="Tail the console output (last 8 KB by default)",
                capability=_READ,
                args_schema={
                    "job": {"type": "string", "required": True},
                    "build_number": {"type": "integer", "required": True},
                    "tail_kb": {"type": "integer", "required": False, "default": 8},
                },
            ),
        ]

    # ── execute ────────────────────────────────────────────────────────────
    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        if action == "list_jobs":
            return await self._list_jobs(args.get("folder"))

        if action == "get_job":
            job = _require(args, "job")
            return await self._get_job(job)

        if action == "trigger_build":
            job = _require(args, "job")
            params = args.get("parameters") or {}
            return await self._trigger_build(job, params)

        if action == "get_build_status":
            job = _require(args, "job")
            n = int(_require(args, "build_number"))
            return await self._get_build_status(job, n)

        if action == "get_build_log":
            job = _require(args, "job")
            n = int(_require(args, "build_number"))
            tail_kb = int(args.get("tail_kb", 8))
            return await self._get_build_log(job, n, tail_kb)

        return {"connector": self.name, "action": action, "args": args, "stub": True}

    # ── live calls (offloaded to threads since python-jenkins is sync) ─────
    async def _list_jobs(self, folder: str | None) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_jobs()}
        try:
            jobs = await asyncio.to_thread(self._jenkins().get_jobs, folder_depth=2 if folder else 0)  # type: ignore[union-attr]
            return {
                "live": True,
                "jobs": [
                    {"name": j.get("name"), "url": j.get("url"), "color": j.get("color")}
                    for j in jobs
                ],
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_jobs()}

    async def _get_job(self, job: str) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_job(job)}
        try:
            info = await asyncio.to_thread(self._jenkins().get_job_info, job)  # type: ignore[union-attr]
            last = info.get("lastBuild") or {}
            return {
                "live": True,
                "name": info.get("name"),
                "url": info.get("url"),
                "buildable": info.get("buildable"),
                "in_queue": info.get("inQueue"),
                "last_build": {
                    "number": last.get("number"),
                    "url": last.get("url"),
                },
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_job(job)}

    async def _trigger_build(self, job: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_trigger(job, params)}
        try:
            queue_id = await asyncio.to_thread(
                self._jenkins().build_job, job, parameters=params or None  # type: ignore[union-attr]
            )
            return {
                "live": True,
                "ok": True,
                "job": job,
                "queue_id": queue_id,
                "parameters": params,
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_trigger(job, params)}

    async def _get_build_status(self, job: str, n: int) -> dict[str, Any]:
        if not self.live:
            return {"live": False, "mock": True, **_mock_build(job, n)}
        try:
            info = await asyncio.to_thread(self._jenkins().get_build_info, job, n)  # type: ignore[union-attr]
            return {
                "live": True,
                "job": job,
                "number": info.get("number"),
                "result": info.get("result"),
                "building": info.get("building"),
                "duration_ms": info.get("duration"),
                "estimated_duration_ms": info.get("estimatedDuration"),
                "url": info.get("url"),
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_build(job, n)}

    async def _get_build_log(self, job: str, n: int, tail_kb: int) -> dict[str, Any]:
        tail_kb = max(1, min(tail_kb, 256))
        if not self.live:
            return {"live": False, "mock": True, **_mock_log(job, n, tail_kb)}
        try:
            log = await asyncio.to_thread(self._jenkins().get_build_console_output, job, n)  # type: ignore[union-attr]
            tail = log[-(tail_kb * 1024):] if log else ""
            return {
                "live": True,
                "job": job,
                "number": n,
                "tail_kb": tail_kb,
                "log": tail,
                "truncated": len(log) > len(tail) if log else False,
            }
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock_log(job, n, tail_kb)}


# ── helpers ────────────────────────────────────────────────────────────────
def _require(args: dict, key: str) -> Any:
    if key not in args or args[key] in (None, ""):
        raise ValueError(f"missing required arg: {key}")
    return args[key]


def _mock_jobs() -> dict[str, Any]:
    return {
        "jobs": [
            {"name": "payments-svc-build",  "url": "https://jenkins.mock/payments", "color": "blue"},
            {"name": "orders-api-build",    "url": "https://jenkins.mock/orders",   "color": "yellow"},
            {"name": "infra-terraform-plan","url": "https://jenkins.mock/tf-plan",  "color": "blue"},
        ]
    }


def _mock_job(job: str) -> dict[str, Any]:
    return {
        "name": job,
        "url": f"https://jenkins.mock/{job}",
        "buildable": True,
        "in_queue": False,
        "last_build": {"number": 412, "url": f"https://jenkins.mock/{job}/412"},
    }


def _mock_trigger(job: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "job": job, "queue_id": 99117, "parameters": params}


def _mock_build(job: str, n: int) -> dict[str, Any]:
    return {
        "job": job,
        "number": n,
        "result": "SUCCESS",
        "building": False,
        "duration_ms": 187_344,
        "estimated_duration_ms": 192_000,
        "url": f"https://jenkins.mock/{job}/{n}",
    }


def _mock_log(job: str, n: int, tail_kb: int) -> dict[str, Any]:
    sample = (
        f"[INFO] Building {job} #{n}\n"
        "[INFO] Running tests...\n"
        "[INFO] 412 tests passed in 12.4s\n"
        "[INFO] Publishing artifact docker.io/hap/{0}:sha-deadbeef\n"
        "[INFO] BUILD SUCCESS\n"
    ).format(job)
    return {
        "job": job,
        "number": n,
        "tail_kb": tail_kb,
        "log": sample,
        "truncated": False,
    }
