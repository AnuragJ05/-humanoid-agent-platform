"""Cross-encoder + keyword-overlap rerankers.

Selected via `HAP_RERANKER_PROVIDER`:

    "auto"          -> cross_encoder if sentence-transformers installed, else keyword
    "cross_encoder" -> sentence_transformers.CrossEncoder, default BAAI/bge-reranker-base
    "keyword"       -> deterministic Jaccard-style overlap (always available)
    "none"          -> no-op (passes results through untouched)

The reranker is a thin layer over a list of `{id, content, ...}` dicts. It
mutates the `score` field but leaves everything else alone, then re-sorts
descending by the new score and trims to `top_k`.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Sequence
from typing import Any, Protocol


_TOKEN_RE = re.compile(r"\b[\w']+\b")


class Reranker(Protocol):
    name: str

    def rerank(
        self,
        query: str,
        docs: Sequence[dict[str, Any]],
        *,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]: ...


# ─── No-op ─────────────────────────────────────────────────────────────────
class NoopReranker:
    name = "none"

    def rerank(
        self, query: str, docs: Sequence[dict[str, Any]], *, top_k: int | None = None
    ) -> list[dict[str, Any]]:
        out = list(docs)
        if top_k is not None:
            out = out[: max(0, top_k)]
        return out


# ─── Keyword overlap ───────────────────────────────────────────────────────
class KeywordReranker:
    """Deterministic Jaccard + IDF-weighted overlap. Hermetic-test friendly."""

    name = "keyword"

    def rerank(
        self, query: str, docs: Sequence[dict[str, Any]], *, top_k: int | None = None
    ) -> list[dict[str, Any]]:
        q_terms = _tokenise(query)
        if not q_terms:
            return list(docs)[: top_k or len(docs)]

        # Tiny IDF over the candidate set so that frequent words hurt less.
        df: dict[str, int] = {}
        contents = [str(d.get("content") or "") for d in docs]
        for c in contents:
            for term in set(_tokenise(c)):
                df[term] = df.get(term, 0) + 1
        n = max(1, len(contents))

        scored: list[tuple[float, dict[str, Any]]] = []
        for d, c in zip(docs, contents):
            d_terms = _tokenise(c)
            if not d_terms:
                scored.append((0.0, d))
                continue
            overlap = set(q_terms) & set(d_terms)
            if not overlap:
                scored.append((0.0, d))
                continue
            tf_score = sum(d_terms.count(t) for t in overlap) / max(1, len(d_terms))
            idf_score = sum(math.log((n + 1) / (df.get(t, 0) + 0.5)) for t in overlap)
            jaccard = len(overlap) / len(set(q_terms) | set(d_terms))
            blended = 0.5 * jaccard + 0.3 * tf_score + 0.2 * (idf_score / max(1, len(overlap)))
            scored.append((blended, d))

        scored.sort(key=lambda kv: kv[0], reverse=True)
        out: list[dict[str, Any]] = []
        for s, d in scored:
            merged = dict(d)
            merged["rerank_score"] = float(s)
            merged["score"] = float(s)
            out.append(merged)
        if top_k is not None:
            out = out[: max(0, top_k)]
        return out


# ─── Cross-encoder (real model) ────────────────────────────────────────────
class CrossEncoderReranker:
    name = "cross_encoder"

    def __init__(self, model_id: str | None = None) -> None:
        from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]

        self._model_id = model_id or os.getenv("HAP_RERANKER_MODEL", "BAAI/bge-reranker-base")
        self._model = CrossEncoder(self._model_id)

    def rerank(
        self, query: str, docs: Sequence[dict[str, Any]], *, top_k: int | None = None
    ) -> list[dict[str, Any]]:
        if not docs:
            return []
        pairs = [(query, str(d.get("content") or "")) for d in docs]
        scores = [float(s) for s in self._model.predict(pairs)]
        zipped = sorted(zip(scores, docs), key=lambda kv: kv[0], reverse=True)
        out: list[dict[str, Any]] = []
        for s, d in zipped:
            merged = dict(d)
            merged["rerank_score"] = s
            merged["score"] = s
            out.append(merged)
        if top_k is not None:
            out = out[: max(0, top_k)]
        return out


# ─── Selection ─────────────────────────────────────────────────────────────
def build_default_reranker() -> Reranker:
    provider = (os.getenv("HAP_RERANKER_PROVIDER") or "auto").strip().lower()
    if provider == "none":
        return NoopReranker()
    if provider == "keyword":
        return KeywordReranker()
    if provider in {"cross_encoder", "auto"}:
        try:
            return CrossEncoderReranker()
        except Exception:
            if provider == "cross_encoder":
                # Caller asked for it; fall back to keyword instead of silently no-op.
                return KeywordReranker()
    return KeywordReranker()


# ─── helpers ───────────────────────────────────────────────────────────────
def _tokenise(text: str) -> list[str]:
    if not text:
        return []
    return [t.lower() for t in _TOKEN_RE.findall(text)]


__all__ = [
    "CrossEncoderReranker",
    "KeywordReranker",
    "NoopReranker",
    "Reranker",
    "build_default_reranker",
]
