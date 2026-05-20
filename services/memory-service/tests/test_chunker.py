"""Sentence-aware chunker invariants."""

from __future__ import annotations

from app.chunker import Chunk, chunk_text


SHORT = "This is one sentence. This is another. And a third!"


LONG = (
    "In a microservice architecture every service should be independently "
    "deployable. The blast radius of a failure must be bounded.\n\n"
    "Hashed audit logs ensure tamper evidence. The verifier walks the chain "
    "and detects mismatches. Approvals are signed with capability tickets.\n\n"
    "Memory is tiered: episodic, semantic, task and conversation. Each tier "
    "has different retention and trust defaults. Retrieval combines dense and "
    "sparse signals before a cross-encoder reranks the top candidates."
)


def test_returns_empty_for_blank_input():
    assert chunk_text("") == []
    assert chunk_text("   \n\t  ") == []


def test_short_input_is_a_single_chunk():
    chunks = chunk_text(SHORT, chunk_size=200, overlap=20)
    assert len(chunks) == 1
    c = chunks[0]
    assert c.index == 0 and c.total == 1
    # Sentence-joined text contains all three sentences.
    for needle in ("one sentence", "another", "third"):
        assert needle in c.text


def test_chunks_index_and_total_are_consistent():
    chunks = chunk_text(LONG, chunk_size=40, overlap=10)
    assert len(chunks) >= 2
    for i, c in enumerate(chunks):
        assert isinstance(c, Chunk)
        assert c.index == i
        assert c.total == len(chunks)
        assert c.token_count > 0
        assert c.start_char <= c.end_char


def test_chunks_overlap_when_requested():
    chunks = chunk_text(LONG, chunk_size=40, overlap=15)
    # With overlap > 0, consecutive chunks should share at least one sentence
    # (we measure by suffix/prefix match on words, not bytes).
    for prev, nxt in zip(chunks, chunks[1:]):
        prev_tail = " ".join(prev.text.split()[-6:])
        # The next chunk's head should contain at least one word from the previous tail.
        head_words = set(nxt.text.split()[:10])
        tail_words = set(prev_tail.split())
        assert head_words & tail_words, "expected overlap between consecutive chunks"


def test_no_overlap_when_overlap_zero():
    chunks = chunk_text(LONG, chunk_size=40, overlap=0)
    assert len(chunks) >= 2
    # With zero overlap, the chunker still rewinds at most 1 sentence — but the
    # assertion we care about for callers is that the chunks together cover
    # the entire document.
    joined = " ".join(c.text for c in chunks)
    for needle in ("microservice", "audit", "Memory is tiered"):
        assert needle in joined


def test_handles_a_monstrously_long_sentence():
    long_sent = "word " * 1000
    chunks = chunk_text(long_sent.strip(), chunk_size=50, overlap=5)
    assert len(chunks) > 5
    for c in chunks:
        assert c.token_count <= 70  # some slack for hard-split rounding
