"""Unit tests for the Explainability Engine.

Tests cover:
- Similarity explanation building
- Impact explanation building
- Correlation explanation building
- Regime explanation building
- Composite explanation building
- Edge cases (empty inputs, missing data, zero sample size)
- No LLM calls verification (AST scan)

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from hermes.plugins.research_engine.confidence import ConfidenceAssessment
from hermes.plugins.research_engine.correlation import CorrelationResult
from hermes.plugins.research_engine.explainability import (
    Evidence,
    Explanation,
    ExplanationBuilder,
)
from hermes.plugins.research_engine.impact import EventImpactProfile
from hermes.plugins.research_engine.models import EventCategory, ResearchEvent
from hermes.plugins.research_engine.regime import MarketRegime, RegimeClassification
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
)


class TestEvidenceDataclass:
    """Test Evidence dataclass creation and fields."""

    def test_evidence_creation(self) -> None:
        """Evidence dataclass should store all fields correctly."""
        ev = Evidence(
            factor="exchange_tier",
            value="tier_1",
            weight=0.8,
            direction="supporting",
            source="impact_engine",
        )
        assert ev.factor == "exchange_tier"
        assert ev.value == "tier_1"
        assert ev.weight == 0.8
        assert ev.direction == "supporting"
        assert ev.source == "impact_engine"

    def test_evidence_opposing(self) -> None:
        """Evidence can be opposing."""
        ev = Evidence(
            factor="market_regime",
            value="bear",
            weight=0.6,
            direction="opposing",
            source="regime_engine",
        )
        assert ev.direction == "opposing"


class TestExplanationDataclass:
    """Test Explanation dataclass creation and defaults."""

    def test_explanation_defaults(self) -> None:
        """Explanation should have sensible defaults for list fields."""
        expl = Explanation(conclusion="test", confidence=0.5)
        assert expl.supporting_evidence == []
        assert expl.counter_evidence == []
        assert expl.risk_factors == []
        assert expl.assumptions == []
        assert expl.data_quality == 0.0
        assert expl.sample_size == 0
        assert expl.similar_events_summary is None

    def test_explanation_full(self) -> None:
        """Explanation with all fields populated."""
        ev = Evidence(
            factor="test",
            value="val",
            weight=0.5,
            direction="supporting",
            source="test_engine",
        )
        expl = Explanation(
            conclusion="Strong buy signal",
            confidence=0.85,
            supporting_evidence=[ev],
            counter_evidence=[],
            risk_factors=["high volatility"],
            assumptions=["market is stable"],
            data_quality=0.9,
            sample_size=50,
            similar_events_summary="event_1: pump",
        )
        assert expl.confidence == 0.85
        assert len(expl.supporting_evidence) == 1
        assert expl.sample_size == 50


class TestBuildSimilarityExplanation:
    """Test ExplanationBuilder.build_similarity_explanation."""

    def test_basic_similarity_explanation(self) -> None:
        """Should build explanation from similar events and distribution."""
        builder = ExplanationBuilder()
        similar_events = [
            SimilarEvent(event_id="evt_1", similarity_score=0.95, outcome="pump"),
            SimilarEvent(event_id="evt_2", similarity_score=0.88, outcome="pump"),
            SimilarEvent(event_id="evt_3", similarity_score=0.75, outcome="dump"),
        ]
        distribution = ProbabilityDistribution(
            pump_pct=66.7,
            dump_pct=33.3,
            neutral_pct=0.0,
            average_return=3.33,
            sample_size=3,
        )
        result = builder.build_similarity_explanation(similar_events, distribution)
        assert isinstance(result, Explanation)
        assert result.sample_size == 3
        assert "pump" in result.conclusion
        assert len(result.supporting_evidence) > 0
        assert result.data_quality > 0.0

    def test_empty_similar_events(self) -> None:
        """Should handle empty similar events list."""
        builder = ExplanationBuilder()
        distribution = ProbabilityDistribution(sample_size=0)
        result = builder.build_similarity_explanation([], distribution)
        assert result.sample_size == 0
        assert result.data_quality == 0.0
        assert any("No similar events" in r for r in result.risk_factors)

    def test_all_dump_outcome(self) -> None:
        """Should identify dump as dominant when all events are dumps."""
        builder = ExplanationBuilder()
        similar_events = [
            SimilarEvent(event_id="evt_1", similarity_score=0.9, outcome="dump"),
            SimilarEvent(event_id="evt_2", similarity_score=0.8, outcome="dump"),
        ]
        distribution = ProbabilityDistribution(
            pump_pct=0.0,
            dump_pct=100.0,
            neutral_pct=0.0,
            average_return=-10.0,
            sample_size=2,
        )
        result = builder.build_similarity_explanation(similar_events, distribution)
        assert "dump" in result.conclusion
        assert any("dump_probability" in e.factor for e in result.supporting_evidence)

    def test_small_sample_risk(self) -> None:
        """Should flag risk when sample size is small."""
        builder = ExplanationBuilder()
        distribution = ProbabilityDistribution(
            pump_pct=50.0,
            dump_pct=50.0,
            neutral_pct=0.0,
            average_return=0.0,
            sample_size=5,
        )
        result = builder.build_similarity_explanation([], distribution)
        assert any("Small sample" in r for r in result.risk_factors)

    def test_no_outcome_events(self) -> None:
        """Should handle events without outcomes."""
        builder = ExplanationBuilder()
        similar_events = [
            SimilarEvent(event_id="evt_1", similarity_score=0.9, outcome=None),
        ]
        distribution = ProbabilityDistribution(sample_size=0)
        result = builder.build_similarity_explanation(similar_events, distribution)
        assert isinstance(result, Explanation)

    def test_similar_events_summary(self) -> None:
        """Should produce a summary of top similar events."""
        builder = ExplanationBuilder()
        similar_events = [
            SimilarEvent(event_id="evt_1", similarity_score=0.95, outcome="pump"),
            SimilarEvent(event_id="evt_2", similarity_score=0.80, outcome="dump"),
        ]
        distribution = ProbabilityDistribution(
            pump_pct=50.0,
            dump_pct=50.0,
            neutral_pct=0.0,
            average_return=0.0,
            sample_size=2,
        )
        result = builder.build_similarity_explanation(similar_events, distribution)
        assert result.similar_events_summary is not None
        assert "evt_1" in result.similar_events_summary


class TestBuildImpactExplanation:
    """Test ExplanationBuilder.build_impact_explanation."""

    def test_basic_impact_explanation(self) -> None:
        """Should build explanation from impact profile and event."""
        builder = ExplanationBuilder()
        profile = EventImpactProfile(
            event_type=EventCategory.LISTING,
            sample_size=50,
            avg_return_1h=2.5,
            avg_return_4h=4.0,
            avg_return_24h=5.5,
            avg_return_7d=3.0,
            median_return_24h=4.0,
            std_dev_24h=8.0,
            win_rate_24h=72.0,
            max_impact=25.0,
            min_impact=-10.0,
            impact_by_tier={1: 7.0, 2: 4.0, 3: 2.0},
            impact_by_regime={"bull": 8.0, "bear": -2.0},
            confidence=0.85,
        )
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="XYZ",
            title="XYZ listed on Binance",
        )
        result = builder.build_impact_explanation(profile, event)
        assert isinstance(result, Explanation)
        assert "listing" in result.conclusion
        assert result.confidence == pytest.approx(0.85)
        assert result.sample_size == 50
        assert len(result.supporting_evidence) > 0

    def test_negative_impact(self) -> None:
        """Should handle events with negative historical impact."""
        builder = ExplanationBuilder()
        profile = EventImpactProfile(
            event_type=EventCategory.DELISTING,
            sample_size=30,
            avg_return_1h=-5.0,
            avg_return_4h=-8.0,
            avg_return_24h=-12.0,
            avg_return_7d=-15.0,
            median_return_24h=-10.0,
            std_dev_24h=6.0,
            win_rate_24h=20.0,
            max_impact=5.0,
            min_impact=-30.0,
            confidence=0.75,
        )
        event = ResearchEvent(
            event_type=EventCategory.DELISTING,
            token_symbol="ABC",
            title="ABC delisted",
        )
        result = builder.build_impact_explanation(profile, event)
        assert any(e.direction == "opposing" for e in result.counter_evidence)
        assert any("Extreme negative" in r for r in result.risk_factors)

    def test_high_volatility_risk(self) -> None:
        """Should flag high std dev as risk."""
        builder = ExplanationBuilder()
        profile = EventImpactProfile(
            event_type=EventCategory.LISTING,
            sample_size=20,
            avg_return_1h=1.0,
            avg_return_4h=2.0,
            avg_return_24h=3.0,
            avg_return_7d=4.0,
            median_return_24h=2.5,
            std_dev_24h=18.0,
            win_rate_24h=55.0,
            max_impact=40.0,
            min_impact=-15.0,
            confidence=0.6,
        )
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="DEF",
            title="DEF listed",
        )
        result = builder.build_impact_explanation(profile, event)
        assert any("variance" in r.lower() for r in result.risk_factors)

    def test_small_sample_impact(self) -> None:
        """Should flag risk for small sample size."""
        builder = ExplanationBuilder()
        profile = EventImpactProfile(
            event_type=EventCategory.AIRDROP,
            sample_size=3,
            avg_return_1h=1.0,
            avg_return_4h=2.0,
            avg_return_24h=3.0,
            avg_return_7d=2.0,
            median_return_24h=2.5,
            std_dev_24h=5.0,
            win_rate_24h=66.7,
            max_impact=10.0,
            min_impact=-3.0,
            confidence=0.2,
        )
        event = ResearchEvent(
            event_type=EventCategory.AIRDROP,
            token_symbol="GHI",
            title="GHI airdrop",
        )
        result = builder.build_impact_explanation(profile, event)
        assert any("Small sample" in r for r in result.risk_factors)


class TestBuildCorrelationExplanation:
    """Test ExplanationBuilder.build_correlation_explanation."""

    def test_basic_correlation_explanation(self) -> None:
        """Should build explanation from correlation result."""
        builder = ExplanationBuilder()
        corr = CorrelationResult(
            factors={"event_type": "listing", "market_regime": "bull"},
            sample_size=25,
            avg_return=8.5,
            win_rate=75.0,
            baseline_avg_return=4.0,
            baseline_win_rate=60.0,
            lift=112.5,
            statistical_significance=True,
            confidence=0.7,
        )
        result = builder.build_correlation_explanation(corr)
        assert isinstance(result, Explanation)
        assert "listing" in result.conclusion
        assert "bull" in result.conclusion
        assert result.confidence == pytest.approx(0.7)
        assert result.sample_size == 25

    def test_negative_lift(self) -> None:
        """Should handle negative lift (worse than baseline)."""
        builder = ExplanationBuilder()
        corr = CorrelationResult(
            factors={"event_type": "listing", "market_regime": "bear"},
            sample_size=15,
            avg_return=-2.0,
            win_rate=40.0,
            baseline_avg_return=4.0,
            baseline_win_rate=60.0,
            lift=-150.0,
            statistical_significance=True,
            confidence=0.6,
        )
        result = builder.build_correlation_explanation(corr)
        assert any(
            e.factor == "lift_over_baseline" and e.direction == "opposing"
            for e in result.counter_evidence
        )

    def test_not_significant(self) -> None:
        """Should flag non-significant results."""
        builder = ExplanationBuilder()
        corr = CorrelationResult(
            factors={"event_type": "listing"},
            sample_size=5,
            avg_return=2.0,
            win_rate=55.0,
            baseline_avg_return=1.5,
            baseline_win_rate=52.0,
            lift=33.3,
            statistical_significance=False,
            confidence=0.3,
        )
        result = builder.build_correlation_explanation(corr)
        assert any("not statistically significant" in r for r in result.risk_factors)
        assert any(e.factor == "statistical_significance" for e in result.counter_evidence)

    def test_empty_factors(self) -> None:
        """Should handle empty factors dict."""
        builder = ExplanationBuilder()
        corr = CorrelationResult(factors={}, sample_size=0, confidence=0.0)
        result = builder.build_correlation_explanation(corr)
        assert isinstance(result, Explanation)
        assert result.sample_size == 0


class TestBuildRegimeExplanation:
    """Test ExplanationBuilder.build_regime_explanation."""

    def test_bull_regime(self) -> None:
        """Should explain bull regime classification."""
        builder = ExplanationBuilder()
        classification = RegimeClassification(
            regime=MarketRegime.BULL,
            confidence=0.8,
            evidence=["BTC 7d change: +12.5%", "Strong upward trend"],
        )
        result = builder.build_regime_explanation(classification)
        assert "bull" in result.conclusion
        assert result.confidence == pytest.approx(0.8)
        assert len(result.supporting_evidence) == 2

    def test_sideways_regime_counter_evidence(self) -> None:
        """Sideways regime should include counter-evidence about ambiguity."""
        builder = ExplanationBuilder()
        classification = RegimeClassification(
            regime=MarketRegime.SIDEWAYS,
            confidence=0.5,
            evidence=["No strong signal"],
        )
        result = builder.build_regime_explanation(classification)
        assert any(e.factor == "regime_ambiguity" for e in result.counter_evidence)

    def test_panic_regime_risk(self) -> None:
        """Panic regime should flag reversal risk."""
        builder = ExplanationBuilder()
        classification = RegimeClassification(
            regime=MarketRegime.PANIC,
            confidence=0.9,
            evidence=["BTC 24h change: -18%"],
        )
        result = builder.build_regime_explanation(classification)
        assert any("reverse" in r.lower() for r in result.risk_factors)

    def test_low_confidence_regime(self) -> None:
        """Low confidence should be flagged as risk."""
        builder = ExplanationBuilder()
        classification = RegimeClassification(
            regime=MarketRegime.RECOVERY,
            confidence=0.3,
            evidence=["Weak recovery signal"],
        )
        result = builder.build_regime_explanation(classification)
        assert any("Low classification confidence" in r for r in result.risk_factors)


class TestBuildCompositeExplanation:
    """Test ExplanationBuilder.build_composite_explanation."""

    def test_composite_all_engines(self) -> None:
        """Should combine all engine outputs into one explanation."""
        builder = ExplanationBuilder()
        similar_events = [
            SimilarEvent(event_id="evt_1", similarity_score=0.9, outcome="pump"),
        ]
        distribution = ProbabilityDistribution(
            pump_pct=70.0,
            dump_pct=20.0,
            neutral_pct=10.0,
            average_return=5.0,
            sample_size=5,
        )
        profile = EventImpactProfile(
            event_type=EventCategory.LISTING,
            sample_size=50,
            avg_return_1h=2.0,
            avg_return_4h=3.5,
            avg_return_24h=5.0,
            avg_return_7d=3.0,
            median_return_24h=4.0,
            std_dev_24h=18.0,
            win_rate_24h=70.0,
            max_impact=20.0,
            min_impact=-25.0,
            confidence=0.85,
        )
        event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="XYZ",
            title="XYZ listing",
        )
        corr = CorrelationResult(
            factors={"event_type": "listing", "market_regime": "bull"},
            sample_size=30,
            avg_return=7.0,
            win_rate=72.0,
            baseline_avg_return=4.0,
            baseline_win_rate=60.0,
            lift=75.0,
            statistical_significance=True,
            confidence=0.75,
        )
        regime = RegimeClassification(
            regime=MarketRegime.BULL,
            confidence=0.8,
            evidence=["BTC up 12%"],
        )
        confidence_assessment = ConfidenceAssessment(
            confidence=0.82,
            evidence=["freshness=0.95", "source_quality=0.9"],
            freshness=0.95,
            source_quality=0.9,
            uncertainty=0.18,
        )
        result = builder.build_composite_explanation(
            similar_events=similar_events,
            probability_distribution=distribution,
            impact_profile=profile,
            current_event=event,
            correlation_result=corr,
            regime_classification=regime,
            confidence_assessment=confidence_assessment,
        )
        assert isinstance(result, Explanation)
        assert result.confidence == pytest.approx(0.82)
        assert len(result.supporting_evidence) > 3
        assert result.sample_size > 0
        assert len(result.risk_factors) > 0
        assert len(result.assumptions) > 0

    def test_composite_no_inputs(self) -> None:
        """Should handle case with no inputs at all."""
        builder = ExplanationBuilder()
        result = builder.build_composite_explanation()
        assert result.conclusion == "Insufficient data for analysis"
        assert result.confidence == 0.0
        assert result.data_quality == 0.0

    def test_composite_partial_inputs(self) -> None:
        """Should work with only some engine outputs."""
        builder = ExplanationBuilder()
        regime = RegimeClassification(
            regime=MarketRegime.BEAR,
            confidence=0.7,
            evidence=["BTC down 15%"],
        )
        result = builder.build_composite_explanation(
            regime_classification=regime,
        )
        assert "bear" in result.conclusion
        assert result.confidence > 0.0

    def test_composite_deduplicates_risks(self) -> None:
        """Should deduplicate risk factors across engines."""
        builder = ExplanationBuilder()
        # Both will have "Historical patterns repeat" assumption
        similar_events = [
            SimilarEvent(event_id="e1", similarity_score=0.9, outcome="pump"),
        ]
        dist = ProbabilityDistribution(
            pump_pct=100.0,
            dump_pct=0.0,
            neutral_pct=0.0,
            average_return=10.0,
            sample_size=1,
        )
        result = builder.build_composite_explanation(
            similar_events=similar_events,
            probability_distribution=dist,
        )
        # Assumptions should not have duplicates
        assert len(result.assumptions) == len(set(result.assumptions))


class TestDataQualityComputation:
    """Test the data quality log2 scaling computation."""

    def test_zero_sample(self) -> None:
        """Zero sample should give 0.0 quality."""
        builder = ExplanationBuilder()
        assert builder._compute_data_quality_from_sample(0) == pytest.approx(0.0)

    def test_hundred_samples(self) -> None:
        """99 samples should give quality close to 1.0."""
        builder = ExplanationBuilder()
        quality = builder._compute_data_quality_from_sample(99)
        assert quality == pytest.approx(1.0)

    def test_large_sample_capped(self) -> None:
        """Large sample should be capped at 1.0."""
        builder = ExplanationBuilder()
        quality = builder._compute_data_quality_from_sample(10000)
        assert quality == pytest.approx(1.0)

    def test_log2_scaling(self) -> None:
        """Should follow log2 scaling formula."""
        builder = ExplanationBuilder()
        for n in [1, 5, 10, 25, 50]:
            expected = min(1.0, math.log2(n + 1) / math.log2(100))
            assert builder._compute_data_quality_from_sample(n) == pytest.approx(expected)


class TestDominantOutcome:
    """Test dominant outcome determination."""

    def test_pump_dominant(self) -> None:
        """Should identify pump when it has highest percentage."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=60.0, dump_pct=30.0, neutral_pct=10.0)
        assert builder._determine_dominant_outcome(dist) == "pump"

    def test_dump_dominant(self) -> None:
        """Should identify dump when it has highest percentage."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=20.0, dump_pct=70.0, neutral_pct=10.0)
        assert builder._determine_dominant_outcome(dist) == "dump"

    def test_neutral_dominant(self) -> None:
        """Should identify neutral when it has highest percentage."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=10.0, dump_pct=10.0, neutral_pct=80.0)
        assert builder._determine_dominant_outcome(dist) == "neutral"

    def test_all_zero(self) -> None:
        """Should handle all-zero distribution."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=0.0, dump_pct=0.0, neutral_pct=0.0)
        # max with all equal returns first key
        result = builder._determine_dominant_outcome(dist)
        assert result in ("pump", "dump", "neutral")


class TestSimilarityConfidenceOutcomeCertainty:
    """Test that similarity confidence reflects outcome certainty."""

    def test_high_certainty_high_confidence(self) -> None:
        """100% dominant outcome with large sample should give high confidence."""
        builder = ExplanationBuilder()
        distribution = ProbabilityDistribution(
            pump_pct=100.0,
            dump_pct=0.0,
            neutral_pct=0.0,
            average_return=10.0,
            sample_size=100,
        )
        result = builder.build_similarity_explanation([], distribution)
        # data_quality ~1.0, outcome_certainty = 1.0
        assert result.confidence == pytest.approx(1.0, abs=0.01)

    def test_even_split_low_confidence(self) -> None:
        """33/33/33 split should give low confidence regardless of sample size."""
        builder = ExplanationBuilder()
        distribution = ProbabilityDistribution(
            pump_pct=33.33,
            dump_pct=33.33,
            neutral_pct=33.34,
            average_return=0.0,
            sample_size=100,
        )
        result = builder.build_similarity_explanation([], distribution)
        # data_quality ~1.0, but outcome_certainty ~0.0
        assert result.confidence < 0.02

    def test_moderate_certainty(self) -> None:
        """66/17/17 split should give moderate confidence."""
        builder = ExplanationBuilder()
        distribution = ProbabilityDistribution(
            pump_pct=66.7,
            dump_pct=16.65,
            neutral_pct=16.65,
            average_return=5.0,
            sample_size=100,
        )
        result = builder.build_similarity_explanation([], distribution)
        # data_quality ~1.0, outcome_certainty = (66.7 - 33.33) / (100 - 33.33) ~ 0.5
        assert 0.4 < result.confidence < 0.6


class TestCompositeConfidenceWeighting:
    """Test that composite confidence weights by data_quality."""

    def test_weighted_over_naive_mean(self) -> None:
        """High-quality engine should dominate over low-quality engine."""
        builder = ExplanationBuilder()
        # Similarity with small sample (low data_quality) but confident
        similar_events = [
            SimilarEvent(event_id="e1", similarity_score=0.9, outcome="pump"),
        ]
        dist = ProbabilityDistribution(
            pump_pct=100.0,
            dump_pct=0.0,
            neutral_pct=0.0,
            average_return=10.0,
            sample_size=2,
        )
        # Regime with high confidence
        regime = RegimeClassification(
            regime=MarketRegime.BULL,
            confidence=0.9,
            evidence=["BTC up 20%"],
        )
        result = builder.build_composite_explanation(
            similar_events=similar_events,
            probability_distribution=dist,
            regime_classification=regime,
        )
        # Regime has data_quality=0.9, similarity has data_quality ~0.24
        # Weighted should be closer to regime confidence (0.9) than naive mean
        # Naive mean would be roughly (sim_conf + 0.9)/2
        assert result.confidence > 0.7

    def test_confidence_assessment_overrides(self) -> None:
        """When ConfidenceAssessment provided, it should override weighting."""
        builder = ExplanationBuilder()
        regime = RegimeClassification(
            regime=MarketRegime.BEAR,
            confidence=0.3,
            evidence=["BTC down"],
        )
        ca = ConfidenceAssessment(
            confidence=0.95,
            evidence=["high freshness"],
            freshness=0.99,
            source_quality=0.95,
            uncertainty=0.05,
        )
        result = builder.build_composite_explanation(
            regime_classification=regime,
            confidence_assessment=ca,
        )
        assert result.confidence == pytest.approx(0.95)


class TestOutcomeCertaintyComputation:
    """Test the _compute_outcome_certainty static method."""

    def test_perfectly_dominant(self) -> None:
        """100/0/0 should give certainty of 1.0."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=100.0, dump_pct=0.0, neutral_pct=0.0)
        assert builder._compute_outcome_certainty(dist) == pytest.approx(1.0)

    def test_even_split(self) -> None:
        """33.33/33.33/33.33 should give certainty of 0.0."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=33.33, dump_pct=33.33, neutral_pct=33.34)
        assert builder._compute_outcome_certainty(dist) == pytest.approx(0.0, abs=0.01)

    def test_two_thirds_dominant(self) -> None:
        """66.67/16.67/16.67 gives certainty ~0.5."""
        builder = ExplanationBuilder()
        dist = ProbabilityDistribution(pump_pct=66.67, dump_pct=16.67, neutral_pct=16.66)
        expected = (66.67 - 100.0 / 3.0) / (100.0 - 100.0 / 3.0)
        assert builder._compute_outcome_certainty(dist) == pytest.approx(expected, abs=0.01)


class TestNoLLMCalls:
    """Verify no LLM/AI imports or calls exist in the module."""

    def test_no_llm_imports_in_explainability(self) -> None:
        """AST scan to verify no LLM-related imports."""
        source_path = Path("src/hermes/plugins/research_engine/explainability.py")
        source = source_path.read_text()
        tree = ast.parse(source)

        forbidden_modules = {
            "openai",
            "anthropic",
            "langchain",
            "transformers",
            "torch",
            "tensorflow",
            "keras",
            "huggingface",
            "llm",
            "gpt",
            "chatgpt",
            "claude",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module_name = alias.name.lower()
                    assert not any(
                        forbidden in module_name for forbidden in forbidden_modules
                    ), f"Forbidden import found: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    module_name = node.module.lower()
                    assert not any(
                        forbidden in module_name for forbidden in forbidden_modules
                    ), f"Forbidden import found: {node.module}"
