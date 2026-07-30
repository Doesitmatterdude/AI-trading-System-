"""Price collector using CCXT fetch_ohlcv().

Fetches OHLCV candle data for a specific pair/timeframe from exchanges,
schedules collection at configured intervals after listing detection,
and tracks high/low/volume over the collection period.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from hermes.plugins.exchange_monitor.exchanges import (
    close_exchange_instance,
    create_exchange_instance,
    get_exchange_config,
)
from hermes.plugins.exchange_monitor.models import DetectedListing

from .models import (
    CollectionResult,
    CollectionStatus,
    CollectionTask,
    PriceSnapshot,
)

logger = logging.getLogger(__name__)

# Mapping of interval labels to seconds offset from listing detection
DEFAULT_INTERVALS: dict[str, int] = {
    "15m": 15 * 60,
    "30m": 30 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "24h": 24 * 60 * 60,
    "7d": 7 * 24 * 60 * 60,
}


def parse_intervals(intervals_str: str) -> dict[str, int]:
    """Parse a comma-separated intervals string into a mapping.

    Args:
        intervals_str: Comma-separated interval labels (e.g., '15m,30m,1h').

    Returns:
        Dict mapping interval label to seconds offset.
    """
    result: dict[str, int] = {}
    for label in intervals_str.split(","):
        label = label.strip()
        if label in DEFAULT_INTERVALS:
            result[label] = DEFAULT_INTERVALS[label]
        else:
            logger.warning("Unknown interval label: %s, skipping", label)
    return result


class PriceCollector:
    """Collects OHLCV price data from exchanges via CCXT.

    Uses fetch_ohlcv() to get candle data and manages collection
    tasks for detected listing events.
    """

    def __init__(
        self,
        intervals: dict[str, int] | None = None,
        max_retries: int = 3,
        base_retry_delay: float = 1.0,
    ) -> None:
        """Initialize the PriceCollector.

        Args:
            intervals: Mapping of interval label to seconds offset.
                       Defaults to DEFAULT_INTERVALS.
            max_retries: Maximum number of retries for fetch_ohlcv.
            base_retry_delay: Base delay in seconds for exponential backoff.
        """
        self._intervals = intervals or dict(DEFAULT_INTERVALS)
        self._max_retries = max_retries
        self._base_retry_delay = base_retry_delay
        self._active_results: dict[str, CollectionResult] = {}

    @property
    def active_results(self) -> dict[str, CollectionResult]:
        """Access active collection results by task_id."""
        return self._active_results

    @property
    def intervals(self) -> dict[str, int]:
        """Access configured collection intervals."""
        return self._intervals

    def create_collection_task(
        self, listing_event: DetectedListing
    ) -> CollectionTask:
        """Create a collection task from a listing event.

        Args:
            listing_event: The detected listing event.

        Returns:
            A CollectionTask ready for scheduling.
        """
        task = CollectionTask(
            token=listing_event.symbol,
            exchange=listing_event.exchange,
            pair=listing_event.trading_pair,
            intervals_remaining=list(self._intervals.keys()),
            start_time=listing_event.detected_at,
        )
        # Initialize a result tracker for this task
        self._active_results[task.task_id] = CollectionResult(
            token=task.token,
            exchange=task.exchange,
            pair=task.pair,
            start_time=task.start_time,
        )
        logger.info(
            "Created collection task %s for %s on %s",
            task.task_id,
            task.pair,
            task.exchange,
        )
        return task

    async def fetch_ohlcv(
        self,
        exchange_id: str,
        pair: str,
        timeframe: str = "1m",
        limit: int = 1,
    ) -> list[PriceSnapshot]:
        """Fetch OHLCV candle data from an exchange.

        Args:
            exchange_id: The exchange identifier.
            pair: The trading pair (e.g., 'SOL/USDT').
            timeframe: CCXT timeframe string (e.g., '1m', '5m', '1h').
            limit: Number of candles to fetch.

        Returns:
            List of PriceSnapshot objects.

        Raises:
            Exception: If all retries fail.
        """
        config = get_exchange_config(exchange_id)
        exchange: Any = await create_exchange_instance(exchange_id)
        last_exception: Exception | None = None

        try:
            for attempt in range(self._max_retries):
                try:
                    ohlcv_data: list[list[Any]] = await exchange.fetch_ohlcv(
                        pair, timeframe=timeframe, limit=limit
                    )
                    snapshots: list[PriceSnapshot] = []
                    for candle in ohlcv_data:
                        # CCXT returns [timestamp_ms, open, high, low, close, volume]
                        ts = datetime.fromtimestamp(
                            candle[0] / 1000.0, tz=UTC
                        )
                        snapshot = PriceSnapshot(
                            timestamp=ts,
                            open=float(candle[1]),
                            high=float(candle[2]),
                            low=float(candle[3]),
                            close=float(candle[4]),
                            volume=float(candle[5]),
                        )
                        snapshots.append(snapshot)
                    return snapshots
                except Exception as e:
                    last_exception = e
                    if attempt < self._max_retries - 1:
                        delay = self._base_retry_delay * (2**attempt)
                        logger.warning(
                            "fetch_ohlcv attempt %d/%d failed for %s on %s: %s. "
                            "Retrying in %.1fs",
                            attempt + 1,
                            self._max_retries,
                            pair,
                            exchange_id,
                            str(e),
                            delay,
                        )
                        await asyncio.sleep(delay)
                    else:
                        logger.error(
                            "All %d fetch_ohlcv attempts failed for %s on %s: %s",
                            self._max_retries,
                            pair,
                            exchange_id,
                            str(e),
                        )
        finally:
            await close_exchange_instance(exchange)

        raise last_exception  # type: ignore[misc]

    async def collect_at_interval(
        self,
        task: CollectionTask,
        interval_label: str,
    ) -> PriceSnapshot | None:
        """Collect price data for a task at a specific interval.

        Args:
            task: The collection task.
            interval_label: The interval label (e.g., '15m').

        Returns:
            PriceSnapshot if successful, None if failed.
        """
        try:
            snapshots = await self.fetch_ohlcv(
                exchange_id=task.exchange,
                pair=task.pair,
                timeframe="1m",
                limit=1,
            )
            if snapshots:
                snapshot = snapshots[0]
                snapshot.interval_label = interval_label
                # Add to the active result tracker
                result = self._active_results.get(task.task_id)
                if result:
                    result.add_snapshot(snapshot)
                logger.info(
                    "Collected %s snapshot for %s on %s: close=%.8f vol=%.2f",
                    interval_label,
                    task.pair,
                    task.exchange,
                    snapshot.close,
                    snapshot.volume,
                )
                return snapshot
            return None
        except Exception as e:
            logger.error(
                "Failed to collect %s snapshot for %s on %s: %s",
                interval_label,
                task.pair,
                task.exchange,
                str(e),
            )
            return None

    def finalize_collection(self, task_id: str) -> CollectionResult | None:
        """Finalize and return the collection result for a task.

        Removes the result from active tracking after finalization to
        prevent memory leaks in long-running instances.

        Args:
            task_id: The task identifier.

        Returns:
            The finalized CollectionResult, or None if not found.
        """
        result = self._active_results.pop(task_id, None)
        if result:
            result.finalize()
            logger.info(
                "Finalized collection for %s: %d snapshots, "
                "high=%.8f, low=%.8f, vol=%.2f",
                task_id,
                len(result.snapshots),
                result.highest_price,
                result.lowest_price,
                result.total_volume,
            )
        return result

    def remove_result(self, task_id: str) -> None:
        """Remove a completed result from active tracking."""
        self._active_results.pop(task_id, None)
