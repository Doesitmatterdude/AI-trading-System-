"""Explainability Engine for Hermes platform.

Produces structured explanations for every intelligence output. For each
conclusion (similarity result, impact score, correlation finding, regime
classification), assembles evidence, counter-evidence, risk factors,
assumptions, and data quality into a structured Explanation dataclass.

The engine produces STRUCTURED data (dataclasses), not natural language prose.
A future Stage 4 LLM layer may render these explanations into prose, but the
structured format is useful as-is for programmatic consumers.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from hermes.core.logging import get_logger
from hermes.plugins.research_engine.confidence import ConfidenceAssessment
from hermes.plugins.research_engine.correlation import CorrelationResult
from hermes.plugins.research_engine.impact import EventImpactProfile
from hermes.plugins.research_engine.models import ResearchEvent
from hermes.plugins.research_engine.regime import MarketRegime, RegimeClassification
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
)

logger = get_logger(module="explainability")


@dataclass
class Evidence:
    """A single piece of evidence supporting or opposing a conclusion.

    Attributes:
        factor: The factor name (e.g., "exchange_tier", "market_regime").
        value: The factor value (e.g., "tier_1", "bull", "72%").
        weight: How much this factor contributed to the conclusion (0.0 to 1.0).
        direction: Whether this evidence is "supporting" or "opposing".
        source: Which engine/module produced this evidence.
    """

    factor: str
    value: str
    weight: float
    direction: str
    source: str


@dataclass
class Explanation:
    """Complete structured explanation for an intelligence output.

    Attributes:
        conclusion: The finding or recommendation.
        confidence: Confidence in the conclusion (0.0 to 1.0).
        supporting_evidence: List of evidence supporting the conclusion.
        counter_evidence: List of evidence opposing the conclusion.
        risk_factors: What could go wrong.
        assumptions: What the conclusion depends on.
        data_quality: Aggregate quality score of input data (0.0 to 1.0).
        sample_size: How many historical events informed this conclusion.
        similar_events_summary: Optional summary of most similar historical events.
    """

    conclusion: str
    confidence: float
    supporting_evidence: list[Evidence] = field(default_factory=list)
    counter_evidence: list[Evidence] = field(default_factory=list)
    risk_factors: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    data_quality: float = 0.0
    sample_size: int = 0
    similar_events_summary: str | None = None


class ExplanationBuilder:
    """Assembles structured explanations from engine outputs.

    Accepts outputs from SimilarityEngine, RegimeEngine, ImpactEngine,
    CorrelationEngine, and ConfidenceEngine, then produces complete
    Explanation dataclass instances.

    All computations are deterministic - no LLM or AI calls.
    """

    def __init__(self) -> None:
        """Initialize the ExplanationBuilder."""
        logger.info("explanation_builder_initialized")

    def build_similarity_explanation(
        self,
        similar_events: list[SimilarEvent],
        probability_distribution: ProbabilityDistribution,
    ) -> Explanation:
        """Build an explanation from similarity analysis results.

        Explains why similar events were identified and what their
        outcomes imply for the current event.

        Args:
            similar_events: List of similar historical events found.
            probability_distribution: Outcome distribution of similar events.

        Returns:
            Explanation with evidence from similarity analysis.
        """
        supporting: list[Evidence] = []
        counter: list[Evidence] = []
        risk_factors: list[str] = []
        assumptions: list[str] = []

        sample_size = probability_distribution.sample_size

        # Determine the dominant outcome
        dominant_outcome = self._determine_dominant_outcome(probability_distribution)
        conclusion = (
            f"Based on {sample_size} similar historical events, "
            f"the dominant outcome is {dominant_outcome} "
            f"with average return of {probability_distribution.average_return:.2f}%"
        )

        # Build supporting evidence from probability distribution
        if probability_distribution.pump_pct > 0:
            direction = "supporting" if dominant_outcome == "pump" else "opposing"
            ev = Evidence(
                factor="pump_probability",
                value=f"{probability_distribution.pump_pct:.1f}%",
                weight=probability_distribution.pump_pct / 100.0,
                direction=direction,
                source="similarity_engine",
            )
            if direction == "supporting":
                supporting.append(ev)
            else:
                counter.append(ev)

        if probability_distribution.dump_pct > 0:
            direction = "supporting" if dominant_outcome == "dump" else "opposing"
            ev = Evidence(
                factor="dump_probability",
                value=f"{probability_distribution.dump_pct:.1f}%",
                weight=probability_distribution.dump_pct / 100.0,
                direction=direction,
                source="similarity_engine",
            )
            if direction == "supporting":
                supporting.append(ev)
            else:
                counter.append(ev)

        if probability_distribution.neutral_pct > 0:
            direction = "supporting" if dominant_outcome == "neutral" else "opposing"
            ev = Evidence(
                factor="neutral_probability",
                value=f"{probability_distribution.neutral_pct:.1f}%",
                weight=probability_distribution.neutral_pct / 100.0,
                direction=direction,
                source="similarity_engine",
            )
            if direction == "supporting":
                supporting.append(ev)
            else:
                counter.append(ev)

        # Add top similar events as supporting evidence
        for event in similar_events[:3]:
            if event.outcome is not None:
                direction = "supporting" if event.outcome == dominant_outcome else "opposing"
                ev = Evidence(
                    factor="similar_event",
                    value=f"{event.event_id} (score={event.similarity_score:.3f}, outcome={event.outcome})",
                    weight=event.similarity_score,
                    direction=direction,
                    source="similarity_engine",
                )
                if direction == "supporting":
                    supporting.append(ev)
                else:
                    counter.append(ev)

        # Risk factors
        if sample_size < 10:
            risk_factors.append(f"Small sample size ({sample_size}) may not be representative")
        if probability_distribution.dump_pct > 30.0:
            risk_factors.append(
                f"Significant dump probability ({probability_distribution.dump_pct:.1f}%)"
            )
        if not similar_events:
            risk_factors.append("No similar events found in historical data")

        # Assumptions
        assumptions.append("Historical patterns repeat under similar conditions")
        assumptions.append("Similarity scoring accurately captures relevant features")
        if sample_size > 0:
            assumptions.append(
                f"Sample of {sample_size} events is representative of the population"
            )

        # Data quality based on sample size confidence
        data_quality = self._compute_data_quality_from_sample(sample_size)

        # Confidence combines data quality with outcome certainty.
        # Outcome certainty: how dominant the leading outcome is
        # (1.0 when one outcome has 100%, lower for even splits).
        outcome_certainty = self._compute_outcome_certainty(probability_distribution)
        confidence = data_quality * outcome_certainty

        # Summary of top similar events
        summary = self._build_similar_events_summary(similar_events)

        logger.debug(
            "similarity_explanation_built",
            sample_size=sample_size,
            dominant_outcome=dominant_outcome,
            supporting_count=len(supporting),
            counter_count=len(counter),
        )

        return Explanation(
            conclusion=conclusion,
            confidence=confidence,
            supporting_evidence=supporting,
            counter_evidence=counter,
            risk_factors=risk_factors,
            assumptions=assumptions,
            data_quality=data_quality,
            sample_size=sample_size,
            similar_events_summary=summary,
        )

    def build_impact_explanation(
        self,
        impact_profile: EventImpactProfile,
        current_event: ResearchEvent,
    ) -> Explanation:
        """Build an explanation from event impact analysis.

        Explains what the historical impact profile predicts for the
        current event based on event type, exchange tier, and regime data.

        Args:
            impact_profile: Historical impact profile for this event type.
            current_event: The current event being analyzed.

        Returns:
            Explanation with evidence from impact analysis.
        """
        supporting: list[Evidence] = []
        counter: list[Evidence] = []
        risk_factors: list[str] = []
        assumptions: list[str] = []

        sample_size = impact_profile.sample_size
        avg_24h = impact_profile.avg_return_24h
        win_rate = impact_profile.win_rate_24h

        conclusion = (
            f"Historical {current_event.event_type.value} events show "
            f"average 24h return of {avg_24h:.2f}% with "
            f"{win_rate:.1f}% win rate (n={sample_size})"
        )

        # Supporting: positive win rate
        if win_rate > 50.0:
            supporting.append(
                Evidence(
                    factor="historical_win_rate",
                    value=f"{win_rate:.1f}%",
                    weight=win_rate / 100.0,
                    direction="supporting",
                    source="impact_engine",
                )
            )
        elif win_rate < 50.0:
            counter.append(
                Evidence(
                    factor="historical_win_rate",
                    value=f"{win_rate:.1f}%",
                    weight=(100.0 - win_rate) / 100.0,
                    direction="opposing",
                    source="impact_engine",
                )
            )

        # Average return direction
        if avg_24h > 0:
            supporting.append(
                Evidence(
                    factor="avg_return_24h",
                    value=f"{avg_24h:.2f}%",
                    weight=min(1.0, abs(avg_24h) / 20.0),
                    direction="supporting",
                    source="impact_engine",
                )
            )
        elif avg_24h < 0:
            counter.append(
                Evidence(
                    factor="avg_return_24h",
                    value=f"{avg_24h:.2f}%",
                    weight=min(1.0, abs(avg_24h) / 20.0),
                    direction="opposing",
                    source="impact_engine",
                )
            )

        # Standard deviation as risk indicator
        if impact_profile.std_dev_24h > 10.0:
            counter.append(
                Evidence(
                    factor="volatility_risk",
                    value=f"std_dev={impact_profile.std_dev_24h:.2f}%",
                    weight=min(1.0, impact_profile.std_dev_24h / 30.0),
                    direction="opposing",
                    source="impact_engine",
                )
            )

        # Impact by tier evidence
        for tier, tier_return in impact_profile.impact_by_tier.items():
            direction = "supporting" if tier_return > 0 else "opposing"
            ev = Evidence(
                factor=f"tier_{tier}_impact",
                value=f"{tier_return:.2f}%",
                weight=min(1.0, abs(tier_return) / 20.0),
                direction=direction,
                source="impact_engine",
            )
            if direction == "supporting":
                supporting.append(ev)
            else:
                counter.append(ev)

        # Confidence from impact profile
        confidence = impact_profile.confidence

        # Risk factors
        if sample_size < 10:
            risk_factors.append(f"Small sample size ({sample_size}) for this event type")
        if impact_profile.std_dev_24h > 15.0:
            risk_factors.append(
                f"High outcome variance (std_dev={impact_profile.std_dev_24h:.2f}%)"
            )
        if impact_profile.min_impact < -20.0:
            risk_factors.append(
                f"Extreme negative outcome observed (min={impact_profile.min_impact:.2f}%)"
            )

        # Assumptions
        assumptions.append(f"Historical {current_event.event_type.value} outcomes are predictive")
        assumptions.append("Market conditions have not structurally changed")
        assumptions.append("Event classification is accurate")

        data_quality = self._compute_data_quality_from_sample(sample_size)

        logger.debug(
            "impact_explanation_built",
            event_type=current_event.event_type.value,
            sample_size=sample_size,
            avg_return_24h=avg_24h,
            confidence=confidence,
        )

        return Explanation(
            conclusion=conclusion,
            confidence=confidence,
            supporting_evidence=supporting,
            counter_evidence=counter,
            risk_factors=risk_factors,
            assumptions=assumptions,
            data_quality=data_quality,
            sample_size=sample_size,
        )

    def build_correlation_explanation(
        self,
        correlation_result: CorrelationResult,
    ) -> Explanation:
        """Build an explanation from correlation analysis results.

        Explains what factor combination was found and how it compares
        to the baseline.

        Args:
            correlation_result: Result of multi-factor correlation analysis.

        Returns:
            Explanation with evidence from correlation analysis.
        """
        supporting: list[Evidence] = []
        counter: list[Evidence] = []
        risk_factors: list[str] = []
        assumptions: list[str] = []

        factors_desc = ", ".join(f"{k}={v}" for k, v in correlation_result.factors.items())
        sample_size = correlation_result.sample_size
        lift = correlation_result.lift

        conclusion = (
            f"Factor combination [{factors_desc}] shows "
            f"{correlation_result.avg_return:.2f}% avg return "
            f"({lift:+.1f}% lift over baseline) with n={sample_size}"
        )

        # Factor evidence
        for factor_name, factor_value in correlation_result.factors.items():
            supporting.append(
                Evidence(
                    factor=factor_name,
                    value=factor_value,
                    weight=1.0 / max(1, len(correlation_result.factors)),
                    direction="supporting",
                    source="correlation_engine",
                )
            )

        # Lift as evidence
        if lift > 0:
            supporting.append(
                Evidence(
                    factor="lift_over_baseline",
                    value=f"{lift:+.1f}%",
                    weight=min(1.0, abs(lift) / 100.0),
                    direction="supporting",
                    source="correlation_engine",
                )
            )
        elif lift < 0:
            counter.append(
                Evidence(
                    factor="lift_over_baseline",
                    value=f"{lift:+.1f}%",
                    weight=min(1.0, abs(lift) / 100.0),
                    direction="opposing",
                    source="correlation_engine",
                )
            )

        # Win rate vs baseline
        win_diff = correlation_result.win_rate - correlation_result.baseline_win_rate
        if win_diff > 0:
            supporting.append(
                Evidence(
                    factor="win_rate_improvement",
                    value=f"{win_diff:+.1f}pp (combo={correlation_result.win_rate:.1f}% vs baseline={correlation_result.baseline_win_rate:.1f}%)",
                    weight=min(1.0, abs(win_diff) / 50.0),
                    direction="supporting",
                    source="correlation_engine",
                )
            )
        elif win_diff < 0:
            counter.append(
                Evidence(
                    factor="win_rate_degradation",
                    value=f"{win_diff:+.1f}pp (combo={correlation_result.win_rate:.1f}% vs baseline={correlation_result.baseline_win_rate:.1f}%)",
                    weight=min(1.0, abs(win_diff) / 50.0),
                    direction="opposing",
                    source="correlation_engine",
                )
            )

        # Statistical significance
        if not correlation_result.statistical_significance:
            counter.append(
                Evidence(
                    factor="statistical_significance",
                    value="not significant",
                    weight=0.3,
                    direction="opposing",
                    source="correlation_engine",
                )
            )
            risk_factors.append("Result is not statistically significant")

        # Risk factors
        if sample_size < 10:
            risk_factors.append(f"Small sample size ({sample_size}) for this factor combination")

        # Assumptions
        assumptions.append("Factor combination is not caused by confounders")
        assumptions.append("Historical correlations persist in current conditions")
        assumptions.append("Baseline comparison is fair and representative")

        confidence = correlation_result.confidence
        data_quality = self._compute_data_quality_from_sample(sample_size)

        logger.debug(
            "correlation_explanation_built",
            factors=correlation_result.factors,
            sample_size=sample_size,
            lift=lift,
            confidence=confidence,
        )

        return Explanation(
            conclusion=conclusion,
            confidence=confidence,
            supporting_evidence=supporting,
            counter_evidence=counter,
            risk_factors=risk_factors,
            assumptions=assumptions,
            data_quality=data_quality,
            sample_size=sample_size,
        )

    def build_regime_explanation(
        self,
        regime_classification: RegimeClassification,
    ) -> Explanation:
        """Build an explanation from market regime classification.

        Explains why a particular regime was identified and what
        evidence supports it.

        Args:
            regime_classification: The classified market regime with evidence.

        Returns:
            Explanation with evidence from regime classification.
        """
        supporting: list[Evidence] = []
        counter: list[Evidence] = []
        risk_factors: list[str] = []
        assumptions: list[str] = []

        regime = regime_classification.regime
        confidence = regime_classification.confidence

        conclusion = (
            f"Market regime classified as {regime.value} " f"with {confidence:.1%} confidence"
        )

        # Convert regime evidence strings to Evidence dataclass instances
        for evidence_str in regime_classification.evidence:
            supporting.append(
                Evidence(
                    factor="regime_indicator",
                    value=evidence_str,
                    weight=confidence,
                    direction="supporting",
                    source="regime_engine",
                )
            )

        # Add regime-specific counter-evidence and risks
        if regime == MarketRegime.SIDEWAYS:
            counter.append(
                Evidence(
                    factor="regime_ambiguity",
                    value="No strong directional signal",
                    weight=1.0 - confidence,
                    direction="opposing",
                    source="regime_engine",
                )
            )
            risk_factors.append("Sideways regime may transition quickly")

        if confidence < 0.5:
            risk_factors.append(f"Low classification confidence ({confidence:.1%})")
            counter.append(
                Evidence(
                    factor="low_confidence",
                    value=f"{confidence:.1%}",
                    weight=1.0 - confidence,
                    direction="opposing",
                    source="regime_engine",
                )
            )

        # Regime-specific risks
        if regime in (MarketRegime.PANIC, MarketRegime.EUPHORIA):
            risk_factors.append("Extreme regime may reverse quickly")
        if regime == MarketRegime.HIGH_VOLATILITY:
            risk_factors.append("High volatility increases outcome uncertainty")

        # Assumptions
        assumptions.append("Market context data is current and accurate")
        assumptions.append("Regime classification thresholds are appropriate")
        assumptions.append("BTC price is a reliable proxy for overall market state")

        # Data quality for regime is based on confidence
        data_quality = confidence

        logger.debug(
            "regime_explanation_built",
            regime=regime.value,
            confidence=confidence,
            evidence_count=len(regime_classification.evidence),
        )

        return Explanation(
            conclusion=conclusion,
            confidence=confidence,
            supporting_evidence=supporting,
            counter_evidence=counter,
            risk_factors=risk_factors,
            assumptions=assumptions,
            data_quality=data_quality,
            sample_size=0,
        )

    def build_composite_explanation(
        self,
        similar_events: list[SimilarEvent] | None = None,
        probability_distribution: ProbabilityDistribution | None = None,
        impact_profile: EventImpactProfile | None = None,
        current_event: ResearchEvent | None = None,
        correlation_result: CorrelationResult | None = None,
        regime_classification: RegimeClassification | None = None,
        confidence_assessment: ConfidenceAssessment | None = None,
    ) -> Explanation:
        """Build a composite explanation combining insights from all engines.

        Merges evidence from similarity, impact, correlation, and regime
        analyses into one unified explanation for a single event.

        Args:
            similar_events: Similar events from SimilarityEngine.
            probability_distribution: Outcome distribution from SimilarityEngine.
            impact_profile: Impact profile from EventImpactEngine.
            current_event: The current event being analyzed.
            correlation_result: Correlation result from CorrelationEngine.
            regime_classification: Regime from MarketRegimeEngine.
            confidence_assessment: Confidence from ConfidenceEngine.

        Returns:
            Unified Explanation combining all available engine outputs.
        """
        all_supporting: list[Evidence] = []
        all_counter: list[Evidence] = []
        all_risk_factors: list[str] = []
        all_assumptions: list[str] = []
        explanations: list[Explanation] = []

        # Build individual explanations for available inputs
        if similar_events is not None and probability_distribution is not None:
            sim_expl = self.build_similarity_explanation(similar_events, probability_distribution)
            explanations.append(sim_expl)

        if impact_profile is not None and current_event is not None:
            impact_expl = self.build_impact_explanation(impact_profile, current_event)
            explanations.append(impact_expl)

        if correlation_result is not None:
            corr_expl = self.build_correlation_explanation(correlation_result)
            explanations.append(corr_expl)

        if regime_classification is not None:
            regime_expl = self.build_regime_explanation(regime_classification)
            explanations.append(regime_expl)

        # Merge all evidence
        for expl in explanations:
            all_supporting.extend(expl.supporting_evidence)
            all_counter.extend(expl.counter_evidence)
            all_risk_factors.extend(expl.risk_factors)
            all_assumptions.extend(expl.assumptions)

        # Deduplicate risk factors and assumptions
        all_risk_factors = list(dict.fromkeys(all_risk_factors))
        all_assumptions = list(dict.fromkeys(all_assumptions))

        # Compute composite confidence
        if confidence_assessment is not None:
            composite_confidence = confidence_assessment.confidence
        elif explanations:
            # Weight each engine's confidence by its data_quality so
            # low-sample engines do not dominate the composite.
            total_weight = sum(e.data_quality for e in explanations)
            if total_weight > 0:
                composite_confidence = (
                    sum(e.confidence * e.data_quality for e in explanations) / total_weight
                )
            else:
                composite_confidence = sum(e.confidence for e in explanations) / len(explanations)
        else:
            composite_confidence = 0.0

        # Compute composite data quality
        if explanations:
            composite_data_quality = sum(e.data_quality for e in explanations) / len(explanations)
        else:
            composite_data_quality = 0.0

        # Compute total sample size (max across engines)
        total_sample_size = max((e.sample_size for e in explanations), default=0)

        # Build composite conclusion
        conclusion_parts: list[str] = []
        for expl in explanations:
            conclusion_parts.append(expl.conclusion)
        composite_conclusion = (
            "; ".join(conclusion_parts) if conclusion_parts else "Insufficient data for analysis"
        )

        # Similar events summary from similarity explanation
        similar_summary: str | None = None
        for expl in explanations:
            if expl.similar_events_summary is not None:
                similar_summary = expl.similar_events_summary
                break

        # Add confidence assessment evidence if available
        if confidence_assessment is not None:
            for ev_str in confidence_assessment.evidence:
                all_supporting.append(
                    Evidence(
                        factor="confidence_factor",
                        value=ev_str,
                        weight=confidence_assessment.confidence,
                        direction="supporting",
                        source="confidence_engine",
                    )
                )

        logger.info(
            "composite_explanation_built",
            engines_used=len(explanations),
            supporting_count=len(all_supporting),
            counter_count=len(all_counter),
            composite_confidence=composite_confidence,
        )

        return Explanation(
            conclusion=composite_conclusion,
            confidence=composite_confidence,
            supporting_evidence=all_supporting,
            counter_evidence=all_counter,
            risk_factors=all_risk_factors,
            assumptions=all_assumptions,
            data_quality=composite_data_quality,
            sample_size=total_sample_size,
            similar_events_summary=similar_summary,
        )

    @staticmethod
    def _determine_dominant_outcome(
        distribution: ProbabilityDistribution,
    ) -> str:
        """Determine the dominant outcome from a probability distribution.

        Args:
            distribution: Probability distribution of outcomes.

        Returns:
            The dominant outcome: "pump", "dump", or "neutral".
        """
        outcomes = {
            "pump": distribution.pump_pct,
            "dump": distribution.dump_pct,
            "neutral": distribution.neutral_pct,
        }
        return max(outcomes, key=lambda k: outcomes[k])

    @staticmethod
    def _compute_data_quality_from_sample(sample_size: int) -> float:
        """Compute data quality score from sample size using log2 scaling.

        Uses the same pattern as ConfidenceEngine:
            quality = min(1.0, log2(sample_size + 1) / log2(100))

        Args:
            sample_size: Number of historical events.

        Returns:
            Data quality score between 0.0 and 1.0.
        """
        if sample_size <= 0:
            return 0.0
        return min(1.0, math.log2(sample_size + 1) / math.log2(100))

    @staticmethod
    def _compute_outcome_certainty(
        distribution: ProbabilityDistribution,
    ) -> float:
        """Compute how certain the outcome distribution is.

        Returns a value between 0.0 and 1.0 reflecting how dominant
        the leading outcome is. A 100/0/0 split yields 1.0, while a
        33.3/33.3/33.3 split yields ~0.33 (the minimum).

        Formula: max(pcts) / 100 scaled so that a perfectly even
        three-way split (33.3%) maps to a low value and a single
        dominant outcome (100%) maps to 1.0.

        Specifically: certainty = (max_pct - 33.33) / (100 - 33.33)
        clamped to [0, 1]. This maps 33.3% -> 0, 100% -> 1 linearly.

        Args:
            distribution: Probability distribution of outcomes.

        Returns:
            Outcome certainty between 0.0 and 1.0.
        """
        max_pct = max(
            distribution.pump_pct,
            distribution.dump_pct,
            distribution.neutral_pct,
        )
        # Even 3-way split is 33.33%; perfectly dominant is 100%
        min_threshold = 100.0 / 3.0
        if max_pct <= min_threshold:
            return 0.0
        return min(1.0, (max_pct - min_threshold) / (100.0 - min_threshold))

    @staticmethod
    def _build_similar_events_summary(
        similar_events: list[SimilarEvent],
    ) -> str | None:
        """Build a summary string of the top similar events.

        Args:
            similar_events: List of similar events.

        Returns:
            Summary string or None if no events.
        """
        if not similar_events:
            return None

        parts: list[str] = []
        for event in similar_events[:5]:
            outcome_str = event.outcome if event.outcome else "unknown"
            parts.append(
                f"{event.event_id}: score={event.similarity_score:.3f}, " f"outcome={outcome_str}"
            )
        return " | ".join(parts)
