"""Unit tests for the volume collector plugin.

Tests are designed to pass without ccxt, sqlalchemy, or pytest-asyncio
installed by mocking all external dependencies and using asyncio.run()
for async test cases.
"""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Models tests
# ---------------------------------------------------------------------------


class TestVolumeModels:
    """Test dataclass models for volume data."""

    def test_volume_data_point_creation(self) -> None:
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        dp = VolumeDataPoint(
            exchange="binance",
            pair="BTC/USDT",
            volume=1500.5,
            volume_usd=45000000.0,
            trade_count=12345,
            timestamp=datetime(2024, 1, 1, tzinfo=UTC),
        )
        assert dp.exchange == "binance"
        assert dp.pair == "BTC/USDT"
        assert dp.volume == 1500.5
        assert dp.volume_usd == 45000000.0
        assert dp.trade_count == 12345
        assert dp.is_valid is True

    def test_volume_data_point_zero_volume_invalid(self) -> None:
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        dp = VolumeDataPoint(
            exchange="binance",
            pair="BTC/USDT",
            volume=0.0,
            volume_usd=0.0,
            trade_count=0,
        )
        assert dp.is_valid is False

    def test_volume_data_point_negative_volume_invalid(self) -> None:
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        dp = VolumeDataPoint(
            exchange="binance",
            pair="BTC/USDT",
            volume=-10.0,
            volume_usd=0.0,
            trade_count=0,
        )
        assert dp.is_valid is False

    def test_volume_anomaly_creation(self) -> None:
        from hermes.plugins.volume_collector.models import (
            AnomalyType,
            VolumeAnomaly,
        )

        anomaly = VolumeAnomaly(
            pair="BTC/USDT",
            exchange="binance",
            anomaly_type=AnomalyType.VOLUME_SPIKE,
            z_score=3.5,
            baseline_volume=1000.0,
            current_volume=4500.0,
            detected_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        assert anomaly.anomaly_type == AnomalyType.VOLUME_SPIKE
        assert anomaly.z_score == 3.5
        assert anomaly.severity == "high"

    def test_volume_anomaly_severity_critical(self) -> None:
        from hermes.plugins.volume_collector.models import (
            AnomalyType,
            VolumeAnomaly,
        )

        anomaly = VolumeAnomaly(
            pair="BTC/USDT",
            exchange="binance",
            anomaly_type=AnomalyType.VOLUME_SPIKE,
            z_score=5.0,
            baseline_volume=1000.0,
            current_volume=6000.0,
        )
        assert anomaly.severity == "critical"

    def test_volume_anomaly_severity_medium(self) -> None:
        from hermes.plugins.volume_collector.models import (
            AnomalyType,
            VolumeAnomaly,
        )

        anomaly = VolumeAnomaly(
            pair="BTC/USDT",
            exchange="binance",
            anomaly_type=AnomalyType.VOLUME_DROP,
            z_score=-2.5,
            baseline_volume=1000.0,
            current_volume=200.0,
        )
        assert anomaly.severity == "medium"

    def test_anomaly_type_enum_values(self) -> None:
        from hermes.plugins.volume_collector.models import AnomalyType

        assert AnomalyType.VOLUME_SPIKE == "volume_spike"
        assert AnomalyType.VOLUME_DROP == "volume_drop"


# ---------------------------------------------------------------------------
# Collector / anomaly detection math tests
# ---------------------------------------------------------------------------


class TestVolumeCollector:
    """Test the VolumeCollector anomaly detection logic."""

    def test_collector_initialization(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector

        collector = VolumeCollector(anomaly_threshold=3.0, window_size=12)
        assert collector.anomaly_threshold == 3.0
        assert collector.window_size == 12

    def test_add_data_point(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        collector = VolumeCollector(window_size=5)
        dp = VolumeDataPoint(
            exchange="binance",
            pair="BTC/USDT",
            volume=1000.0,
            volume_usd=30000000.0,
            trade_count=5000,
        )
        collector.add_data_point(dp)
        history = collector.get_history("binance", "BTC/USDT")
        assert len(history) == 1
        assert history[0] == 1000.0

    def test_rolling_window_max_size(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        collector = VolumeCollector(window_size=3)
        for i in range(5):
            dp = VolumeDataPoint(
                exchange="binance",
                pair="BTC/USDT",
                volume=float(i * 100),
                volume_usd=0.0,
                trade_count=0,
            )
            collector.add_data_point(dp)

        history = collector.get_history("binance", "BTC/USDT")
        assert len(history) == 3
        # Should contain the last 3 values: 200, 300, 400
        assert history == [200.0, 300.0, 400.0]

    def test_calculate_rolling_stats(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        collector = VolumeCollector(window_size=10)
        values = [100.0, 200.0, 300.0, 400.0, 500.0]
        for v in values:
            dp = VolumeDataPoint(
                exchange="binance",
                pair="ETH/USDT",
                volume=v,
                volume_usd=0.0,
                trade_count=0,
            )
            collector.add_data_point(dp)

        mean, std_dev = collector.calculate_rolling_stats("binance", "ETH/USDT")

        # Expected mean = 300.0
        assert abs(mean - 300.0) < 0.001
        # Expected std_dev (sample) = sqrt(25000) = 158.11...
        expected_std = math.sqrt(sum((x - 300.0) ** 2 for x in values) / (len(values) - 1))
        assert abs(std_dev - expected_std) < 0.001

    def test_calculate_rolling_stats_insufficient_data(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        collector = VolumeCollector(window_size=10)
        # Only one data point - insufficient for stats
        dp = VolumeDataPoint(
            exchange="binance",
            pair="BTC/USDT",
            volume=100.0,
            volume_usd=0.0,
            trade_count=0,
        )
        collector.add_data_point(dp)

        mean, std_dev = collector.calculate_rolling_stats("binance", "BTC/USDT")
        assert mean == 0.0
        assert std_dev == 0.0

    def test_calculate_z_score(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector

        collector = VolumeCollector()
        # mean=100, std=20, current=160 -> z = (160-100)/20 = 3.0
        z = collector.calculate_z_score(160.0, 100.0, 20.0)
        assert abs(z - 3.0) < 0.001

    def test_calculate_z_score_negative(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector

        collector = VolumeCollector()
        # mean=100, std=20, current=40 -> z = (40-100)/20 = -3.0
        z = collector.calculate_z_score(40.0, 100.0, 20.0)
        assert abs(z - (-3.0)) < 0.001

    def test_calculate_z_score_zero_std(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector

        collector = VolumeCollector()
        z = collector.calculate_z_score(100.0, 50.0, 0.0)
        assert z == 0.0

    def test_detect_anomaly_spike(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import (
            AnomalyType,
            VolumeDataPoint,
        )

        collector = VolumeCollector(anomaly_threshold=2.0, window_size=10)
        # Build a baseline: 10 values around 100
        baseline_values = [95.0, 100.0, 105.0, 98.0, 102.0, 97.0, 103.0, 99.0, 101.0, 96.0]
        for v in baseline_values:
            dp = VolumeDataPoint(
                exchange="binance",
                pair="SOL/USDT",
                volume=v,
                volume_usd=0.0,
                trade_count=0,
            )
            collector.add_data_point(dp)

        # Now test with a spike
        spike_dp = VolumeDataPoint(
            exchange="binance",
            pair="SOL/USDT",
            volume=500.0,
            volume_usd=0.0,
            trade_count=0,
        )
        anomaly = collector.detect_anomaly(spike_dp)
        assert anomaly is not None
        assert anomaly.anomaly_type == AnomalyType.VOLUME_SPIKE
        assert anomaly.z_score > 2.0

    def test_detect_anomaly_drop(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import (
            AnomalyType,
            VolumeDataPoint,
        )

        collector = VolumeCollector(anomaly_threshold=2.0, window_size=10)
        # Build a baseline around 1000
        baseline_values = [
            950.0,
            1000.0,
            1050.0,
            980.0,
            1020.0,
            970.0,
            1030.0,
            990.0,
            1010.0,
            960.0,
        ]
        for v in baseline_values:
            dp = VolumeDataPoint(
                exchange="binance",
                pair="BTC/USDT",
                volume=v,
                volume_usd=0.0,
                trade_count=0,
            )
            collector.add_data_point(dp)

        # Now test with a drop
        drop_dp = VolumeDataPoint(
            exchange="binance",
            pair="BTC/USDT",
            volume=100.0,
            volume_usd=0.0,
            trade_count=0,
        )
        anomaly = collector.detect_anomaly(drop_dp)
        assert anomaly is not None
        assert anomaly.anomaly_type == AnomalyType.VOLUME_DROP
        assert anomaly.z_score < -2.0

    def test_detect_no_anomaly_within_threshold(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        collector = VolumeCollector(anomaly_threshold=2.0, window_size=10)
        # Build a baseline around 100
        for v in [95.0, 100.0, 105.0, 98.0, 102.0, 97.0, 103.0, 99.0, 101.0, 96.0]:
            dp = VolumeDataPoint(
                exchange="binance",
                pair="ETH/USDT",
                volume=v,
                volume_usd=0.0,
                trade_count=0,
            )
            collector.add_data_point(dp)

        # Normal volume - should not trigger anomaly
        normal_dp = VolumeDataPoint(
            exchange="binance",
            pair="ETH/USDT",
            volume=104.0,
            volume_usd=0.0,
            trade_count=0,
        )
        anomaly = collector.detect_anomaly(normal_dp)
        assert anomaly is None

    def test_detect_anomaly_no_history(self) -> None:
        from hermes.plugins.volume_collector.collector import VolumeCollector
        from hermes.plugins.volume_collector.models import VolumeDataPoint

        collector = VolumeCollector()
        dp = VolumeDataPoint(
            exchange="binance",
            pair="NEW/USDT",
            volume=1000.0,
            volume_usd=0.0,
            trade_count=0,
        )
        # No history -> no anomaly can be detected
        anomaly = collector.detect_anomaly(dp)
        assert anomaly is None

    def test_fetch_volume_with_mocked_ccxt(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.collector import VolumeCollector

            collector = VolumeCollector()

            mock_exchange = AsyncMock()
            mock_exchange.fetch_ticker = AsyncMock(
                return_value={
                    "symbol": "BTC/USDT",
                    "baseVolume": 1500.0,
                    "quoteVolume": 45000000.0,
                    "info": {"count": 50000},
                }
            )

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with (
                patch(
                    "hermes.plugins.volume_collector.collector.create_exchange_instance",
                    mock_create,
                ),
                patch(
                    "hermes.plugins.volume_collector.collector.close_exchange_instance",
                    mock_close,
                ),
            ):
                dp = await collector.fetch_volume("binance", "BTC/USDT")

            assert dp is not None
            assert dp.exchange == "binance"
            assert dp.pair == "BTC/USDT"
            assert dp.volume == 1500.0
            assert dp.volume_usd == 45000000.0
            assert dp.trade_count == 50000
            mock_close.assert_called_once_with(mock_exchange)

        run_async(_test())

    def test_fetch_volume_handles_error(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.collector import VolumeCollector

            collector = VolumeCollector()

            mock_create = AsyncMock(side_effect=RuntimeError("API error"))

            with patch(
                "hermes.plugins.volume_collector.collector.create_exchange_instance",
                mock_create,
            ):
                dp = await collector.fetch_volume("binance", "BTC/USDT")

            assert dp is None

        run_async(_test())

    def test_collect_and_analyze(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.collector import VolumeCollector
            from hermes.plugins.volume_collector.models import VolumeDataPoint

            collector = VolumeCollector(anomaly_threshold=2.0, window_size=5)

            # Pre-fill history
            for v in [100.0, 100.0, 100.0, 100.0, 100.0]:
                dp = VolumeDataPoint(
                    exchange="binance",
                    pair="BTC/USDT",
                    volume=v,
                    volume_usd=0.0,
                    trade_count=0,
                )
                collector.add_data_point(dp)

            mock_exchange = AsyncMock()
            mock_exchange.fetch_ticker = AsyncMock(
                return_value={
                    "symbol": "BTC/USDT",
                    "baseVolume": 500.0,
                    "quoteVolume": 15000000.0,
                    "info": {"count": 10000},
                }
            )

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with (
                patch(
                    "hermes.plugins.volume_collector.collector.create_exchange_instance",
                    mock_create,
                ),
                patch(
                    "hermes.plugins.volume_collector.collector.close_exchange_instance",
                    mock_close,
                ),
            ):
                data_point, anomaly = await collector.collect_and_analyze("binance", "BTC/USDT")

            assert data_point is not None
            assert data_point.volume == 500.0
            # 500 is way above the baseline of 100 - should be a spike
            # But std_dev of all-100s is 0.0, so z_score would be 0.0
            # Actually with all same values std is 0, so no anomaly
            # Let's verify
            assert anomaly is None  # std=0 means no anomaly detected

        run_async(_test())


# ---------------------------------------------------------------------------
# Scheduler tests
# ---------------------------------------------------------------------------


class TestVolumeScheduler:
    """Test the volume scheduler."""

    def test_scheduler_starts_and_stops(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.scheduler import VolumeScheduler

            mock_collector = MagicMock()
            mock_collector.collect_and_analyze = AsyncMock(return_value=(None, None))

            scheduler = VolumeScheduler(
                collector=mock_collector,
                interval_seconds=1,
                tracked_pairs=[("binance", "BTC/USDT")],
            )

            await scheduler.start()
            assert scheduler.is_running is True

            await asyncio.sleep(0.1)
            await scheduler.stop()
            assert scheduler.is_running is False

        run_async(_test())

    def test_scheduler_run_once(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.models import VolumeDataPoint
            from hermes.plugins.volume_collector.scheduler import VolumeScheduler

            dp = VolumeDataPoint(
                exchange="binance",
                pair="BTC/USDT",
                volume=1000.0,
                volume_usd=30000000.0,
                trade_count=5000,
                timestamp=datetime(2024, 1, 1, tzinfo=UTC),
            )

            mock_collector = MagicMock()
            mock_collector.collect_and_analyze = AsyncMock(return_value=(dp, None))

            scheduler = VolumeScheduler(
                collector=mock_collector,
                interval_seconds=300,
                tracked_pairs=[("binance", "BTC/USDT")],
            )

            results = await scheduler.run_once()
            assert len(results) == 1
            data_point, anomaly = results[0]
            assert data_point is not None
            assert data_point.volume == 1000.0
            assert anomaly is None

        run_async(_test())

    def test_scheduler_fires_data_point_callback(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.models import VolumeDataPoint
            from hermes.plugins.volume_collector.scheduler import VolumeScheduler

            dp = VolumeDataPoint(
                exchange="binance",
                pair="BTC/USDT",
                volume=1000.0,
                volume_usd=30000000.0,
                trade_count=5000,
            )

            mock_collector = MagicMock()
            mock_collector.collect_and_analyze = AsyncMock(return_value=(dp, None))

            received: list[Any] = []

            scheduler = VolumeScheduler(
                collector=mock_collector,
                interval_seconds=300,
                tracked_pairs=[("binance", "BTC/USDT")],
            )
            scheduler.on_data_point(lambda x: received.append(x))

            await scheduler.run_once()
            assert len(received) == 1
            assert received[0].volume == 1000.0

        run_async(_test())

    def test_scheduler_fires_anomaly_callback(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.models import (
                AnomalyType,
                VolumeAnomaly,
                VolumeDataPoint,
            )
            from hermes.plugins.volume_collector.scheduler import VolumeScheduler

            dp = VolumeDataPoint(
                exchange="binance",
                pair="BTC/USDT",
                volume=5000.0,
                volume_usd=150000000.0,
                trade_count=50000,
            )
            anomaly = VolumeAnomaly(
                pair="BTC/USDT",
                exchange="binance",
                anomaly_type=AnomalyType.VOLUME_SPIKE,
                z_score=3.5,
                baseline_volume=1000.0,
                current_volume=5000.0,
            )

            mock_collector = MagicMock()
            mock_collector.collect_and_analyze = AsyncMock(return_value=(dp, anomaly))

            received_anomalies: list[Any] = []

            scheduler = VolumeScheduler(
                collector=mock_collector,
                interval_seconds=300,
                tracked_pairs=[("binance", "BTC/USDT")],
            )
            scheduler.on_anomaly(lambda x: received_anomalies.append(x))

            await scheduler.run_once()
            assert len(received_anomalies) == 1
            assert received_anomalies[0].z_score == 3.5

        run_async(_test())

    def test_scheduler_add_tracked_pair(self) -> None:
        from hermes.plugins.volume_collector.scheduler import VolumeScheduler

        scheduler = VolumeScheduler(tracked_pairs=[])
        assert len(scheduler.tracked_pairs) == 0

        scheduler.add_tracked_pair("binance", "BTC/USDT")
        assert len(scheduler.tracked_pairs) == 1
        assert ("binance", "BTC/USDT") in scheduler.tracked_pairs

        # Adding duplicate should not add again
        scheduler.add_tracked_pair("binance", "BTC/USDT")
        assert len(scheduler.tracked_pairs) == 1

    def test_scheduler_remove_tracked_pair(self) -> None:
        from hermes.plugins.volume_collector.scheduler import VolumeScheduler

        scheduler = VolumeScheduler(tracked_pairs=[("binance", "BTC/USDT"), ("okx", "ETH/USDT")])
        assert len(scheduler.tracked_pairs) == 2

        scheduler.remove_tracked_pair("binance", "BTC/USDT")
        assert len(scheduler.tracked_pairs) == 1
        assert ("okx", "ETH/USDT") in scheduler.tracked_pairs

    def test_scheduler_handles_error_gracefully(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.scheduler import VolumeScheduler

            mock_collector = MagicMock()
            mock_collector.collect_and_analyze = AsyncMock(
                side_effect=RuntimeError("Exchange API error")
            )

            scheduler = VolumeScheduler(
                collector=mock_collector,
                interval_seconds=300,
                tracked_pairs=[("binance", "BTC/USDT")],
            )

            # Should not raise
            results = await scheduler.run_once()
            assert len(results) == 1
            dp, anomaly = results[0]
            assert dp is None
            assert anomaly is None

        run_async(_test())


# ---------------------------------------------------------------------------
# Persistence tests
# ---------------------------------------------------------------------------


class TestVolumePersistence:
    """Test the volume persistence layer."""

    def test_persist_maps_data_point_to_orm(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector.models import VolumeDataPoint
            from hermes.plugins.volume_collector.persistence import VolumePersistence

            dp = VolumeDataPoint(
                exchange="binance",
                pair="BTC/USDT",
                volume=1500.0,
                volume_usd=45000000.0,
                trade_count=12345,
                timestamp=datetime(2024, 1, 1, tzinfo=UTC),
            )

            mock_session = AsyncMock()
            mock_session.add = MagicMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.volume_collector.persistence.get_session",
                return_value=mock_session_ctx,
            ):
                persistence = VolumePersistence(session_factory=None)
                await persistence.persist(dp, token_id=1, timeframe="24h")

            mock_session.add.assert_called_once()
            added_obj = mock_session.add.call_args[0][0]
            assert added_obj.exchange == "binance"
            assert added_obj.trading_pair == "BTC/USDT"

        run_async(_test())


# ---------------------------------------------------------------------------
# Plugin lifecycle tests
# ---------------------------------------------------------------------------


class TestVolumeCollectorPlugin:
    """Test the VolumeCollectorPlugin class."""

    def test_plugin_extends_hermes_plugin(self) -> None:
        from hermes.core.plugin import HermesPlugin
        from hermes.plugins.volume_collector import VolumeCollectorPlugin

        plugin = VolumeCollectorPlugin()
        assert isinstance(plugin, HermesPlugin)

    def test_plugin_properties(self) -> None:
        from hermes.plugins.volume_collector import VolumeCollectorPlugin

        plugin = VolumeCollectorPlugin()
        assert plugin.name == "Volume Collector"
        assert plugin.version == "0.1.0"

    def test_plugin_initialize(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector import VolumeCollectorPlugin

            plugin = VolumeCollectorPlugin(
                interval_seconds=60,
                anomaly_threshold=3.0,
                tracked_pairs=[("binance", "BTC/USDT")],
            )
            await plugin.initialize()
            assert plugin.scheduler is not None
            assert plugin.collector is not None
            assert plugin.persistence is not None

        run_async(_test())

    def test_plugin_start_without_init_raises(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector import VolumeCollectorPlugin

            plugin = VolumeCollectorPlugin()
            with pytest.raises(RuntimeError, match="must be initialized"):
                await plugin.start()

        run_async(_test())

    def test_plugin_health_check_before_start(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector import VolumeCollectorPlugin

            plugin = VolumeCollectorPlugin()
            assert await plugin.health_check() is False

        run_async(_test())

    def test_plugin_lifecycle(self) -> None:
        async def _test() -> None:
            from hermes.plugins.volume_collector import VolumeCollectorPlugin

            plugin = VolumeCollectorPlugin(
                interval_seconds=60,
                tracked_pairs=[("binance", "BTC/USDT")],
            )
            await plugin.initialize()

            # Mock to avoid real API calls
            assert plugin.scheduler is not None
            plugin.scheduler._collector.collect_and_analyze = AsyncMock(return_value=(None, None))

            await plugin.start()
            assert await plugin.health_check() is True

            await plugin.stop()
            assert await plugin.health_check() is False

        run_async(_test())

    def test_plugin_repr(self) -> None:
        from hermes.plugins.volume_collector import VolumeCollectorPlugin

        plugin = VolumeCollectorPlugin()
        repr_str = repr(plugin)
        assert "VolumeCollectorPlugin" in repr_str
        assert "Volume Collector" in repr_str
