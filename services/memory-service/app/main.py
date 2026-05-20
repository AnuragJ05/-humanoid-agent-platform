"""Memory Service — RAG + episodic/semantic/task/conversation memory on pgvector.

Phase 9 surface:

POST /index
    Single-item indexing. Embeds + stores one record. Used by the orchestrator
    to memorialise tasks.

POST /ingest
    Long-document ingestion. Chunks the input (sentence-aware), batch-embeds
    every chunk, stores them all under a shared `source`. Returns chunk count.

POST /search
    Retrieves top-k items for a natural-language query.
    `mode`:   "dense" (default) | "hybrid" (RRF over pgvector + Postgres FTS)
    `rerank`: false (default) | true (CrossEncoder if available, else keyword)

GET  /items
    Recent items, optionally filtered by kind / source. Powers the UI.

GET  /stats
    Per-kind + per-source counts. Powers the UI.

POST /forget
    GDPR-style purge for the calling user (or whole tenant if admin).

GET  /info
    Embedder + reranker provider info, useful for the dashboard / smoke checks.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from hap_shared.db import IdentityResolver
from hap_shared.db.session import get_engine, get_sessionmaker
from hap_shared.fastapi import create_app, get_principal
from hap_shared.logging import get_logger
from hap_shared.security.principal import Principal

from app.chunker import chunk_overlap_default, chunk_size_default, chunk_text
from app.embedder import batched, build_default_embedder
from app.repository import MemoryRepository
from app.reranker import build_default_reranker

_log = get_logger("hap.memory")

_EMBED_BATCH = 32


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = get_engine()
    sm = get_sessionmaker(engine)
    embedder = build_default_embedder()
    reranker = build_default_reranker()
    app.state.db_engine = engine
    app.state.db_session = sm
    app.state.identity = IdentityResolver(sm)
    app.state.embedder = embedder
    app.state.reranker = reranker
    app.state.repo = MemoryRepository(sm, dim=embedder.dim)
    _log.info(
        "memory.ready",
        embedder=embedder.name,
        embedder_dim=embedder.dim,
        reranker=reranker.name,
    )
    try:
        yield
    finally:
        await engine.dispose()


app = create_app(
    service_name="memory-service",
    version="0.2.0",
    description="Multi-tier memory store backed by pgvector with hybrid retrieval.",
    extra_lifespan=_lifespan,
)


_KIND = Literal["episodic", "semantic", "task", "conversation"]


# ── Schemas ────────────────────────────────────────────────────────────────
class IndexRequest(BaseModel):
    kind: _KIND
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: str | None = None
    trust_score: float = 0.5


class IngestRequest(BaseModel):
    kind: _KIND = "semantic"
    content: str
    source: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    trust_score: float = 0.5
    chunk_size: int | None = None
    chunk_overlap: int | None = None


class SearchRequest(BaseModel):
    query: str
    kind: _KIND | None = None
    top_k: int = 5
    mode: Literal["dense", "hybrid"] = "dense"
    rerank: bool = False
    candidate_pool: int = 25


# ── Routes ─────────────────────────────────────────────────────────────────
@app.get("/info")
async def info(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    embedder = app.state.embedder
    reranker = app.state.reranker
    return {
        "embedder": {"name": embedder.name, "dim": embedder.dim},
        "reranker": {"name": reranker.name},
        "chunker": {
            "default_size": chunk_size_default(),
            "default_overlap": chunk_overlap_default(),
        },
    }


@app.post("/index")
async def index_item(
    body: IndexRequest, principal: Annotated[Principal, Depends(get_principal)]
) -> dict[str, Any]:
    principal.require_permission("memory:write")
    identity: IdentityResolver = app.state.identity
    repo: MemoryRepository = app.state.repo
    tenant_id, user_id = await identity.resolve(principal)
    embedding = app.state.embedder.embed([body.content])[0]
    new_id = await repo.upsert(
        tenant_id=tenant_id,
        user_id=user_id,
        kind=body.kind,
        content=body.content,
        embedding=embedding,
        metadata=body.metadata,
        source=body.source,
        trust_score=body.trust_score,
    )
    return {"id": str(new_id), "ok": True}


@app.post("/ingest")
async def ingest_document(
    body: IngestRequest, principal: Annotated[Principal, Depends(get_principal)]
) -> dict[str, Any]:
    principal.require_permission("memory:write")
    identity: IdentityResolver = app.state.identity
    repo: MemoryRepository = app.state.repo
    tenant_id, user_id = await identity.resolve(principal)

    chunks = chunk_text(
        body.content,
        chunk_size=body.chunk_size,
        overlap=body.chunk_overlap,
    )
    if not chunks:
        return {"ok": True, "chunks": 0, "ids": []}

    # Batch-embed for cost + throughput when using a network embedder.
    texts = [c.text for c in chunks]
    embeddings: list[list[float]] = []
    for batch in batched(texts, _EMBED_BATCH):
        embeddings.extend(app.state.embedder.embed(batch))

    records: list[dict[str, Any]] = []
    for c, e in zip(chunks, embeddings):
        records.append(
            {
                "content": c.text,
                "embedding": e,
                "metadata": {
                    **body.metadata,
                    "chunk_index": c.index,
                    "chunk_total": c.total,
                    "start_char": c.start_char,
                    "end_char": c.end_char,
                    "token_count": c.token_count,
                },
                "source": body.source,
                "trust_score": body.trust_score,
            }
        )

    ids = await repo.bulk_upsert(
        tenant_id=tenant_id, user_id=user_id, kind=body.kind, records=records,
    )
    return {"ok": True, "chunks": len(ids), "ids": [str(i) for i in ids]}


@app.post("/search")
async def search(
    body: SearchRequest, principal: Annotated[Principal, Depends(get_principal)]
) -> dict[str, Any]:
    principal.require_permission("memory:read")
    identity: IdentityResolver = app.state.identity
    repo: MemoryRepository = app.state.repo
    tenant_id = await identity.tenant_uuid(principal.tenant_id)

    qv = app.state.embedder.embed([body.query])[0]

    if body.mode == "hybrid":
        results = await repo.hybrid_search(
            tenant_id=tenant_id,
            query=body.query,
            query_embedding=qv,
            kind=body.kind,
            top_k=max(body.top_k, body.candidate_pool if body.rerank else body.top_k),
            candidate_pool=body.candidate_pool,
        )
    else:
        results = await repo.search(
            tenant_id=tenant_id, query_embedding=qv, kind=body.kind,
            top_k=body.candidate_pool if body.rerank else body.top_k,
        )

    if body.rerank:
        reranker = app.state.reranker
        results = reranker.rerank(body.query, results, top_k=body.top_k)
    else:
        results = results[: body.top_k]

    return {
        "results": results,
        "mode": body.mode,
        "reranked_with": app.state.reranker.name if body.rerank else None,
        "embedder": app.state.embedder.name,
    }


@app.get("/items")
async def list_items(
    principal: Annotated[Principal, Depends(get_principal)],
    kind: _KIND | None = None,
    source: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    principal.require_permission("memory:read")
    identity: IdentityResolver = app.state.identity
    repo: MemoryRepository = app.state.repo
    tenant_id = await identity.tenant_uuid(principal.tenant_id)
    items = await repo.list_recent(
        tenant_id=tenant_id, kind=kind, source=source, limit=max(1, min(limit, 500)),
    )
    return {"items": items}


@app.get("/stats")
async def stats(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    principal.require_permission("memory:read")
    identity: IdentityResolver = app.state.identity
    repo: MemoryRepository = app.state.repo
    tenant_id = await identity.tenant_uuid(principal.tenant_id)
    return await repo.stats(tenant_id=tenant_id)


@app.post("/forget")
async def forget(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    principal.require_permission("memory:write")
    identity: IdentityResolver = app.state.identity
    repo: MemoryRepository = app.state.repo
    tenant_id, user_id = await identity.resolve(principal)
    deleted = await repo.forget(tenant_id=tenant_id, user_id=user_id)
    return {"deleted": deleted}
