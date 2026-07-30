"""Unit tests for the exchange monitor plugin.

Tests are designed to pass without ccxt, sqlalchemy, or pytest-asyncio
installed by mocking all external dependencies and using asyncio.run()
for async test cases.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Models tests (uses stdlib dataclasses only)
# ---------------------------------------------------------------------------


class TestModels:
    """Test dataclass models for detected events."""

    def test_detected_listing_creation(self) -> None:
        from hermes.plugins.exchange_monitor.models import DetectedListing, EventType

        listing = DetectedListing(
            exchange="binance",
            symbol="TEST",
            trading_pair="TEST/USDT",
            base_currency="TEST",
            quote_currency="USDT",
            detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            spot_enabled=True,
            futures_enabled=False,
        )
        assert listing.exchange == "binance"
        assert listing.symbol == "TEST"
        assert listing.trading_pair == "TEST/USDT"
        assert listing.event_type == EventType.NEW_LISTING

    def test_detected_delisting_creation(self) -> None:
        from hermes.plugins.exchange_monitor.models import (
            DetectedDelisting,
            EventType,
        )

        delisting = DetectedDelisting(
            exchange="kucoin",
            symbol="OLD",
            trading_pair="OLD/USDT",
            base_currency="OLD",
            quote_currency="USDT",
            detected_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        assert delisting.exchange == "kucoin"
        assert delisting.event_type == EventType.DELISTING

    def test_trading_pair_change_creation(self) -> None:
        from hermes.plugins.exchange_monitor.models import (
            EventType,
            TradingPairChange,
        )

        change = TradingPairChange(
            exchange="bybit",
            trading_pair="BTC/USDT",
            change_type="margin",
            old_value="False",
            new_value="True",
            detected_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        assert change.change_type == "margin"
        assert change.event_type == EventType.TRADING_PAIR_CHANGE

    def test_exchange_market_snapshot(self) -> None:
        from hermes.plugins.exchange_monitor.models import ExchangeMarketSnapshot

        snapshot = ExchangeMarketSnapshot(
            exchange="binance",
            markets={
                "BTC/USDT": {"symbol": "BTC/USDT", "base": "BTC", "quote": "USDT"},
                "ETH/USDT": {"symbol": "ETH/USDT", "base": "ETH", "quote": "USDT"},
            },
            fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        assert snapshot.market_count == 2
        assert snapshot.exchange == "binance"


# ---------------------------------------------------------------------------
# Exchange config tests
# ---------------------------------------------------------------------------


class TestExchangeConfig:
    """Test exchange configuration and helpers."""

    def test_supported_exchange_ids(self) -> None:
        from hermes.plugins.exchange_monitor.exchanges import (
            get_supported_exchange_ids,
        )

        ids = get_supported_exchange_ids()
        expected = [
            "binance", "bitget", "kucoin", "bybit",
            "okx", "gateio", "bithumb", "mexc",
        ]
        assert set(ids) == set(expected)
        assert len(ids) == 8

    def test_get_exchange_config_valid(self) -> None:
        from hermes.plugins.exchange_monitor.exchanges import get_exchange_config

        config = get_exchange_config("binance")
        assert config.id == "binance"
        assert config.name == "Binance"
        assert config.ccxt_id == "binance"
        assert config.rate_limit_ms > 0
        assert config.max_retries > 0

    def test_get_exchange_config_invalid(self) -> None:
        from hermes.plugins.exchange_monitor.exchanges import get_exchange_config

        with pytest.raises(ValueError, match="Unsupported exchange"):
            get_exchange_config("nonexistent_exchange")

    def test_all_configs_have_required_fields(self) -> None:
        from hermes.plugins.exchange_monitor.exchanges import (
            SUPPORTED_EXCHANGES,
        )

        for exchange_id, config in SUPPORTED_EXCHANGES.items():
            assert config.id == exchange_id
            assert config.name != ""
            assert config.ccxt_id != ""
            assert config.rate_limit_ms > 0
            assert config.max_retries >= 1
            assert config.timeout_ms > 0


# ---------------------------------------------------------------------------
# Detector tests (mock CCXT)
# ---------------------------------------------------------------------------


class TestListingDetector:
    """Test the ListingDetector market comparison logic."""

    def _make_market(
        self,
        base: str,
        quote: str,
        spot: bool = True,
        futures: bool = False,
        margin: bool = False,
        active: bool = True,
    ) -> dict[str, Any]:
        symbol = f"{base}/{quote}"
        return {
            "symbol": symbol,
            "base": base,
            "quote": quote,
            "type": "spot",
            "spot": spot,
            "futures": futures,
            "margin": margin,
            "active": active,
        }

    def test_detect_new_listings(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        previous: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "ETH/USDT": self._make_market("ETH", "USDT"),
        }
        current: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "ETH/USDT": self._make_market("ETH", "USDT"),
            "SOL/USDT": self._make_market("SOL", "USDT"),
            "DOGE/USDT": self._make_market("DOGE", "USDT"),
        }

        listings, delistings, changes = detector.compare_markets(
            "binance", previous, current
        )

        assert len(listings) == 2
        assert len(delistings) == 0
        assert len(changes) == 0

        listed_pairs = {item.trading_pair for item in listings}
        assert "SOL/USDT" in listed_pairs
        assert "DOGE/USDT" in listed_pairs

    def test_detect_delistings(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        previous: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "ETH/USDT": self._make_market("ETH", "USDT"),
            "LUNA/USDT": self._make_market("LUNA", "USDT"),
        }
        current: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "ETH/USDT": self._make_market("ETH", "USDT"),
        }

        listings, delistings, changes = detector.compare_markets(
            "binance", previous, current
        )

        assert len(listings) == 0
        assert len(delistings) == 1
        assert delistings[0].trading_pair == "LUNA/USDT"
        assert delistings[0].exchange == "binance"

    def test_detect_trading_pair_changes(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        previous: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT", margin=False),
        }
        current: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT", margin=True),
        }

        listings, delistings, changes = detector.compare_markets(
            "binance", previous, current
        )

        assert len(listings) == 0
        assert len(delistings) == 0
        assert len(changes) == 1
        assert changes[0].change_type == "margin"
        assert changes[0].old_value == "False"
        assert changes[0].new_value == "True"

    def test_no_changes_when_markets_identical(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        markets: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "ETH/USDT": self._make_market("ETH", "USDT"),
        }

        listings, delistings, changes = detector.compare_markets(
            "binance", markets, markets
        )

        assert len(listings) == 0
        assert len(delistings) == 0
        assert len(changes) == 0

    def test_simultaneous_listings_and_delistings(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        previous: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "OLD/USDT": self._make_market("OLD", "USDT"),
        }
        current: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
            "NEW/USDT": self._make_market("NEW", "USDT"),
        }

        listings, delistings, changes = detector.compare_markets(
            "okx", previous, current
        )

        assert len(listings) == 1
        assert listings[0].trading_pair == "NEW/USDT"
        assert listings[0].exchange == "okx"
        assert len(delistings) == 1
        assert delistings[0].trading_pair == "OLD/USDT"

    def test_empty_previous_markets_all_new(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        previous: dict[str, dict[str, Any]] = {}
        current: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
        }

        listings, delistings, changes = detector.compare_markets(
            "mexc", previous, current
        )

        assert len(listings) == 1
        assert len(delistings) == 0

    def test_empty_current_markets_all_delisted(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        previous: dict[str, dict[str, Any]] = {
            "BTC/USDT": self._make_market("BTC", "USDT"),
        }
        current: dict[str, dict[str, Any]] = {}

        listings, delistings, changes = detector.compare_markets(
            "gateio", previous, current
        )

        assert len(listings) == 0
        assert len(delistings) == 1

    def test_parse_raw_markets_filters_inactive(self) -> None:
        from hermes.plugins.exchange_monitor.detector import ListingDetector

        detector = ListingDetector()
        raw_markets = [
            {
                "symbol": "BTC/USDT",
                "base": "BTC",
                "quote": "USDT",
                "type": "spot",
                "spot": True,
                "future": False,
                "swap": False,
                "active": True,
                "margin": False,
            },
            {
                "symbol": "OLD/USDT",
                "base": "OLD",
                "quote": "USDT",
                "type": "spot",
                "spot": True,
                "future": False,
                "swap": False,
                "active": False,
                "margin": False,
            },
        ]
        result = detector._parse_raw_markets(raw_markets)
        assert "BTC/USDT" in result
        assert "OLD/USDT" not in result


# ---------------------------------------------------------------------------
# Scheduler tests (mock detector, use asyncio.run)
# ---------------------------------------------------------------------------


class TestMonitorScheduler:
    """Test the async scheduler."""

    def test_scheduler_starts_and_stops(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.scheduler import MonitorScheduler

            mock_detector = MagicMock()
            mock_detector.detect_changes_for_exchange = AsyncMock(
                return_value=([], [], [])
            )

            scheduler = MonitorScheduler(
                detector=mock_detector,
                interval_seconds=1,
                exchange_ids=["binance"],
            )

            await scheduler.start()
            assert scheduler.is_running is True

            await asyncio.sleep(0.1)
            await scheduler.stop()
            assert scheduler.is_running is False

        run_async(_test())

    def test_scheduler_run_once(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.models import DetectedListing
            from hermes.plugins.exchange_monitor.scheduler import MonitorScheduler

            listing = DetectedListing(
                exchange="binance",
                symbol="NEW",
                trading_pair="NEW/USDT",
                base_currency="NEW",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )

            mock_detector = MagicMock()
            mock_detector.detect_changes_for_exchange = AsyncMock(
                return_value=([listing], [], [])
            )

            scheduler = MonitorScheduler(
                detector=mock_detector,
                interval_seconds=300,
                exchange_ids=["binance"],
            )

            results = await scheduler.run_once()
            assert "binance" in results
            listings, delistings, changes = results["binance"]
            assert len(listings) == 1
            assert listings[0].symbol == "NEW"

        run_async(_test())

    def test_scheduler_fires_callbacks(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.models import DetectedListing
            from hermes.plugins.exchange_monitor.scheduler import MonitorScheduler

            listing = DetectedListing(
                exchange="binance",
                symbol="CB",
                trading_pair="CB/USDT",
                base_currency="CB",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )

            mock_detector = MagicMock()
            mock_detector.detect_changes_for_exchange = AsyncMock(
                return_value=([listing], [], [])
            )

            callback_received: list[Any] = []

            scheduler = MonitorScheduler(
                detector=mock_detector,
                interval_seconds=300,
                exchange_ids=["binance"],
            )
            scheduler.on_listing(lambda x: callback_received.append(x))

            await scheduler.run_once()
            assert len(callback_received) == 1
            assert callback_received[0].symbol == "CB"

        run_async(_test())

    def test_scheduler_handles_exchange_error(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.scheduler import MonitorScheduler

            mock_detector = MagicMock()
            mock_detector.detect_changes_for_exchange = AsyncMock(
                side_effect=RuntimeError("Exchange API error")
            )

            scheduler = MonitorScheduler(
                detector=mock_detector,
                interval_seconds=300,
                exchange_ids=["binance"],
            )

            # Should not raise
            results = await scheduler.run_once()
            assert "binance" in results
            listings, delistings, changes = results["binance"]
            assert len(listings) == 0

        run_async(_test())


# ---------------------------------------------------------------------------
# Rate limiter tests
# ---------------------------------------------------------------------------


class TestRateLimiter:
    """Test the rate limiter."""

    def test_rate_limiter_allows_within_limit(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.scheduler import RateLimiter

            limiter = RateLimiter(max_calls=5, period_seconds=1.0)
            # Should allow 5 calls immediately
            for _ in range(5):
                await limiter.acquire()

        run_async(_test())

    def test_rate_limiter_blocks_over_limit(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.scheduler import RateLimiter

            limiter = RateLimiter(max_calls=2, period_seconds=0.5)
            await limiter.acquire()
            await limiter.acquire()

            # Third call should take at least some time
            start = time.monotonic()
            await limiter.acquire()
            elapsed = time.monotonic() - start
            # Should have waited roughly 0.5 seconds
            assert elapsed >= 0.3

        run_async(_test())


# ---------------------------------------------------------------------------
# Plugin class tests
# ---------------------------------------------------------------------------


class TestExchangeMonitorPlugin:
    """Test the ExchangeMonitorPlugin class."""

    def test_plugin_extends_hermes_plugin(self) -> None:
        from hermes.core.plugin import HermesPlugin
        from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

        plugin = ExchangeMonitorPlugin()
        assert isinstance(plugin, HermesPlugin)

    def test_plugin_properties(self) -> None:
        from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

        plugin = ExchangeMonitorPlugin()
        assert plugin.name == "Exchange Monitor"
        assert plugin.version == "0.1.0"

    def test_plugin_initialize(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

            plugin = ExchangeMonitorPlugin(
                interval_seconds=60,
                exchange_ids=["binance", "okx"],
            )
            await plugin.initialize()
            assert plugin.scheduler is not None

        run_async(_test())

    def test_plugin_start_without_init_raises(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

            plugin = ExchangeMonitorPlugin()
            with pytest.raises(RuntimeError, match="must be initialized"):
                await plugin.start()

        run_async(_test())

    def test_plugin_health_check_before_start(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

            plugin = ExchangeMonitorPlugin()
            assert await plugin.health_check() is False

        run_async(_test())

    def test_plugin_lifecycle(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

            plugin = ExchangeMonitorPlugin(
                interval_seconds=60,
                exchange_ids=["binance"],
            )
            await plugin.initialize()

            # Mock the detector to avoid real API calls
            assert plugin.scheduler is not None
            plugin.scheduler._detector.detect_changes_for_exchange = AsyncMock(
                return_value=([], [], [])
            )

            await plugin.start()
            assert await plugin.health_check() is True

            await plugin.stop()
            assert await plugin.health_check() is False

        run_async(_test())

    def test_plugin_repr(self) -> None:
        from hermes.plugins.exchange_monitor import ExchangeMonitorPlugin

        plugin = ExchangeMonitorPlugin()
        repr_str = repr(plugin)
        assert "ExchangeMonitorPlugin" in repr_str
        assert "Exchange Monitor" in repr_str


# ---------------------------------------------------------------------------
# Detector async tests (mock CCXT)
# ---------------------------------------------------------------------------


class TestDetectorAsync:
    """Test the async detection logic with mocked CCXT."""

    def test_first_run_stores_baseline(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.detector import ListingDetector

            detector = ListingDetector()

            mock_exchange = AsyncMock()
            mock_exchange.fetch_markets = AsyncMock(
                return_value=[
                    {
                        "symbol": "BTC/USDT",
                        "base": "BTC",
                        "quote": "USDT",
                        "type": "spot",
                        "spot": True,
                        "future": False,
                        "swap": False,
                        "active": True,
                        "margin": False,
                    },
                ]
            )
            mock_exchange.close = AsyncMock()

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with patch(
                "hermes.plugins.exchange_monitor.detector.create_exchange_instance",
                mock_create,
            ), patch(
                "hermes.plugins.exchange_monitor.detector.close_exchange_instance",
                mock_close,
            ):
                listings, delistings, changes = (
                    await detector.detect_changes_for_exchange("binance")
                )

            # First run stores baseline, no changes
            assert len(listings) == 0
            assert len(delistings) == 0
            assert len(changes) == 0
            assert "binance" in detector.previous_snapshots

        run_async(_test())

    def test_second_run_detects_new_listing(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.detector import ListingDetector
            from hermes.plugins.exchange_monitor.models import (
                ExchangeMarketSnapshot,
            )

            detector = ListingDetector()

            # Pre-set a baseline
            detector.set_previous_snapshot(
                "binance",
                ExchangeMarketSnapshot(
                    exchange="binance",
                    markets={
                        "BTC/USDT": {
                            "symbol": "BTC/USDT",
                            "base": "BTC",
                            "quote": "USDT",
                            "type": "spot",
                            "spot": True,
                            "futures": False,
                            "margin": False,
                            "active": True,
                        },
                    },
                    fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
                ),
            )

            # Mock CCXT returning a new market
            mock_exchange = AsyncMock()
            mock_exchange.fetch_markets = AsyncMock(
                return_value=[
                    {
                        "symbol": "BTC/USDT",
                        "base": "BTC",
                        "quote": "USDT",
                        "type": "spot",
                        "spot": True,
                        "future": False,
                        "swap": False,
                        "active": True,
                        "margin": False,
                    },
                    {
                        "symbol": "SOL/USDT",
                        "base": "SOL",
                        "quote": "USDT",
                        "type": "spot",
                        "spot": True,
                        "future": False,
                        "swap": False,
                        "active": True,
                        "margin": False,
                    },
                ]
            )
            mock_exchange.close = AsyncMock()

            mock_create = AsyncMock(return_value=mock_exchange)
            mock_close = AsyncMock()

            with patch(
                "hermes.plugins.exchange_monitor.detector.create_exchange_instance",
                mock_create,
            ), patch(
                "hermes.plugins.exchange_monitor.detector.close_exchange_instance",
                mock_close,
            ):
                listings, delistings, changes = (
                    await detector.detect_changes_for_exchange("binance")
                )

            assert len(listings) == 1
            assert listings[0].trading_pair == "SOL/USDT"
            assert listings[0].symbol == "SOL"
            assert len(delistings) == 0

        run_async(_test())
