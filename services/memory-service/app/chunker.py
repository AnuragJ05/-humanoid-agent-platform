"""Sentence-aware text chunker.

Splits a long document into overlapping windows suitable for embedding +
retrieval. Tries to keep sentences intact and uses `tiktoken` for accurate
token counts when available, falling back to a word-count proxy.

Defaults are tuned for `text-embedding-3-small` (8 K context) and BGE
(512 token max). Tweak via env:

    HAP_RAG_CHUNK_SIZE      target tokens per chunk (default 400)
    HAP_RAG_CHUNK_OVERLAP   token overlap between chunks (default 60)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable


# Sentence boundaries. Conservative so we don't break on common abbreviations.
_SENT_BOUNDARY = re.compile(r"(?<=[\.\!\?])\s+(?=[A-Z\(\[\"'])")
# Paragraph boundaries. Two newlines or markdown bullets / headings.
_PARA_BOUNDARY = re.compile(r"\n{2,}")


@dataclass(slots=True)
class Chunk:
    text: str
    index: int
    total: int
    start_char: int
    end_char: int
    token_count: int


def chunk_size_default() -> int:
    try:
        return max(50, int(os.getenv("HAP_RAG_CHUNK_SIZE", "400")))
    except ValueError:
        return 400


def chunk_overlap_default() -> int:
    try:
        return max(0, int(os.getenv("HAP_RAG_CHUNK_OVERLAP", "60")))
    except ValueError:
        return 60


# ─── Token counter ─────────────────────────────────────────────────────────
def _count_tokens(text: str) -> int:
    """Token count via tiktoken if installed, else a word-count proxy."""
    try:
        import tiktoken  # type: ignore[import-not-found]

        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:
        # Rough heuristic: ~0.75 words per token for English prose.
        words = re.findall(r"\S+", text)
        return max(1, int(len(words) / 0.75))


# ─── Public API ────────────────────────────────────────────────────────────
def chunk_text(
    text: str,
    *,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[Chunk]:
    """Chunk `text` into sentence-aligned windows.

    Walks sentences greedily, accumulating until the running token count would
    exceed `chunk_size`. When it does, emits a chunk and rewinds by `overlap`
    tokens so the next chunk shares context with the previous one.
    """
    if not text or not text.strip():
        return []

    size = chunk_size or chunk_size_default()
    over = min(overlap if overlap is not None else chunk_overlap_default(), max(1, size - 1))

    sentences = _split_sentences(text)
    if not sentences:
        return []

    chunks: list[tuple[str, int, int]] = []  # (text, start_char, end_char)
    cur_parts: list[tuple[str, int, int]] = []
    cur_tokens = 0
    overlap_buffer: list[tuple[str, int, int]] = []

    for sent_text, start, end in sentences:
        sent_tokens = _count_tokens(sent_text)

        # If a single sentence is longer than chunk_size, hard-split it.
        if sent_tokens > size:
            if cur_parts:
                chunks.append(_join_parts(cur_parts))
                overlap_buffer = _take_overlap(cur_parts, over)
                cur_parts = list(overlap_buffer)
                cur_tokens = sum(_count_tokens(p[0]) for p in cur_parts)
            for sub_text, sub_start, sub_end in _hard_split(sent_text, start, size):
                chunks.append((sub_text, sub_start, sub_end))
            continue

        if cur_tokens + sent_tokens > size and cur_parts:
            chunks.append(_join_parts(cur_parts))
            overlap_buffer = _take_overlap(cur_parts, over)
            cur_parts = list(overlap_buffer) + [(sent_text, start, end)]
            cur_tokens = sum(_count_tokens(p[0]) for p in cur_parts)
        else:
            cur_parts.append((sent_text, start, end))
            cur_tokens += sent_tokens

    if cur_parts:
        chunks.append(_join_parts(cur_parts))

    total = len(chunks)
    return [
        Chunk(
            text=t,
            index=i,
            total=total,
            start_char=s,
            end_char=e,
            token_count=_count_tokens(t),
        )
        for i, (t, s, e) in enumerate(chunks)
    ]


# ─── Internals ─────────────────────────────────────────────────────────────
def _split_sentences(text: str) -> list[tuple[str, int, int]]:
    """Return (sentence, start_char, end_char) tuples that cover the input."""
    out: list[tuple[str, int, int]] = []
    cursor = 0
    for paragraph_match in _iter_with_offsets(text, _PARA_BOUNDARY):
        para = paragraph_match[0]
        para_start = paragraph_match[1]
        if not para.strip():
            cursor = para_start + len(para)
            continue
        # Split paragraph into sentences.
        offset = para_start
        for sent in _SENT_BOUNDARY.split(para):
            sent = sent.strip("\n")
            if not sent:
                continue
            try:
                local_start = para.index(sent, offset - para_start)
            except ValueError:
                local_start = 0
            start = para_start + local_start
            end = start + len(sent)
            out.append((sent, start, end))
            offset = end
        cursor = para_start + len(para)
    return out


def _iter_with_offsets(text: str, sep_re: re.Pattern[str]) -> Iterable[tuple[str, int]]:
    pos = 0
    for m in sep_re.finditer(text):
        yield text[pos : m.start()], pos
        pos = m.end()
    yield text[pos:], pos


def _join_parts(parts: list[tuple[str, int, int]]) -> tuple[str, int, int]:
    text = " ".join(p[0] for p in parts).strip()
    return text, parts[0][1], parts[-1][2]


def _take_overlap(
    parts: list[tuple[str, int, int]], overlap_tokens: int
) -> list[tuple[str, int, int]]:
    """Return the trailing sentences whose total token count is <= overlap_tokens."""
    if overlap_tokens <= 0 or not parts:
        return []
    out: list[tuple[str, int, int]] = []
    running = 0
    for p in reversed(parts):
        t = _count_tokens(p[0])
        if running + t > overlap_tokens and out:
            break
        out.insert(0, p)
        running += t
    return out


def _hard_split(text: str, start_offset: int, size_tokens: int) -> list[tuple[str, int, int]]:
    """Last-resort splitter for monstrously long sentences.

    Splits on whitespace boundaries to keep approximate token budgets.
    Re-uses `_count_tokens` because that's what `size_tokens` is calibrated to.
    """
    words = re.findall(r"\S+\s*", text)
    out: list[tuple[str, int, int]] = []
    buf: list[str] = []
    buf_tokens = 0
    cur_start = start_offset
    char_pos = start_offset
    for w in words:
        wt = _count_tokens(w)
        if buf and buf_tokens + wt > size_tokens:
            chunk_text_ = "".join(buf).strip()
            out.append((chunk_text_, cur_start, cur_start + len(chunk_text_)))
            cur_start = char_pos
            buf, buf_tokens = [], 0
        buf.append(w)
        buf_tokens += wt
        char_pos += len(w)
    if buf:
        chunk_text_ = "".join(buf).strip()
        out.append((chunk_text_, cur_start, cur_start + len(chunk_text_)))
    return out


__all__ = ["Chunk", "chunk_text", "chunk_size_default", "chunk_overlap_default"]
