"""Async scheduler for volume collection.

Runs volume checks at configurable intervals for all tracked
trading pairs with proper rate limiting and error handling.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable

from .collector import VolumeCollector
from .models import VolumeAnomaly, VolumeDataPoint

logger = logging.getLogger(__name__)


class VolumeRateLimiter:
    """Simple token-bucket rate limiter for exchange API calls.

    Ensures we don't exceed a maximum number of requests per
    time window to avoid exchange API bans.
    """

    def __init__(
        self, max_calls: int = 5, period_seconds: float = 60.0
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


class VolumeScheduler:
    """Async scheduler that runs volume collection periodically.

    Features:
    - Configurable check interval (default 3600s / 1 hour)
    - Rate limiting per exchange
    - Callback support for data points and anomalies
    - Graceful shutdown via cancellation
    """

    def __init__(
        self,
        collector: VolumeCollector | None = None,
        interval_seconds: int = 3600,
        rate_limit_calls: int = 5,
        rate_limit_period: float = 60.0,
        tracked_pairs: list[tuple[str, str]] | None = None,
        on_data_point: Callable[[VolumeDataPoint], Any] | None = None,
        on_anomaly: Callable[[VolumeAnomaly], Any] | None = None,
    ) -> None:
        """Initialize the scheduler.

        Args:
            collector: VolumeCollector instance. Created if not provided.
            interval_seconds: Seconds between collection cycles.
            rate_limit_calls: Max API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
            tracked_pairs: List of (exchange_id, pair) tuples to monitor.
            on_data_point: Callback for each collected data point.
            on_anomaly: Callback for each detected anomaly.
        """
        self._collector = collector or VolumeCollector()
        self._interval_seconds = interval_seconds
        self._rate_limiter = VolumeRateLimiter(
            rate_limit_calls, rate_limit_period
        )
        self._tracked_pairs: list[tuple[str, str]] = tracked_pairs or []
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._on_data_point_callbacks: list[Callable[[VolumeDataPoint], Any]] = []
        self._on_anomaly_callbacks: list[Callable[[VolumeAnomaly], Any]] = []

        if on_data_point is not None:
            self._on_data_point_callbacks.append(on_data_point)
        if on_anomaly is not None:
            self._on_anomaly_callbacks.append(on_anomaly)

    @property
    def is_running(self) -> bool:
        """Check if the scheduler is currently running."""
        return self._running

    @property
    def collector(self) -> VolumeCollector:
        """Access the underlying VolumeCollector."""
        return self._collector

    @property
    def tracked_pairs(self) -> list[tuple[str, str]]:
        """Get the list of tracked (exchange, pair) tuples."""
        return self._tracked_pairs

    def add_tracked_pair(self, exchange_id: str, pair: str) -> None:
        """Add a trading pair to track.

        Args:
            exchange_id: Exchange identifier.
            pair: Trading pair symbol.
        """
        entry = (exchange_id, pair)
        if entry not in self._tracked_pairs:
            self._tracked_pairs.append(entry)
            logger.info("Added tracked pair: %s on %s", pair, exchange_id)

    def remove_tracked_pair(self, exchange_id: str, pair: str) -> None:
        """Remove a trading pair from tracking.

        Args:
            exchange_id: Exchange identifier.
            pair: Trading pair symbol.
        """
        entry = (exchange_id, pair)
        if entry in self._tracked_pairs:
            self._tracked_pairs.remove(entry)
            logger.info("Removed tracked pair: %s on %s", pair, exchange_id)

    def on_data_point(self, callback: Callable[[VolumeDataPoint], Any]) -> None:
        """Register a callback for volume data point events.

        Args:
            callback: Sync or async function to call on data points.
        """
        self._on_data_point_callbacks.append(callback)

    def on_anomaly(self, callback: Callable[[VolumeAnomaly], Any]) -> None:
        """Register a callback for volume anomaly events.

        Args:
            callback: Sync or async function to call on anomalies.
        """
        self._on_anomaly_callbacks.append(callback)

    async def start(self) -> None:
        """Start the scheduler loop."""
        if self._running:
            logger.warning("Volume scheduler already running")
            return

        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info(
            "Volume scheduler started (interval=%ds, pairs=%d)",
            self._interval_seconds,
            len(self._tracked_pairs),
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
        logger.info("Volume scheduler stopped")

    async def run_once(
        self,
    ) -> list[tuple[VolumeDataPoint | None, VolumeAnomaly | None]]:
        """Run a single collection cycle for all tracked pairs.

        Returns:
            List of (data_point, anomaly) tuples for each tracked pair.
        """
        results: list[tuple[VolumeDataPoint | None, VolumeAnomaly | None]] = []

        for exchange_id, pair in self._tracked_pairs:
            await self._rate_limiter.acquire()
            try:
                data_point, anomaly = await self._collector.collect_and_analyze(
                    exchange_id, pair
                )
                results.append((data_point, anomaly))

                # Fire callbacks
                if data_point is not None:
                    await self._fire_data_point_callbacks(data_point)
                if anomaly is not None:
                    await self._fire_anomaly_callbacks(anomaly)

            except Exception as e:
                logger.error(
                    "Error collecting volume for %s on %s: %s",
                    pair,
                    exchange_id,
                    str(e),
                )
                results.append((None, None))

        return results

    async def _run_loop(self) -> None:
        """Internal loop that runs collection cycles."""
        while self._running:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in volume scheduler loop: %s", str(e))

            # Sleep between cycles
            try:
                await asyncio.sleep(self._interval_seconds)
            except asyncio.CancelledError:
                break

    async def _fire_data_point_callbacks(
        self, data_point: VolumeDataPoint
    ) -> None:
        """Fire registered callbacks for a data point event."""
        for callback in self._on_data_point_callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback(data_point)
                else:
                    callback(data_point)
            except Exception as e:
                logger.error("Data point callback error: %s", e)

    async def _fire_anomaly_callbacks(self, anomaly: VolumeAnomaly) -> None:
        """Fire registered callbacks for an anomaly event."""
        for callback in self._on_anomaly_callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback(anomaly)
                else:
                    callback(anomaly)
            except Exception as e:
                logger.error("Anomaly callback error: %s", e)
