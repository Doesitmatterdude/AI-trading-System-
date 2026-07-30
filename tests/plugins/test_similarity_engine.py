"""Unit tests for the Similarity Engine.

Tests cover:
- Identical events produce high similarity score
- Completely different events produce low score
- Top K selection works correctly
- Probability distribution sums to ~100%
- Empty historical data returns empty list
- Single historical event
- Configurable weights affect results
- All-same-values edge case
- None values handled gracefully
- Outcome mapping works

All tests use run_async() + mock pattern where needed.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from hermes.plugins.research_engine.models import FeatureVector
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
    SimilarityEngine,
)


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _make_vector(
    event_id: str = "evt-1",
    event_type: str | None = "listing",
    exchange_tier: int | None = 1,
    market_cap_category: str | None = "mid",
    btc_trend: str | None = "bullish",
    volume_change: Decimal | None = Decimal("50.0"),
    volatility: Decimal | None = Decimal("2.5"),
    days_since_launch: int | None = 100,
    fdv_ratio: Decimal | None = Decimal("2.0"),
    liquidity_score: Decimal | None = Decimal("0.5"),
    sector: str | None = "defi",
    blockchain: str | None = "ethereum",
) -> FeatureVector:
    """Helper to create a FeatureVector with sensible defaults."""
    return FeatureVector(
        event_id=event_id,
        event_type=event_type,
        exchange_tier=exchange_tier,
        market_cap_category=market_cap_category,
        btc_trend=btc_trend,
        volume_change=volume_change,
        volatility=volatility,
        days_since_launch=days_since_launch,
        fdv_ratio=fdv_ratio,
        liquidity_score=liquidity_score,
        sector=sector,
        blockchain=blockchain,
    )


class TestIdenticalEvents:
    """Test that identical events produce maximum similarity."""

    def test_identical_events_max_score(self) -> None:
        """Two identical feature vectors should have similarity ~1.0."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [_make_vector(event_id="hist-1")]

        results = engine.find_similar(target, historical, k=1)

        assert len(results) == 1
        assert results[0].similarity_score == pytest.approx(1.0)

    def test_identical_with_multiple_historical(self) -> None:
        """Identical event should score highest among diverse set."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        identical = _make_vector(event_id="identical")
        different = _make_vector(
            event_id="different",
            event_type="delisting",
            exchange_tier=3,
            market_cap_category="micro",
            btc_trend="bearish",
        )

        results = engine.find_similar(target, [different, identical], k=2)

        assert results[0].event_id == "identical"
        assert results[0].similarity_score > results[1].similarity_score


class TestDifferentEvents:
    """Test that completely different events produce low scores."""

    def test_completely_different_events_low_score(self) -> None:
        """Events with all different features should have low similarity."""
        engine = SimilarityEngine()
        target = _make_vector(
            event_id="target",
            event_type="listing",
            exchange_tier=1,
            market_cap_category="mega",
            btc_trend="bullish",
            volume_change=Decimal("100.0"),
            volatility=Decimal("1.0"),
            days_since_launch=1000,
            fdv_ratio=Decimal("10.0"),
            liquidity_score=Decimal("0.9"),
            sector="defi",
            blockchain="ethereum",
        )
        different = _make_vector(
            event_id="hist-1",
            event_type="delisting",
            exchange_tier=3,
            market_cap_category="micro",
            btc_trend="bearish",
            volume_change=Decimal("0.0"),
            volatility=Decimal("10.0"),
            days_since_launch=1,
            fdv_ratio=Decimal("0.1"),
            liquidity_score=Decimal("0.01"),
            sector="gaming",
            blockchain="solana",
        )

        results = engine.find_similar(target, [different], k=1)

        assert len(results) == 1
        assert results[0].similarity_score < 0.3


class TestTopKSelection:
    """Test that top K selection works correctly."""

    def test_top_k_selection(self) -> None:
        """Requesting k=3 should return exactly 3 results from 10."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [
            _make_vector(event_id=f"hist-{i}", days_since_launch=i * 50)
            for i in range(10)
        ]

        results = engine.find_similar(target, historical, k=3)

        assert len(results) == 3

    def test_k_larger_than_historical(self) -> None:
        """Requesting k > len(historical) should return all available."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [_make_vector(event_id=f"hist-{i}") for i in range(3)]

        results = engine.find_similar(target, historical, k=10)

        assert len(results) == 3

    def test_results_sorted_by_score(self) -> None:
        """Results should be sorted by similarity score descending."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [
            _make_vector(event_id="hist-0", event_type="listing"),
            _make_vector(event_id="hist-1", event_type="delisting"),
            _make_vector(event_id="hist-2", event_type="listing",
                         exchange_tier=3),
        ]

        results = engine.find_similar(target, historical, k=3)

        for i in range(len(results) - 1):
            assert results[i].similarity_score >= results[i + 1].similarity_score


