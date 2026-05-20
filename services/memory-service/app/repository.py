"""pgvector-backed memory repository with hybrid (dense + sparse) search.

All queries are tenant-scoped. The repo speaks pgvector via text-cast literals
so it works with stock asyncpg drivers without needing the optional pgvector
adapter (we don't want services to depend on it just for the cast).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.fusion import reciprocal_rank_fusion


class MemoryRepository:
    def __init__(self, sessionmaker: async_sessionmaker, *, dim: int) -> None:
        self._sm = sessionmaker
        self._dim = dim

    # ── writes ─────────────────────────────────────────────────────────────
    async def upsert(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        kind: str,
        content: str,
        embedding: list[float],
        metadata: dict[str, Any],
        source: str | None = None,
        trust_score: float = 0.5,
    ) -> uuid.UUID:
        if len(embedding) != self._dim:
            raise ValueError(f"embedding dim mismatch: got {len(embedding)} expected {self._dim}")

        async with self._sm() as session:
            row = await session.execute(
                text(
                    """
                    INSERT INTO hap.memory_items
                        (tenant_id, user_id, kind, content, metadata, source, trust_score, embedding)
                    VALUES
                        (:tenant_id, :user_id, :kind, :content, CAST(:metadata AS JSONB), :source, :trust_score, CAST(:embedding AS vector))
                    RETURNING id
                    """
                ),
                {
                    "tenant_id": str(tenant_id),
                    "user_id": str(user_id) if user_id else None,
                    "kind": kind,
                    "content": content,
                    "metadata": json.dumps(metadata),
                    "source": source,
                    "trust_score": trust_score,
                    "embedding": _vec_literal(embedding),
                },
            )
            new_id = row.scalar_one()
            await session.commit()
            return uuid.UUID(str(new_id))

    async def bulk_upsert(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        kind: str,
        records: list[dict[str, Any]],
    ) -> list[uuid.UUID]:
        """Insert many chunks under a shared (tenant, user, kind) — used by /ingest.

        Each record carries its own `content`, `embedding`, `metadata`, `source`,
        `trust_score`. Runs in a single transaction.
        """
        if not records:
            return []
        for r in records:
            if len(r["embedding"]) != self._dim:
                raise ValueError("embedding dim mismatch in bulk_upsert")

        out: list[uuid.UUID] = []
        async with self._sm() as session:
            for r in records:
                row = await session.execute(
                    text(
                        """
                        INSERT INTO hap.memory_items
                            (tenant_id, user_id, kind, content, metadata, source, trust_score, embedding)
                        VALUES
                            (:tenant_id, :user_id, :kind, :content, CAST(:metadata AS JSONB),
                             :source, :trust_score, CAST(:embedding AS vector))
                        RETURNING id
                        """
                    ),
                    {
                        "tenant_id": str(tenant_id),
                        "user_id": str(user_id) if user_id else None,
                        "kind": kind,
                        "content": r["content"],
                        "metadata": json.dumps(r.get("metadata") or {}),
                        "source": r.get("source"),
                        "trust_score": float(r.get("trust_score", 0.5)),
                        "embedding": _vec_literal(r["embedding"]),
                    },
                )
                out.append(uuid.UUID(str(row.scalar_one())))
            await session.commit()
        return out

    # ── reads / search ─────────────────────────────────────────────────────
    async def search(
        self,
        *,
        tenant_id: uuid.UUID,
        query_embedding: list[float],
        kind: str | None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "tenant_id": str(tenant_id),
            "query": _vec_literal(query_embedding),
            "limit": top_k,
        }
        kind_filter = ""
        if kind:
            kind_filter = "AND kind = :kind"
            params["kind"] = kind

        sql = f"""
            SELECT id, kind, content, metadata, source, trust_score,
                   1 - (embedding <=> CAST(:query AS vector)) AS score
            FROM hap.memory_items
            WHERE tenant_id = :tenant_id
              AND embedding IS NOT NULL
              {kind_filter}
            ORDER BY embedding <=> CAST(:query AS vector)
            LIMIT :limit
        """
        async with self._sm() as session:
            res = await session.execute(text(sql), params)
            rows = res.mappings().all()

        return [_row_to_dict(r) for r in rows]

    async def keyword_search(
        self,
        *,
        tenant_id: uuid.UUID,
        query: str,
        kind: str | None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Postgres full-text search against the generated `content_tsv` column.

        Uses `plainto_tsquery` so callers don't have to escape user input.
        """
        params: dict[str, Any] = {
            "tenant_id": str(tenant_id),
            "q": query,
            "limit": top_k,
        }
        kind_filter = ""
        if kind:
            kind_filter = "AND kind = :kind"
            params["kind"] = kind

        sql = f"""
            SELECT id, kind, content, metadata, source, trust_score,
                   ts_rank_cd(content_tsv, plainto_tsquery('english', :q)) AS score
            FROM hap.memory_items
            WHERE tenant_id = :tenant_id
              AND content_tsv @@ plainto_tsquery('english', :q)
              {kind_filter}
            ORDER BY score DESC
            LIMIT :limit
        """
        async with self._sm() as session:
            res = await session.execute(text(sql), params)
            rows = res.mappings().all()
        return [_row_to_dict(r) for r in rows]

    async def hybrid_search(
        self,
        *,
        tenant_id: uuid.UUID,
        query: str,
        query_embedding: list[float],
        kind: str | None,
        top_k: int = 5,
        candidate_pool: int = 25,
        weights: tuple[float, float] = (1.0, 0.6),
    ) -> list[dict[str, Any]]:
        """Reciprocal-Rank-Fusion over dense (pgvector) and sparse (tsvector)."""
        dense = await self.search(
            tenant_id=tenant_id, query_embedding=query_embedding,
            kind=kind, top_k=candidate_pool,
        )
        try:
            sparse = await self.keyword_search(
                tenant_id=tenant_id, query=query, kind=kind, top_k=candidate_pool,
            )
        except Exception:
            # If the tsvector column doesn't exist yet (older DB), fall back
            # to dense-only so callers aren't broken by a missing migration.
            sparse = []

        fused = reciprocal_rank_fusion(
            [dense, sparse],
            weights=[weights[0], weights[1]],
            top_k=top_k,
        )
        return fused

    async def list_recent(
        self,
        *,
        tenant_id: uuid.UUID,
        kind: str | None = None,
        source: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"tenant_id": str(tenant_id), "limit": limit}
        clauses = ["tenant_id = :tenant_id"]
        if kind:
            clauses.append("kind = :kind")
            params["kind"] = kind
        if source:
            clauses.append("source = :source")
            params["source"] = source
        where = " AND ".join(clauses)
        sql = f"""
            SELECT id, kind, content, metadata, source, trust_score, created_at
            FROM hap.memory_items
            WHERE {where}
            ORDER BY created_at DESC
            LIMIT :limit
        """
        async with self._sm() as session:
            res = await session.execute(text(sql), params)
            rows = res.mappings().all()
        return [
            {
                "id": str(r["id"]),
                "kind": r["kind"],
                "content": r["content"],
                "metadata": r["metadata"],
                "source": r["source"],
                "trust_score": float(r["trust_score"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]

    async def stats(self, *, tenant_id: uuid.UUID) -> dict[str, Any]:
        async with self._sm() as session:
            kinds = (
                await session.execute(
                    text(
                        """
                        SELECT kind, COUNT(*) AS n
                        FROM hap.memory_items
                        WHERE tenant_id = :tenant_id
                        GROUP BY kind
                        """
                    ),
                    {"tenant_id": str(tenant_id)},
                )
            ).mappings().all()
            sources = (
                await session.execute(
                    text(
                        """
                        SELECT coalesce(source, '(none)') AS source, COUNT(*) AS n
                        FROM hap.memory_items
                        WHERE tenant_id = :tenant_id
                        GROUP BY source
                        ORDER BY n DESC
                        LIMIT 10
                        """
                    ),
                    {"tenant_id": str(tenant_id)},
                )
            ).mappings().all()
            total = (
                await session.execute(
                    text("SELECT COUNT(*) FROM hap.memory_items WHERE tenant_id = :tenant_id"),
                    {"tenant_id": str(tenant_id)},
                )
            ).scalar_one()
        return {
            "total": int(total),
            "by_kind": {r["kind"]: int(r["n"]) for r in kinds},
            "top_sources": [{"source": r["source"], "count": int(r["n"])} for r in sources],
        }

    async def forget(self, *, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> int:
        params: dict[str, Any] = {"tenant_id": str(tenant_id)}
        clause = "tenant_id = :tenant_id"
        if user_id:
            clause += " AND user_id = :user_id"
            params["user_id"] = str(user_id)
        async with self._sm() as session:
            r = await session.execute(text(f"DELETE FROM hap.memory_items WHERE {clause}"), params)
            await session.commit()
            return int(r.rowcount or 0)


def _row_to_dict(r: Any) -> dict[str, Any]:
    return {
        "id": str(r["id"]),
        "kind": r["kind"],
        "content": r["content"],
        "metadata": r["metadata"],
        "source": r["source"],
        "trust_score": float(r["trust_score"]),
        "score": float(r["score"]) if r["score"] is not None else 0.0,
    }


def _vec_literal(vec: list[float]) -> str:
    """pgvector accepts text in '[v1,v2,...]' form and casts via CAST(... AS vector)."""
    return "[" + ",".join(f"{x:.7f}" for x in vec) + "]"
