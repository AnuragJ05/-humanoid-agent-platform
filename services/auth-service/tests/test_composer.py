"""RBACComposer._combine — pure function over (user, role rows).

We don't spin Postgres here; we exercise the in-memory combiner directly,
which lets us lock the wildcard / dedupe / fallback behaviour cheaply.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any


# Lightweight stand-ins for the SQLAlchemy ORM models so we don't need a DB.
@dataclass(slots=True)
class _U:
    id: uuid.UUID
    tenant_id: uuid.UUID
    sso_subject: str
    email: str | None = None
    display_name: str | None = None
    status: str = "active"


@dataclass(slots=True)
class _R:
    id: uuid.UUID
    name: str
    permissions: list[str]


def _import_combine():
    from app.composer import _combine

    return _combine


TID = uuid.uuid4()


def _user(subject="alice") -> _U:
    return _U(id=uuid.uuid4(), tenant_id=TID, sso_subject=subject, email=f"{subject}@x", display_name=subject)


def _role(name: str, perms: list[str]) -> _R:
    return _R(id=uuid.uuid4(), name=name, permissions=perms)


def test_no_roles_returns_empty_lists():
    combine = _import_combine()
    out = combine(_user(), [])
    assert out.roles == []
    assert out.permissions == []
    assert out.role_ids == []


def test_unions_permissions_and_dedupes():
    combine = _import_combine()
    out = combine(_user(), [
        _role("dev", ["a", "b", "c"]),
        _role("qa",  ["b", "c", "d"]),
    ])
    assert out.roles == ["dev", "qa"]
    assert out.permissions == ["a", "b", "c", "d"]


def test_wildcard_collapses_to_star_only():
    combine = _import_combine()
    out = combine(_user(), [
        _role("dev",   ["a", "b"]),
        _role("admin", ["*"]),
    ])
    assert out.permissions == ["*"]
    assert out.has_wildcard() is True


def test_role_names_deduped_when_same_name_in_two_scopes():
    combine = _import_combine()
    out = combine(_user(), [_role("dev", ["a"]), _role("dev", ["b"])])
    assert out.roles == ["dev"]
    assert out.permissions == ["a", "b"]


def test_role_ids_sorted_and_deduped():
    combine = _import_combine()
    rid = uuid.uuid4()
    r1 = _R(id=rid, name="x", permissions=["a"])
    r2 = _R(id=rid, name="x", permissions=["b"])
    out = combine(_user(), [r1, r2])
    assert out.role_ids == [str(rid)]


def test_as_dict_round_trip():
    combine = _import_combine()
    out = combine(_user("bob"), [_role("dev", ["a", "b"])])
    d = out.as_dict()
    assert d["sso_subject"] == "bob"
    assert d["roles"] == ["dev"]
    assert d["permissions"] == ["a", "b"]
    assert d["active"] is True
    assert "user_id" in d and "tenant_id" in d


def test_status_inactive_marks_not_active():
    combine = _import_combine()
    u = _user()
    u.status = "disabled"
    out = combine(u, [_role("dev", ["a"])])
    assert out.as_dict()["active"] is False
