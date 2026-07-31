"""Confidence Engine for Hermes platform.

Produces a unified confidence score for any intelligence output.
Combines multiple factors: source reliability, data freshness decay,
corroboration bonus, historical accuracy, and sample size scaling.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from hermes.core.logging import get_logger

logger = get_logger(module="confidence_engine")


@dataclass
class ConfidenceAssessment:
    """Result of a confidence computation.

    Attributes:
        confidence: Overall confidence score (0.0 to 1.0).
        evidence: List of factors contributing to the score.
        freshness: Data freshness score (0.0 to 1.0).
        source_quality: Aggregate source quality score (0.0 to 1.0).
        uncertainty: Quantified uncertainty (1.0 - confidence).
    """

    confidence: float
    evidence: list[str] = field(default_factory=list)
    freshness: float = 0.0
    source_quality: float = 0.0
    uncertainty: float = 1.0


class ConfidenceEngine:
    """Engine for computing unified confidence scores.

    Combines five factors into a single confidence score:
    1. Source reliability weight (configurable per source)
    2. Data freshness decay (exponential with configurable half-life)
    3. Corroboration bonus (multiple sources agree)
    4. Historical accuracy (accuracy of this event type)
    5. Sample size factor (more similar events = higher confidence)

    All computations are deterministic - no LLM or AI calls.
    """

    # Default weights for combining the five factors
    FACTOR_WEIGHTS = {
        "source_quality": 0.25,
        "freshness": 0.25,
        "corroboration": 0.15,
        "historical_accuracy": 0.20,
        "sample_size": 0.15,
    }

    def __init__(
        self,
        half_life_hours: float = 24.0,
        source_weights: dict[str, float] | None = None,
    ) -> None:
        """Initialize the Confidence Engine.

        Args:
            half_life_hours: Half-life for freshness exponential decay in hours.
                After this many hours, freshness drops to 0.5.
            source_weights: Mapping of source name to reliability weight (0.0-1.0).
                Unknown sources default to 0.5.
        """
        self._half_life_hours = half_life_hours
        self._source_weights = source_weights or {}
        logger.info(
            "confidence_engine_initialized",
            half_life_hours=half_life_hours,
            known_sources=len(self._source_weights),
        )

    def compute_confidence(
        self,
        data_age_hours: float,
        sources: list[str],
        corroborating_sources: int = 1,
        historical_accuracy: float = 0.5,
        sample_size: int = 0,
    ) -> ConfidenceAssessment:
        """Compute a unified confidence score from multiple factors.

        Args:
            data_age_hours: Age of the underlying data in hours.
            sources: List of source names that contributed data.
            corroborating_sources: Number of independent sources that agree.
            historical_accuracy: Historical accuracy rate for this event type (0.0-1.0).
            sample_size: Number of similar historical events available.

        Returns:
            ConfidenceAssessment with the computed confidence and breakdown.
        """
        evidence: list[str] = []

        # Factor 1: Data freshness decay (exponential)
        freshness = self._compute_freshness(data_age_hours)
        evidence.append(
            f"freshness={freshness:.3f} (age={data_age_hours:.1f}h, half_life={self._half_life_hours}h)"
        )

        # Factor 2: Source quality (average reliability of all sources)
        source_quality = self._compute_source_quality(sources)
        evidence.append(f"source_quality={source_quality:.3f} (sources={len(sources)})")

        # Factor 3: Corroboration bonus
        corroboration_score = self._compute_corroboration(corroborating_sources)
        evidence.append(
            f"corroboration={corroboration_score:.3f} (corroborating={corroborating_sources})"
        )

        # Factor 4: Historical accuracy
        accuracy_score = max(0.0, min(1.0, historical_accuracy))
        evidence.append(f"historical_accuracy={accuracy_score:.3f}")

        # Factor 5: Sample size factor (log scaling)
        sample_factor = self._compute_sample_size_factor(sample_size)
        evidence.append(f"sample_size_factor={sample_factor:.3f} (n={sample_size})")

        # Weighted average of all factors
        confidence = (
            self.FACTOR_WEIGHTS["freshness"] * freshness
            + self.FACTOR_WEIGHTS["source_quality"] * source_quality
            + self.FACTOR_WEIGHTS["corroboration"] * corroboration_score
            + self.FACTOR_WEIGHTS["historical_accuracy"] * accuracy_score
            + self.FACTOR_WEIGHTS["sample_size"] * sample_factor
        )

        # Clamp to [0.0, 1.0]
        confidence = max(0.0, min(1.0, confidence))
        uncertainty = 1.0 - confidence

        logger.debug(
            "confidence_computed",
            confidence=confidence,
            freshness=freshness,
            source_quality=source_quality,
            corroboration=corroboration_score,
            historical_accuracy=accuracy_score,
            sample_factor=sample_factor,
        )

        return ConfidenceAssessment(
            confidence=confidence,
            evidence=evidence,
            freshness=freshness,
            source_quality=source_quality,
            uncertainty=uncertainty,
        )

    def _compute_freshness(self, data_age_hours: float) -> float:
        """Compute freshness using exponential decay.

        freshness = 2^(-age / half_life)

        Args:
            data_age_hours: Age of data in hours.

        Returns:
            Freshness score between 0.0 and 1.0.
        """
        if data_age_hours <= 0:
            return 1.0
        if self._half_life_hours <= 0:
            return 0.0
        return math.pow(2, -data_age_hours / self._half_life_hours)

    def _compute_source_quality(self, sources: list[str]) -> float:
        """Compute aggregate source quality from source reliability weights.

        Unknown sources default to 0.5 reliability.

        Args:
            sources: List of source names.

        Returns:
            Average source quality (0.0 to 1.0), or 0.0 if no sources.
        """
        if not sources:
            return 0.0

        total = 0.0
        for source in sources:
            weight = self._source_weights.get(source, 0.5)
            total += weight

        return total / len(sources)

    def _compute_corroboration(self, corroborating_sources: int) -> float:
        """Compute corroboration bonus from number of agreeing sources.

        Base score of 0.5 for a single source, plus 0.1 per additional
        corroborating source, capped at 0.3 bonus (total max 0.8 from
        corroboration alone, then combined with other factors).

        Args:
            corroborating_sources: Number of independent confirming sources.

        Returns:
            Corroboration score between 0.0 and 1.0.
        """
        if corroborating_sources <= 0:
            return 0.0

        base = 0.5
        bonus = min(0.3, 0.1 * (corroborating_sources - 1))
        return min(1.0, base + bonus)

    def _compute_sample_size_factor(self, sample_size: int) -> float:
        """Compute confidence factor from sample size using log scaling.

        factor = min(1.0, log2(sample_size + 1) / log2(100))

        This means ~100 samples gives confidence factor of 1.0.

        Args:
            sample_size: Number of similar historical events.

        Returns:
            Sample size factor between 0.0 and 1.0.
        """
        if sample_size <= 0:
            return 0.0
        return min(1.0, math.log2(sample_size + 1) / math.log2(100))
