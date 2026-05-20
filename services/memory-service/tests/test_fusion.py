"""Reciprocal Rank Fusion combiner."""

from __future__ import annotations

import pytest

from app.fusion import merge_unique, reciprocal_rank_fusion


def _ranking(*ids):
    return [{"id": i, "content": f"doc-{i}"} for i in ids]


def test_empty_inputs_return_empty():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_top_of_both_lists_wins():
    dense = _ranking("a", "b", "c")
    sparse = _ranking("a", "x", "y")
    out = reciprocal_rank_fusion([dense, sparse])
    assert out[0]["id"] == "a"
    # 'a' must score higher than any single-list winner
    a_score = out[0]["score"]
    other_scores = [r["score"] for r in out if r["id"] != "a"]
    assert all(a_score > s for s in other_scores)


def test_all_returned_with_no_top_k():
    dense = _ranking("a", "b", "c")
    sparse = _ranking("d", "e", "f")
    out = reciprocal_rank_fusion([dense, sparse])
    assert {r["id"] for r in out} == {"a", "b", "c", "d", "e", "f"}


def test_top_k_caps_results():
    out = reciprocal_rank_fusion(
        [_ranking("a", "b", "c"), _ranking("d", "e", "f")], top_k=2
    )
    assert len(out) == 2


def test_weights_bias_toward_higher_weighted_list():
    # 'x' is rank 1 in the (heavily weighted) sparse list; 'a' is rank 1 in
    # the (lightly weighted) dense list. Sparse should win.
    out = reciprocal_rank_fusion(
        [_ranking("a", "b"), _ranking("x", "y")],
        weights=[0.1, 5.0],
    )
    assert out[0]["id"] == "x"


def test_weights_length_validated():
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([_ranking("a"), _ranking("b")], weights=[1.0])


def test_score_is_replaced_with_fused_score():
    dense = [{"id": "a", "content": "x", "score": 99.0}]
    sparse = [{"id": "a", "content": "x", "score": 0.001}]
    out = reciprocal_rank_fusion([dense, sparse])
    # Fused score is the sum of 1/(60+1) twice, which is ~0.0327, not 99.
    assert out[0]["score"] < 1.0
    assert out[0]["fused"] is True


def test_merge_unique_preserves_first_seen_order():
    a = [{"id": 1}, {"id": 2}]
    b = [{"id": 2}, {"id": 3}]
    out = merge_unique(a, b)
    assert [r["id"] for r in out] == [1, 2, 3]
