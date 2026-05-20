-- Multi-tier memory store backed by pgvector with hybrid (dense + sparse) search.

CREATE TABLE IF NOT EXISTS hap.memory_items (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id    UUID NOT NULL REFERENCES hap.tenants(id) ON DELETE CASCADE,
    user_id      UUID REFERENCES hap.users(id) ON DELETE SET NULL,
    session_id   UUID REFERENCES hap.agent_sessions(id) ON DELETE SET NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('episodic','semantic','task','conversation')),
    source       TEXT,
    trust_score  REAL NOT NULL DEFAULT 0.5,
    content      TEXT NOT NULL,
    metadata     JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding    VECTOR(1024),
    -- Phase 9: full-text search column for hybrid retrieval. Generated from
    -- `content` so application code never has to keep it in sync.
    content_tsv  TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', coalesce(content, ''))) STORED,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_items_tenant_idx  ON hap.memory_items(tenant_id);
CREATE INDEX IF NOT EXISTS memory_items_user_idx    ON hap.memory_items(user_id);
CREATE INDEX IF NOT EXISTS memory_items_kind_idx    ON hap.memory_items(kind);
CREATE INDEX IF NOT EXISTS memory_items_created_idx ON hap.memory_items(created_at DESC);
CREATE INDEX IF NOT EXISTS memory_items_source_idx  ON hap.memory_items(source);

-- ANN index for dense retrieval. ivfflat needs ANALYZE after bulk load for good recall.
CREATE INDEX IF NOT EXISTS memory_items_embedding_idx
    ON hap.memory_items USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

-- Sparse (BM25-style) retrieval index.
CREATE INDEX IF NOT EXISTS memory_items_tsv_idx
    ON hap.memory_items USING gin (content_tsv);
