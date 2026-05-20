-- Idempotent forward-migration for Phase 9 hybrid search.
-- Safe to run multiple times against an existing dev DB.

ALTER TABLE hap.memory_items
    ADD COLUMN IF NOT EXISTS content_tsv TSVECTOR
    GENERATED ALWAYS AS (to_tsvector('english', coalesce(content, ''))) STORED;

CREATE INDEX IF NOT EXISTS memory_items_tsv_idx
    ON hap.memory_items USING gin (content_tsv);

CREATE INDEX IF NOT EXISTS memory_items_source_idx
    ON hap.memory_items(source);
