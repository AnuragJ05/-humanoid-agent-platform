"""Transient classification + backoff loop."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.domain.llm.retry import is_transient, with_backoff


def _http_status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.com/")
    response = httpx.Response(code, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


def test_timeouts_are_transient():
    assert is_transient(asyncio.TimeoutError()) is True
    assert is_transient(httpx.TimeoutException("t")) is True
    assert is_transient(httpx.ConnectError("net down")) is True


def test_429_and_5xx_are_transient():
    assert is_transient(_http_status_error(429)) is True
    assert is_transient(_http_status_error(503)) is True
    assert is_transient(_http_status_error(500)) is True


def test_400_and_401_are_permanent():
    assert is_transient(_http_status_error(400)) is False
    assert is_transient(_http_status_error(401)) is False
    assert is_transient(_http_status_error(403)) is False


def test_text_hints_are_transient():
    assert is_transient(RuntimeError("Service overloaded")) is True
    assert is_transient(RuntimeError("rate_limited; please retry")) is True
    assert is_transient(RuntimeError("upstream returned 504 Gateway Timeout")) is True


def test_arbitrary_runtime_errors_are_permanent():
    assert is_transient(ValueError("bad arg")) is False
    assert is_transient(RuntimeError("schema mismatch")) is False


@pytest.mark.asyncio
async def test_with_backoff_retries_then_succeeds(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    monkeypatch.setattr("app.domain.llm.retry.asyncio.sleep", fake_sleep)
    calls = {"n": 0}

    async def op() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise asyncio.TimeoutError()
        return "ok"

    out = await with_backoff(op, max_retries=3, base_delay=0.1)
    assert out == "ok"
    assert calls["n"] == 3
    assert len(sleeps) == 2


@pytest.mark.asyncio
async def test_with_backoff_gives_up_after_max_retries(monkeypatch):
    async def fake_sleep(_d: float) -> None:
        return None

    monkeypatch.setattr("app.domain.llm.retry.asyncio.sleep", fake_sleep)

    calls = {"n": 0}

    async def op() -> str:
        calls["n"] += 1
        raise asyncio.TimeoutError()

    with pytest.raises(asyncio.TimeoutError):
        await with_backoff(op, max_retries=2, base_delay=0.1)
    assert calls["n"] == 3  # 1 try + 2 retries


@pytest.mark.asyncio
async def test_with_backoff_does_not_retry_permanent():
    calls = {"n": 0}

    async def op() -> str:
        calls["n"] += 1
        raise ValueError("bad arg")

    with pytest.raises(ValueError):
        await with_backoff(op, max_retries=5)
    assert calls["n"] == 1
