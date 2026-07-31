"""Unit tests for the historical price collector plugin.

Tests are designed to pass without ccxt, sqlalchemy, or pytest-asyncio
installed by mocking all external dependencies and using asyncio.run()
for async test cases.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Models tests (uses stdlib dataclasses only)
# ---------------------------------------------------------------------------


class TestModels:
    """Test dataclass models for collection tasks and results."""

    def test_collection_task_creation(self) -> None:
        from hermes.plugins.historical_collector.models import (
            CollectionStatus,
            CollectionTask,
        )

        task = CollectionTask(
            token="SOL",
            exchange="binance",
            pair="SOL/USDT",
            intervals_remaining=["15m", "30m", "1h"],
            start_time=datetime(2024, 1, 1, tzinfo=UTC),
        )
        assert task.token == "SOL"
        assert task.exchange == "binance"
        assert task.pair == "SOL/USDT"
        assert task.status == CollectionStatus.PENDING
        assert len(task.intervals_remaining) == 3
        assert task.task_id != ""

    def test_collection_task_auto_id(self) -> None:
        from hermes.plugins.historical_collector.models import CollectionTask

        task = CollectionTask(
            token="ETH",
            exchange="okx",
            pair="ETH/USDT",
            start_time=datetime(2024, 6, 15, 10, 30, 0, tzinfo=UTC),
        )
        assert "okx" in task.task_id
        assert "ETH" in task.task_id

    def test_price_snapshot_creation(self) -> None:
        from hermes.plugins.historical_collector.models import PriceSnapshot

        snapshot = PriceSnapshot(
            timestamp=datetime(2024, 1, 1, tzinfo=UTC),
            open=100.0,
            high=110.0,
            low=95.0,
            close=105.0,
            volume=50000.0,
            interval_label="15m",
        )
        assert snapshot.open == 100.0
        assert snapshot.high == 110.0
        assert snapshot.low == 95.0
        assert snapshot.close == 105.0
        assert snapshot.volume == 50000.0
        assert snapshot.interval_label == "15m"

    def test_collection_result_add_snapshot(self) -> None:
        from hermes.plugins.historical_collector.models import (
            CollectionResult,
            PriceSnapshot,
        )

        result = CollectionResult(
            token="BTC",
            exchange="binance",
            pair="BTC/USDT",
            start_time=datetime(2024, 1, 1, tzinfo=UTC),
        )
        snap1 = PriceSnapshot(
            timestamp=datetime(2024, 1, 1, 0, 15, tzinfo=UTC),
            open=40000.0,
            high=41000.0,
            low=39500.0,
            close=40500.0,
            volume=1000.0,
        )
        snap2 = PriceSnapshot(
            timestamp=datetime(2024, 1, 1, 0, 30, tzinfo=UTC),
            open=40500.0,
            high=42000.0,
            low=40000.0,
            close=41500.0,
            volume=2000.0,
        )
        result.add_snapshot(snap1)
        result.add_snapshot(snap2)

        assert len(result.snapshots) == 2
        assert result.highest_price == 42000.0
        assert result.lowest_price == 39500.0
        assert result.total_volume == 3000.0

    def test_collection_result_finalize(self) -> None:
        from hermes.plugins.historical_collector.models import (
            CollectionResult,
            CollectionStatus,
            PriceSnapshot,
        )

        result = CollectionResult(
            token="SOL",
            exchange="kucoin",
            pair="SOL/USDT",
        )
        snap = PriceSnapshot(
            timestamp=datetime(2024, 1, 1, tzinfo=UTC),
            open=100.0,
            high=110.0,
            low=90.0,
            close=105.0,
            volume=500.0,
        )
        result.add_snapshot(snap)
        result.finalize()

        assert result.status == CollectionStatus.COMPLETED
        assert result.end_time is not None

    def test_collection_result_finalize_empty(self) -> None:
        from hermes.plugins.historical_collector.models import (
            CollectionResult,
            CollectionStatus,
        )

        result = CollectionResult(
            token="NEW",
            exchange="bybit",
            pair="NEW/USDT",
        )
        result.finalize()

        assert result.status == CollectionStatus.COMPLETED
        assert result.lowest_price == 0.0


# ---------------------------------------------------------------------------
# Collector tests (mock CCXT)
# ---------------------------------------------------------------------------


class TestPriceCollector:
    """Test the PriceCollector class with mocked CCXT."""

    def test_create_collection_task(self) -> None:
        from hermes.plugins.exchange_monitor.models import DetectedListing
        from hermes.plugins.historical_collector.collector import PriceCollector

        collector = PriceCollector()
        listing = DetectedListing(
            exchange="binance",
            symbol="NEW",
            trading_pair="NEW/USDT",
            base_currency="NEW",
            quote_currency="USDT",
            detected_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        task = collector.create_collection_task(listing)

        assert task.token == "NEW"
        assert task.exchange == "binance"
        assert task.pair == "NEW/USDT"
        assert len(task.intervals_remaining) == 6
        assert task.task_id in collector.active_results

    def test_fetch_ohlcv_success(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector

            collector = PriceCollector()

            mock_exchange = AsyncMock()
            # CCXT returns [timestamp_ms, open, high, low, close, volume]
            mock_exchange.fetch_ohlcv = AsyncMock(
                return_value=[
                    [1704067200000, 100.0, 110.0, 95.0, 105.0, 50000.0],
                ]
            )
            mock_exchange.close = AsyncMock()

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with (
                patch(
                    "hermes.plugins.historical_collector.collector.create_exchange_instance",
                    mock_create,
                ),
                patch(
                    "hermes.plugins.historical_collector.collector.close_exchange_instance",
                    mock_close,
                ),
            ):
                snapshots = await collector.fetch_ohlcv(
                    "binance", "SOL/USDT", timeframe="1m", limit=1
                )

            assert len(snapshots) == 1
            assert snapshots[0].open == 100.0
            assert snapshots[0].high == 110.0
            assert snapshots[0].low == 95.0
            assert snapshots[0].close == 105.0
            assert snapshots[0].volume == 50000.0

        run_async(_test())

    def test_fetch_ohlcv_retry_on_failure(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector

            collector = PriceCollector(max_retries=3, base_retry_delay=0.01)

            mock_exchange = AsyncMock()
            mock_exchange.fetch_ohlcv = AsyncMock(
                side_effect=[
                    RuntimeError("Network error"),
                    [[1704067200000, 100.0, 110.0, 95.0, 105.0, 50000.0]],
                ]
            )
            mock_exchange.close = AsyncMock()

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with (
                patch(
                    "hermes.plugins.historical_collector.collector.create_exchange_instance",
                    mock_create,
                ),
                patch(
                    "hermes.plugins.historical_collector.collector.close_exchange_instance",
                    mock_close,
                ),
            ):
                snapshots = await collector.fetch_ohlcv(
                    "binance", "SOL/USDT", timeframe="1m", limit=1
                )

            assert len(snapshots) == 1

        run_async(_test())

    def test_fetch_ohlcv_all_retries_fail(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector

            collector = PriceCollector(max_retries=2, base_retry_delay=0.01)

            mock_exchange = AsyncMock()
            mock_exchange.fetch_ohlcv = AsyncMock(side_effect=RuntimeError("Persistent error"))
            mock_exchange.close = AsyncMock()

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with (
                patch(
                    "hermes.plugins.historical_collector.collector.create_exchange_instance",
                    mock_create,
                ),
                patch(
                    "hermes.plugins.historical_collector.collector.close_exchange_instance",
                    mock_close,
                ),
            ):
                with pytest.raises(RuntimeError, match="Persistent error"):
                    await collector.fetch_ohlcv("binance", "SOL/USDT", timeframe="1m", limit=1)

        run_async(_test())

    def test_collect_at_interval(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.models import DetectedListing
            from hermes.plugins.historical_collector.collector import PriceCollector

            collector = PriceCollector()

            listing = DetectedListing(
                exchange="binance",
                symbol="TEST",
                trading_pair="TEST/USDT",
                base_currency="TEST",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            task = collector.create_collection_task(listing)

            mock_exchange = AsyncMock()
            mock_exchange.fetch_ohlcv = AsyncMock(
                return_value=[
                    [1704067200000, 50.0, 55.0, 48.0, 52.0, 10000.0],
                ]
            )
            mock_exchange.close = AsyncMock()

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with (
                patch(
                    "hermes.plugins.historical_collector.collector.create_exchange_instance",
                    mock_create,
                ),
                patch(
                    "hermes.plugins.historical_collector.collector.close_exchange_instance",
                    mock_close,
                ),
            ):
                snapshot = await collector.collect_at_interval(task, "15m")

            assert snapshot is not None
            assert snapshot.interval_label == "15m"
            assert snapshot.close == 52.0

            # Check result tracking
            result = collector.active_results[task.task_id]
            assert len(result.snapshots) == 1
            assert result.highest_price == 55.0
            assert result.lowest_price == 48.0

        run_async(_test())

    def test_finalize_collection(self) -> None:
        from hermes.plugins.exchange_monitor.models import DetectedListing
        from hermes.plugins.historical_collector.collector import PriceCollector
        from hermes.plugins.historical_collector.models import (
            CollectionStatus,
            PriceSnapshot,
        )

        collector = PriceCollector()
        listing = DetectedListing(
            exchange="okx",
            symbol="SOL",
            trading_pair="SOL/USDT",
            base_currency="SOL",
            quote_currency="USDT",
            detected_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        task = collector.create_collection_task(listing)

        # Add a snapshot manually to the result
        result = collector.active_results[task.task_id]
        result.add_snapshot(
            PriceSnapshot(
                timestamp=datetime(2024, 1, 1, tzinfo=UTC),
                open=100.0,
                high=110.0,
                low=90.0,
                close=105.0,
                volume=5000.0,
            )
        )

        finalized = collector.finalize_collection(task.task_id)
        assert finalized is not None
        assert finalized.status == CollectionStatus.COMPLETED
        assert finalized.end_time is not None

    def test_parse_intervals(self) -> None:
        from hermes.plugins.historical_collector.collector import parse_intervals

        result = parse_intervals("15m,30m,1h,4h,24h,7d")
        assert len(result) == 6
        assert result["15m"] == 15 * 60
        assert result["7d"] == 7 * 24 * 60 * 60

    def test_parse_intervals_unknown_ignored(self) -> None:
        from hermes.plugins.historical_collector.collector import parse_intervals

        result = parse_intervals("15m,INVALID,1h")
        assert len(result) == 2
        assert "15m" in result
        assert "1h" in result
        assert "INVALID" not in result


# ---------------------------------------------------------------------------
# Scheduler tests
# ---------------------------------------------------------------------------


class TestCollectionScheduler:
    """Test the CollectionScheduler queue logic."""

    def test_scheduler_starts_and_stops(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector
            from hermes.plugins.historical_collector.scheduler import (
                CollectionScheduler,
            )

            collector = PriceCollector()
            scheduler = CollectionScheduler(
                collector=collector,
                rate_limit_calls=5,
                rate_limit_period=60.0,
            )

            await scheduler.start()
            assert scheduler.is_running is True

            await asyncio.sleep(0.1)
            await scheduler.stop()
            assert scheduler.is_running is False

        run_async(_test())

    def test_schedule_collection_adds_to_queue(self) -> None:
        from hermes.plugins.historical_collector.collector import PriceCollector
        from hermes.plugins.historical_collector.models import CollectionTask
        from hermes.plugins.historical_collector.scheduler import (
            CollectionScheduler,
        )

        collector = PriceCollector()
        scheduler = CollectionScheduler(collector=collector)

        task = CollectionTask(
            token="SOL",
            exchange="binance",
            pair="SOL/USDT",
            intervals_remaining=["15m", "30m", "1h"],
            start_time=datetime(2024, 1, 1, tzinfo=UTC),
        )

        scheduler.schedule_collection(task)
        assert scheduler.queue_size == 3
        assert task.task_id in scheduler.pending_tasks

    def test_process_next_when_due(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector
            from hermes.plugins.historical_collector.models import (
                CollectionTask,
            )
            from hermes.plugins.historical_collector.scheduler import (
                CollectionScheduler,
            )

            collector = PriceCollector()
            # Mock the collect_at_interval method
            collector.collect_at_interval = AsyncMock(return_value=None)

            scheduler = CollectionScheduler(collector=collector)

            # Create task with past start time so intervals are already due
            task = CollectionTask(
                token="TEST",
                exchange="binance",
                pair="TEST/USDT",
                intervals_remaining=["15m"],
                start_time=datetime(2020, 1, 1, tzinfo=UTC),
            )

            # Initialize result
            from hermes.plugins.historical_collector.models import CollectionResult

            collector._active_results[task.task_id] = CollectionResult(
                token=task.token,
                exchange=task.exchange,
                pair=task.pair,
                start_time=task.start_time,
            )

            scheduler.schedule_collection(task)
            assert scheduler.queue_size == 1

            processed = await scheduler.process_next()
            assert processed is True
            assert scheduler.queue_size == 0

        run_async(_test())

    def test_process_next_not_yet_due(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector
            from hermes.plugins.historical_collector.models import CollectionTask
            from hermes.plugins.historical_collector.scheduler import (
                CollectionScheduler,
            )

            collector = PriceCollector()
            scheduler = CollectionScheduler(collector=collector)

            # Far-future start time
            task = CollectionTask(
                token="TEST",
                exchange="binance",
                pair="TEST/USDT",
                intervals_remaining=["7d"],
                start_time=datetime(2099, 1, 1, tzinfo=UTC),
            )
            scheduler.schedule_collection(task)

            processed = await scheduler.process_next()
            assert processed is False

        run_async(_test())

    def test_process_next_empty_queue(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.collector import PriceCollector
            from hermes.plugins.historical_collector.scheduler import (
                CollectionScheduler,
            )

            collector = PriceCollector()
            scheduler = CollectionScheduler(collector=collector)

            processed = await scheduler.process_next()
            assert processed is False

        run_async(_test())


# ---------------------------------------------------------------------------
# Rate limiter tests
# ---------------------------------------------------------------------------


class TestCollectionRateLimiter:
    """Test the collection rate limiter."""

    def test_rate_limiter_allows_within_limit(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.scheduler import (
                CollectionRateLimiter,
            )

            limiter = CollectionRateLimiter(max_calls=5, period_seconds=1.0)
            for _ in range(5):
                await limiter.acquire()

        run_async(_test())

    def test_rate_limiter_blocks_over_limit(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.scheduler import (
                CollectionRateLimiter,
            )

            limiter = CollectionRateLimiter(max_calls=2, period_seconds=0.5)
            await limiter.acquire()
            await limiter.acquire()

            start = time.monotonic()
            await limiter.acquire()
            elapsed = time.monotonic() - start
            assert elapsed >= 0.3

        run_async(_test())

    def test_rate_limiter_properties(self) -> None:
        from hermes.plugins.historical_collector.scheduler import (
            CollectionRateLimiter,
        )

        limiter = CollectionRateLimiter(max_calls=10, period_seconds=30.0)
        assert limiter.max_calls == 10
        assert limiter.period_seconds == 30.0


# ---------------------------------------------------------------------------
# Persistence tests
# ---------------------------------------------------------------------------


class TestCollectionPersistence:
    """Test the persistence bridge from dataclasses to ORM models."""

    def test_snapshot_to_historical_price(self) -> None:
        from hermes.plugins.historical_collector.models import PriceSnapshot
        from hermes.plugins.historical_collector.persistence import (
            CollectionPersistence,
        )

        persistence = CollectionPersistence()
        snapshot = PriceSnapshot(
            timestamp=datetime(2024, 1, 1, tzinfo=UTC),
            open=100.0,
            high=110.0,
            low=95.0,
            close=105.0,
            volume=50000.0,
            interval_label="1h",
        )
        price = persistence.snapshot_to_historical_price(
            snapshot=snapshot,
            exchange="binance",
            pair="SOL/USDT",
            token_id=1,
            timeframe="1h",
        )
        assert price.exchange == "binance"
        assert price.trading_pair == "SOL/USDT"
        assert price.token_id == 1
        assert price.timeframe == "1h"
        assert float(price.open_price) == 100.0
        assert float(price.high_price) == 110.0
        assert float(price.low_price) == 95.0
        assert float(price.close_price) == 105.0
        assert float(price.volume) == 50000.0
        assert price.candle_timestamp == datetime(2024, 1, 1, tzinfo=UTC)

    def test_snapshot_to_historical_volume(self) -> None:
        from hermes.plugins.historical_collector.models import PriceSnapshot
        from hermes.plugins.historical_collector.persistence import (
            CollectionPersistence,
        )

        persistence = CollectionPersistence()
        snapshot = PriceSnapshot(
            timestamp=datetime(2024, 1, 1, tzinfo=UTC),
            open=100.0,
            high=110.0,
            low=95.0,
            close=105.0,
            volume=50000.0,
            interval_label="4h",
        )
        volume = persistence.snapshot_to_historical_volume(
            snapshot=snapshot,
            exchange="okx",
            pair="BTC/USDT",
            token_id=2,
            timeframe="4h",
        )
        assert volume.exchange == "okx"
        assert volume.trading_pair == "BTC/USDT"
        assert volume.token_id == 2
        assert volume.timeframe == "4h"
        assert float(volume.volume) == 50000.0
        assert volume.volume_timestamp == datetime(2024, 1, 1, tzinfo=UTC)

    def test_result_to_orm_models(self) -> None:
        from hermes.plugins.historical_collector.models import (
            CollectionResult,
            PriceSnapshot,
        )
        from hermes.plugins.historical_collector.persistence import (
            CollectionPersistence,
        )

        persistence = CollectionPersistence()
        result = CollectionResult(
            token="SOL",
            exchange="binance",
            pair="SOL/USDT",
            start_time=datetime(2024, 1, 1, tzinfo=UTC),
        )
        result.add_snapshot(
            PriceSnapshot(
                timestamp=datetime(2024, 1, 1, 0, 15, tzinfo=UTC),
                open=100.0,
                high=110.0,
                low=95.0,
                close=105.0,
                volume=1000.0,
                interval_label="15m",
            )
        )
        result.add_snapshot(
            PriceSnapshot(
                timestamp=datetime(2024, 1, 1, 0, 30, tzinfo=UTC),
                open=105.0,
                high=115.0,
                low=100.0,
                close=112.0,
                volume=2000.0,
                interval_label="30m",
            )
        )

        prices, volumes = persistence.result_to_orm_models(result, token_id=5)
        assert len(prices) == 2
        assert len(volumes) == 2
        assert prices[0].token_id == 5
        assert prices[0].timeframe == "15m"
        assert prices[1].timeframe == "30m"

    def test_persist_without_session_raises(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector.models import CollectionResult
            from hermes.plugins.historical_collector.persistence import (
                CollectionPersistence,
            )

            persistence = CollectionPersistence(session_factory=None)
            result = CollectionResult(
                token="X",
                exchange="binance",
                pair="X/USDT",
            )
            with pytest.raises(RuntimeError, match="session_factory"):
                await persistence.persist(result)

        run_async(_test())


# ---------------------------------------------------------------------------
# Plugin class tests
# ---------------------------------------------------------------------------


class TestHistoricalCollectorPlugin:
    """Test the HistoricalCollectorPlugin class."""

    def test_plugin_extends_hermes_plugin(self) -> None:
        from hermes.core.plugin import HermesPlugin
        from hermes.plugins.historical_collector import HistoricalCollectorPlugin

        plugin = HistoricalCollectorPlugin()
        assert isinstance(plugin, HermesPlugin)

    def test_plugin_properties(self) -> None:
        from hermes.plugins.historical_collector import HistoricalCollectorPlugin

        plugin = HistoricalCollectorPlugin()
        assert plugin.name == "Historical Collector"
        assert plugin.version == "0.1.0"

    def test_plugin_initialize(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector import (
                HistoricalCollectorPlugin,
            )

            plugin = HistoricalCollectorPlugin(
                intervals_str="15m,30m,1h",
                rate_limit_calls=10,
                rate_limit_period=30.0,
            )
            await plugin.initialize()
            assert plugin.scheduler is not None
            assert plugin.collector is not None
            assert plugin.persistence is not None

        run_async(_test())

    def test_plugin_start_without_init_raises(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector import (
                HistoricalCollectorPlugin,
            )

            plugin = HistoricalCollectorPlugin()
            with pytest.raises(RuntimeError, match="must be initialized"):
                await plugin.start()

        run_async(_test())

    def test_plugin_health_check_before_start(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector import (
                HistoricalCollectorPlugin,
            )

            plugin = HistoricalCollectorPlugin()
            assert await plugin.health_check() is False

        run_async(_test())

    def test_plugin_lifecycle(self) -> None:
        async def _test() -> None:
            from hermes.plugins.historical_collector import (
                HistoricalCollectorPlugin,
            )

            plugin = HistoricalCollectorPlugin(
                intervals_str="15m,1h",
                rate_limit_calls=5,
                rate_limit_period=10.0,
            )
            await plugin.initialize()
            await plugin.start()
            assert await plugin.health_check() is True

            await plugin.stop()
            assert await plugin.health_check() is False

        run_async(_test())

    def test_plugin_on_listing_detected(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.models import DetectedListing
            from hermes.plugins.historical_collector import (
                HistoricalCollectorPlugin,
            )

            plugin = HistoricalCollectorPlugin(intervals_str="15m,30m")
            await plugin.initialize()

            listing = DetectedListing(
                exchange="binance",
                symbol="NEW",
                trading_pair="NEW/USDT",
                base_currency="NEW",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )

            await plugin.on_listing_detected(listing)

            assert plugin.scheduler is not None
            assert plugin.scheduler.queue_size == 2
            assert len(plugin.scheduler.pending_tasks) == 1

        run_async(_test())

    def test_plugin_on_listing_not_initialized(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.models import DetectedListing
            from hermes.plugins.historical_collector import (
                HistoricalCollectorPlugin,
            )

            plugin = HistoricalCollectorPlugin()

            listing = DetectedListing(
                exchange="binance",
                symbol="NEW",
                trading_pair="NEW/USDT",
                base_currency="NEW",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            # Should not raise, just log warning
            await plugin.on_listing_detected(listing)

        run_async(_test())

    def test_plugin_repr(self) -> None:
        from hermes.plugins.historical_collector import HistoricalCollectorPlugin

        plugin = HistoricalCollectorPlugin()
        repr_str = repr(plugin)
        assert "HistoricalCollectorPlugin" in repr_str
        assert "Historical Collector" in repr_str