class TestProbabilityDistribution:
    """Test probability distribution computation."""

    def test_probability_distribution_sums_to_100(self) -> None:
        """Pump + dump + neutral percentages should sum to 100."""
        engine = SimilarityEngine()
        events = [
            SimilarEvent(event_id="e1", similarity_score=0.9, outcome="pump"),
            SimilarEvent(event_id="e2", similarity_score=0.8, outcome="dump"),
            SimilarEvent(event_id="e3", similarity_score=0.7, outcome="neutral"),
            SimilarEvent(event_id="e4", similarity_score=0.6, outcome="pump"),
        ]

        dist = engine.compute_probability_distribution(events)

        total = dist.pump_pct + dist.dump_pct + dist.neutral_pct
        assert total == pytest.approx(100.0)

    def test_all_pumps(self) -> None:
        """All pump outcomes should give 100% pump."""
        engine = SimilarityEngine()
        events = [
            SimilarEvent(event_id=f"e{i}", similarity_score=0.9, outcome="pump")
            for i in range(5)
        ]

        dist = engine.compute_probability_distribution(events)

        assert dist.pump_pct == pytest.approx(100.0)
        assert dist.dump_pct == pytest.approx(0.0)
        assert dist.neutral_pct == pytest.approx(0.0)

    def test_average_return_computed(self) -> None:
        """Average return should be computed from outcome mapping."""
        engine = SimilarityEngine()
        events = [
            SimilarEvent(event_id="e1", similarity_score=0.9, outcome="pump"),
            SimilarEvent(event_id="e2", similarity_score=0.8, outcome="dump"),
        ]

        dist = engine.compute_probability_distribution(events)

        # pump=+10%, dump=-10%, average = 0%
        assert dist.average_return == pytest.approx(0.0)

    def test_sample_size_correct(self) -> None:
        """Sample size should count only events with outcomes."""
        engine = SimilarityEngine()
        events = [
            SimilarEvent(event_id="e1", similarity_score=0.9, outcome="pump"),
            SimilarEvent(event_id="e2", similarity_score=0.8, outcome=None),
            SimilarEvent(event_id="e3", similarity_score=0.7, outcome="dump"),
        ]

        dist = engine.compute_probability_distribution(events)

        assert dist.sample_size == 2

    def test_empty_events_list(self) -> None:
        """Empty list should return zero distribution."""
        engine = SimilarityEngine()
        dist = engine.compute_probability_distribution([])

        assert dist.pump_pct == 0.0
        assert dist.dump_pct == 0.0
        assert dist.neutral_pct == 0.0
        assert dist.sample_size == 0


class TestEmptyHistoricalData:
    """Test behavior with empty historical data."""

    def test_empty_historical_data(self) -> None:
        """Empty historical list should return empty results."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")

        results = engine.find_similar(target, [], k=10)

        assert results == []


class TestSingleHistoricalEvent:
    """Test behavior with a single historical event."""

    def test_single_historical_event(self) -> None:
        """Single historical event should be returned."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [_make_vector(event_id="only-one")]

        results = engine.find_similar(target, historical, k=5)

        assert len(results) == 1
        assert results[0].event_id == "only-one"


