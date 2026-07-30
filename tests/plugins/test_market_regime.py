"""Unit tests for the Market Regime Engine.

Tests cover:
- Each of the 8 regime classification rules
- Priority ordering when multiple rules match
- Edge cases: missing data, zero volatility, None fields
- Event labeling functionality

All tests use run_async() + mock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from hermes.plugins.research_engine.models import (
    EventCategory,
    MarketContext,
    ResearchEvent,
)
from hermes.plugins.research_engine.regime import (
    MarketRegime,
    MarketRegimeEngine,
    RegimeClassification,
)


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _make_context(
    btc_price: float = 50000.0,
    volatility: float | None = None,
    btc_24h_change: float | None = None,
) -> MarketContext:
    """Helper to create a MarketContext with common defaults."""
    funding_rates = None
    if btc_24h_change is not None:
        funding_rates = {"btc_24h_change": btc_24h_change}

    return MarketContext(
        snapshot_time=datetime(2024, 3, 15, tzinfo=UTC),
        btc_price=Decimal(str(btc_price)),
        volatility=Decimal(str(volatility)) if volatility is not None else None,
        funding_rates=funding_rates,
    )


class TestRegimeClassification:
    """Test the RegimeClassification dataclass."""

    def test_basic_construction(self) -> None:
        """Test RegimeClassification can be created."""
        rc = RegimeClassification(
            regime=MarketRegime.BULL,
            confidence=0.8,
            evidence=["BTC up 12%"],
        )
        assert rc.regime == MarketRegime.BULL
        assert rc.confidence == 0.8
        assert len(rc.evidence) == 1

    def test_default_evidence(self) -> None:
        """Test that evidence defaults to empty list."""
        rc = RegimeClassification(regime=MarketRegime.SIDEWAYS, confidence=0.5)
        assert rc.evidence == []


class TestMarketRegimeEnum:
    """Test the MarketRegime StrEnum."""

    def test_all_eight_values(self) -> None:
        """Test all 8 regime values exist."""
        assert len(MarketRegime) == 8
        assert MarketRegime.BULL == "bull"
        assert MarketRegime.BEAR == "bear"
        assert MarketRegime.SIDEWAYS == "sideways"
        assert MarketRegime.RECOVERY == "recovery"
        assert MarketRegime.HIGH_VOLATILITY == "high_volatility"
        assert MarketRegime.LOW_VOLATILITY == "low_volatility"
        assert MarketRegime.PANIC == "panic"
        assert MarketRegime.EUPHORIA == "euphoria"

    def test_string_representation(self) -> None:
        """Test StrEnum string behavior."""
        assert str(MarketRegime.BULL) == "bull"
        assert MarketRegime("bear") == MarketRegime.BEAR


class TestPanicRegime:
    """Test PANIC classification (highest priority)."""

    def test_panic_on_extreme_drop(self) -> None:
        """Test PANIC when BTC drops > 15% in 24h."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=42500.0, btc_24h_change=-16.0)
        result = engine.classify(ctx)
        assert result.regime == MarketRegime.PANIC
        assert result.confidence > 0.5

    def test_panic_exactly_minus_15(self) -> None:
        """Test that exactly -15% does NOT trigger PANIC (must be < -15%)."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=42500.0, btc_24h_change=-15.0)
        result = engine.classify(ctx)
        assert result.regime != MarketRegime.PANIC

    def test_panic_severe_drop(self) -> None:
        """Test PANIC confidence scales with severity."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=35000.0, btc_24h_change=-25.0)
        result = engine.classify(ctx)
        assert result.regime == MarketRegime.PANIC
        assert result.confidence >= 0.9


class TestEuphoriaRegime:
    """Test EUPHORIA classification (highest priority)."""

    def test_euphoria_on_extreme_pump(self) -> None:
        """Test EUPHORIA when BTC rises > 15% in 24h."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=57500.0, btc_24h_change=18.0)
        result = engine.classify(ctx)
        assert result.regime == MarketRegime.EUPHORIA
        assert result.confidence > 0.5

    def test_euphoria_exactly_15(self) -> None:
        """Test that exactly +15% does NOT trigger EUPHORIA (must be > +15%)."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=57500.0, btc_24h_change=15.0)
        result = engine.classify(ctx)
        assert result.regime != MarketRegime.EUPHORIA


