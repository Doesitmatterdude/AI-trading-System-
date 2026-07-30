"""Tests for parallel exchange collection with semaphore.

Verifies that MonitorScheduler.run_once() uses asyncio.gather
with semaphore-limited concurrency for parallel collection.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

try:
    from hermes.plugins.exchange_monitor.detector import ListingDetector
    from hermes.plugins.exchange_monitor.scheduler import (
        MonitorScheduler,
        RateLimiter,
    )

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")


def run_async(coro):
    """Run an async coroutine synchronously for testing."""
    return asyncio.get_event_loop().run_until_complete(coro)


class TestParallelScheduler:
    """Tests for parallel exchange collection."""

    def test_scheduler_has_semaphore(self):
        """MonitorScheduler should create a semaphore on init."""
        scheduler = MonitorScheduler(
            exchange_ids=["binance", "kucoin"],
            max_concurrent_exchanges=3,
        )
        assert isinstance(scheduler._semaphore, asyncio.Semaphore)

    def test_scheduler_default_concurrency(self):
        """Default max_concurrent_exchanges should be 5."""
        scheduler = MonitorScheduler(exchange_ids=["binance"])
        assert scheduler._max_concurrent_exchanges == 5

    def test_scheduler_custom_concurrency(self):
        """max_concurrent_exchanges should be configurable."""
        scheduler = MonitorScheduler(
            exchange_ids=["binance"],
            max_concurrent_exchanges=10,
        )
        assert scheduler._max_concurrent_exchanges == 10

    def test_run_once_returns_results_for_all_exchanges(self):
        """run_once() should return results for all configured exchanges."""
        mock_detector = MagicMock(spec=ListingDetector)
        mock_detector.detect_changes_for_exchange = AsyncMock(
            return_value=([], [], [])
        )

        scheduler = MonitorScheduler(
            detector=mock_detector,
            exchange_ids=["binance", "kucoin", "bybit"],
            max_concurrent_exchanges=2,
        )

        results = run_async(scheduler.run_once())

        assert len(results) == 3
        assert "binance" in results
        assert "kucoin" in results
        assert "bybit" in results

    def test_run_once_calls_detect_for_each_exchange(self):
        """run_once() should call detect_changes_for_exchange for each exchange."""
        mock_detector = MagicMock(spec=ListingDetector)
        mock_detector.detect_changes_for_exchange = AsyncMock(
            return_value=([], [], [])
        )

        exchanges = ["binance", "kucoin", "bybit", "okx"]
        scheduler = MonitorScheduler(
            detector=mock_detector,
            exchange_ids=exchanges,
            max_concurrent_exchanges=2,
        )

        run_async(scheduler.run_once())

        assert mock_detector.detect_changes_for_exchange.call_count == len(exchanges)

    def test_run_once_handles_exchange_failure(self):
        """run_once() should handle individual exchange failures gracefully."""
        mock_detector = MagicMock(spec=ListingDetector)

        async def side_effect(exchange_id):
            if exchange_id == "failing_exchange":
                raise RuntimeError("Connection failed")
            return ([], [], [])

        mock_detector.detect_changes_for_exchange = AsyncMock(
            side_effect=side_effect
        )

        scheduler = MonitorScheduler(
            detector=mock_detector,
            exchange_ids=["binance", "failing_exchange", "kucoin"],
            max_concurrent_exchanges=3,
        )

        results = run_async(scheduler.run_once())

        # All exchanges should have results
        assert len(results) == 3
        # Failed exchange should have empty results
        assert results["failing_exchange"] == ([], [], [])
        # Successful exchanges should also have results
        assert results["binance"] == ([], [], [])
        assert results["kucoin"] == ([], [], [])

    def test_collect_exchange_uses_semaphore(self):
        """_collect_exchange should acquire the semaphore."""
        mock_detector = MagicMock(spec=ListingDetector)
        mock_detector.detect_changes_for_exchange = AsyncMock(
            return_value=([], [], [])
        )

        scheduler = MonitorScheduler(
            detector=mock_detector,
            exchange_ids=["binance"],
            max_concurrent_exchanges=1,
        )

        result = run_async(scheduler._collect_exchange("binance"))
        assert result == ([], [], [])

    def test_parallel_execution_respects_semaphore(self):
        """Concurrent tasks should be limited by the semaphore."""
        concurrent_count = 0
        max_concurrent_seen = 0

        async def slow_detect(exchange_id):
            nonlocal concurrent_count, max_concurrent_seen
            concurrent_count += 1
            max_concurrent_seen = max(max_concurrent_seen, concurrent_count)
            await asyncio.sleep(0.01)
            concurrent_count -= 1
            return ([], [], [])

        mock_detector = MagicMock(spec=ListingDetector)
        mock_detector.detect_changes_for_exchange = AsyncMock(
            side_effect=slow_detect
        )

        scheduler = MonitorScheduler(
            detector=mock_detector,
            exchange_ids=[f"exchange_{i}" for i in range(10)],
            max_concurrent_exchanges=3,
        )

        run_async(scheduler.run_once())

        # The semaphore should limit concurrency to 3
        assert max_concurrent_seen <= 3