class TestConfigurableWeights:
    """Test that configurable weights affect results."""

    def test_configurable_weights_affect_results(self) -> None:
        """Custom weights should change which events rank highest."""
        engine = SimilarityEngine()
        target = _make_vector(
            event_id="target",
            event_type="listing",
            sector="defi",
        )
        # Same event_type, different sector
        same_type = _make_vector(
            event_id="same-type",
            event_type="listing",
            sector="gaming",
        )
        # Different event_type, same sector
        same_sector = _make_vector(
            event_id="same-sector",
            event_type="delisting",
            sector="defi",
        )

        # With high event_type weight, same_type should win
        results_type_heavy = engine.find_similar(
            target,
            [same_type, same_sector],
            k=2,
            weights={"event_type": 10.0, "sector": 0.1},
        )
        assert results_type_heavy[0].event_id == "same-type"

        # With high sector weight, same_sector should win
        results_sector_heavy = engine.find_similar(
            target,
            [same_type, same_sector],
            k=2,
            weights={"event_type": 0.1, "sector": 10.0},
        )
        assert results_sector_heavy[0].event_id == "same-sector"


class TestAllSameValues:
    """Test edge case where all historical events are identical."""

    def test_all_same_values_edge_case(self) -> None:
        """All identical historical events should have the same score."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [_make_vector(event_id=f"hist-{i}") for i in range(5)]

        results = engine.find_similar(target, historical, k=5)

        # All scores should be equal (1.0 for identical)
        scores = [r.similarity_score for r in results]
        assert all(s == pytest.approx(scores[0]) for s in scores)


class TestNoneValuesHandled:
    """Test that None values are handled gracefully."""

    def test_none_values_handled_gracefully(self) -> None:
        """Features with None should be skipped, not cause errors."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        # Historical event with many None values
        sparse = FeatureVector(
            event_id="sparse",
            event_type="listing",
            exchange_tier=None,
            market_cap_category=None,
            btc_trend=None,
            volume_change=None,
            volatility=None,
            days_since_launch=None,
            fdv_ratio=None,
            liquidity_score=None,
            sector=None,
            blockchain=None,
        )

        results = engine.find_similar(target, [sparse], k=1)

        assert len(results) == 1
        # Should still compute a score (based on event_type match only)
        assert 0.0 <= results[0].similarity_score <= 1.0

    def test_target_none_values(self) -> None:
        """Target with None values should still work."""
        engine = SimilarityEngine()
        target = FeatureVector(
            event_id="target",
            event_type=None,
            exchange_tier=None,
            market_cap_category=None,
            btc_trend=None,
            volume_change=None,
            volatility=None,
            days_since_launch=None,
            fdv_ratio=None,
            liquidity_score=None,
            sector=None,
            blockchain=None,
        )
        historical = [_make_vector(event_id="hist-1")]

        results = engine.find_similar(target, historical, k=1)

        assert len(results) == 1
        # With all None, no features match, score should be 0
        assert results[0].similarity_score == pytest.approx(0.0)


class TestOutcomeMapping:
    """Test that outcome mapping works correctly."""

    def test_outcome_mapping_works(self) -> None:
        """Outcomes dict should be applied to results."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [
            _make_vector(event_id="hist-1"),
            _make_vector(event_id="hist-2", event_type="delisting"),
        ]
        outcomes = {"hist-1": "pump", "hist-2": "dump"}

        results = engine.find_similar(
            target, historical, k=2, outcomes=outcomes
        )

        # Find results by event_id
        result_map = {r.event_id: r for r in results}
        assert result_map["hist-1"].outcome == "pump"
        assert result_map["hist-2"].outcome == "dump"

    def test_missing_outcome_is_none(self) -> None:
        """Events not in outcomes dict should have None outcome."""
        engine = SimilarityEngine()
        target = _make_vector(event_id="target")
        historical = [_make_vector(event_id="hist-1")]

        results = engine.find_similar(target, historical, k=1, outcomes={})

        assert results[0].outcome is None
