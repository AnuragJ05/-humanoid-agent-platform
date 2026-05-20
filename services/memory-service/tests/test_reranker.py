"""Keyword + Noop reranker behavior."""

from __future__ import annotations

from app.reranker import KeywordReranker, NoopReranker, build_default_reranker


DOCS = [
    {"id": "1", "content": "Pgvector cosine similarity over normalised embeddings.", "score": 0.4},
    {"id": "2", "content": "OPA rego policies enforce two-person rules in production.", "score": 0.5},
    {"id": "3", "content": "BGE reranker re-orders pgvector candidates for relevance.", "score": 0.3},
]


def test_noop_passes_through_and_caps():
    r = NoopReranker()
    out = r.rerank("anything", DOCS, top_k=2)
    assert len(out) == 2
    # Order preserved.
    assert [d["id"] for d in out] == ["1", "2"]


def test_keyword_picks_lexically_closest_doc():
    r = KeywordReranker()
    out = r.rerank("pgvector reranker BGE", DOCS, top_k=3)
    # Doc 3 mentions pgvector, BGE, AND reranker.
    assert out[0]["id"] == "3"


def test_keyword_handles_empty_query():
    r = KeywordReranker()
    out = r.rerank("", DOCS, top_k=2)
    assert len(out) == 2


def test_keyword_assigns_zero_score_when_no_overlap():
    r = KeywordReranker()
    out = r.rerank("vampire weather", DOCS, top_k=3)
    assert all(d.get("rerank_score", 0.0) == 0.0 or d.get("score") == 0.0 for d in out)


def test_default_reranker_falls_back_to_keyword(monkeypatch):
    """Without sentence-transformers installed, auto must end up at keyword,
    not crash."""
    monkeypatch.delenv("HAP_RERANKER_PROVIDER", raising=False)
    r = build_default_reranker()
    # Either the local env has CrossEncoder available (cross_encoder) or it
    # doesn't (keyword). Both are acceptable; what matters is the call path
    # never raises and we get a usable reranker.
    assert r.name in {"cross_encoder", "keyword"}
    out = r.rerank("pgvector", DOCS, top_k=1)
    assert len(out) == 1


def test_explicit_none_returns_noop(monkeypatch):
    monkeypatch.setenv("HAP_RERANKER_PROVIDER", "none")
    r = build_default_reranker()
    assert r.name == "none"
