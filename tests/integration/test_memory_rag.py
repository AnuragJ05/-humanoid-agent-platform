"""Memory service: ingest a document, search hybrid + dense."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


_DOC = """\
The HAP platform routes every agent step through a risk classifier that
scores a capability + args tuple on a 0..100 scale. Anything above 70 is
treated as irreversible and forces two-person approval in production.

Memory is tiered into episodic, semantic, task, and conversation kinds.
Retrieval combines pgvector cosine similarity with Postgres full-text
search and re-ranks the top candidates with a cross-encoder.
"""


@pytest.mark.asyncio
async def test_info_reports_embedder(admin: APIClient):
    out = await admin.get("/api/memory/info")
    assert "embedder" in out
    assert "reranker" in out


@pytest.mark.asyncio
@pytest.mark.slow
async def test_ingest_then_search_returns_hits(admin: APIClient, unique_id: str):
    src = f"itest/{unique_id}"
    ingested = await admin.post(
        "/api/memory/ingest",
        json_body={
            "kind": "semantic",
            "content": _DOC,
            "source": src,
        },
    )
    assert ingested["ok"] is True
    assert ingested["chunks"] >= 1

    # Dense search.
    dense = await admin.post(
        "/api/memory/search",
        json_body={"query": "risk classifier irreversible", "mode": "dense", "top_k": 3},
    )
    assert any("risk classifier" in (r["content"] or "").lower() for r in dense["results"])

    # Hybrid search.
    hybrid = await admin.post(
        "/api/memory/search",
        json_body={"query": "tiered memory pgvector", "mode": "hybrid", "top_k": 3},
    )
    assert hybrid["mode"] == "hybrid"
    assert len(hybrid["results"]) >= 1


@pytest.mark.asyncio
async def test_stats_exposes_counts(admin: APIClient):
    stats = await admin.get("/api/memory/stats")
    assert "total" in stats
    assert "by_kind" in stats
