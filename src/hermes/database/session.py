"""Async database session management.

Provides engine creation, session factory, and context managers
for database operations. Uses a singleton pattern for the engine
to avoid recreating connections on every request.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from hermes.core.config import get_settings

# Module-level singleton for the async engine
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine(database_url: str | None = None) -> AsyncEngine:
    """Get or create the singleton async SQLAlchemy engine.

    Creates the engine on first call and caches it at module level.
    Subsequent calls return the same engine instance.

    Args:
        database_url: Database connection URL. If None, uses settings.

    Returns:
        AsyncEngine singleton instance.
    """
    global _engine

    if _engine is None:
        settings = get_settings()
        url = database_url or settings.database_url

        _engine = create_async_engine(
            url,
            echo=settings.database_echo,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
        )

    return _engine


def get_session_factory(
    engine: AsyncEngine | None = None,
) -> async_sessionmaker[AsyncSession]:
    """Get or create the singleton session factory.

    Creates the session factory on first call and caches it at module level.
    Subsequent calls return the same factory instance.

    Args:
        engine: Optional AsyncEngine. If None, uses get_engine().

    Returns:
        async_sessionmaker singleton instance.
    """
    global _session_factory

    if _session_factory is None:
        if engine is None:
            engine = get_engine()

        _session_factory = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    return _session_factory


async def dispose_engine() -> None:
    """Dispose the singleton engine and reset module state.

    Should be called during application shutdown to cleanly
    close all database connections in the pool.
    """
    global _engine, _session_factory

    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


def create_engine(database_url: str | None = None) -> AsyncEngine:
    """Create an async SQLAlchemy engine.

    This is a convenience function that creates a NEW engine instance
    (not the singleton). Use get_engine() for the cached singleton.

    Args:
        database_url: Database connection URL. If None, uses settings.

    Returns:
        AsyncEngine instance.
    """
    settings = get_settings()
    url = database_url or settings.database_url

    return create_async_engine(
        url,
        echo=settings.database_echo,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to the given engine.

    Args:
        engine: AsyncEngine to bind sessions to.

    Returns:
        async_sessionmaker configured for the engine.
    """
    return async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@asynccontextmanager
async def get_session(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> AsyncGenerator[AsyncSession, None]:
    """Async context manager for database sessions.

    Provides a transactional scope around a series of operations.
    Commits on success, rolls back on exception.

    Uses the singleton session factory when no factory is provided,
    avoiding engine recreation on every call.

    Args:
        session_factory: Optional session factory. If None, uses the singleton.

    Yields:
        AsyncSession instance.
    """
    if session_factory is None:
        session_factory = get_session_factory()

    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
