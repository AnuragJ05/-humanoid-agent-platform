"""Permission guards for the new Phase 4 deepening routers."""

from __future__ import annotations

import pytest

from hap_shared.errors import AuthorizationError
from hap_shared.security.principal import Principal

from app.secrets_router import _require_secrets_read, _require_secrets_write
from app.tenants_router import _require_tenants_manage, _require_tenants_read


def _principal(*, roles=(), perms=frozenset()) -> Principal:
    return Principal(
        user_id="u",
        tenant_id="default",
        email="u@x",
        roles=tuple(roles),
        permissions=perms,
    )


def test_admin_satisfies_every_phase4_guard():
    p = _principal(roles=("admin",))
    _require_secrets_read(p)
    _require_secrets_write(p)
    _require_tenants_read(p)
    _require_tenants_manage(p)


def test_wildcard_satisfies_every_phase4_guard():
    p = _principal(perms=frozenset({"*"}))
    _require_secrets_read(p)
    _require_secrets_write(p)
    _require_tenants_read(p)
    _require_tenants_manage(p)


def test_secrets_read_perm_does_not_grant_secrets_write():
    p = _principal(perms=frozenset({"secrets.read"}))
    _require_secrets_read(p)
    with pytest.raises(AuthorizationError):
        _require_secrets_write(p)


def test_tenants_read_perm_does_not_grant_tenants_manage():
    p = _principal(perms=frozenset({"tenants.read"}))
    _require_tenants_read(p)
    with pytest.raises(AuthorizationError):
        _require_tenants_manage(p)


def test_developer_role_can_read_secrets_not_write():
    # The seed grants developer `secrets.read` (see migration 002b).
    p = _principal(roles=("developer",), perms=frozenset({"secrets.read"}))
    _require_secrets_read(p)
    with pytest.raises(AuthorizationError):
        _require_secrets_write(p)


def test_unprivileged_user_rejected_everywhere():
    p = _principal(perms=frozenset({"agent:plan"}))
    for guard in (_require_secrets_read, _require_secrets_write,
                  _require_tenants_read, _require_tenants_manage):
        with pytest.raises(AuthorizationError):
            guard(p)
