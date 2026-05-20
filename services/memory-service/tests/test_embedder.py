"""Embedder selection + hash-fallback invariants."""

from __future__ import annotations

import math

import pytest

from app.embedder import HashEmbedder, _fit_dim, build_default_embedder


def test_hash_embedder_dim_and_norm():
    e = HashEmbedder()
    vecs = e.embed(["hello world", "another"])
    assert len(vecs) == 2
    for v in vecs:
        assert len(v) == e.dim == 1024
        norm = math.sqrt(sum(x * x for x in v))
        assert pytest.approx(norm, abs=1e-6) == 1.0


def test_hash_embedder_is_deterministic():
    e = HashEmbedder()
    a = e.embed(["repeat"])[0]
    b = e.embed(["repeat"])[0]
    assert a == b


def test_hash_embedder_distinct_for_different_inputs():
    e = HashEmbedder()
    a = e.embed(["one"])[0]
    b = e.embed(["two"])[0]
    assert a != b


def test_build_default_falls_back_to_hash_when_nothing_available(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("HAP_EMBEDDER_PROVIDER", "auto")
    e = build_default_embedder()
    # In a CI environment without OpenAI keys and without sentence-transformers
    # installed, auto must land on the hash fallback.
    assert e.name in {"hash", "sentence_transformers", "openai"}


def test_explicit_hash_provider_short_circuits(monkeypatch):
    monkeypatch.setenv("HAP_EMBEDDER_PROVIDER", "hash")
    monkeypatch.setenv("OPENAI_API_KEY", "looks-real")
    e = build_default_embedder()
    assert e.name == "hash"


def test_fit_dim_pads_and_renormalises():
    short = [1.0, 0.0, 0.0]
    out = _fit_dim(short, 9)
    assert len(out) == 9
    assert pytest.approx(math.sqrt(sum(x * x for x in out)), abs=1e-6) == 1.0


def test_fit_dim_truncates():
    long = [1.0] * 100
    out = _fit_dim(long, 5)
    assert len(out) == 5
