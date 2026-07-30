"""Unit tests for the Event Impact Engine.

Tests cover:
- Single event type with multiple outcomes (avg, median, std, win_rate)
- Multiple event types produce separate profiles
- Empty input returns empty list
- Single outcome (std_dev edge case)
- All same values edge case
- Impact by tier correctness
- Impact by regime correctness
- Confidence scales with sample size
- Win rate boundary tests (all positive, all negative, mixed)
- Verify no LLM imports in the module

All tests use run_async() + mock pattern where needed.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
import math
import statistics

import pytest

from hermes.plugins.research_engine.impact import (
    EventImpactEngine,
    EventImpactProfile,
    HistoricalOutcome,
)
from hermes.plugins.research_engine.models import EventCategory


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _make_outcome(
    event_type: EventCategory = EventCategory.LISTING,
    exchange_tier: int = 1,
    market_regime: str = "bull",
    return_1h: float = 1.0,
    return_4h: float = 2.0,
    return_24h: float = 5.0,
    return_7d: float = 10.0,
) -> HistoricalOutcome:
    """Helper to create a HistoricalOutcome with sensible defaults."""
    return HistoricalOutcome(
        event_type=event_type,
        exchange_tier=exchange_tier,
        market_regime=market_regime,
        return_1h=return_1h,
        return_4h=return_4h,
        return_24h=return_24h,
        return_7d=return_7d,
    )


class TestSingleEventTypeMultipleOutcomes:
    """Test statistics computation for a single event type with multiple outcomes."""

    def test_average_returns_computed(self) -> None:
        """Average returns should be the mean of the group."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_1h=1.0, return_4h=2.0, return_24h=5.0, return_7d=10.0),
            _make_outcome(return_1h=3.0, return_4h=4.0, return_24h=7.0, return_7d=14.0),
            _make_outcome(return_1h=2.0, return_4h=3.0, return_24h=6.0, return_7d=12.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert len(profiles) == 1
        profile = profiles[0]
        assert profile.avg_return_1h == pytest.approx(2.0)
        assert profile.avg_return_4h == pytest.approx(3.0)
        assert profile.avg_return_24h == pytest.approx(6.0)
        assert profile.avg_return_7d == pytest.approx(12.0)

    def test_median_return_24h_computed(self) -> None:
        """Median return should be the statistical median of 24h returns."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=1.0),
            _make_outcome(return_24h=5.0),
            _make_outcome(return_24h=100.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].median_return_24h == pytest.approx(5.0)

    def test_std_dev_24h_computed(self) -> None:
        """Standard deviation should match statistics.stdev."""
        engine = EventImpactEngine()
        returns_24h = [2.0, 4.0, 6.0, 8.0, 10.0]
        outcomes = [_make_outcome(return_24h=r) for r in returns_24h]

        profiles = engine.compute_profiles(outcomes)

        expected_std = statistics.stdev(returns_24h)
        assert profiles[0].std_dev_24h == pytest.approx(expected_std)

    def test_win_rate_computed(self) -> None:
        """Win rate should be percentage of positive 24h returns."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=5.0),
            _make_outcome(return_24h=-3.0),
            _make_outcome(return_24h=2.0),
            _make_outcome(return_24h=-1.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        # 2 out of 4 positive = 50%
        assert profiles[0].win_rate_24h == pytest.approx(50.0)

    def test_max_and_min_impact(self) -> None:
        """Max and min impact should be the extremes of 24h returns."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=-10.0),
            _make_outcome(return_24h=5.0),
            _make_outcome(return_24h=20.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].max_impact == pytest.approx(20.0)
        assert profiles[0].min_impact == pytest.approx(-10.0)

    def test_sample_size_correct(self) -> None:
        """Sample size should equal the number of outcomes in the group."""
        engine = EventImpactEngine()
        outcomes = [_make_outcome() for _ in range(7)]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].sample_size == 7


class TestMultipleEventTypes:
    """Test that multiple event types produce separate profiles."""

    def test_separate_profiles_per_type(self) -> None:
        """Different event types should produce different profiles."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(event_type=EventCategory.LISTING, return_24h=10.0),
            _make_outcome(event_type=EventCategory.LISTING, return_24h=8.0),
            _make_outcome(event_type=EventCategory.DELISTING, return_24h=-5.0),
            _make_outcome(event_type=EventCategory.DELISTING, return_24h=-7.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert len(profiles) == 2
        profile_map = {p.event_type: p for p in profiles}

        listing_profile = profile_map[EventCategory.LISTING]
        assert listing_profile.avg_return_24h == pytest.approx(9.0)
        assert listing_profile.sample_size == 2

        delisting_profile = profile_map[EventCategory.DELISTING]
        assert delisting_profile.avg_return_24h == pytest.approx(-6.0)
        assert delisting_profile.sample_size == 2

    def test_three_event_types(self) -> None:
        """Three distinct event types produce three profiles."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(event_type=EventCategory.LISTING),
            _make_outcome(event_type=EventCategory.AIRDROP),
            _make_outcome(event_type=EventCategory.HARD_FORK),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert len(profiles) == 3
        types = {p.event_type for p in profiles}
        assert types == {EventCategory.LISTING, EventCategory.AIRDROP, EventCategory.HARD_FORK}


class TestEmptyInput:
    """Test behavior with empty input."""

    def test_empty_input_returns_empty_list(self) -> None:
        """Empty outcomes list should return empty profiles list."""
        engine = EventImpactEngine()
        profiles = engine.compute_profiles([])
        assert profiles == []


class TestSingleOutcome:
    """Test behavior with a single outcome (std_dev edge case)."""

    def test_single_outcome_std_dev_zero(self) -> None:
        """Single outcome should have std_dev of 0.0 (not enough data)."""
        engine = EventImpactEngine()
        outcomes = [_make_outcome(return_24h=5.0)]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].std_dev_24h == pytest.approx(0.0)

    def test_single_outcome_statistics(self) -> None:
        """Single outcome: avg equals median equals the single value."""
        engine = EventImpactEngine()
        outcomes = [_make_outcome(return_1h=3.0, return_4h=4.0, return_24h=5.0, return_7d=6.0)]

        profiles = engine.compute_profiles(outcomes)

        profile = profiles[0]
        assert profile.avg_return_1h == pytest.approx(3.0)
        assert profile.avg_return_4h == pytest.approx(4.0)
        assert profile.avg_return_24h == pytest.approx(5.0)
        assert profile.avg_return_7d == pytest.approx(6.0)
        assert profile.median_return_24h == pytest.approx(5.0)
        assert profile.max_impact == pytest.approx(5.0)
        assert profile.min_impact == pytest.approx(5.0)

    def test_single_outcome_win_rate(self) -> None:
        """Single positive outcome should give 100% win rate."""
        engine = EventImpactEngine()
        outcomes = [_make_outcome(return_24h=5.0)]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].win_rate_24h == pytest.approx(100.0)

    def test_single_negative_outcome_win_rate(self) -> None:
        """Single negative outcome should give 0% win rate."""
        engine = EventImpactEngine()
        outcomes = [_make_outcome(return_24h=-5.0)]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].win_rate_24h == pytest.approx(0.0)


class TestAllSameValues:
    """Test edge case where all outcomes have the same values."""

    def test_all_same_values(self) -> None:
        """All identical outcomes: avg=median=value, std=0."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_1h=2.0, return_4h=3.0, return_24h=5.0, return_7d=8.0)
            for _ in range(10)
        ]

        profiles = engine.compute_profiles(outcomes)

        profile = profiles[0]
        assert profile.avg_return_1h == pytest.approx(2.0)
        assert profile.avg_return_4h == pytest.approx(3.0)
        assert profile.avg_return_24h == pytest.approx(5.0)
        assert profile.avg_return_7d == pytest.approx(8.0)
        assert profile.median_return_24h == pytest.approx(5.0)
        assert profile.std_dev_24h == pytest.approx(0.0)
        assert profile.win_rate_24h == pytest.approx(100.0)
        assert profile.max_impact == pytest.approx(5.0)
        assert profile.min_impact == pytest.approx(5.0)

    def test_all_zero_returns(self) -> None:
        """All zero returns: win_rate is 0% (zero is not positive)."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=0.0) for _ in range(5)
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].win_rate_24h == pytest.approx(0.0)
        assert profiles[0].avg_return_24h == pytest.approx(0.0)
        assert profiles[0].std_dev_24h == pytest.approx(0.0)


class TestImpactByTier:
    """Test impact by exchange tier computation."""

    def test_impact_by_tier_single_tier(self) -> None:
        """All outcomes from same tier: one entry in impact_by_tier."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(exchange_tier=1, return_24h=5.0),
            _make_outcome(exchange_tier=1, return_24h=7.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].impact_by_tier == {1: pytest.approx(6.0)}

    def test_impact_by_tier_multiple_tiers(self) -> None:
        """Multiple tiers: separate averages per tier."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(exchange_tier=1, return_24h=10.0),
            _make_outcome(exchange_tier=1, return_24h=12.0),
            _make_outcome(exchange_tier=2, return_24h=5.0),
            _make_outcome(exchange_tier=2, return_24h=3.0),
            _make_outcome(exchange_tier=3, return_24h=-2.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        tier_impact = profiles[0].impact_by_tier
        assert tier_impact[1] == pytest.approx(11.0)
        assert tier_impact[2] == pytest.approx(4.0)
        assert tier_impact[3] == pytest.approx(-2.0)

    def test_impact_by_tier_keys(self) -> None:
        """Keys should be the integer tier values present in data."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(exchange_tier=1, return_24h=5.0),
            _make_outcome(exchange_tier=3, return_24h=3.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert set(profiles[0].impact_by_tier.keys()) == {1, 3}


class TestImpactByRegime:
    """Test impact by market regime computation."""

    def test_impact_by_regime_single_regime(self) -> None:
        """All outcomes from same regime: one entry in impact_by_regime."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(market_regime="bull", return_24h=8.0),
            _make_outcome(market_regime="bull", return_24h=12.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].impact_by_regime == {"bull": pytest.approx(10.0)}

    def test_impact_by_regime_multiple_regimes(self) -> None:
        """Multiple regimes: separate averages per regime."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(market_regime="bull", return_24h=10.0),
            _make_outcome(market_regime="bull", return_24h=8.0),
            _make_outcome(market_regime="bear", return_24h=-5.0),
            _make_outcome(market_regime="bear", return_24h=-3.0),
            _make_outcome(market_regime="sideways", return_24h=1.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        regime_impact = profiles[0].impact_by_regime
        assert regime_impact["bull"] == pytest.approx(9.0)
        assert regime_impact["bear"] == pytest.approx(-4.0)
        assert regime_impact["sideways"] == pytest.approx(1.0)

    def test_impact_by_regime_keys(self) -> None:
        """Keys should be the regime strings present in data."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(market_regime="bull", return_24h=5.0),
            _make_outcome(market_regime="panic", return_24h=-10.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert set(profiles[0].impact_by_regime.keys()) == {"bull", "panic"}


class TestConfidenceScaling:
    """Test that confidence scales with sample size using log2 scaling."""

    def test_confidence_zero_samples(self) -> None:
        """Zero sample size should give confidence of 0.0."""
        confidence = EventImpactEngine._compute_sample_size_confidence(0)
        assert confidence == pytest.approx(0.0)

    def test_confidence_one_sample(self) -> None:
        """One sample should give low confidence."""
        confidence = EventImpactEngine._compute_sample_size_confidence(1)
        expected = math.log2(2) / math.log2(100)
        assert confidence == pytest.approx(expected)

    def test_confidence_99_samples_near_max(self) -> None:
        """99 samples: log2(100)/log2(100) = 1.0."""
        confidence = EventImpactEngine._compute_sample_size_confidence(99)
        assert confidence == pytest.approx(1.0)

    def test_confidence_large_sample_capped(self) -> None:
        """Very large sample size should be capped at 1.0."""
        confidence = EventImpactEngine._compute_sample_size_confidence(10000)
        assert confidence == pytest.approx(1.0)

    def test_confidence_increases_with_samples(self) -> None:
        """More samples should produce higher confidence in profiles."""
        engine = EventImpactEngine()
        few_outcomes = [_make_outcome() for _ in range(3)]
        many_outcomes = [_make_outcome() for _ in range(50)]

        few_profiles = engine.compute_profiles(few_outcomes)
        many_profiles = engine.compute_profiles(many_outcomes)

        assert many_profiles[0].confidence > few_profiles[0].confidence

    def test_confidence_monotonically_increasing(self) -> None:
        """Confidence should be monotonically increasing with sample size."""
        prev = 0.0
        for n in [1, 5, 10, 25, 50, 75, 99]:
            c = EventImpactEngine._compute_sample_size_confidence(n)
            assert c >= prev
            prev = c


class TestWinRateBoundary:
    """Test win_rate boundary conditions."""

    def test_all_positive_returns(self) -> None:
        """All positive 24h returns should give 100% win rate."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=1.0),
            _make_outcome(return_24h=5.0),
            _make_outcome(return_24h=0.5),
            _make_outcome(return_24h=10.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].win_rate_24h == pytest.approx(100.0)

    def test_all_negative_returns(self) -> None:
        """All negative 24h returns should give 0% win rate."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=-1.0),
            _make_outcome(return_24h=-5.0),
            _make_outcome(return_24h=-0.5),
            _make_outcome(return_24h=-10.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        assert profiles[0].win_rate_24h == pytest.approx(0.0)

    def test_mixed_returns(self) -> None:
        """Mixed returns should give proportional win rate."""
        engine = EventImpactEngine()
        outcomes = [
            _make_outcome(return_24h=5.0),
            _make_outcome(return_24h=-3.0),
            _make_outcome(return_24h=2.0),
            _make_outcome(return_24h=0.0),  # Zero is not positive
            _make_outcome(return_24h=-1.0),
        ]

        profiles = engine.compute_profiles(outcomes)

        # 2 positive out of 5 = 40%
        assert profiles[0].win_rate_24h == pytest.approx(40.0)

    def test_win_rate_bounded_zero_to_hundred(self) -> None:
        """Win rate should always be between 0.0 and 100.0."""
        engine = EventImpactEngine()
        outcomes = [_make_outcome(return_24h=float(i - 5)) for i in range(11)]

        profiles = engine.compute_profiles(outcomes)

        assert 0.0 <= profiles[0].win_rate_24h <= 100.0


class TestNoLLMImports:
    """Test that no LLM/AI imports exist in the impact module."""

    def test_no_openai_import(self) -> None:
        """Module should not import openai."""
        import ast
        import pathlib

        source = pathlib.Path("src/hermes/plugins/research_engine/impact.py").read_text()
        tree = ast.parse(source)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "openai" not in alias.name.lower()
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    assert "openai" not in node.module.lower()

    def test_no_anthropic_import(self) -> None:
        """Module should not import anthropic."""
        import ast
        import pathlib

        source = pathlib.Path("src/hermes/plugins/research_engine/impact.py").read_text()
        tree = ast.parse(source)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "anthropic" not in alias.name.lower()
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    assert "anthropic" not in node.module.lower()

    def test_no_langchain_import(self) -> None:
        """Module should not import langchain."""
        import ast
        import pathlib

        source = pathlib.Path("src/hermes/plugins/research_engine/impact.py").read_text()
        tree = ast.parse(source)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "langchain" not in alias.name.lower()
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    assert "langchain" not in node.module.lower()

    def test_no_llm_string_in_source(self) -> None:
        """Module source should not contain LLM-related function calls."""
        import pathlib

        source = pathlib.Path("src/hermes/plugins/research_engine/impact.py").read_text()
        llm_indicators = ["openai", "anthropic", "langchain", "ChatGPT", "GPT-4"]
        for indicator in llm_indicators:
            assert indicator.lower() not in source.lower()


class TestEventImpactProfileDataclass:
    """Test that EventImpactProfile has all required fields."""

    def test_all_fields_present(self) -> None:
        """EventImpactProfile should have all specified fields."""
        profile = EventImpactProfile(
            event_type=EventCategory.LISTING,
            sample_size=10,
            avg_return_1h=1.0,
            avg_return_4h=2.0,
            avg_return_24h=5.0,
            avg_return_7d=10.0,
            median_return_24h=4.5,
            std_dev_24h=2.5,
            win_rate_24h=60.0,
            max_impact=15.0,
            min_impact=-3.0,
            impact_by_tier={1: 6.0, 2: 4.0, 3: 2.0},
            impact_by_regime={"bull": 8.0, "bear": -2.0},
            confidence=0.75,
        )

        assert profile.event_type == EventCategory.LISTING
        assert profile.sample_size == 10
        assert profile.avg_return_1h == 1.0
        assert profile.avg_return_4h == 2.0
        assert profile.avg_return_24h == 5.0
        assert profile.avg_return_7d == 10.0
        assert profile.median_return_24h == 4.5
        assert profile.std_dev_24h == 2.5
        assert profile.win_rate_24h == 60.0
        assert profile.max_impact == 15.0
        assert profile.min_impact == -3.0
        assert profile.impact_by_tier == {1: 6.0, 2: 4.0, 3: 2.0}
        assert profile.impact_by_regime == {"bull": 8.0, "bear": -2.0}
        assert profile.confidence == 0.75

    def test_default_mutable_fields(self) -> None:
        """Mutable default fields should be independent instances."""
        profile1 = EventImpactProfile(
            event_type=EventCategory.LISTING,
            sample_size=1,
            avg_return_1h=0.0,
            avg_return_4h=0.0,
            avg_return_24h=0.0,
            avg_return_7d=0.0,
            median_return_24h=0.0,
            std_dev_24h=0.0,
            win_rate_24h=0.0,
            max_impact=0.0,
            min_impact=0.0,
        )
        profile2 = EventImpactProfile(
            event_type=EventCategory.DELISTING,
            sample_size=1,
            avg_return_1h=0.0,
            avg_return_4h=0.0,
            avg_return_24h=0.0,
            avg_return_7d=0.0,
            median_return_24h=0.0,
            std_dev_24h=0.0,
            win_rate_24h=0.0,
            max_impact=0.0,
            min_impact=0.0,
        )

        profile1.impact_by_tier[1] = 5.0
        assert 1 not in profile2.impact_by_tier


class TestHistoricalOutcomeDataclass:
    """Test HistoricalOutcome dataclass."""

    def test_creation(self) -> None:
        """HistoricalOutcome should be creatable with all fields."""
        outcome = HistoricalOutcome(
            event_type=EventCategory.LISTING,
            exchange_tier=1,
            market_regime="bull",
            return_1h=1.5,
            return_4h=3.0,
            return_24h=7.5,
            return_7d=15.0,
        )

        assert outcome.event_type == EventCategory.LISTING
        assert outcome.exchange_tier == 1
        assert outcome.market_regime == "bull"
        assert outcome.return_1h == 1.5
        assert outcome.return_4h == 3.0
        assert outcome.return_24h == 7.5
        assert outcome.return_7d == 15.0
