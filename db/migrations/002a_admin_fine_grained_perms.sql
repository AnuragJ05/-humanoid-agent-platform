-- Phase 4: ensure built-in 'manager' role can READ admin pages.
-- Admins keep '*' which already implies these.
-- Idempotent: only updates if the perms aren't already present.

UPDATE hap.roles
SET permissions = (
    SELECT jsonb_agg(DISTINCT p)
    FROM jsonb_array_elements_text(
        permissions
        || '["admin:roles.read","admin:users.read"]'::jsonb
    ) AS p
)
WHERE name = 'manager' AND is_builtin = true;
