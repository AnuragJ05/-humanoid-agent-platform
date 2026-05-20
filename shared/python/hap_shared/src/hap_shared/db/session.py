"""Async engine + session-maker helpers.

Each service typically does at startup:

    engine = get_engine()
    SessionLocal = get_sessionmaker(engine)
    app.state.db = SessionLocal
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from hap_shared.config import get_settings


def get_engine(*, echo: bool = False) -> AsyncEngine:
    s = get_settings()
    return create_async_engine(
        s.postgres_dsn,
        echo=echo,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )


def get_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


@asynccontextmanager
async def lifespan_db(app) -> AsyncIterator[None]:  # type: ignore[no-untyped-def]
    """FastAPI lifespan helper: spins up engine + sessionmaker on app.state."""
    engine = get_engine()
    app.state.db_engine = engine
    app.state.db_session = get_sessionmaker(engine)
    try:
        yield
    finally:
        await engine.dispose()
