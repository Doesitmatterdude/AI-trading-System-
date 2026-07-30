"""Async database session management.

Provides engine creation, session factory, and context managers
for database operations.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from hermes.core.config import get_settings


def create_engine(database_url: str | None = None):
    """Create an async SQLAlchemy engine.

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


def create_session_factory(engine) -> async_sessionmaker[AsyncSession]:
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

    Args:
        session_factory: Optional session factory. If None, creates a default one.

    Yields:
        AsyncSession instance.
    """
    if session_factory is None:
        engine = create_engine()
        session_factory = create_session_factory(engine)

    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