class TestHighVolatilityRegime:
    """Test HIGH_VOLATILITY classification."""

    def test_high_vol_above_2_std(self) -> None:
        """Test HIGH_VOLATILITY when current vol > 2 std devs above mean."""
        engine = MarketRegimeEngine()
        # Historical volatility: mean ~5, std ~1
        historical = [4.0, 5.0, 6.0, 4.5, 5.5, 5.0, 4.8, 5.2]
        # Current volatility well above 2 std devs
        ctx = _make_context(btc_price=50000.0, volatility=9.0)
        result = engine.classify(ctx, historical_volatility=historical)
        assert result.regime == MarketRegime.HIGH_VOLATILITY

    def test_high_vol_not_triggered_at_1_std(self) -> None:
        """Test that 1 std dev above mean does NOT trigger HIGH_VOLATILITY."""
        engine = MarketRegimeEngine()
        historical = [4.0, 5.0, 6.0, 4.5, 5.5, 5.0, 4.8, 5.2]
        # Current at about 1 std above mean
        ctx = _make_context(btc_price=50000.0, volatility=5.8)
        result = engine.classify(ctx, historical_volatility=historical)
        assert result.regime != MarketRegime.HIGH_VOLATILITY


class TestLowVolatilityRegime:
    """Test LOW_VOLATILITY classification."""

    def test_low_vol_below_half_std(self) -> None:
        """Test LOW_VOLATILITY when current vol < 0.5 std devs below mean."""
        engine = MarketRegimeEngine()
        # Historical volatility: mean ~5, std ~1
        historical = [4.0, 5.0, 6.0, 4.5, 5.5, 5.0, 4.8, 5.2]
        # Current volatility below 0.5 std devs of mean
        ctx = _make_context(btc_price=50000.0, volatility=4.0)
        result = engine.classify(ctx, historical_volatility=historical)
        assert result.regime == MarketRegime.LOW_VOLATILITY

    def test_low_vol_not_triggered_at_mean(self) -> None:
        """Test that volatility at mean does NOT trigger LOW_VOLATILITY."""
        engine = MarketRegimeEngine()
        historical = [4.0, 5.0, 6.0, 4.5, 5.5, 5.0, 4.8, 5.2]
        ctx = _make_context(btc_price=50000.0, volatility=5.0)
        result = engine.classify(ctx, historical_volatility=historical)
        assert result.regime != MarketRegime.LOW_VOLATILITY


class TestRecoveryRegime:
    """Test RECOVERY classification."""

    def test_recovery_after_bear(self) -> None:
        """Test RECOVERY when 7d change > +5% and previous was BEAR."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=55000.0)
        result = engine.classify(
            ctx,
            btc_price_7d_ago=50000.0,  # +10% change
            previous_regime=MarketRegime.BEAR,
        )
        assert result.regime == MarketRegime.RECOVERY

    def test_recovery_not_triggered_without_bear(self) -> None:
        """Test that +7% after SIDEWAYS does NOT trigger RECOVERY."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=53500.0)
        result = engine.classify(
            ctx,
            btc_price_7d_ago=50000.0,  # +7%
            previous_regime=MarketRegime.SIDEWAYS,
        )
        assert result.regime != MarketRegime.RECOVERY

    def test_recovery_not_triggered_below_5pct(self) -> None:
        """Test that +4% after BEAR does NOT trigger RECOVERY."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=52000.0)
        result = engine.classify(
            ctx,
            btc_price_7d_ago=50000.0,  # +4%
            previous_regime=MarketRegime.BEAR,
        )
        assert result.regime != MarketRegime.RECOVERY


class TestBullRegime:
    """Test BULL classification."""

    def test_bull_above_10pct(self) -> None:
        """Test BULL when BTC 7d change > +10%."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=56000.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)  # +12%
        assert result.regime == MarketRegime.BULL

    def test_bull_exactly_10pct(self) -> None:
        """Test that exactly +10% does NOT trigger BULL (must be > +10%)."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=55000.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)  # +10%
        assert result.regime != MarketRegime.BULL


class TestBearRegime:
    """Test BEAR classification."""

    def test_bear_below_minus_10pct(self) -> None:
        """Test BEAR when BTC 7d change < -10%."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=44000.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)  # -12%
        assert result.regime == MarketRegime.BEAR

    def test_bear_exactly_minus_10pct(self) -> None:
        """Test that exactly -10% does NOT trigger BEAR (must be < -10%)."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=45000.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)  # -10%
        assert result.regime != MarketRegime.BEAR


class TestSidewaysRegime:
    """Test SIDEWAYS classification (default)."""

    def test_sideways_small_change(self) -> None:
        """Test SIDEWAYS when 7d change is between -3% and +3%."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=51000.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)  # +2%
        assert result.regime == MarketRegime.SIDEWAYS

    def test_sideways_negative_small(self) -> None:
        """Test SIDEWAYS with small negative change."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=49000.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)  # -2%
        assert result.regime == MarketRegime.SIDEWAYS

    def test_sideways_no_data(self) -> None:
        """Test SIDEWAYS as default when no 7d price available."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=50000.0)
        result = engine.classify(ctx)
        assert result.regime == MarketRegime.SIDEWAYS


