-- Phase 4 deepening: add new fine-grained permissions to built-in roles
-- (admin keeps `*` and is unaffected). Idempotent — re-running is a no-op.

UPDATE hap.roles
SET permissions = (
    SELECT jsonb_agg(DISTINCT p)
    FROM jsonb_array_elements_text(
        permissions || '["secrets.read","tenants.read"]'::jsonb
    ) AS p
)
WHERE name = 'developer' AND is_builtin = true;

UPDATE hap.roles
SET permissions = (
    SELECT jsonb_agg(DISTINCT p)
    FROM jsonb_array_elements_text(
        permissions
        || '["secrets.read","secrets.write","tenants.read","admin:tokens.revoke"]'::jsonb
    ) AS p
)
WHERE name = 'devops' AND is_builtin = true;

UPDATE hap.roles
SET permissions = (
    SELECT jsonb_agg(DISTINCT p)
    FROM jsonb_array_elements_text(
        permissions || '["secrets.read","tenants.read"]'::jsonb
    ) AS p
)
WHERE name = 'manager' AND is_builtin = true;
