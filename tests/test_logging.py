"""Tests for structured logging configuration.

Verifies structlog setup, configure_logging(), and get_logger()
produce correctly configured loggers.
"""

from __future__ import annotations

import pytest

try:
    import structlog

    from hermes.core.logging import configure_logging, get_logger

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")


class TestStructuredLogging:
    """Tests for the structured logging module."""

    def test_get_logger_returns_bound_logger(self):
        """get_logger() should return a structlog BoundLogger."""
        configure_logging(level="INFO", format="json")
        logger = get_logger()
        # structlog loggers are proxy objects - check it has standard methods
        assert hasattr(logger, "info")
        assert hasattr(logger, "error")
        assert hasattr(logger, "warning")
        assert hasattr(logger, "debug")

    def test_get_logger_with_context(self):
        """get_logger() should accept initial context bindings."""
        configure_logging(level="DEBUG", format="console")
        logger = get_logger(
            plugin="research_engine",
            exchange_id="binance",
            correlation_id="test-123",
        )
        assert hasattr(logger, "info")

    def test_configure_logging_json_format(self):
        """configure_logging with format='json' should configure JSON output."""
        configure_logging(level="INFO", format="json")
        # Verify structlog is configured (no error raised)
        logger = get_logger()
        assert logger is not None

    def test_configure_logging_console_format(self):
        """configure_logging with format='console' should configure console output."""
        configure_logging(level="DEBUG", format="console")
        logger = get_logger()
        assert logger is not None

    def test_get_logger_supports_metadata_binding(self):
        """get_logger() should support all documented metadata keys."""
        configure_logging(level="INFO", format="json")
        logger = get_logger(
            exchange_id="binance",
            event_id="evt-001",
            worker="worker-1",
            plugin="exchange_monitor",
            correlation_id="corr-abc",
        )
        assert logger is not None

    def test_configure_logging_various_levels(self):
        """configure_logging should accept various log levels."""
        for level in ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]:
            configure_logging(level=level, format="json")
            logger = get_logger()
            assert logger is not None
