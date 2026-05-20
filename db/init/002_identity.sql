-- Identity, tenants, RBAC.

CREATE TABLE IF NOT EXISTS hap.tenants (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hap.users (
    id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id     UUID NOT NULL REFERENCES hap.tenants(id) ON DELETE CASCADE,
    sso_subject   TEXT NOT NULL,
    email         TEXT NOT NULL,
    display_name  TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, sso_subject),
    UNIQUE (tenant_id, email)
);
CREATE INDEX IF NOT EXISTS users_tenant_idx ON hap.users(tenant_id);

CREATE TABLE IF NOT EXISTS hap.roles (
    id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id    UUID REFERENCES hap.tenants(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    description  TEXT,
    permissions  JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_builtin   BOOLEAN NOT NULL DEFAULT false,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS hap.user_roles (
    user_id  UUID NOT NULL REFERENCES hap.users(id) ON DELETE CASCADE,
    role_id  UUID NOT NULL REFERENCES hap.roles(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, role_id)
);

INSERT INTO hap.tenants(slug, name)
    VALUES ('default', 'Default Tenant')
    ON CONFLICT (slug) DO NOTHING;

-- Built-in roles (tenant-scoped to NULL = global).
INSERT INTO hap.roles(name, description, permissions, is_builtin) VALUES
  ('admin',        'Full platform access',                                 '["*"]'::jsonb, true),
  ('developer',    'Engineering tasks, non-prod execution',                '["agent:plan","agent:execute","execution:shell.run","execution:git.read","execution:git.write:non-main","execution:k8s.read","execution:docker.read","execution:k8s.apply:non-prod","memory:read","memory:write","connector:jira.read","connector:jira.write","connector:github.read","connector:desktop.read","connector:desktop.write","connector:slack.send","secrets.read","tenants.read"]'::jsonb, true),
  ('qa',           'Test execution and reporting',                         '["agent:plan","agent:execute","execution:shell.run","execution:git.read","memory:read","connector:jira.read","connector:jira.write","connector:github.read","connector:desktop.read","connector:desktop.write","connector:slack.send"]'::jsonb, true),
  ('devops',       'Infra ops; prod requires two-person approval',         '["agent:plan","agent:execute","execution:shell.run","execution:git.read","execution:k8s.read","execution:docker.read","execution:k8s.apply:non-prod","execution:k8s.apply:prod","execution:terraform.apply:non-prod","memory:read","memory:write","connector:jira.read","connector:jira.write","connector:github.read","connector:desktop.read","connector:desktop.write","connector:slack.send","secrets.read","secrets.write","tenants.read","admin:tokens.revoke"]'::jsonb, true),
  ('manager',      'Read all + approve high-risk',                         '["agent:plan","memory:read","approval:execute","approval:execute:irreversible","audit:read","admin:roles.read","admin:users.read","secrets.read","tenants.read","connector:jira.read","connector:jira.write","connector:desktop.read","connector:desktop.write","connector:slack.send"]'::jsonb, true),
  ('scrum_master', 'Sprint reports, no execution',                         '["agent:plan","memory:read","connector:jira.read","connector:jira.write","connector:slack.send"]'::jsonb, true),
  ('hr',           'HR connectors only',                                   '["agent:plan","memory:read","connector:hr.read","connector:slack.send"]'::jsonb, true),
  ('support',      'Read-only across systems + ticketing',                 '["agent:plan","memory:read","connector:jira.read","connector:jira.write","connector:github.read","connector:desktop.read","connector:desktop.write","connector:slack.send"]'::jsonb, true),
  ('readonly',     'Read everything, execute nothing',                     '["agent:plan","memory:read","connector:jira.read","connector:github.read","connector:desktop.read","audit:read"]'::jsonb, true)
ON CONFLICT (tenant_id, name) DO NOTHING;
