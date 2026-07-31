"""Event Persistence Plugin for the Hermes platform.

Bridges Stage 1 detector dataclasses (DetectedListing, DetectedDelisting,
TradingPairChange) to their corresponding PostgreSQL ORM models
(Token, ExchangeListing, Event).

Registers as callbacks on the exchange monitor plugin to automatically
persist all detected events.

This is a NO LLM zone - all logic is purely deterministic.
"""

import logging
from typing import Any

from hermes.core.plugin import HermesPlugin
from hermes.plugins.exchange_monitor.models import (
    DetectedDelisting,
    DetectedListing,
    TradingPairChange,
)

from .pipeline import DEFAULT_DEDUP_WINDOW_SECONDS, EventPipeline

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_DEDUP_WINDOW_SECONDS",
    "EventPersistencePlugin",
    "EventPipeline",
]


class EventPersistencePlugin(HermesPlugin):
    """Event persistence plugin that converts detections to DB records.

    This plugin registers callbacks on the exchange monitor and
    automatically persists:
    - New listings -> Token + ExchangeListing + Event records
    - Delistings -> Event records (marks ExchangeListing inactive)
    - Trading pair changes -> Event records

    All conversions are handled by the EventPipeline class.
    """

    def __init__(
        self,
        session_factory: Any = None,
        exchange_monitor: Any = None,
        dedup_window_seconds: int = DEFAULT_DEDUP_WINDOW_SECONDS,
    ) -> None:
        """Initialize the EventPersistencePlugin.

        Args:
            session_factory: Async session factory for database access.
            exchange_monitor: ExchangeMonitorPlugin instance to register
                callbacks on.
            dedup_window_seconds: Window in which an identical event is treated
                as a duplicate and not written again.
        """
        self._session_factory = session_factory
        self._exchange_monitor = exchange_monitor
        self._dedup_window_seconds = dedup_window_seconds
        self._pipeline: EventPipeline | None = None
        self._initialized = False

    @property
    def name(self) -> str:
        """Human-readable name of the plugin."""
        return "Event Persistence"

    @property
    def version(self) -> str:
        """Semantic version of the plugin."""
        return "0.1.0"

    @property
    def pipeline(self) -> EventPipeline | None:
        """Access the underlying EventPipeline (available after initialize)."""
        return self._pipeline

    async def initialize(self) -> None:
        """Initialize plugin resources.

        Creates the EventPipeline and registers callbacks on the
        exchange monitor if available.
        """
        self._pipeline = EventPipeline(
            session_factory=self._session_factory,
            dedup_window_seconds=self._dedup_window_seconds,
        )

        # Register callbacks on the exchange monitor
        if self._exchange_monitor is not None:
            self._exchange_monitor.register_listing_callback(self._on_listing)
            self._exchange_monitor.register_delisting_callback(self._on_delisting)
            self._exchange_monitor.register_change_callback(self._on_change)
            logger.info("Registered persistence callbacks on exchange monitor")

        self._initialized = True
        logger.info("EventPersistencePlugin initialized")

    async def start(self) -> None:
        """Start the plugin.

        The event persistence plugin is purely reactive (callback-driven),
        so start is a no-op beyond validation.
        """
        if not self._initialized or self._pipeline is None:
            raise RuntimeError("Plugin must be initialized before starting")
        logger.info("EventPersistencePlugin started")

    async def stop(self) -> None:
        """Stop the plugin gracefully."""
        logger.info("EventPersistencePlugin stopped")

    async def health_check(self) -> bool:
        """Check if the plugin is healthy.

        Returns:
            True if the pipeline is initialized, False otherwise.
        """
        return self._pipeline is not None and self._initialized

    async def _on_listing(self, listing: DetectedListing) -> None:
        """Callback for new listing events.

        Args:
            listing: The detected listing from the exchange monitor.
        """
        if self._pipeline is None:
            return
        try:
            await self._pipeline.process_listing(listing)
        except Exception as e:
            logger.error(
                "Error persisting listing %s: %s",
                listing.trading_pair,
                str(e),
            )

    async def _on_delisting(self, delisting: DetectedDelisting) -> None:
        """Callback for delisting events.

        Args:
            delisting: The detected delisting from the exchange monitor.
        """
        if self._pipeline is None:
            return
        try:
            await self._pipeline.process_delisting(delisting)
        except Exception as e:
            logger.error(
                "Error persisting delisting %s: %s",
                delisting.trading_pair,
                str(e),
            )

    async def _on_change(self, change: TradingPairChange) -> None:
        """Callback for trading pair change events.

        Args:
            change: The detected change from the exchange monitor.
        """
        if self._pipeline is None:
            return
        try:
            await self._pipeline.process_change(change)
        except Exception as e:
            logger.error(
                "Error persisting change %s: %s",
                change.trading_pair,
                str(e),
            )
