"""Structured logging configuration for Hermes.

Provides structlog-based logging with support for JSON output
in production and human-readable console output in development.
Supports contextual metadata binding for correlation and tracing.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog


def configure_logging(level: str = "INFO", format: str = "json") -> None:
    """Configure structlog and stdlib logging for the application.

    Sets up structlog with appropriate processors based on the
    output format. JSON format is used in production, console
    format in development.

    Args:
        level: Logging level string (DEBUG, INFO, WARNING, ERROR, CRITICAL).
        format: Output format - 'json' for production, 'console' for development.
    """
    log_level = getattr(logging, level.upper(), logging.INFO)

    # Shared processors for all output formats
    shared_processors: list[Any] = [
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if format == "json":
        # Production: JSON output for structured log aggregation
        processors = shared_processors + [
            structlog.processors.JSONRenderer(),
        ]
    else:
        # Development: human-readable console output
        processors = shared_processors + [
            structlog.dev.ConsoleRenderer(),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Also configure stdlib logging to match
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )


def get_logger(**initial_context: Any) -> structlog.stdlib.BoundLogger:
    """Get a structlog bound logger with optional initial context.

    Supports contextual metadata binding for tracing and correlation:
    - exchange_id: identifies which exchange a log relates to
    - event_id: identifies a specific event being processed
    - worker: identifies the worker/task producing the log
    - plugin: identifies the plugin producing the log
    - correlation_id: links related log entries across services

    Args:
        **initial_context: Key-value pairs to bind to the logger.
            Common keys: exchange_id, event_id, worker, plugin, correlation_id.

    Returns:
        A structlog BoundLogger instance with the given context bound.

    Example:
        logger = get_logger(plugin="research_engine", correlation_id="abc-123")
        logger.info("Processing event", event_id="evt-456")
    """
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(**initial_context)
    return logger
