"""Async scheduler for exchange monitoring.

Runs the listing detector at configurable intervals with proper
error handling, retries, and rate limiting.
This is a NO LLM zone - purely deterministic logic.
"""

import asyncio
import logging
import time
from typing import Any

from .detector import ListingDetector
from .exchanges import get_supported_exchange_ids
from .models import DetectedDelisting, DetectedListing, TradingPairChange

logger = logging.getLogger(__name__)


class RateLimiter:
    """Simple token-bucket rate limiter for exchange API calls.

    Ensures we don't exceed a maximum number of requests per
    time window to avoid exchange API bans.
    """

    def __init__(
        self, max_calls: int = 10, period_seconds: float = 60.0
    ) -> None:
        """Initialize the rate limiter.

        Args:
            max_calls: Maximum number of calls allowed per period.
            period_seconds: The time period in seconds.
        """
        self._max_calls = max_calls
        self._period_seconds = period_seconds
        self._calls: list[float] = []

    async def acquire(self) -> None:
        """Wait until a request slot is available."""
        while True:
            now = time.monotonic()
            # Remove expired entries
            self._calls = [
                t for t in self._calls
                if now - t < self._period_seconds
            ]
            if len(self._calls) < self._max_calls:
                self._calls.append(now)
                return
            # Wait for the oldest call to expire
            wait_time = self._period_seconds - (now - self._calls[0])
            if wait_time > 0:
                logger.debug("Rate limit reached, waiting %.1fs", wait_time)
                await asyncio.sleep(wait_time)


