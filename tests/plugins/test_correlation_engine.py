"""Unit tests for the Correlation Engine.

Tests cover:
- Basic 2-factor correlation computation
- 3-factor correlation filtering
- Lift computation (positive and negative)
- Statistical significance flag logic
- Top correlations ranked by lift
- Correlation matrix coefficient computation
- Edge cases (empty data, no matches, single event, all same returns)
- Boundary tests (confidence clamped 0-1)
- Configurable minimum sample size threshold
- Verification that no LLM imports exist

All tests use deterministic, realistic mocked data.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import ast
import math
import pathlib

import pytest

from hermes.plugins.research_engine.correlation import (
    CorrelationEngine,
    CorrelationEvent,
    CorrelationMatrix,
    CorrelationResult,
)


def _make_event(
    event_type: str = "listing",
    market_regime: str = "bull",
    exchange_tier: int = 1,
    sector: str | None = "defi",
    blockchain: str | None = "ethereum",
    return_24h: float = 5.0,
) -> CorrelationEvent:
    """Helper to create a CorrelationEvent with sensible defaults."""
    return CorrelationEvent(
        event_type=event_type,
        market_regime=market_regime,
        exchange_tier=exchange_tier,
        sector=sector,
        blockchain=blockchain,
        return_24h=return_24h,
    )


def _make_diverse_events(n: int = 20) -> list[CorrelationEvent]:
    """Create a diverse set of events for testing.

    Generates events with varied factors to test multi-factor filtering.
    """
    events: list[CorrelationEvent] = []
    event_types = ["listing", "token_unlock", "token_burn"]
    regimes = ["bull", "bear", "sideways"]
    tiers = [1, 2, 3]
    sectors = ["defi", "gaming", "infrastructure"]
    chains = ["ethereum", "solana", "polygon"]

    for i in range(n):
        # Vary returns: listings in bull on tier-1 tend to do better
        base_return = 3.0
        et = event_types[i % 3]
        regime = regimes[i % 3]
        tier = tiers[i % 3]

        # Create a pattern: listings in bull markets on tier-1 do well
        if et == "listing" and regime == "bull" and tier == 1:
            ret = 12.0 + (i % 5)
        elif et == "listing" and regime == "bear":
            ret = -5.0 + (i % 3)
        elif et == "token_unlock" and regime == "bear":
            ret = -8.0 - (i % 4)
        else:
            ret = base_return + (i % 7) - 3.0

        events.append(
            CorrelationEvent(
                event_type=et,
                market_regime=regime,
                exchange_tier=tier,
                sector=sectors[i % 3],
                blockchain=chains[i % 3],
                return_24h=ret,
            )
        )

    return events


class TestBasicCorrelation:
    """Test basic 2-factor correlation queries."""

    def test_two_factor_query_returns_results(self) -> None:
        """A 2-factor query should filter and return correct stats."""
        events = [
            _make_event(event_type="listing", market_regime="bull", return_24h=10.0),
            _make_event(event_type="listing", market_regime="bull", return_24h=8.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-3.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-5.0),
            _make_event(event_type="listing", market_regime="bull", return_24h=12.0),
        ]

        engine = CorrelationEngine(min_sample_size=2)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        assert result.sample_size == 3
        assert result.avg_return == pytest.approx(10.0, abs=0.01)
        assert result.win_rate == pytest.approx(100.0, abs=0.01)

    def test_two_factor_baseline_includes_all_same_type(self) -> None:
        """Baseline should include all events of the same event_type."""
        events = [
            _make_event(event_type="listing", market_regime="bull", return_24h=10.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-4.0),
            _make_event(event_type="token_burn", market_regime="bull", return_24h=20.0),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # Baseline is all listings: (10.0 + (-4.0)) / 2 = 3.0
        assert result.baseline_avg_return == pytest.approx(3.0, abs=0.01)

    def test_factors_stored_in_result(self) -> None:
        """The factors dict should be stored in the result."""
        events = [_make_event()]
        engine = CorrelationEngine(min_sample_size=1)
        factors = {"event_type": "listing", "market_regime": "bull"}
        result = engine.compute_correlation(events, factors)

        assert result.factors == factors


class TestThreeFactorCorrelation:
    """Test 3-factor correlation queries."""

    def test_three_factor_filtering(self) -> None:
        """3-factor query filters on all three criteria."""
        events = [
            _make_event(event_type="listing", market_regime="bull", exchange_tier=1, return_24h=15.0),
            _make_event(event_type="listing", market_regime="bull", exchange_tier=2, return_24h=5.0),
            _make_event(event_type="listing", market_regime="bull", exchange_tier=1, return_24h=12.0),
            _make_event(event_type="listing", market_regime="bear", exchange_tier=1, return_24h=-3.0),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events,
            {"event_type": "listing", "market_regime": "bull", "exchange_tier": "1"},
        )

        assert result.sample_size == 2
        assert result.avg_return == pytest.approx(13.5, abs=0.01)

    def test_three_factor_with_sector(self) -> None:
        """3-factor query with sector filter."""
        events = [
            _make_event(event_type="listing", market_regime="bull", sector="defi", return_24h=10.0),
            _make_event(event_type="listing", market_regime="bull", sector="gaming", return_24h=3.0),
            _make_event(event_type="listing", market_regime="bull", sector="defi", return_24h=8.0),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events,
            {"event_type": "listing", "market_regime": "bull", "sector": "defi"},
        )

        assert result.sample_size == 2
        assert result.avg_return == pytest.approx(9.0, abs=0.01)


class TestLiftComputation:
    """Test lift calculation (percentage improvement over baseline)."""

    def test_positive_lift(self) -> None:
        """Positive lift when filtered set outperforms baseline."""
        events = [
            _make_event(event_type="listing", market_regime="bull", return_24h=10.0),
            _make_event(event_type="listing", market_regime="bull", return_24h=12.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-2.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-4.0),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # Baseline avg: (10 + 12 - 2 - 4) / 4 = 4.0
        # Filtered avg: (10 + 12) / 2 = 11.0
        # Lift: ((11.0 - 4.0) / |4.0|) * 100 = 175.0%
        assert result.lift == pytest.approx(175.0, abs=0.01)

    def test_negative_lift(self) -> None:
        """Negative lift when filtered set underperforms baseline."""
        events = [
            _make_event(event_type="listing", market_regime="bull", return_24h=10.0),
            _make_event(event_type="listing", market_regime="bull", return_24h=12.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-2.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-4.0),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bear"}
        )

        # Baseline avg: 4.0, Filtered avg: -3.0
        # Lift: ((-3.0 - 4.0) / |4.0|) * 100 = -175.0%
        assert result.lift == pytest.approx(-175.0, abs=0.01)

    def test_zero_baseline_returns_zero_lift(self) -> None:
        """When baseline avg return is zero, lift should be 0."""
        events = [
            _make_event(event_type="listing", market_regime="bull", return_24h=5.0),
            _make_event(event_type="listing", market_regime="bear", return_24h=-5.0),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # Baseline avg: (5 + (-5)) / 2 = 0.0
        assert result.lift == pytest.approx(0.0, abs=0.01)


class TestStatisticalSignificance:
    """Test statistical significance flag logic."""

    def test_significant_when_sample_and_effect_sufficient(self) -> None:
        """Significance = True when sample >= min AND effect > 1 std dev."""
        # Create 10 bull events with high returns and 10 bear with low returns
        events: list[CorrelationEvent] = []
        for _ in range(10):
            events.append(_make_event(market_regime="bull", return_24h=15.0))
        for _ in range(10):
            events.append(_make_event(market_regime="bear", return_24h=-5.0))

        engine = CorrelationEngine(min_sample_size=10)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # Baseline std dev of [15,15,...,-5,-5,...] is large
        # Effect (15.0 - 5.0 = 10.0) should be > std dev
        assert result.statistical_significance is True

    def test_not_significant_when_sample_too_small(self) -> None:
        """Not significant when sample size is below threshold."""
        events = [
            _make_event(market_regime="bull", return_24h=50.0),
            _make_event(market_regime="bear", return_24h=-50.0),
        ]

        engine = CorrelationEngine(min_sample_size=10)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # Only 1 matching event, below threshold of 10
        assert result.statistical_significance is False

    def test_not_significant_when_effect_small(self) -> None:
        """Not significant when effect is smaller than 1 std dev."""
        # Create events where bull is barely different from overall
        events: list[CorrelationEvent] = []
        for i in range(15):
            events.append(_make_event(market_regime="bull", return_24h=5.0 + i * 0.1))
        for i in range(15):
            events.append(_make_event(market_regime="bear", return_24h=4.5 + i * 0.1))

        engine = CorrelationEngine(min_sample_size=10)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # The difference between bull avg and overall avg is tiny
        # compared to the overall std dev, so not significant
        assert result.statistical_significance is False


class TestTopCorrelations:
    """Test find_top_correlations method."""

    def test_returns_sorted_by_absolute_lift(self) -> None:
        """Top correlations should be sorted by absolute lift descending."""
        events = _make_diverse_events(30)

        engine = CorrelationEngine(min_sample_size=1)
        results = engine.find_top_correlations(events, max_factors=2, top_n=5)

        assert len(results) <= 5
        # Verify sorted by absolute lift descending
        lifts = [abs(r.lift) for r in results]
        assert lifts == sorted(lifts, reverse=True)

    def test_limits_to_top_n(self) -> None:
        """Should not return more than top_n results."""
        events = _make_diverse_events(30)

        engine = CorrelationEngine(min_sample_size=1)
        results = engine.find_top_correlations(events, max_factors=2, top_n=3)

        assert len(results) <= 3

    def test_includes_two_and_three_factor_combos(self) -> None:
        """With max_factors=3, should include 2-factor and 3-factor results."""
        events = _make_diverse_events(30)

        engine = CorrelationEngine(min_sample_size=1)
        results = engine.find_top_correlations(events, max_factors=3, top_n=50)

        # Check we have results with both 2 and 3 factors
        factor_counts = {len(r.factors) for r in results}
        assert 2 in factor_counts
        # 3-factor combos should also be present given enough data
        assert 3 in factor_counts

    def test_empty_events_returns_empty(self) -> None:
        """Empty event list returns empty results."""
        engine = CorrelationEngine(min_sample_size=1)
        results = engine.find_top_correlations([], max_factors=2, top_n=5)
        assert results == []

    def test_max_iterations_guard(self) -> None:
        """max_iterations caps the number of combinations evaluated."""
        events = _make_diverse_events(30)

        engine = CorrelationEngine(min_sample_size=1)
        # With max_iterations=1, should stop after 1 combination
        results = engine.find_top_correlations(
            events, max_factors=3, top_n=50, max_iterations=1
        )
        # Should have at most 1 result (may be 0 if first combo has no matches)
        assert len(results) <= 1

    def test_factor_value_filtering_by_min_sample_size(self) -> None:
        """Factor values below min_sample_size are excluded from search."""
        # Create events where "rare_sector" appears only once
        events = [
            _make_event(sector="defi", return_24h=5.0),
            _make_event(sector="defi", return_24h=6.0),
            _make_event(sector="defi", return_24h=7.0),
            _make_event(sector="rare_sector", return_24h=100.0),
        ]

        # With min_sample_size=3, "rare_sector" should be excluded
        engine = CorrelationEngine(min_sample_size=3)
        results = engine.find_top_correlations(events, max_factors=2, top_n=50)

        # None of the results should include rare_sector as a factor
        for result in results:
            assert result.factors.get("sector") != "rare_sector"


class TestCorrelationMatrix:
    """Test correlation matrix computation."""

    def test_matrix_returns_pairs(self) -> None:
        """Matrix should return one entry per factor pair."""
        events = _make_diverse_events(20)
        engine = CorrelationEngine()

        results = engine.compute_correlation_matrix(
            events, ["event_type", "market_regime", "exchange_tier"]
        )

        # 3 factors = 3 pairs: (A,B), (A,C), (B,C)
        assert len(results) == 3

    def test_matrix_coefficient_range(self) -> None:
        """Correlation coefficients should be between -1 and 1."""
        events = _make_diverse_events(20)
        engine = CorrelationEngine()

        results = engine.compute_correlation_matrix(
            events, ["event_type", "market_regime"]
        )

        for entry in results:
            assert -1.0 <= entry.correlation_coefficient <= 1.0

    def test_matrix_sample_size_matches_events(self) -> None:
        """Sample size in matrix should match number of events."""
        events = _make_diverse_events(15)
        engine = CorrelationEngine()

        results = engine.compute_correlation_matrix(
            events, ["event_type", "market_regime"]
        )

        for entry in results:
            assert entry.sample_size == 15

    def test_matrix_insufficient_factors(self) -> None:
        """With fewer than 2 factor names, return empty list."""
        events = _make_diverse_events(10)
        engine = CorrelationEngine()

        results = engine.compute_correlation_matrix(events, ["event_type"])
        assert results == []

    def test_matrix_empty_events(self) -> None:
        """Empty events list returns empty matrix."""
        engine = CorrelationEngine()
        results = engine.compute_correlation_matrix(
            [], ["event_type", "market_regime"]
        )
        assert results == []


class TestEdgeCases:
    """Test edge cases: empty data, no matches, single event, all same values."""

    def test_empty_events_list(self) -> None:
        """Empty events list returns default CorrelationResult."""
        engine = CorrelationEngine()
        result = engine.compute_correlation(
            [], {"event_type": "listing", "market_regime": "bull"}
        )

        assert result.sample_size == 0
        assert result.avg_return == 0.0
        assert result.lift == 0.0
        assert result.statistical_significance is False

    def test_empty_factors_dict(self) -> None:
        """Empty factors dict returns default CorrelationResult."""
        events = [_make_event()]
        engine = CorrelationEngine()
        result = engine.compute_correlation(events, {})

        assert result.sample_size == 0

    def test_no_matching_events(self) -> None:
        """When no events match the factors, sample_size is 0."""
        events = [
            _make_event(event_type="listing", market_regime="bull"),
            _make_event(event_type="listing", market_regime="bull"),
        ]

        engine = CorrelationEngine()
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bear"}
        )

        assert result.sample_size == 0
        assert result.avg_return == 0.0

    def test_single_event(self) -> None:
        """Single event should produce valid result."""
        events = [_make_event(return_24h=7.5)]
        engine = CorrelationEngine(min_sample_size=1)

        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        assert result.sample_size == 1
        assert result.avg_return == pytest.approx(7.5, abs=0.01)
        assert result.win_rate == pytest.approx(100.0, abs=0.01)

    def test_all_same_returns(self) -> None:
        """All events with same return should produce zero std dev and no significance."""
        events = [
            _make_event(market_regime="bull", return_24h=5.0),
            _make_event(market_regime="bull", return_24h=5.0),
            _make_event(market_regime="bear", return_24h=5.0),
        ] * 5  # 15 events all with return 5.0

        engine = CorrelationEngine(min_sample_size=5)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        # Zero std dev means no significance
        assert result.statistical_significance is False
        assert result.lift == pytest.approx(0.0, abs=0.01)

    def test_none_sector_and_blockchain(self) -> None:
        """Events with None sector/blockchain should not match sector queries."""
        events = [
            CorrelationEvent(
                event_type="listing",
                market_regime="bull",
                exchange_tier=1,
                sector=None,
                blockchain=None,
                return_24h=10.0,
            ),
        ]

        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "sector": "defi"}
        )

        assert result.sample_size == 0

    def test_zero_sample_size_confidence(self) -> None:
        """Zero sample size should give zero confidence."""
        engine = CorrelationEngine()
        result = engine.compute_correlation(
            [], {"event_type": "listing"}
        )
        assert result.confidence == 0.0


class TestBoundary:
    """Test boundary conditions: confidence clamped 0-1."""

    def test_confidence_clamped_to_zero_minimum(self) -> None:
        """Confidence should never be below 0.0."""
        engine = CorrelationEngine()
        # Zero events = zero confidence
        result = engine.compute_correlation([], {"event_type": "listing"})
        assert result.confidence >= 0.0

    def test_confidence_clamped_to_one_maximum(self) -> None:
        """Confidence should never exceed 1.0 even with large sample."""
        events = [_make_event(return_24h=float(i)) for i in range(200)]
        engine = CorrelationEngine(min_sample_size=1)

        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        assert result.confidence <= 1.0

    def test_confidence_increases_with_sample_size(self) -> None:
        """Larger sample sizes should yield higher confidence."""
        engine = CorrelationEngine(min_sample_size=1)

        small_events = [_make_event(return_24h=5.0) for _ in range(3)]
        large_events = [_make_event(return_24h=5.0) for _ in range(50)]

        small_result = engine.compute_correlation(
            small_events, {"event_type": "listing", "market_regime": "bull"}
        )
        large_result = engine.compute_correlation(
            large_events, {"event_type": "listing", "market_regime": "bull"}
        )

        assert large_result.confidence > small_result.confidence

    def test_win_rate_between_zero_and_hundred(self) -> None:
        """Win rate should always be between 0.0 and 100.0."""
        events = [
            _make_event(return_24h=-5.0),
            _make_event(return_24h=-3.0),
        ]
        engine = CorrelationEngine(min_sample_size=1)
        result = engine.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )

        assert 0.0 <= result.win_rate <= 100.0


class TestMinSampleSize:
    """Test configurable minimum sample size threshold."""

    def test_default_min_sample_size_is_ten(self) -> None:
        """Default min sample size should be 10."""
        engine = CorrelationEngine()
        assert engine._min_sample_size == 10

    def test_custom_min_sample_size(self) -> None:
        """Custom min sample size should be respected."""
        engine = CorrelationEngine(min_sample_size=5)
        assert engine._min_sample_size == 5

    def test_significance_respects_custom_threshold(self) -> None:
        """Statistical significance should use the configured threshold."""
        # Create events with a strong effect but only 5 matching
        events: list[CorrelationEvent] = []
        for _ in range(5):
            events.append(_make_event(market_regime="bull", return_24h=20.0))
        for _ in range(5):
            events.append(_make_event(market_regime="bear", return_24h=-10.0))

        # With min_sample_size=5, should be significant
        engine_low = CorrelationEngine(min_sample_size=5)
        result_low = engine_low.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )
        assert result_low.statistical_significance is True

        # With min_sample_size=10, should NOT be significant (only 5 matching)
        engine_high = CorrelationEngine(min_sample_size=10)
        result_high = engine_high.compute_correlation(
            events, {"event_type": "listing", "market_regime": "bull"}
        )
        assert result_high.statistical_significance is False


class TestNoLLM:
    """Verify no LLM or AI imports exist in the correlation module."""

    def test_no_llm_imports_in_source(self) -> None:
        """The correlation.py module must not import any LLM/AI libraries."""
        source_path = pathlib.Path(
            "src/hermes/plugins/research_engine/correlation.py"
        )
        source_code = source_path.read_text()
        tree = ast.parse(source_code)

        # Forbidden module patterns
        forbidden = [
            "openai",
            "anthropic",
            "langchain",
            "llama",
            "transformers",
            "torch",
            "tensorflow",
            "cohere",
            "ai21",
            "bedrock",
            "genai",
            "vertexai",
        ]

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module_name = alias.name.lower()
                    for f in forbidden:
                        assert f not in module_name, (
                            f"Forbidden LLM import found: {alias.name}"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.module is not None:
                    module_name = node.module.lower()
                    for f in forbidden:
                        assert f not in module_name, (
                            f"Forbidden LLM import found: {node.module}"
                        )

    def test_no_llm_string_references(self) -> None:
        """No LLM-related string references in the source code."""
        source_path = pathlib.Path(
            "src/hermes/plugins/research_engine/correlation.py"
        )
        source_code = source_path.read_text()

        # Should not contain calls to LLM APIs
        forbidden_patterns = [
            "openai.ChatCompletion",
            "anthropic.Anthropic",
            "langchain",
            "llm.predict",
            "model.generate",
        ]

        for pattern in forbidden_patterns:
            assert pattern not in source_code, (
                f"Forbidden LLM pattern found: {pattern}"
            )
