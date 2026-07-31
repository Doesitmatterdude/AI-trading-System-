"""Similarity Engine for Hermes platform.

Given a new event's feature vector, finds the K most historically similar
events using weighted feature comparison. Computes probability distributions
based on historical outcomes of similar events.

Algorithm:
1. Categorical features: 1.0 if match, 0.0 if not
2. Numeric features: normalize to [0,1] using min-max from the historical set,
   then compute 1.0 - abs(target - historical) for per-feature similarity
3. Weighted sum of per-feature similarities, normalized by total weight
4. Return top K by similarity score

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from hermes.core.logging import get_logger
from hermes.plugins.research_engine.models import FeatureVector

logger = get_logger(module="similarity_engine")


@dataclass
class SimilarEvent:
    """A historical event matched by similarity.

    Attributes:
        event_id: Identifier of the matched historical event.
        similarity_score: Similarity to the target (0.0 to 1.0).
        outcome: Historical outcome if known ("pump", "dump", "neutral", or None).
    """

    event_id: str
    similarity_score: float
    outcome: str | None = None


@dataclass
class ProbabilityDistribution:
    """Probability distribution of outcomes among similar events.

    Attributes:
        pump_pct: Percentage of similar events that resulted in a pump.
        dump_pct: Percentage of similar events that resulted in a dump.
        neutral_pct: Percentage of similar events that were neutral.
        average_return: Average return percentage of similar events.
        sample_size: Number of events with known outcomes.
    """

    pump_pct: float = 0.0
    dump_pct: float = 0.0
    neutral_pct: float = 0.0
    average_return: float = 0.0
    sample_size: int = 0


class SimilarityEngine:
    """Engine for finding historically similar events.

    Uses weighted feature comparison to identify the most similar
    historical events and compute probability distributions from
    their outcomes.

    All computations are deterministic - no LLM or AI calls.
    """

    # Default feature weights for similarity computation
    DEFAULT_WEIGHTS: dict[str, float] = {
        "event_type": 2.0,
        "exchange_tier": 1.5,
        "market_cap_category": 1.5,
        "btc_trend": 1.0,
        "volume_change": 1.0,
        "volatility": 1.0,
        "days_since_launch": 0.8,
        "fdv_ratio": 0.8,
        "liquidity_score": 1.2,
        "sector": 1.0,
        "blockchain": 0.5,
    }

    # Features that use categorical matching (exact match = 1.0, else 0.0)
    CATEGORICAL_FEATURES: set[str] = {
        "event_type",
        "market_cap_category",
        "btc_trend",
        "sector",
        "blockchain",
    }

    # Features that use numeric similarity (normalized distance)
    NUMERIC_FEATURES: set[str] = {
        "exchange_tier",
        "volume_change",
        "volatility",
        "days_since_launch",
        "fdv_ratio",
        "liquidity_score",
    }

    def __init__(self) -> None:
        """Initialize the Similarity Engine."""
        logger.info("similarity_engine_initialized")

    def find_similar(
        self,
        target: FeatureVector,
        historical: list[FeatureVector],
        k: int = 10,
        weights: dict[str, float] | None = None,
        outcomes: dict[str, str] | None = None,
    ) -> list[SimilarEvent]:
        """Find the K most similar historical events to the target.

        Args:
            target: The feature vector of the event to compare against.
            historical: List of historical feature vectors to search.
            k: Number of top similar events to return.
            weights: Optional custom feature weights. Uses DEFAULT_WEIGHTS if None.
            outcomes: Optional mapping of event_id to outcome string
                ("pump", "dump", "neutral").

        Returns:
            List of up to K SimilarEvent objects, sorted by similarity (highest first).
        """
        if not historical:
            logger.debug("find_similar_empty_history")
            return []

        active_weights = weights if weights is not None else self.DEFAULT_WEIGHTS
        outcomes = outcomes or {}

        # Compute min-max ranges for numeric features across historical set
        numeric_ranges = self._compute_numeric_ranges(historical)

        # Score each historical event
        scored: list[tuple[float, FeatureVector]] = []
        for hist_vec in historical:
            score = self._compute_similarity(target, hist_vec, active_weights, numeric_ranges)
            scored.append((score, hist_vec))

        # Sort by similarity descending, take top K
        scored.sort(key=lambda x: x[0], reverse=True)
        top_k = scored[:k]

        results: list[SimilarEvent] = []
        for score, vec in top_k:
            event_id = vec.event_id
            outcome = outcomes.get(event_id)
            results.append(
                SimilarEvent(
                    event_id=event_id,
                    similarity_score=score,
                    outcome=outcome,
                )
            )

        logger.debug(
            "find_similar_complete",
            target_id=target.event_id,
            historical_count=len(historical),
            results_count=len(results),
            top_score=results[0].similarity_score if results else 0.0,
        )

        return results

    def compute_probability_distribution(
        self, similar_events: list[SimilarEvent]
    ) -> ProbabilityDistribution:
        """Compute outcome probability distribution from similar events.

        Counts events with known outcomes and computes percentages for
        pump, dump, and neutral outcomes.

        Args:
            similar_events: List of similar events with optional outcomes.

        Returns:
            ProbabilityDistribution with percentages and sample size.
        """
        if not similar_events:
            return ProbabilityDistribution()

        # Filter to events with known outcomes
        with_outcomes = [e for e in similar_events if e.outcome is not None]

        if not with_outcomes:
            return ProbabilityDistribution(sample_size=0)

        pump_count = sum(1 for e in with_outcomes if e.outcome == "pump")
        dump_count = sum(1 for e in with_outcomes if e.outcome == "dump")
        neutral_count = sum(1 for e in with_outcomes if e.outcome == "neutral")

        total = len(with_outcomes)

        # Compute average return from outcomes that have numeric values
        # For simplicity, assign: pump = +10%, dump = -10%, neutral = 0%
        returns_map = {"pump": 10.0, "dump": -10.0, "neutral": 0.0}
        total_return = sum((returns_map.get(e.outcome or "", 0.0) for e in with_outcomes), 0.0)
        average_return = total_return / total if total > 0 else 0.0

        distribution = ProbabilityDistribution(
            pump_pct=(pump_count / total) * 100.0,
            dump_pct=(dump_count / total) * 100.0,
            neutral_pct=(neutral_count / total) * 100.0,
            average_return=average_return,
            sample_size=total,
        )

        logger.debug(
            "probability_distribution_computed",
            pump_pct=distribution.pump_pct,
            dump_pct=distribution.dump_pct,
            neutral_pct=distribution.neutral_pct,
            average_return=distribution.average_return,
            sample_size=total,
        )

        return distribution

    def _compute_similarity(
        self,
        target: FeatureVector,
        historical: FeatureVector,
        weights: dict[str, float],
        numeric_ranges: dict[str, tuple[float, float]],
    ) -> float:
        """Compute weighted similarity between two feature vectors.

        Args:
            target: Target feature vector.
            historical: Historical feature vector to compare.
            weights: Feature weights for the comparison.
            numeric_ranges: Min-max ranges for numeric features.

        Returns:
            Similarity score between 0.0 and 1.0.
        """
        total_weight = 0.0
        weighted_similarity = 0.0

        for feature_name, weight in weights.items():
            target_val = self._get_feature_value(target, feature_name)
            hist_val = self._get_feature_value(historical, feature_name)

            # Skip if either value is None
            if target_val is None or hist_val is None:
                continue

            if feature_name in self.CATEGORICAL_FEATURES:
                # Categorical: exact match = 1.0, else 0.0
                sim = 1.0 if str(target_val) == str(hist_val) else 0.0
            elif feature_name in self.NUMERIC_FEATURES:
                # Numeric: normalized distance
                sim = self._numeric_similarity(
                    float(target_val), float(hist_val), numeric_ranges.get(feature_name)
                )
            else:
                # Unknown feature type: skip
                continue

            weighted_similarity += weight * sim
            total_weight += weight

        if total_weight == 0.0:
            return 0.0

        return weighted_similarity / total_weight

    def _numeric_similarity(
        self,
        target_val: float,
        hist_val: float,
        value_range: tuple[float, float] | None,
    ) -> float:
        """Compute similarity for a numeric feature using min-max normalization.

        Normalizes both values to [0, 1] using the range, then computes
        1.0 - abs(normalized_target - normalized_hist).

        Args:
            target_val: Target feature value.
            hist_val: Historical feature value.
            value_range: (min, max) from the historical dataset.

        Returns:
            Similarity between 0.0 and 1.0.
        """
        if value_range is None:
            # No range info: fall back to exact match
            return 1.0 if target_val == hist_val else 0.0

        min_val, max_val = value_range
        range_size = max_val - min_val

        if range_size == 0:
            # Degenerate range (e.g. a single historical event): min-max
            # normalisation carries no information, so fall back to exact
            # match. Returning 1.0 unconditionally would score every numeric
            # feature as a perfect match, no matter how far apart the values.
            return 1.0 if target_val == hist_val else 0.0

        # Normalize to [0, 1]
        norm_target = (target_val - min_val) / range_size
        norm_hist = (hist_val - min_val) / range_size

        # Clamp to [0, 1] in case target is outside historical range
        norm_target = max(0.0, min(1.0, norm_target))
        norm_hist = max(0.0, min(1.0, norm_hist))

        return 1.0 - abs(norm_target - norm_hist)

    def _compute_numeric_ranges(
        self, historical: list[FeatureVector]
    ) -> dict[str, tuple[float, float]]:
        """Compute min-max ranges for numeric features from the historical set.

        Args:
            historical: List of historical feature vectors.

        Returns:
            Dict mapping feature name to (min, max) tuple.
        """
        ranges: dict[str, tuple[float, float]] = {}

        for feature_name in self.NUMERIC_FEATURES:
            values: list[float] = []
            for vec in historical:
                val = self._get_feature_value(vec, feature_name)
                if val is not None:
                    values.append(float(val))

            if values:
                ranges[feature_name] = (min(values), max(values))

        return ranges

    @staticmethod
    def _get_feature_value(vector: FeatureVector, feature_name: str) -> Any:
        """Get a feature value from a FeatureVector by name.

        Handles the conversion from Decimal to float-compatible values.

        Args:
            vector: The feature vector.
            feature_name: Name of the feature to retrieve.

        Returns:
            The feature value, or None if not present.
        """
        value = getattr(vector, feature_name, None)
        if value is None:
            return None
        if isinstance(value, Decimal):
            return float(value)
        return value
