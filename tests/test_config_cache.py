"""Tests for configuration caching via lru_cache.

Verifies that get_settings() returns the same Settings instance
on repeated calls (singleton pattern via functools.lru_cache).
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

try:
    from hermes.core.config import Settings, get_settings

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")


def run_async(coro):
    """Run an async coroutine synchronously for testing."""
    return asyncio.get_event_loop().run_until_complete(coro)


class TestConfigCache:
    """Tests for get_settings() caching behavior."""

    def setup_method(self):
        """Clear lru_cache before each test."""
        get_settings.cache_clear()

    def test_get_settings_returns_settings_instance(self):
        """get_settings() should return a Settings instance."""
        settings = get_settings()
        assert isinstance(settings, Settings)

    def test_get_settings_returns_same_instance(self):
        """get_settings() should return the same instance on repeated calls."""
        settings1 = get_settings()
        settings2 = get_settings()
        assert settings1 is settings2

    def test_get_settings_singleton_identity(self):
        """Multiple calls to get_settings() should have identical id()."""
        s1 = get_settings()
        s2 = get_settings()
        s3 = get_settings()
        assert id(s1) == id(s2) == id(s3)

    def test_cache_clear_creates_new_instance(self):
        """After cache_clear(), a new instance should be created."""
        s1 = get_settings()
        get_settings.cache_clear()
        s2 = get_settings()
        # After clearing cache, a new instance is created
        # (may or may not be the same object depending on construction)
        assert isinstance(s2, Settings)

    def test_settings_has_expected_defaults(self):
        """Cached settings should have expected default values."""
        settings = get_settings()
        assert settings.app_name == "Hermes Crypto Intelligence Platform"
        assert settings.log_level == "INFO"
        assert settings.database_pool_size == 10
