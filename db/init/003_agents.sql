-- Agent sessions, tasks, steps, approvals.

CREATE TABLE IF NOT EXISTS hap.agent_sessions (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id    UUID NOT NULL REFERENCES hap.tenants(id) ON DELETE CASCADE,
    user_id      UUID NOT NULL REFERENCES hap.users(id) ON DELETE CASCADE,
    mode         TEXT NOT NULL DEFAULT 'assisted'
                 CHECK (mode IN ('auto', 'assisted', 'manual')),
    active_role  TEXT NOT NULL DEFAULT 'engineer',
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at     TIMESTAMPTZ,
    metadata     JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS agent_sessions_user_idx ON hap.agent_sessions(user_id);

CREATE TABLE IF NOT EXISTS hap.tasks (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id   UUID NOT NULL REFERENCES hap.agent_sessions(id) ON DELETE CASCADE,
    title        TEXT NOT NULL,
    goal         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending','planning','running','awaiting_approval','succeeded','failed','cancelled')),
    plan         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS tasks_session_idx ON hap.tasks(session_id);
CREATE INDEX IF NOT EXISTS tasks_status_idx  ON hap.tasks(status);

CREATE TABLE IF NOT EXISTS hap.task_steps (
    id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id       UUID NOT NULL REFERENCES hap.tasks(id) ON DELETE CASCADE,
    idx           INT NOT NULL,
    action        TEXT NOT NULL,
    args          JSONB NOT NULL DEFAULT '{}'::jsonb,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','classifying','awaiting_approval','running','succeeded','failed','skipped','cancelled')),
    risk_level    TEXT
                  CHECK (risk_level IS NULL OR risk_level IN ('safe','caution','destructive','irreversible')),
    risk_score    INT CHECK (risk_score IS NULL OR (risk_score BETWEEN 0 AND 100)),
    risk_reasons  JSONB NOT NULL DEFAULT '[]'::jsonb,
    result        JSONB,
    started_at    TIMESTAMPTZ,
    ended_at      TIMESTAMPTZ,
    UNIQUE (task_id, idx)
);
CREATE INDEX IF NOT EXISTS task_steps_task_idx   ON hap.task_steps(task_id);
CREATE INDEX IF NOT EXISTS task_steps_status_idx ON hap.task_steps(status);

CREATE TABLE IF NOT EXISTS hap.approvals (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    step_id         UUID NOT NULL REFERENCES hap.task_steps(id) ON DELETE CASCADE,
    requested_by    UUID NOT NULL REFERENCES hap.users(id),
    requested_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    decision        TEXT
                    CHECK (decision IS NULL OR decision IN ('approved','rejected','expired')),
    decided_by      UUID REFERENCES hap.users(id),
    decided_at      TIMESTAMPTZ,
    diff_preview    JSONB,
    blast_radius    JSONB,
    signature       TEXT,
    expires_at      TIMESTAMPTZ NOT NULL,
    two_person      BOOLEAN NOT NULL DEFAULT false,
    cosignatures    JSONB NOT NULL DEFAULT '[]'::jsonb
);
CREATE INDEX IF NOT EXISTS approvals_step_idx ON hap.approvals(step_id);
CREATE INDEX IF NOT EXISTS approvals_open_idx ON hap.approvals(decision) WHERE decision IS NULL;
