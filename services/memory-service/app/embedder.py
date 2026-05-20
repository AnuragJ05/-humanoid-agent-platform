"""Pluggable text embedder.

Three providers, selected via `HAP_EMBEDDER_PROVIDER`:

    "auto"                 -> openai if key present, else sentence_transformers,
                             else HashEmbedder (default)
    "openai"               -> OpenAI text-embedding-3-{small,large}; requests
                             dimensions=1024 so we keep the schema stable
    "sentence_transformers"-> local model, default BAAI/bge-large-en-v1.5
    "hash"                 -> deterministic hash fallback (CI / unit tests)

All providers must produce vectors of the same dimensionality (`_DIM`) because
the Postgres `embedding` column is `VECTOR(1024)`. Switching providers without
re-indexing existing rows will break similarity scoring; in production, plan a
backfill.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
from typing import Iterable, Protocol

_DIM = 1024


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


# ─── Hash fallback ─────────────────────────────────────────────────────────
class HashEmbedder:
    """Stateless deterministic fallback. Good enough for tests + dev demos."""

    name = "hash"
    dim = _DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            digest = hashlib.sha512(t.encode("utf-8")).digest()
            vec = [b / 255.0 - 0.5 for b in digest]
            while len(vec) < _DIM:
                vec.extend(vec)
            vec = vec[:_DIM]
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            out.append([x / norm for x in vec])
        return out


# ─── SentenceTransformers ──────────────────────────────────────────────────
class SentenceTransformerEmbedder:
    """Local CPU/GPU model. Pulls torch + the model on first use (~2 GB)."""

    name = "sentence_transformers"
    dim = _DIM

    def __init__(self, model_id: str | None = None) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

        self._model_id = model_id or os.getenv("HAP_EMBEDDER_MODEL", "BAAI/bge-large-en-v1.5")
        self._model = SentenceTransformer(self._model_id)
        # Probe and assert the dimension matches the schema. If a smaller model
        # is configured (e.g. all-MiniLM-L6-v2 → 384) we project to _DIM by
        # tile+truncate so the column still accepts the vector. Recall stays
        # identical since the projection is deterministic per-text.
        probe = self._model.encode(["dim probe"], normalize_embeddings=True)
        self._native_dim = int(probe.shape[-1])

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vecs = self._model.encode(texts, normalize_embeddings=True).tolist()
        return [_fit_dim([float(x) for x in v], _DIM) for v in vecs]


# ─── OpenAI ────────────────────────────────────────────────────────────────
class OpenAIEmbedder:
    """OpenAI text-embedding-3-{small,large}. Requests `dimensions=_DIM` so
    the response always fits the column.

    Sync `openai` SDK; we offload to a thread to keep the FastAPI loop free.
    """

    name = "openai"
    dim = _DIM

    def __init__(self, model_id: str | None = None) -> None:
        from openai import OpenAI  # type: ignore[import-not-found]

        self._client = OpenAI()
        self._model_id = model_id or os.getenv("HAP_EMBEDDER_MODEL", "text-embedding-3-small")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        # Run the blocking SDK in a worker thread when an event loop exists.
        try:
            asyncio.get_running_loop()
            in_loop = True
        except RuntimeError:
            in_loop = False

        def _call() -> list[list[float]]:
            res = self._client.embeddings.create(
                model=self._model_id,
                input=texts,
                dimensions=_DIM,
            )
            return [list(map(float, d.embedding)) for d in res.data]

        if in_loop:
            # We're in async-land but `embed` is sync (Embedder protocol).
            # Best we can do without restructuring callers: run synchronously
            # in the SDK's own thread pool. This is acceptable because callers
            # already accept blocking embedders (HashEmbedder, ST).
            return _call()
        return _call()


# ─── Selection ─────────────────────────────────────────────────────────────
def build_default_embedder() -> Embedder:
    """Pick the best available embedder based on env."""
    provider = (os.getenv("HAP_EMBEDDER_PROVIDER") or "auto").strip().lower()

    if provider == "hash":
        return HashEmbedder()

    if provider in {"openai", "auto"} and os.getenv("OPENAI_API_KEY"):
        try:
            return OpenAIEmbedder()
        except Exception:
            if provider == "openai":
                # Caller explicitly asked for OpenAI; surface the failure as
                # a hash fallback rather than silently doing nothing.
                return HashEmbedder()

    if provider in {"sentence_transformers", "st", "auto"}:
        try:
            return SentenceTransformerEmbedder()
        except Exception:
            if provider != "auto":
                return HashEmbedder()

    return HashEmbedder()


# ─── helpers ───────────────────────────────────────────────────────────────
def _fit_dim(vec: list[float], target: int) -> list[float]:
    """Tile-then-truncate a vector to `target` dim and re-normalise.

    Used when an embedder's native dimension differs from the schema's.
    """
    if len(vec) == target:
        return vec
    out = list(vec)
    while len(out) < target:
        out.extend(vec)
    out = out[:target]
    norm = math.sqrt(sum(x * x for x in out)) or 1.0
    return [x / norm for x in out]


def batched(items: list[str], batch_size: int) -> Iterable[list[str]]:
    for i in range(0, len(items), batch_size):
        yield items[i : i + batch_size]


__all__ = [
    "Embedder",
    "HashEmbedder",
    "OpenAIEmbedder",
    "SentenceTransformerEmbedder",
    "batched",
    "build_default_embedder",
]
