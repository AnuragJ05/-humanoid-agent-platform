"""Reciprocal Rank Fusion for hybrid retrieval.

Given multiple ranked lists (e.g. dense vector hits + sparse BM25 hits), RRF
produces a single re-ranked list:

    score(d) = sum_i 1 / (k + rank_i(d))

with `k = 60` per the original Cormack et al. paper. The fused score has no
absolute meaning but the ordering is robust.

We extend it with per-list weights so callers can bias toward a particular
retriever (e.g. weight dense > sparse on natural-language queries).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

DEFAULT_K = 60.0


def reciprocal_rank_fusion(
    rankings: list[list[dict[str, Any]]],
    *,
    weights: list[float] | None = None,
    k: float = DEFAULT_K,
    id_key: str = "id",
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """Fuse multiple ranked lists into one.

    `rankings` is a list of lists of dicts. Each dict must contain `id_key`.
    Items are merged by id; the first occurrence wins for fields other than
    `score` (which is replaced by the fused RRF score).
    """
    if not rankings:
        return []
    weights = weights or [1.0] * len(rankings)
    if len(weights) != len(rankings):
        raise ValueError("weights length must equal rankings length")

    fused_score: dict[Any, float] = {}
    canonical: dict[Any, dict[str, Any]] = {}

    for lst, w in zip(rankings, weights):
        for rank, item in enumerate(lst, start=1):
            rid = item.get(id_key)
            if rid is None:
                continue
            fused_score[rid] = fused_score.get(rid, 0.0) + w * (1.0 / (k + rank))
            if rid not in canonical:
                canonical[rid] = dict(item)

    out: list[dict[str, Any]] = []
    for rid, score in sorted(fused_score.items(), key=lambda kv: kv[1], reverse=True):
        merged = dict(canonical[rid])
        merged["score"] = score
        merged["fused"] = True
        out.append(merged)

    if top_k is not None:
        out = out[: max(0, top_k)]
    return out


def merge_unique(
    *rankings: Iterable[dict[str, Any]],
    id_key: str = "id",
) -> list[dict[str, Any]]:
    """Concatenate rankings dropping duplicates while preserving first-seen order."""
    seen: set[Any] = set()
    out: list[dict[str, Any]] = []
    for lst in rankings:
        for item in lst:
            rid = item.get(id_key)
            if rid in seen:
                continue
            seen.add(rid)
            out.append(item)
    return out


__all__ = ["reciprocal_rank_fusion", "merge_unique", "DEFAULT_K"]
