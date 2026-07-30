"""Unit tests for the Feature Engineering Engine.

Tests cover:
- Market cap category thresholds (micro, small, mid, large, mega)
- Exchange tier mapping for all 11 exchanges
- FDV ratio calculation
- Liquidity score calculation
- Days since launch
- Full feature vector computation

All tests use run_async() + mock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from hermes.plugins.research_engine.features import FeatureEngineer
from hermes.plugins.research_engine.models import (
    EventCategory,
    FeatureVector,
    MarketContext,
    ResearchEvent,
)


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class TestFeatureEngineer:
    """Test the FeatureEngineer class."""

    def test_market_cap_category_micro(self) -> None:
        """Test that market cap < 10M is classified as micro."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"market_cap": 5_000_000},
        )

        features = engineer.compute_features(event)
        assert features.market_cap_category == "micro"

    def test_market_cap_category_small(self) -> None:
        """Test that market cap 10M-100M is classified as small."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"market_cap": 50_000_000},
        )

        features = engineer.compute_features(event)
        assert features.market_cap_category == "small"

    def test_market_cap_category_mid(self) -> None:
        """Test that market cap 100M-1B is classified as mid."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"market_cap": 500_000_000},
        )

        features = engineer.compute_features(event)
        assert features.market_cap_category == "mid"

    def test_market_cap_category_large(self) -> None:
        """Test that market cap 1B-10B is classified as large."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"market_cap": 5_000_000_000},
        )

        features = engineer.compute_features(event)
        assert features.market_cap_category == "large"

    def test_market_cap_category_mega(self) -> None:
        """Test that market cap >= 10B is classified as mega."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"market_cap": 15_000_000_000},
        )

        features = engineer.compute_features(event)
        assert features.market_cap_category == "mega"

    def test_market_cap_category_unknown(self) -> None:
        """Test that missing market cap returns unknown."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={},
        )

        features = engineer.compute_features(event)
        assert features.market_cap_category == "unknown"

    def test_exchange_tier_mapping(self) -> None:
        """Verify all 11 exchanges map to correct tiers."""
        engineer = FeatureEngineer()

        # Tier 1
        assert engineer._compute_exchange_tier("binance") == 1
        assert engineer._compute_exchange_tier("coinbase") == 1
        assert engineer._compute_exchange_tier("kraken") == 1

        # Tier 2
        assert engineer._compute_exchange_tier("okx") == 2
        assert engineer._compute_exchange_tier("bybit") == 2
        assert engineer._compute_exchange_tier("kucoin") == 2
        assert engineer._compute_exchange_tier("upbit") == 2

        # Tier 3
        assert engineer._compute_exchange_tier("gate.io") == 3
        assert engineer._compute_exchange_tier("mexc") == 3
        assert engineer._compute_exchange_tier("bitget") == 3
        assert engineer._compute_exchange_tier("bithumb") == 3

        # Unknown defaults to tier 3
        assert engineer._compute_exchange_tier("unknown_exchange") == 3

    def test_fdv_ratio_calculation(self) -> None:
        """Test FDV ratio = fdv / market_cap."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"fdv": 200_000_000, "market_cap": 100_000_000},
        )

        features = engineer.compute_features(event)
        assert float(features.fdv_ratio) == pytest.approx(2.0)

    def test_fdv_ratio_missing_data(self) -> None:
        """Test FDV ratio returns 0.0 when data is missing."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"market_cap": 100_000_000},
        )

        features = engineer.compute_features(event)
        assert float(features.fdv_ratio) == 0.0

    def test_liquidity_score(self) -> None:
        """Test liquidity score = volume_24h / market_cap."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={
                "volume_24h": 50_000_000,
                "market_cap": 100_000_000,
            },
        )

        features = engineer.compute_features(event)
        assert float(features.liquidity_score) == pytest.approx(0.5)

    def test_liquidity_score_zero_cap(self) -> None:
        """Test liquidity score returns 0.0 when market cap is zero."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            raw_data={"volume_24h": 50_000_000, "market_cap": 0},
        )

        features = engineer.compute_features(event)
        assert float(features.liquidity_score) == 0.0

    def test_days_since_launch(self) -> None:
        """Test days_since_launch computation."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            event_date=datetime(2024, 3, 15, tzinfo=UTC),
            raw_data={
                "first_listing_date": "2024-01-01T00:00:00+00:00",
            },
        )

        features = engineer.compute_features(event)
        # Jan 1 to Mar 15 = 74 days
        assert features.days_since_launch == 74

    def test_days_since_launch_unknown(self) -> None:
        """Test that missing first_listing_date returns 0."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="TEST",
            title="Test listing",
            event_date=datetime(2024, 3, 15, tzinfo=UTC),
            raw_data={},
        )

        features = engineer.compute_features(event)
        assert features.days_since_launch == 0

    def test_compute_features_returns_feature_vector(self) -> None:
        """Test that compute_features returns a FeatureVector with all fields."""
        engineer = FeatureEngineer()

        market_context = MarketContext(
            snapshot_time=datetime(2024, 1, 15, tzinfo=UTC),
            btc_trend="bullish",
            volatility=Decimal("2.5"),
            total_volume=Decimal("85000000000"),
        )

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="BTC listing on Binance",
            event_date=datetime(2024, 3, 15, tzinfo=UTC),
            raw_data={
                "market_cap": 500_000_000,
                "fdv": 1_000_000_000,
                "volume_24h": 100_000_000,
                "exchange": "binance",
                "sector": "layer1",
                "blockchain": "bitcoin",
                "first_listing_date": "2024-01-01T00:00:00+00:00",
            },
        )

        features = engineer.compute_features(event, market_context)

        assert isinstance(features, FeatureVector)
        assert features.days_since_launch == 74
        assert features.market_cap_category == "mid"
        assert float(features.fdv_ratio) == pytest.approx(2.0)
        assert float(features.liquidity_score) == pytest.approx(0.2)
        assert features.exchange_tier == 1
        assert features.btc_trend == "bullish"
        assert features.event_type == "listing"
        assert features.sector == "layer1"
        assert features.blockchain == "bitcoin"
        assert features.community_score == Decimal("0.0")
        assert features.developer_activity == Decimal("0.0")

    def test_btc_trend_from_context(self) -> None:
        """Test that btc_trend is pulled from market context."""
        engineer = FeatureEngineer()

        market_context = MarketContext(
            snapshot_time=datetime(2024, 1, 15, tzinfo=UTC),
            btc_trend="bearish",
        )

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="ETH",
            title="ETH event",
        )

        features = engineer.compute_features(event, market_context)
        assert features.btc_trend == "bearish"

    def test_btc_trend_unknown_without_context(self) -> None:
        """Test that btc_trend is 'unknown' without market context."""
        engineer = FeatureEngineer()

        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="ETH",
            title="ETH event",
        )

        features = engineer.compute_features(event, None)
        assert features.btc_trend == "unknown"
