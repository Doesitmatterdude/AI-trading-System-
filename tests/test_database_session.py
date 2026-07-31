"""Tests for database session singleton pattern.

Verifies that get_engine() returns a singleton engine and
get_session_factory() returns a singleton factory. Also tests
dispose_engine() cleanup.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

try:
    from hermes.database import session as session_module
    from hermes.database.session import (
        dispose_engine,
        get_engine,
        get_session,
        get_session_factory,
    )

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")


def run_async(coro):
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class TestDatabaseSession:
    """Tests for the database session singleton pattern."""

    def setup_method(self):
        """Reset module state before each test."""
        session_module._engine = None
        session_module._session_factory = None

    def teardown_method(self):
        """Reset module state after each test."""
        session_module._engine = None
        session_module._session_factory = None

    @patch("hermes.database.session.create_async_engine")
    @patch("hermes.database.session.get_settings")
    def test_get_engine_creates_singleton(self, mock_settings, mock_create):
        """get_engine() should return the same engine on repeated calls."""
        mock_settings.return_value = MagicMock(
            database_url="postgresql+asyncpg://test:test@localhost/test",
            database_echo=False,
            database_pool_size=5,
            database_max_overflow=10,
        )
        mock_create.return_value = MagicMock()

        engine1 = get_engine()
        engine2 = get_engine()

        assert engine1 is engine2
        # create_async_engine should only be called once
        mock_create.assert_called_once()

    @patch("hermes.database.session.create_async_engine")
    @patch("hermes.database.session.get_settings")
    def test_get_session_factory_creates_singleton(self, mock_settings, mock_create):
        """get_session_factory() should return the same factory on repeated calls."""
        mock_settings.return_value = MagicMock(
            database_url="postgresql+asyncpg://test:test@localhost/test",
            database_echo=False,
            database_pool_size=5,
            database_max_overflow=10,
        )
        mock_create.return_value = MagicMock()

        factory1 = get_session_factory()
        factory2 = get_session_factory()

        assert factory1 is factory2

    @patch("hermes.database.session.create_async_engine")
    @patch("hermes.database.session.get_settings")
    def test_dispose_engine_resets_state(self, mock_settings, mock_create):
        """dispose_engine() should reset engine and factory to None."""
        mock_settings.return_value = MagicMock(
            database_url="postgresql+asyncpg://test:test@localhost/test",
            database_echo=False,
            database_pool_size=5,
            database_max_overflow=10,
        )
        mock_engine = MagicMock()
        # asyncio.coroutine was removed in Python 3.11; AsyncMock is the
        # supported way to make dispose() awaitable.
        mock_engine.dispose = AsyncMock(return_value=None)
        mock_create.return_value = mock_engine

        # Create engine
        get_engine()
        assert session_module._engine is not None

        # Dispose
        run_async(dispose_engine())

        assert session_module._engine is None
        assert session_module._session_factory is None

    @patch("hermes.database.session.create_async_engine")
    @patch("hermes.database.session.get_settings")
    def test_get_engine_uses_settings_url(self, mock_settings, mock_create):
        """get_engine() should use the URL from settings by default."""
        mock_settings.return_value = MagicMock(
            database_url="postgresql+asyncpg://hermes:pass@db:5432/hermes",
            database_echo=True,
            database_pool_size=20,
            database_max_overflow=5,
        )
        mock_create.return_value = MagicMock()

        get_engine()

        mock_create.assert_called_once_with(
            "postgresql+asyncpg://hermes:pass@db:5432/hermes",
            echo=True,
            pool_size=20,
            max_overflow=5,
        )

    @patch("hermes.database.session.create_async_engine")
    @patch("hermes.database.session.get_settings")
    def test_get_engine_custom_url(self, mock_settings, mock_create):
        """get_engine() should accept a custom database URL."""
        mock_settings.return_value = MagicMock(
            database_url="postgresql+asyncpg://default@localhost/default",
            database_echo=False,
            database_pool_size=5,
            database_max_overflow=10,
        )
        mock_create.return_value = MagicMock()

        get_engine(database_url="postgresql+asyncpg://custom@localhost/custom")

        mock_create.assert_called_once_with(
            "postgresql+asyncpg://custom@localhost/custom",
            echo=False,
            pool_size=5,
            max_overflow=10,
        )
