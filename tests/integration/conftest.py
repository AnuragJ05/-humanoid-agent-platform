"""Shared fixtures for the integration suite.

Talks to a running compose stack via the api-gateway only — never reaches a
service directly. The dev-token shortcut (`dev.<user>.<role>`) keeps these
tests hermetic against Keycloak: when `HAP_ENV=dev` (default in the compose
stack) the gateway accepts those bearers and synthesizes a Principal from them.

Skip markers:
    @pytest.mark.requires_vault     — Vault-backed flows
    @pytest.mark.requires_keycloak  — full OIDC dance (not the dev shortcut)
    @pytest.mark.requires_ollama    — local Ollama LLM
    @pytest.mark.requires_redis     — Redis-only flows (caches, denylist persistence)
    @pytest.mark.slow               — multi-second flows (orchestrator end-to-end, etc)

To run only smoke + fast: `pytest tests/integration -m "not slow"`
To run everything: `pytest tests/integration`

Environment knobs:
    HAP_TEST_GATEWAY_URL    default http://localhost:8000
    HAP_TEST_WS_URL         default ws://localhost:8000
    HAP_TEST_DEV_TOKEN      default dev.alice.admin
    HAP_TEST_TIMEOUT        per-call HTTP timeout, seconds (default 10)
    HAP_TEST_WAIT_SECONDS   how long to wait for the stack at session start (default 60)
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest


# ── Configuration ─────────────────────────────────────────────────────────
GATEWAY_URL = os.getenv("HAP_TEST_GATEWAY_URL", "http://localhost:8000").rstrip("/")
WS_URL = os.getenv("HAP_TEST_WS_URL", "ws://localhost:8000").rstrip("/")
ADMIN_TOKEN = os.getenv("HAP_TEST_DEV_TOKEN", "dev.alice.admin")
USER_TOKEN = os.getenv("HAP_TEST_USER_TOKEN", "dev.bob.developer")
READONLY_TOKEN = os.getenv("HAP_TEST_READONLY_TOKEN", "dev.carol.readonly")
TIMEOUT = float(os.getenv("HAP_TEST_TIMEOUT", "10"))
WAIT_SECONDS = float(os.getenv("HAP_TEST_WAIT_SECONDS", "60"))


# Markers registered automatically so `pytest --strict-markers` is happy.
def pytest_configure(config: pytest.Config) -> None:
    for marker, doc in (
        ("requires_vault",    "Vault-backed flows; set VAULT_ADDR + VAULT_TOKEN"),
        ("requires_keycloak", "Full Keycloak OIDC dance; set KEYCLOAK_ISSUER reachable"),
        ("requires_ollama",   "Local Ollama LLM at OLLAMA_BASE_URL"),
        ("requires_redis",    "Redis-only flows (cache TTL, denylist persistence)"),
        ("slow",              "Multi-second integration flow"),
    ):
        config.addinivalue_line("markers", f"{marker}: {doc}")


# ── API client ────────────────────────────────────────────────────────────
@dataclass
class APIClient:
    """Thin wrapper that injects the bearer token + handy assertions."""

    token: str
    base_url: str = GATEWAY_URL
    timeout: float = TIMEOUT
    _client: httpx.AsyncClient = field(default=None, repr=False)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self._client = httpx.AsyncClient(timeout=self.timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any | None = None,
        params: dict[str, Any] | None = None,
        expect: int | tuple[int, ...] | None = 200,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"
        headers = {**self.headers, **(extra_headers or {})}
        r = await self._client.request(method, url, json=json_body, params=params, headers=headers)
        if expect is not None:
            allowed = (expect,) if isinstance(expect, int) else expect
            if r.status_code not in allowed:
                raise AssertionError(
                    f"{method} {path} expected {allowed}, got {r.status_code}: {r.text[:300]}"
                )
        return r

    async def get(self, path: str, **kw: Any) -> Any:
        r = await self.request("GET", path, **kw)
        return _maybe_json(r)

    async def post(self, path: str, json_body: Any | None = None, **kw: Any) -> Any:
        r = await self.request("POST", path, json_body=json_body, **kw)
        return _maybe_json(r)

    async def put(self, path: str, json_body: Any | None = None, **kw: Any) -> Any:
        r = await self.request("PUT", path, json_body=json_body, **kw)
        return _maybe_json(r)

    async def delete(self, path: str, **kw: Any) -> Any:
        r = await self.request("DELETE", path, **kw)
        return _maybe_json(r)


def _maybe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return r.text


# ── Realtime WS subscriber ────────────────────────────────────────────────
@asynccontextmanager
async def realtime_events(token: str = ADMIN_TOKEN) -> AsyncIterator["RealtimeTape"]:
    """Open the gateway's /api/realtime/ws and capture every event for assertions."""
    import websockets  # type: ignore[import-not-found]

    ws_url = f"{WS_URL}/api/realtime/ws"
    tape = RealtimeTape()
    async with websockets.connect(ws_url, max_size=2 ** 22, open_timeout=10) as ws:
        await ws.send(json.dumps({"type": "auth", "token": token}))
        # Drain the `ready` frame so caller's wait_for() doesn't trip on it.
        first = await asyncio.wait_for(ws.recv(), timeout=5)
        try:
            tape.events.append(json.loads(first))
        except Exception:
            pass

        async def _pump() -> None:
            try:
                async for raw in ws:
                    try:
                        tape.events.append(json.loads(raw))
                    except Exception:
                        continue
            except Exception:
                return

        pump_task = asyncio.create_task(_pump())
        try:
            yield tape
        finally:
            pump_task.cancel()
            try:
                await pump_task
            except (asyncio.CancelledError, BaseException):
                pass


