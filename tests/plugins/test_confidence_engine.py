"""Unit tests for the Confidence Engine.

Tests cover:
- Freshness decay (exponential with configurable half-life)
- Corroboration bonus (multiple sources agree)
- Source quality weighting (known vs unknown sources)
- Sample size factor (log scaling)
- Overall confidence bounds (0.0-1.0)
- Edge cases (no sources, single source, very old data)
- All factors combined

All tests use run_async() + mock pattern where needed.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
import math

import pytest

from hermes.plugins.research_engine.confidence import (
    ConfidenceAssessment,
    ConfidenceEngine,
)


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class TestFreshnessDecay:
    """Test freshness exponential decay calculations."""

    def test_freshness_decay_recent(self) -> None:
        """Age=0 hours should produce freshness of 1.0."""
        engine = ConfidenceEngine(half_life_hours=24.0)
        result = engine.compute_confidence(
            data_age_hours=0.0,
            sources=["source_a"],
        )
        assert result.freshness == pytest.approx(1.0)

    def test_freshness_decay_one_half_life(self) -> None:
        """Age equal to half-life should produce freshness of 0.5."""
        engine = ConfidenceEngine(half_life_hours=24.0)
        result = engine.compute_confidence(
            data_age_hours=24.0,
            sources=["source_a"],
        )
        assert result.freshness == pytest.approx(0.5)

    def test_freshness_decay_old(self) -> None:
        """Age=48 hours with 24h half-life should produce freshness ~0.25."""
        engine = ConfidenceEngine(half_life_hours=24.0)
        result = engine.compute_confidence(
            data_age_hours=48.0,
            sources=["source_a"],
        )
        assert result.freshness == pytest.approx(0.25)

    def test_freshness_decay_very_old(self) -> None:
        """Age=1000 hours should produce very low freshness."""
        engine = ConfidenceEngine(half_life_hours=24.0)
        result = engine.compute_confidence(
            data_age_hours=1000.0,
            sources=["source_a"],
        )
        assert result.freshness < 0.001

    def test_freshness_custom_half_life(self) -> None:
        """Custom half-life should change decay rate."""
        engine = ConfidenceEngine(half_life_hours=12.0)
        result = engine.compute_confidence(
            data_age_hours=12.0,
            sources=["source_a"],
        )
        assert result.freshness == pytest.approx(0.5)


class TestCorroborationBonus:
    """Test corroboration scoring."""

    def test_single_source_baseline(self) -> None:
        """Single corroborating source gives baseline score of 0.5."""
        engine = ConfidenceEngine()
        # Access internal method for isolated testing
        score = engine._compute_corroboration(1)
        assert score == pytest.approx(0.5)

    def test_two_sources_bonus(self) -> None:
        """Two corroborating sources add 0.1 bonus."""
        engine = ConfidenceEngine()
        score = engine._compute_corroboration(2)
        assert score == pytest.approx(0.6)

    def test_four_sources_capped_bonus(self) -> None:
        """Four sources: bonus capped at 0.3."""
        engine = ConfidenceEngine()
        score = engine._compute_corroboration(4)
        assert score == pytest.approx(0.8)

    def test_many_sources_cap(self) -> None:
        """Many corroborating sources should not exceed cap."""
        engine = ConfidenceEngine()
        score = engine._compute_corroboration(10)
        # base 0.5 + min(0.3, 0.1*9) = 0.5 + 0.3 = 0.8
        assert score == pytest.approx(0.8)

    def test_zero_sources(self) -> None:
        """Zero corroborating sources gives 0.0."""
        engine = ConfidenceEngine()
        score = engine._compute_corroboration(0)
        assert score == pytest.approx(0.0)

    def test_corroboration_increases_confidence(self) -> None:
        """More corroboration should increase overall confidence."""
        engine = ConfidenceEngine()
        result_one = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["source_a"],
            corroborating_sources=1,
        )
        result_many = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["source_a"],
            corroborating_sources=5,
        )
        assert result_many.confidence > result_one.confidence


class TestSourceQualityWeighting:
    """Test source quality computation."""

    def test_known_reliable_source(self) -> None:
        """Known reliable source should produce high source quality."""
        engine = ConfidenceEngine(
            source_weights={"trusted_feed": 0.9, "blog": 0.3}
        )
        result = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["trusted_feed"],
        )
        assert result.source_quality == pytest.approx(0.9)

    def test_unknown_source_defaults(self) -> None:
        """Unknown source should default to 0.5."""
        engine = ConfidenceEngine(source_weights={"trusted_feed": 0.9})
        result = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["unknown_source"],
        )
        assert result.source_quality == pytest.approx(0.5)

    def test_multiple_sources_averaged(self) -> None:
        """Multiple sources should have their qualities averaged."""
        engine = ConfidenceEngine(
            source_weights={"high_quality": 0.9, "low_quality": 0.3}
        )
        result = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["high_quality", "low_quality"],
        )
        assert result.source_quality == pytest.approx(0.6)

    def test_reliable_source_increases_confidence(self) -> None:
        """More reliable source should give higher overall confidence."""
        engine = ConfidenceEngine(
            source_weights={"reliable": 0.95, "unreliable": 0.1}
        )
        result_reliable = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["reliable"],
        )
        result_unreliable = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["unreliable"],
        )
        assert result_reliable.confidence > result_unreliable.confidence


class TestSampleSizeFactor:
    """Test sample size log scaling."""

    def test_zero_samples(self) -> None:
        """Zero sample size should give factor of 0.0."""
        engine = ConfidenceEngine()
        factor = engine._compute_sample_size_factor(0)
        assert factor == pytest.approx(0.0)

    def test_one_sample(self) -> None:
        """One sample should give low factor."""
        engine = ConfidenceEngine()
        factor = engine._compute_sample_size_factor(1)
        # log2(2) / log2(100) = 1.0 / 6.644 ~= 0.15
        expected = math.log2(2) / math.log2(100)
        assert factor == pytest.approx(expected)

    def test_hundred_samples_near_max(self) -> None:
        """99 samples should approach 1.0."""
        engine = ConfidenceEngine()
        factor = engine._compute_sample_size_factor(99)
        # log2(100) / log2(100) = 1.0
        assert factor == pytest.approx(1.0)

    def test_large_sample_capped(self) -> None:
        """Very large sample size should be capped at 1.0."""
        engine = ConfidenceEngine()
        factor = engine._compute_sample_size_factor(10000)
        assert factor == pytest.approx(1.0)

    def test_sample_size_increases_confidence(self) -> None:
        """More samples should increase overall confidence."""
        engine = ConfidenceEngine()
        result_few = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["source_a"],
            sample_size=2,
        )
        result_many = engine.compute_confidence(
            data_age_hours=1.0,
            sources=["source_a"],
            sample_size=100,
        )
        assert result_many.confidence > result_few.confidence


class TestConfidenceBounds:
    """Test that confidence is always bounded between 0.0 and 1.0."""

    def test_confidence_never_exceeds_one(self) -> None:
        """Even with all perfect inputs, confidence should not exceed 1.0."""
        engine = ConfidenceEngine(
            half_life_hours=24.0,
            source_weights={"perfect_source": 1.0},
        )
        result = engine.compute_confidence(
            data_age_hours=0.0,
            sources=["perfect_source"],
            corroborating_sources=10,
            historical_accuracy=1.0,
            sample_size=10000,
        )
        assert 0.0 <= result.confidence <= 1.0

    def test_confidence_never_below_zero(self) -> None:
        """Even with all terrible inputs, confidence should not go below 0.0."""
        engine = ConfidenceEngine(
            half_life_hours=24.0,
            source_weights={"bad_source": 0.0},
        )
        result = engine.compute_confidence(
            data_age_hours=10000.0,
            sources=["bad_source"],
            corroborating_sources=0,
            historical_accuracy=0.0,
            sample_size=0,
        )
        assert 0.0 <= result.confidence <= 1.0

    def test_uncertainty_complement(self) -> None:
        """Uncertainty should always equal 1.0 - confidence."""
        engine = ConfidenceEngine()
        result = engine.compute_confidence(
            data_age_hours=5.0,
            sources=["source_a", "source_b"],
            corroborating_sources=2,
            historical_accuracy=0.7,
            sample_size=50,
        )
        assert result.uncertainty == pytest.approx(1.0 - result.confidence)


class TestEdgeCases:
    """Test edge cases for the confidence engine."""

    def test_no_sources(self) -> None:
        """Empty sources list should result in zero source quality."""
        engine = ConfidenceEngine()
        result = engine.compute_confidence(
            data_age_hours=1.0,
            sources=[],
        )
        assert result.source_quality == pytest.approx(0.0)
        # Overall confidence should still be valid
        assert 0.0 <= result.confidence <= 1.0

    def test_very_old_data(self) -> None:
        """Very old data (1000 hours) should have near-zero freshness."""
        engine = ConfidenceEngine(half_life_hours=24.0)
        result = engine.compute_confidence(
            data_age_hours=1000.0,
            sources=["source_a"],
        )
        assert result.freshness < 0.001
        assert 0.0 <= result.confidence <= 1.0

    def test_evidence_list_populated(self) -> None:
        """Evidence list should contain descriptions of all factors."""
        engine = ConfidenceEngine()
        result = engine.compute_confidence(
            data_age_hours=5.0,
            sources=["source_a"],
            corroborating_sources=2,
            historical_accuracy=0.8,
            sample_size=20,
        )
        assert len(result.evidence) == 5
        assert any("freshness" in e for e in result.evidence)
        assert any("source_quality" in e for e in result.evidence)
        assert any("corroboration" in e for e in result.evidence)
        assert any("historical_accuracy" in e for e in result.evidence)
        assert any("sample_size_factor" in e for e in result.evidence)


class TestAllFactorsCombined:
    """Test the full confidence computation with all factors."""

    def test_all_factors_combined(self) -> None:
        """Test with realistic values for all factors."""
        engine = ConfidenceEngine(
            half_life_hours=24.0,
            source_weights={"coingecko": 0.85, "binance_api": 0.9},
        )
        result = engine.compute_confidence(
            data_age_hours=6.0,
            sources=["coingecko", "binance_api"],
            corroborating_sources=3,
            historical_accuracy=0.72,
            sample_size=45,
        )

        # All fields should be populated
        assert 0.0 <= result.confidence <= 1.0
        assert 0.0 <= result.freshness <= 1.0
        assert 0.0 <= result.source_quality <= 1.0
        assert 0.0 <= result.uncertainty <= 1.0
        assert len(result.evidence) > 0

        # Freshness at 6 hours with 24h half-life: 2^(-6/24) = 2^(-0.25) ~= 0.84
        assert result.freshness == pytest.approx(math.pow(2, -6.0 / 24.0))

        # Source quality: avg(0.85, 0.9) = 0.875
        assert result.source_quality == pytest.approx(0.875)

    def test_confidence_dataclass_fields(self) -> None:
        """Verify ConfidenceAssessment dataclass has all required fields."""
        assessment = ConfidenceAssessment(
            confidence=0.75,
            evidence=["test_evidence"],
            freshness=0.9,
            source_quality=0.8,
            uncertainty=0.25,
        )
        assert assessment.confidence == 0.75
        assert assessment.evidence == ["test_evidence"]
        assert assessment.freshness == 0.9
        assert assessment.source_quality == 0.8
        assert assessment.uncertainty == 0.25
