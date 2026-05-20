"""Fine-grained permission guards.

We exercise the helpers directly so we don't need a DB or FastAPI app to
validate that 'admin' role + wildcard '*' both short-circuit, and that a
plain user without the right capability is rejected.
"""

from __future__ import annotations

import pytest

from hap_shared.errors import AuthorizationError
from hap_shared.security.principal import Principal

from app.rbac_admin import _require_roles_manage, _require_roles_read
from app.users import _require_users_manage, _require_users_read


def _principal(*, roles=(), perms=frozenset()) -> Principal:
    return Principal(
        user_id="u",
        tenant_id="default",
        email="u@x",
        roles=tuple(roles),
        permissions=perms,
    )


def test_admin_role_passes_all_guards():
    p = _principal(roles=("admin",))
    _require_roles_read(p)
    _require_roles_manage(p)
    _require_users_read(p)
    _require_users_manage(p)


def test_wildcard_permission_passes_all_guards():
    p = _principal(perms=frozenset({"*"}))
    _require_roles_read(p)
    _require_roles_manage(p)
    _require_users_read(p)
    _require_users_manage(p)


def test_explicit_perm_satisfies_specific_guard():
    p = _principal(perms=frozenset({"admin:roles.read"}))
    _require_roles_read(p)
    with pytest.raises(AuthorizationError):
        _require_roles_manage(p)


def test_users_read_perm_does_not_grant_users_manage():
    p = _principal(perms=frozenset({"admin:users.read"}))
    _require_users_read(p)
    with pytest.raises(AuthorizationError):
        _require_users_manage(p)


def test_unprivileged_user_rejected_everywhere():
    p = _principal(perms=frozenset({"agent:plan", "memory:read"}))
    for guard in (_require_roles_read, _require_roles_manage,
                  _require_users_read, _require_users_manage):
        with pytest.raises(AuthorizationError):
            guard(p)


def test_developer_role_alone_does_not_satisfy_admin_guards():
    p = _principal(roles=("developer",), perms=frozenset({"execution:shell.run"}))
    with pytest.raises(AuthorizationError):
        _require_users_manage(p)