@dataclass
class RealtimeTape:
    events: list[dict] = field(default_factory=list)

    async def wait_for(
        self,
        predicate,
        *,
        timeout: float = 30.0,
        poll_interval: float = 0.1,
    ) -> dict:
        """Block until an event satisfying `predicate` arrives. Returns it."""
        deadline = time.monotonic() + timeout
        i = 0
        while time.monotonic() < deadline:
            while i < len(self.events):
                e = self.events[i]
                i += 1
                if predicate(e):
                    return e
            await asyncio.sleep(poll_interval)
        raise AssertionError(
            f"timeout after {timeout}s waiting for predicate; saw {len(self.events)} events"
        )

    def of_type(self, t: str) -> list[dict]:
        return [e for e in self.events if e.get("type") == t]


# ── Service-up gate ───────────────────────────────────────────────────────
async def _wait_for_gateway(timeout: float) -> None:
    """Block until the gateway answers `/healthz` (or any 200) on `/`."""
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=2.0) as c:
        while time.monotonic() < deadline:
            try:
                r = await c.get(f"{GATEWAY_URL}/healthz")
                if r.status_code < 500:
                    return
            except Exception as exc:
                last_err = exc
            await asyncio.sleep(0.5)
    raise pytest.skip.Exception(  # type: ignore[attr-defined]
        f"gateway not reachable at {GATEWAY_URL} after {timeout}s ({last_err}). "
        "Run `make up` first or set HAP_TEST_GATEWAY_URL."
    )


# ── Fixtures ─────────────────────────────────────────────────────────────
@pytest.fixture(scope="session")
def event_loop():
    """Session-wide event loop so the gateway-up gate can be session-scoped."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session", autouse=True)
def _wait_for_stack(event_loop):
    """Block once per session for the stack to come up. Skips otherwise."""
    try:
        event_loop.run_until_complete(_wait_for_gateway(WAIT_SECONDS))
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"compose stack not available: {exc}", allow_module_level=True)


@pytest.fixture
async def admin() -> AsyncIterator[APIClient]:
    c = APIClient(token=ADMIN_TOKEN)
    try:
        yield c
    finally:
        await c.aclose()


@pytest.fixture
async def developer() -> AsyncIterator[APIClient]:
    c = APIClient(token=USER_TOKEN)
    try:
        yield c
    finally:
        await c.aclose()


@pytest.fixture
async def readonly() -> AsyncIterator[APIClient]:
    c = APIClient(token=READONLY_TOKEN)
    try:
        yield c
    finally:
        await c.aclose()


@pytest.fixture
def unique_id() -> str:
    """Per-test unique slug for tenants/users so reruns don't clash."""
    return uuid.uuid4().hex[:10]


__all__ = [
    "ADMIN_TOKEN",
    "APIClient",
    "GATEWAY_URL",
    "RealtimeTape",
    "USER_TOKEN",
    "WS_URL",
    "realtime_events",
]