class TestPriorityOrdering:
    """Test that regime priority ordering is respected."""

    def test_panic_overrides_bear(self) -> None:
        """Test PANIC takes priority over BEAR conditions."""
        engine = MarketRegimeEngine()
        # 24h drop = -20%, 7d drop = -15%: PANIC wins
        ctx = _make_context(btc_price=42500.0, btc_24h_change=-20.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)
        assert result.regime == MarketRegime.PANIC

    def test_euphoria_overrides_bull(self) -> None:
        """Test EUPHORIA takes priority over BULL conditions."""
        engine = MarketRegimeEngine()
        # 24h rise = +18%, 7d rise = +12%: EUPHORIA wins
        ctx = _make_context(btc_price=56000.0, btc_24h_change=18.0)
        result = engine.classify(ctx, btc_price_7d_ago=50000.0)
        assert result.regime == MarketRegime.EUPHORIA

    def test_high_volatility_overrides_bull(self) -> None:
        """Test HIGH_VOLATILITY takes priority over BULL."""
        engine = MarketRegimeEngine()
        historical = [4.0, 5.0, 6.0, 4.5, 5.5, 5.0, 4.8, 5.2]
        # High volatility + bullish 7d change
        ctx = _make_context(btc_price=56000.0, volatility=9.0)
        result = engine.classify(
            ctx,
            btc_price_7d_ago=50000.0,
            historical_volatility=historical,
        )
        assert result.regime == MarketRegime.HIGH_VOLATILITY

    def test_panic_overrides_high_volatility(self) -> None:
        """Test PANIC takes priority over HIGH_VOLATILITY."""
        engine = MarketRegimeEngine()
        historical = [4.0, 5.0, 6.0, 4.5, 5.5, 5.0, 4.8, 5.2]
        ctx = _make_context(btc_price=40000.0, volatility=9.0, btc_24h_change=-20.0)
        result = engine.classify(ctx, historical_volatility=historical)
        assert result.regime == MarketRegime.PANIC


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_none_btc_price(self) -> None:
        """Test classification with None BTC price."""
        engine = MarketRegimeEngine()
        ctx = MarketContext(snapshot_time=datetime(2024, 3, 15, tzinfo=UTC))
        result = engine.classify(ctx)
        assert result.regime == MarketRegime.SIDEWAYS

    def test_zero_btc_price_7d_ago(self) -> None:
        """Test that zero btc_price_7d_ago does not cause division by zero."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=50000.0)
        result = engine.classify(ctx, btc_price_7d_ago=0.0)
        assert result.regime == MarketRegime.SIDEWAYS

    def test_empty_historical_volatility(self) -> None:
        """Test with empty historical volatility list."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=50000.0, volatility=5.0)
        result = engine.classify(ctx, historical_volatility=[])
        # Cannot compute vol stats, falls through
        assert result.regime == MarketRegime.SIDEWAYS

    def test_single_historical_volatility(self) -> None:
        """Test with single historical volatility value (cannot compute std)."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=50000.0, volatility=5.0)
        result = engine.classify(ctx, historical_volatility=[5.0])
        assert result.regime == MarketRegime.SIDEWAYS

    def test_zero_volatility_std(self) -> None:
        """Test with all same historical volatility (std = 0)."""
        engine = MarketRegimeEngine()
        ctx = _make_context(btc_price=50000.0, volatility=5.0)
        result = engine.classify(ctx, historical_volatility=[5.0, 5.0, 5.0])
        # std is 0, so vol check is skipped
        assert result.regime == MarketRegime.SIDEWAYS


class TestLabelEvent:
    """Test the label_event convenience method."""

    def test_label_event_returns_regime(self) -> None:
        """Test that label_event returns a MarketRegime enum value."""
        engine = MarketRegimeEngine()
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="BTC listing",
        )
        ctx = _make_context(btc_price=56000.0)
        regime = engine.label_event(event, ctx, btc_price_7d_ago=50000.0)
        assert regime == MarketRegime.BULL

    def test_label_event_panic(self) -> None:
        """Test labeling an event during panic."""
        engine = MarketRegimeEngine()
        event = ResearchEvent(
            event_type=EventCategory.SECURITY_INCIDENT,
            token_symbol="ETH",
            title="Major hack",
        )
        ctx = _make_context(btc_price=40000.0, btc_24h_change=-20.0)
        regime = engine.label_event(event, ctx)
        assert regime == MarketRegime.PANIC

    def test_label_event_uses_previous_regime(self) -> None:
        """Test that label_event respects previous_regime for RECOVERY."""
        engine = MarketRegimeEngine()
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="SOL",
            title="SOL listing",
        )
        ctx = _make_context(btc_price=54000.0)
        regime = engine.label_event(
            event,
            ctx,
            btc_price_7d_ago=50000.0,  # +8%
            previous_regime=MarketRegime.BEAR,
        )
        assert regime == MarketRegime.RECOVERY
