-- Tamper-evident hash-chained audit log.
CREATE TABLE IF NOT EXISTS hap.audit_events (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id    UUID NOT NULL REFERENCES hap.tenants(id) ON DELETE CASCADE,
    actor_id     UUID REFERENCES hap.users(id),
    actor_kind   TEXT NOT NULL CHECK (actor_kind IN ('user','agent','system')),
    action       TEXT NOT NULL,
    target       TEXT,
    payload      JSONB NOT NULL DEFAULT '{}'::jsonb,
    request_id   TEXT,
    trace_id     TEXT,
    task_step_id UUID REFERENCES hap.task_steps(id),
    prev_hash    TEXT NOT NULL,
    this_hash    TEXT NOT NULL,
    at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_events_tenant_idx ON hap.audit_events(tenant_id);
CREATE INDEX IF NOT EXISTS audit_events_at_idx     ON hap.audit_events(at DESC);
CREATE INDEX IF NOT EXISTS audit_events_action_idx ON hap.audit_events(action);