class MonitorScheduler:
    """Async scheduler that runs the listing detector periodically.

    Features:
    - Configurable check interval (default 300s / 5 minutes)
    - Rate limiting per exchange
    - Error handling with exponential backoff
    - Graceful shutdown support via cancellation
    """

    def __init__(
        self,
        detector: ListingDetector | None = None,
        interval_seconds: int = 300,
        rate_limit_calls: int = 10,
        rate_limit_period: float = 60.0,
        exchange_ids: list[str] | None = None,
        max_concurrent_exchanges: int = 5,
    ) -> None:
        """Initialize the scheduler.

        Args:
            detector: ListingDetector instance. Created if not provided.
            interval_seconds: Seconds between detection cycles (default 300).
            rate_limit_calls: Max exchange API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
            exchange_ids: Exchanges to monitor. Defaults to all supported.
            max_concurrent_exchanges: Maximum number of exchanges to check
                concurrently (default 5). Controls parallelism via semaphore.
        """
        self._detector = detector or ListingDetector()
        self._interval_seconds = interval_seconds
        self._rate_limiter = RateLimiter(rate_limit_calls, rate_limit_period)
        self._exchange_ids = exchange_ids or get_supported_exchange_ids()
        self._max_concurrent_exchanges = max_concurrent_exchanges
        self._semaphore = asyncio.Semaphore(max_concurrent_exchanges)
        self._running = False
        self._consecutive_failures: dict[str, int] = {}
        self._task: asyncio.Task[None] | None = None
        self._on_listing_callbacks: list[Any] = []
        self._on_delisting_callbacks: list[Any] = []
        self._on_change_callbacks: list[Any] = []

    @property
    def is_running(self) -> bool:
        """Check if the scheduler is currently running."""
        return self._running

    @property
    def detector(self) -> ListingDetector:
        """Access the underlying ListingDetector."""
        return self._detector

    def on_listing(self, callback: Any) -> None:
        """Register a callback for new listing events."""
        self._on_listing_callbacks.append(callback)

    def on_delisting(self, callback: Any) -> None:
        """Register a callback for delisting events."""
        self._on_delisting_callbacks.append(callback)

    def on_change(self, callback: Any) -> None:
        """Register a callback for trading pair change events."""
        self._on_change_callbacks.append(callback)

    async def start(self) -> None:
        """Start the scheduler loop."""
        if self._running:
            logger.warning("Scheduler already running")
            return

        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info(
            "Exchange monitor scheduler started (interval=%ds, exchanges=%d)",
            self._interval_seconds,
            len(self._exchange_ids),
        )

    async def stop(self) -> None:
        """Stop the scheduler gracefully."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("Exchange monitor scheduler stopped")

    async def run_once(self) -> dict[
        str,
        tuple[
            list[DetectedListing],
            list[DetectedDelisting],
            list[TradingPairChange],
        ],
    ]:
        """Run a single detection cycle across all configured exchanges.

        Uses asyncio.gather with a semaphore for controlled parallel
        collection across exchanges.

        Returns:
            Dict mapping exchange_id to (listings, delistings, changes) tuple.
        """
        results: dict[
            str,
            tuple[
                list[DetectedListing],
                list[DetectedDelisting],
                list[TradingPairChange],
            ],
        ] = {}

        # Collect all exchanges in parallel with semaphore-limited concurrency
        gathered = await asyncio.gather(
            *[self._collect_exchange(eid) for eid in self._exchange_ids]
        )

        for exchange_id, result in zip(self._exchange_ids, gathered):
            results[exchange_id] = result

        # Fire callbacks
        await self._fire_callbacks(results)

        return results

    async def _collect_exchange(
        self, exchange_id: str
    ) -> tuple[
        list[DetectedListing],
        list[DetectedDelisting],
        list[TradingPairChange],
    ]:
        """Collect data for a single exchange with semaphore and rate limiting.

        Acquires the concurrency semaphore, then the rate limiter, then
        calls _check_exchange_with_backoff.

        Args:
            exchange_id: The exchange to collect from.

        Returns:
            Tuple of (listings, delistings, changes).
        """
        async with self._semaphore:
            await self._rate_limiter.acquire()
            try:
                result = await self._check_exchange_with_backoff(exchange_id)
                # Reset failure counter on success
                self._consecutive_failures[exchange_id] = 0
                return result
            except Exception as e:
                logger.error(
                    "Unhandled error checking %s: %s", exchange_id, str(e)
                )
                return ([], [], [])

    async def _run_loop(self) -> None:
        """Internal loop that runs detection cycles."""
        while self._running:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in scheduler loop: %s", str(e))

            # Sleep between cycles
            try:
                await asyncio.sleep(self._interval_seconds)
            except asyncio.CancelledError:
                break

    async def _check_exchange_with_backoff(
        self, exchange_id: str
    ) -> tuple[
        list[DetectedListing],
        list[DetectedDelisting],
        list[TradingPairChange],
    ]:
        """Check an exchange with exponential backoff on consecutive failures.

        If an exchange has failed consecutively, adds an extra delay
        before retrying (up to a maximum of 5 minutes).

        Args:
            exchange_id: The exchange to check.

        Returns:
            Tuple of (listings, delistings, changes).
        """
        failures = self._consecutive_failures.get(exchange_id, 0)

        # Apply backoff delay for previously failed exchanges
        if failures > 0:
            backoff_delay = min(60.0 * (2 ** (failures - 1)), 300.0)
            logger.info(
                "Applying %.1fs backoff for %s (failures=%d)",
                backoff_delay,
                exchange_id,
                failures,
            )
            await asyncio.sleep(backoff_delay)

        try:
            result = await self._detector.detect_changes_for_exchange(exchange_id)
            return result
        except Exception as e:
            self._consecutive_failures[exchange_id] = failures + 1
            raise e

    async def _fire_callbacks(
        self,
        results: dict[
            str,
            tuple[
                list[DetectedListing],
                list[DetectedDelisting],
                list[TradingPairChange],
            ],
        ],
    ) -> None:
        """Fire registered callbacks for detected events."""
        for _exchange_id, (listings, delistings, changes) in results.items():
            for listing in listings:
                for callback in self._on_listing_callbacks:
                    try:
                        if asyncio.iscoroutinefunction(callback):
                            await callback(listing)
                        else:
                            callback(listing)
                    except Exception as e:
                        logger.error("Listing callback error: %s", e)

            for delisting in delistings:
                for callback in self._on_delisting_callbacks:
                    try:
                        if asyncio.iscoroutinefunction(callback):
                            await callback(delisting)
                        else:
                            callback(delisting)
                    except Exception as e:
                        logger.error("Delisting callback error: %s", e)

            for change in changes:
                for callback in self._on_change_callbacks:
                    try:
                        if asyncio.iscoroutinefunction(callback):
                            await callback(change)
                        else:
                            callback(change)
                    except Exception as e:
                        logger.error("Change callback error: %s", e)
