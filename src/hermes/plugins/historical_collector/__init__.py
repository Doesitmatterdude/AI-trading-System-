"""Historical Price Collector Plugin for the Hermes platform.

Collects OHLCV price data at specific intervals (15m, 30m, 1h, 4h,
24h, 7d) after a listing event is detected. Tracks highest/lowest
price and volume over the collection period.

This is a NO LLM zone - all logic is purely deterministic.
"""

import logging
from typing import Any

from hermes.core.plugin import HermesPlugin
from hermes.plugins.exchange_monitor.models import DetectedListing

from .collector import PriceCollector
from .models import CollectionResult, CollectionStatus, CollectionTask, PriceSnapshot
from .persistence import CollectionPersistence
from .scheduler import CollectionRateLimiter, CollectionScheduler

logger = logging.getLogger(__name__)

__all__ = [
    "HistoricalCollectorPlugin",
    "PriceCollector",
    "CollectionScheduler",
    "CollectionRateLimiter",
    "CollectionPersistence",
    "CollectionTask",
    "PriceSnapshot",
    "CollectionResult",
    "CollectionStatus",
]


class HistoricalCollectorPlugin(HermesPlugin):
    """Historical price collector plugin.

    Registers as a callback on the exchange monitor's on_listing event.
    When a new listing is detected, schedules OHLCV price data collection
    at configured intervals to track price performance after listing.
    """

    def __init__(
        self,
        intervals_str: str = "15m,30m,1h,4h,24h,7d",
        rate_limit_calls: int = 5,
        rate_limit_period: float = 60.0,
        session_factory: Any = None,
    ) -> None:
        """Initialize the HistoricalCollectorPlugin.

        Args:
            intervals_str: Comma-separated interval labels.
            rate_limit_calls: Max API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
            session_factory: Optional async session factory for persistence.
        """
        self._intervals_str = intervals_str
        self._rate_limit_calls = rate_limit_calls
        self._rate_limit_period = rate_limit_period
        self._session_factory = session_factory
        self._collector: PriceCollector | None = None
        self._scheduler: CollectionScheduler | None = None
        self._persistence: CollectionPersistence | None = None
        self._initialized = False

    @property
    def name(self) -> str:
        """Human-readable name of the plugin."""
        return "Historical Collector"

    @property
    def version(self) -> str:
        """Semantic version of the plugin."""
        return "0.1.0"

    @property
    def scheduler(self) -> CollectionScheduler | None:
        """Access the underlying scheduler (available after initialize)."""
        return self._scheduler

    @property
    def collector(self) -> PriceCollector | None:
        """Access the underlying collector (available after initialize)."""
        return self._collector

    @property
    def persistence(self) -> CollectionPersistence | None:
        """Access the persistence layer (available after initialize)."""
        return self._persistence

    async def initialize(self) -> None:
        """Initialize plugin resources.

        Creates the collector, scheduler, and persistence instances.
        """
        from .collector import parse_intervals

        intervals = parse_intervals(self._intervals_str)
        self._collector = PriceCollector(intervals=intervals)
        self._persistence = CollectionPersistence(
            session_factory=self._session_factory
        )
        self._scheduler = CollectionScheduler(
            collector=self._collector,
            rate_limit_calls=self._rate_limit_calls,
            rate_limit_period=self._rate_limit_period,
            on_complete=self._on_collection_complete,
        )
        self._initialized = True
        logger.info(
            "HistoricalCollectorPlugin initialized "
            "(intervals=%s, rate_limit=%d/%ds)",
            self._intervals_str,
            self._rate_limit_calls,
            int(self._rate_limit_period),
        )

    async def start(self) -> None:
        """Start the collection scheduler."""
        if not self._initialized or self._scheduler is None:
            raise RuntimeError("Plugin must be initialized before starting")

        await self._scheduler.start()
        logger.info("HistoricalCollectorPlugin started")

    async def stop(self) -> None:
        """Stop the collection scheduler."""
        if self._scheduler is not None:
            await self._scheduler.stop()
        logger.info("HistoricalCollectorPlugin stopped")

    async def health_check(self) -> bool:
        """Check if the plugin is healthy.

        Returns:
            True if the scheduler is running, False otherwise.
        """
        if self._scheduler is None:
            return False
        return self._scheduler.is_running

    async def on_listing_detected(self, listing: DetectedListing) -> None:
        """Callback for when a new listing is detected.

        Creates a collection task and schedules it for price tracking.

        Args:
            listing: The detected listing event from the exchange monitor.
        """
        if self._collector is None or self._scheduler is None:
            logger.warning(
                "Received listing event but plugin not initialized"
            )
            return

        task = self._collector.create_collection_task(listing)
        self._scheduler.schedule_collection(task)
        logger.info(
            "Scheduled collection for new listing: %s on %s",
            listing.trading_pair,
            listing.exchange,
        )

    async def _on_collection_complete(self, result: CollectionResult) -> None:
        """Handle completed collection results.

        Persists results to the database if session_factory is configured.

        Args:
            result: The completed CollectionResult.
        """
        logger.info(
            "Collection complete for %s on %s: %d snapshots",
            result.pair,
            result.exchange,
            len(result.snapshots),
        )
        if self._persistence and self._session_factory:
            try:
                await self._persistence.persist(result)
            except Exception as e:
                logger.error(
                    "Failed to persist results for %s: %s",
                    result.pair,
                    str(e),
                )
