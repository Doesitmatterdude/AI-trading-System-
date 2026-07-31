"""Unit tests for the Historical Research Engine.

Tests are designed to pass without ccxt, sqlalchemy, or pytest-asyncio
installed by mocking all external dependencies and using asyncio.run()
for async test cases.

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from sqlalchemy.exc import IntegrityError


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Market Snapshot Collector Tests
# ---------------------------------------------------------------------------


class TestMarketSnapshotCollector:
    """Test the MarketSnapshotCollector class."""

    def test_capture_snapshot_returns_market_context(self) -> None:
        """Test that capture_snapshot returns a MarketContext with all 15 fields."""

        async def _test() -> None:
            from hermes.plugins.research_engine.market_snapshot import (
                MarketSnapshotCollector,
            )

            collector = MarketSnapshotCollector(exchange_id="binance")

            mock_exchange = AsyncMock()
            mock_exchange.fetch_ticker = AsyncMock(
                side_effect=[
                    {
                        "symbol": "BTC/USDT",
                        "last": 65000.0,
                        "quoteVolume": 2000000000.0,
                    },
                    {
                        "symbol": "ETH/USDT",
                        "last": 3500.0,
                        "quoteVolume": 500000000.0,
                    },
                ]
            )
            mock_exchange.fetch_ohlcv = AsyncMock(
                side_effect=[
                    # BTC 7-day candles (close prices around 60000)
                    [
                        [1, 59000, 61000, 58000, 60000, 1000],
                        [2, 60000, 62000, 59000, 61000, 1100],
                        [3, 61000, 63000, 60000, 62000, 1200],
                        [4, 62000, 64000, 61000, 63000, 1300],
                        [5, 63000, 65000, 62000, 64000, 1400],
                        [6, 64000, 66000, 63000, 63500, 1500],
                        [7, 63500, 67000, 63000, 63000, 1600],
                    ],
                    # ETH 7-day candles (close prices around 3200)
                    [
                        [1, 3000, 3200, 2900, 3100, 500],
                        [2, 3100, 3300, 3000, 3200, 600],
                        [3, 3200, 3400, 3100, 3300, 700],
                        [4, 3300, 3500, 3200, 3200, 800],
                        [5, 3200, 3400, 3100, 3150, 900],
                        [6, 3150, 3300, 3050, 3100, 1000],
                        [7, 3100, 3200, 3000, 3050, 1100],
                    ],
                ]
            )
            mock_exchange.close = AsyncMock()

            mock_ccxt = MagicMock()
            mock_ccxt.binance = MagicMock(return_value=mock_exchange)

            # capture_snapshot() imports ccxt.async_support lazily inside the
            # function, so there is no module-level `ccxt` attribute to patch;
            # patch the submodule on the ccxt package instead.
            with patch("ccxt.async_support", mock_ccxt):
                snapshot = await collector.capture_snapshot()

            # Verify all 15 fields are populated or intentionally None
            assert snapshot.snapshot_time is not None
            assert snapshot.btc_price == Decimal("65000.0")
            assert snapshot.eth_price == Decimal("3500.0")
            assert snapshot.total_market_cap is None  # Not available from ticker
            assert snapshot.btc_dominance is None
            assert snapshot.fear_greed_index is None
            assert snapshot.funding_rates is None
            assert snapshot.open_interest is None
            assert snapshot.stablecoin_market_cap is None
            assert snapshot.average_funding is None
            assert snapshot.volatility is None
            assert snapshot.total_volume is not None
            assert snapshot.btc_trend is not None
            assert snapshot.eth_trend is not None
            assert snapshot.altcoin_trend is not None

        run_async(_test())

    def test_trend_calculation_bullish(self) -> None:
        """Test that price > 7d SMA produces 'bullish' trend."""
        from hermes.plugins.research_engine.market_snapshot import (
            MarketSnapshotCollector,
        )

        collector = MarketSnapshotCollector()

        # SMA of closes = (50+51+52+53+54+55+56)/7 = 53
        # Current price = 60, which is > 53 by more than 1%
        ohlcv = [
            [1, 0, 0, 0, 50, 0],
            [2, 0, 0, 0, 51, 0],
            [3, 0, 0, 0, 52, 0],
            [4, 0, 0, 0, 53, 0],
            [5, 0, 0, 0, 54, 0],
            [6, 0, 0, 0, 55, 0],
            [7, 0, 0, 0, 56, 0],
        ]
        trend = collector._calculate_trend(Decimal("60"), ohlcv)
        assert trend == "bullish"

    def test_trend_calculation_bearish(self) -> None:
        """Test that price < 7d SMA produces 'bearish' trend."""
        from hermes.plugins.research_engine.market_snapshot import (
            MarketSnapshotCollector,
        )

        collector = MarketSnapshotCollector()

        # SMA of closes = (100+101+102+103+104+105+106)/7 = 103
        # Current price = 90, which is < 103 by more than 1%
        ohlcv = [
            [1, 0, 0, 0, 100, 0],
            [2, 0, 0, 0, 101, 0],
            [3, 0, 0, 0, 102, 0],
            [4, 0, 0, 0, 103, 0],
            [5, 0, 0, 0, 104, 0],
            [6, 0, 0, 0, 105, 0],
            [7, 0, 0, 0, 106, 0],
        ]
        trend = collector._calculate_trend(Decimal("90"), ohlcv)
        assert trend == "bearish"

    def test_trend_calculation_neutral(self) -> None:
        """Test that price within 1% of SMA produces 'neutral' trend."""
        from hermes.plugins.research_engine.market_snapshot import (
            MarketSnapshotCollector,
        )

        collector = MarketSnapshotCollector()

        # SMA = 100, price = 100.5 (0.5% above) -> neutral
        ohlcv = [
            [1, 0, 0, 0, 100, 0],
            [2, 0, 0, 0, 100, 0],
            [3, 0, 0, 0, 100, 0],
            [4, 0, 0, 0, 100, 0],
            [5, 0, 0, 0, 100, 0],
            [6, 0, 0, 0, 100, 0],
            [7, 0, 0, 0, 100, 0],
        ]
        trend = collector._calculate_trend(Decimal("100.5"), ohlcv)
        assert trend == "neutral"

    def test_persist_snapshot_creates_orm_record(self) -> None:
        """Test that persist_snapshot calls session.add with correct model."""

        async def _test() -> None:
            from hermes.plugins.research_engine.market_snapshot import (
                MarketSnapshotCollector,
            )
            from hermes.plugins.research_engine.models import MarketContext

            collector = MarketSnapshotCollector()

            snapshot = MarketContext(
                snapshot_time=datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC),
                btc_price=Decimal("65000.00"),
                eth_price=Decimal("3500.00"),
                total_market_cap=Decimal("2500000000000"),
                btc_dominance=Decimal("52.5"),
                fear_greed_index=72,
                funding_rates={"BTC": 0.01},
                open_interest=Decimal("15000000000"),
                stablecoin_market_cap=Decimal("130000000000"),
                average_funding=Decimal("0.008"),
                volatility=Decimal("2.5"),
                total_volume=Decimal("85000000000"),
                btc_trend="bullish",
                eth_trend="neutral",
                altcoin_trend="neutral",
            )

            mock_session = AsyncMock()
            mock_session.add = MagicMock()
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.market_snapshot.get_session",
                return_value=mock_session_ctx,
            ):
                result_id = await collector.persist_snapshot(snapshot)

            assert result_id is not None
            mock_session.add.assert_called_once()
            added_obj = mock_session.add.call_args[0][0]
            assert added_obj.btc_price == Decimal("65000.00")
            assert added_obj.eth_price == Decimal("3500.00")
            assert added_obj.btc_trend == "bullish"
            assert added_obj.snapshot_time == datetime(
                2024, 1, 15, 12, 0, 0, tzinfo=UTC
            )

        run_async(_test())


# ---------------------------------------------------------------------------
# Data Validator Tests
# ---------------------------------------------------------------------------


class TestDataValidator:
    """Test the DataValidator class."""

    def test_multi_source_high_confidence(self) -> None:
        """Test that 2+ agreeing sources produce confidence >= 0.8."""
        from hermes.plugins.research_engine.models import (
            EventCategory,
            ResearchEvent,
        )
        from hermes.plugins.research_engine.validation import DataValidator

        validator = DataValidator()
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="BTC listed on Exchange X",
            source="exchange_official",
        )

        result = validator.validate_event(event, existing_sources=["rss"])
        assert result.confidence >= Decimal("0.8")
        assert result.is_valid is True
        assert result.sources_checked == 2

    def test_single_source_medium_confidence(self) -> None:
        """Test that a single source produces confidence = 0.5."""
        from hermes.plugins.research_engine.models import (
            EventCategory,
            ResearchEvent,
        )
        from hermes.plugins.research_engine.validation import DataValidator

        validator = DataValidator()
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="ETH",
            title="ETH upgrade announced",
            source="rss",
        )

        result = validator.validate_event(event, existing_sources=[])
        assert result.confidence == Decimal("0.5")
        assert result.is_valid is True
        assert result.sources_checked == 1

    def test_conflicting_sources_low_confidence(self) -> None:
        """Test that conflicting sources reduce confidence."""
        from hermes.plugins.research_engine.models import (
            EventCategory,
            ResearchEvent,
        )
        from hermes.plugins.research_engine.validation import DataValidator

        validator = DataValidator()
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="SOL",
            title="SOL listing",
            source="social",
        )

        result = validator.validate_with_conflicts(
            event,
            existing_sources=[],
            conflicting_sources=["exchange_official", "rss"],
        )
        # social (0.3) vs exchange_official (1.0) + rss (0.7)
        # agreeing_weight = 0.3, conflicting_weight = 1.7
        # ratio = 0.3 / 2.0 = 0.15
        assert result.confidence < Decimal("0.5")
        assert result.is_valid is False
        assert len(result.discrepancies) == 2

    def test_source_reliability_ranking(self) -> None:
        """Test that exchange_official > rss > web_scrape > social."""
        from hermes.plugins.research_engine.validation import DataValidator

        validator = DataValidator()
        assert validator.get_source_reliability("exchange_official") == 1.0
        assert validator.get_source_reliability("rss") == 0.7
        assert validator.get_source_reliability("web_scrape") == 0.5
        assert validator.get_source_reliability("social") == 0.3

    def test_never_overwrites_creates_version(self) -> None:
        """Test that version is always incremented, never overwritten."""
        from hermes.plugins.research_engine.validation import DataValidator

        validator = DataValidator()
        assert validator.get_next_version(1) == 2
        assert validator.get_next_version(5) == 6
        assert validator.get_next_version(0) == 1

    def test_detect_conflicts_finds_differences(self) -> None:
        """Test that detect_conflicts identifies differing fields."""
        from hermes.plugins.research_engine.models import (
            EventCategory,
            ResearchEvent,
        )
        from hermes.plugins.research_engine.validation import DataValidator

        validator = DataValidator()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="BTC listing on Binance",
            description="Official listing",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="rss",
        )

        existing = [
            ResearchEvent(
                event_type=EventCategory.LISTING,
                token_symbol="BTC",
                title="Bitcoin listed on Binance",
                description="New listing event",
                event_date=datetime(2024, 1, 16, tzinfo=UTC),
                source="exchange_official",
            )
        ]

        conflicts = validator.detect_conflicts(event, existing)
        assert "title" in conflicts
        assert "event_date" in conflicts
        assert "description" in conflicts


# ---------------------------------------------------------------------------
# Quality Checker Tests
# ---------------------------------------------------------------------------


class TestQualityChecker:
    """Test the QualityChecker class."""

    def test_duplicate_detected(self) -> None:
        """Test that an existing key is detected as duplicate."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        existing_keys = {"binance:BTC/USDT:2024-01-15", "okx:ETH/USDT:2024-01-14"}
        assert checker.check_duplicate(
            "binance:BTC/USDT:2024-01-15", existing_keys
        ) is True

    def test_no_duplicate_new_record(self) -> None:
        """Test that a new key is not detected as duplicate."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        existing_keys = {"binance:BTC/USDT:2024-01-15"}
        assert checker.check_duplicate(
            "binance:ETH/USDT:2024-01-15", existing_keys
        ) is False

    def test_price_outlier_detected(self) -> None:
        """Test that a value >5 std devs from mean is detected as outlier."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        # All historical prices are around 100 with std ~1
        historical = [99.0, 100.0, 101.0, 100.5, 99.5, 100.2, 99.8, 100.1, 99.9, 100.3]
        # Price of 200 is way more than 5 std devs away
        assert checker.check_price_outlier(200.0, historical) is True

    def test_price_normal_not_outlier(self) -> None:
        """Test that a normal price is not flagged as outlier."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        historical = [99.0, 100.0, 101.0, 100.5, 99.5, 100.2, 99.8, 100.1, 99.9, 100.3]
        # Price of 101.5 is within normal range
        assert checker.check_price_outlier(101.5, historical) is False

    def test_volume_outlier_detected(self) -> None:
        """Test that volume >5 std devs is detected."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        historical = [1000.0, 1010.0, 990.0, 1005.0, 995.0, 1002.0, 998.0, 1001.0, 999.0, 1003.0]
        # Volume of 10000 is way beyond 5 std devs
        assert checker.check_volume_outlier(10000.0, historical) is True

    def test_missing_timestamps_detected(self) -> None:
        """Test detection of missing timestamp fields."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        record = {"event_date": datetime(2024, 1, 1, tzinfo=UTC), "created_at": None}
        required = ["event_date", "created_at", "updated_at"]
        missing = checker.check_missing_timestamps(record, required)
        assert "created_at" in missing
        assert "updated_at" in missing
        assert "event_date" not in missing

    def test_corrupted_negative_price(self) -> None:
        """Test detection of negative price values."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        record = {
            "opening_price": -5.0,
            "title": "Valid title",
            "token_symbol": "BTC",
        }
        corrupted = checker.check_corrupted_record(record)
        assert "opening_price" in corrupted

    def test_corrupted_future_date(self) -> None:
        """Test detection of dates in the future."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        future = datetime.now(UTC) + timedelta(days=365)
        record = {
            "event_date": future,
            "title": "Valid title",
            "token_symbol": "BTC",
        }
        corrupted = checker.check_corrupted_record(record)
        assert "event_date" in corrupted

    def test_invalid_symbol_lowercase(self) -> None:
        """Test that lowercase symbols are flagged as invalid."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        assert checker.check_invalid_symbol("btc") is True

    def test_invalid_symbol_too_long(self) -> None:
        """Test that symbols >10 chars are flagged as invalid."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        assert checker.check_invalid_symbol("ABCDEFGHIJK") is True

    def test_valid_symbol(self) -> None:
        """Test that valid uppercase alphanumeric symbols pass."""
        from hermes.plugins.research_engine.quality import QualityChecker

        checker = QualityChecker()
        assert checker.check_invalid_symbol("BTC") is False
        assert checker.check_invalid_symbol("ETH") is False
        assert checker.check_invalid_symbol("USDT") is False
        assert checker.check_invalid_symbol("SHIB1000") is False


# ---------------------------------------------------------------------------
# Research Persistence Tests
# ---------------------------------------------------------------------------


class TestResearchPersistence:
    """Test the ResearchPersistence class."""

    def test_persist_event_creates_record(self) -> None:
        """Test that persist_event calls session.add with correct model."""

        async def _test() -> None:
            from hermes.plugins.research_engine.models import (
                EventCategory,
                ResearchEvent,
            )
            from hermes.plugins.research_engine.persistence import (
                ResearchPersistence,
            )

            event = ResearchEvent(
                event_type=EventCategory.LISTING,
                token_symbol="BTC",
                title="BTC listed on Binance",
                source="exchange_official",
                confidence=Decimal("0.95"),
            )

            mock_session = AsyncMock()
            mock_session.add = MagicMock()
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.persistence.get_session",
                return_value=mock_session_ctx,
            ):
                persistence = ResearchPersistence(session_factory=None)
                result_id = await persistence.persist_event(event)

            assert result_id is not None
            # UUID format check
            uuid.UUID(result_id)
            mock_session.add.assert_called_once()
            added_obj = mock_session.add.call_args[0][0]
            assert added_obj.token_symbol == "BTC"
            assert added_obj.title == "BTC listed on Binance"
            assert added_obj.event_type == "listing"

        run_async(_test())

    def test_persist_event_idempotent(self) -> None:
        """Test that IntegrityError does not crash persist_event."""

        async def _test() -> None:
            from hermes.plugins.research_engine.models import (
                EventCategory,
                ResearchEvent,
            )
            from hermes.plugins.research_engine.persistence import (
                ResearchPersistence,
            )

            event = ResearchEvent(
                event_type=EventCategory.LISTING,
                token_symbol="BTC",
                title="BTC listed on Binance",
                source="exchange_official",
            )

            # The duplicate lookup after the IntegrityError uses the *sync*
            # Result API (scalar_one_or_none), so the result must be a
            # MagicMock; an auto-specced AsyncMock child would return a
            # coroutine here.
            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=None)

            mock_session = AsyncMock()
            mock_session.add = MagicMock()
            mock_session.flush = AsyncMock(
                side_effect=IntegrityError(
                    "duplicate", params=None, orig=Exception("dup")
                )
            )
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.persistence.get_session",
                return_value=mock_session_ctx,
            ):
                persistence = ResearchPersistence(session_factory=None)
                # Should not raise
                result_id = await persistence.persist_event(event)

            assert result_id is not None

        run_async(_test())

    def test_get_or_create_event_returns_existing(self) -> None:
        """Test that get_or_create returns existing event without creating."""

        async def _test() -> None:
            from hermes.plugins.research_engine.persistence import (
                ResearchPersistence,
            )

            existing_id = uuid.uuid4()

            mock_result = MagicMock()
            mock_existing = MagicMock()
            mock_existing.id = existing_id
            mock_result.scalar_one_or_none = MagicMock(
                return_value=mock_existing
            )

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.persistence.get_session",
                return_value=mock_session_ctx,
            ):
                persistence = ResearchPersistence(session_factory=None)
                event_id, was_created = await persistence.get_or_create_event(
                    "test-dedup-key"
                )

            assert event_id == str(existing_id)
            assert was_created is False

        run_async(_test())

    def test_persist_market_snapshot_creates_record(self) -> None:
        """Test that persist_market_snapshot stores correct data."""

        async def _test() -> None:
            from hermes.plugins.research_engine.models import MarketContext
            from hermes.plugins.research_engine.persistence import (
                ResearchPersistence,
            )

            snapshot = MarketContext(
                snapshot_time=datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC),
                btc_price=Decimal("65000.00"),
                eth_price=Decimal("3500.00"),
                btc_trend="bullish",
                eth_trend="neutral",
                altcoin_trend="neutral",
            )

            mock_session = AsyncMock()
            mock_session.add = MagicMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.persistence.get_session",
                return_value=mock_session_ctx,
            ):
                persistence = ResearchPersistence(session_factory=None)
                result_id = await persistence.persist_market_snapshot(snapshot)

            assert result_id is not None
            uuid.UUID(result_id)  # Should not raise
            mock_session.add.assert_called_once()
            added_obj = mock_session.add.call_args[0][0]
            assert added_obj.btc_price == Decimal("65000.00")
            assert added_obj.btc_trend == "bullish"

        run_async(_test())
