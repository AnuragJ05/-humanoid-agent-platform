"""Capability handler registry — exact + family-wildcard lookup."""

from __future__ import annotations

import pytest

from app.handlers.base import HandlerContext, HandlerResult, Registry


class _Stub:
    capability = "execution:k8s.apply"
    aliases = ("execution:k8s.write",)
    requires_ticket = True

    async def run(self, args, ctx):
        return HandlerResult(ok=True, detail="stub")


class _Read:
    capability = "execution:git.read"
    requires_ticket = False

    async def run(self, args, ctx):
        return HandlerResult(ok=True, detail="read")


@pytest.fixture
def reg() -> Registry:
    r = Registry()
    r.register(_Stub())
    r.register(_Read())
    return r


def test_exact_match(reg):
    h = reg.get("execution:k8s.apply")
    assert isinstance(h, _Stub)


def test_alias_lookup(reg):
    h = reg.get("execution:k8s.write")
    assert isinstance(h, _Stub)


def test_family_wildcard_falls_back_to_base(reg):
    h = reg.matches("execution:k8s.apply:prod")
    assert isinstance(h, _Stub)


def test_unknown_capability_returns_none(reg):
    assert reg.matches("execution:nope.action") is None


def test_register_without_capability_raises():
    r = Registry()

    class _Bad:
        capability = ""
        requires_ticket = False
        async def run(self, args, ctx):
            return HandlerResult(ok=True)

    with pytest.raises(ValueError):
        r.register(_Bad())


def test_all_returns_unique_handlers(reg):
    handlers = list(reg.all())
    # Two handlers registered (Stub registered twice via alias should still
    # appear once thanks to id()-based dedupe).
    assert len(handlers) == 2


def test_capabilities_lists_keys(reg):
    caps = reg.capabilities()
    assert "execution:k8s.apply" in caps
    assert "execution:k8s.write" in caps
    assert "execution:git.read" in caps
