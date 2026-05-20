"""Async SQLAlchemy session helpers + ORM model registry shared across services."""

from hap_shared.db.identity import IdentityResolver
from hap_shared.db.models import (
    AgentSession,
    Approval,
    AuditEvent,
    Base,
    MemoryItem,
    Role,
    Task,
    TaskStep,
    Tenant,
    User,
    UserRole,
)
from hap_shared.db.session import get_engine, get_sessionmaker, lifespan_db

__all__ = [
    "AgentSession",
    "Approval",
    "AuditEvent",
    "Base",
    "IdentityResolver",
    "MemoryItem",
    "Role",
    "Task",
    "TaskStep",
    "Tenant",
    "User",
    "UserRole",
    "get_engine",
    "get_sessionmaker",
    "lifespan_db",
]
