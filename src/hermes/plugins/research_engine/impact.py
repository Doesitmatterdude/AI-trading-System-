"""Event Impact Engine for Hermes platform.

Quantifies the historical price impact of each event type by computing
statistical profiles: average/median returns, standard deviation, win rates,
and breakdowns by exchange tier and market regime.

Integrates with the ConfidenceEngine pattern for sample-size-based confidence.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any

from hermes.core.logging import get_logger
from hermes.plugins.research_engine.models import EventCategory

logger = get_logger(module="event_impact")


@dataclass
class HistoricalOutcome:
    """A single historical event with its observed price outcome.

    Attributes:
        event_type: The category of the event.
        exchange_tier: Exchange tier (1 = top tier, 2 = mid, 3 = lower).
        market_regime: Market regime at the time of the event.
        return_1h: Price return 1 hour after the event (percentage).
        return_4h: Price return 4 hours after the event (percentage).
        return_24h: Price return 24 hours after the event (percentage).
        return_7d: Price return 7 days after the event (percentage).
    """

    event_type: EventCategory
    exchange_tier: int
    market_regime: str
    return_1h: float
    return_4h: float
    return_24h: float
    return_7d: float


@dataclass
class EventImpactProfile:
    """Statistical profile of an event type's historical price impact.

    Attributes:
        event_type: The event category this profile describes.
        sample_size: Number of historical outcomes analyzed.
        avg_return_1h: Average return at 1 hour.
        avg_return_4h: Average return at 4 hours.
        avg_return_24h: Average return at 24 hours.
        avg_return_7d: Average return at 7 days.
        median_return_24h: Median return at 24 hours.
        std_dev_24h: Standard deviation of 24-hour returns.
        win_rate_24h: Percentage of outcomes with positive 24h return (0.0 to 100.0).
        max_impact: Maximum observed 24-hour return.
        min_impact: Minimum observed 24-hour return.
        impact_by_tier: Average 24h return grouped by exchange tier.
        impact_by_regime: Average 24h return grouped by market regime.
        confidence: Confidence score based on sample size (0.0 to 1.0).
    """

    event_type: EventCategory
    sample_size: int
    avg_return_1h: float
    avg_return_4h: float
    avg_return_24h: float
    avg_return_7d: float
    median_return_24h: float
    std_dev_24h: float
    win_rate_24h: float
    max_impact: float
    min_impact: float
    impact_by_tier: dict[int, float] = field(default_factory=dict)
    impact_by_regime: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0


class EventImpactEngine:
    """Engine for computing historical impact profiles per event type.

    Groups historical outcomes by event category and computes statistical
    summaries including averages, medians, standard deviations, win rates,
    and breakdowns by exchange tier and market regime.

    Uses the ConfidenceEngine log2 scaling pattern for sample-size-based
    confidence scoring.

    All computations are deterministic - no LLM or AI calls.
    """

    def __init__(self) -> None:
        """Initialize the Event Impact Engine."""
        logger.info("event_impact_engine_initialized")

    def compute_profiles(
        self, outcomes: list[HistoricalOutcome]
    ) -> list[EventImpactProfile]:
        """Compute impact profiles for all event types present in the outcomes.

        Groups outcomes by event_type, computes statistical summaries for each
        group, and returns a list of EventImpactProfile objects.

        Args:
            outcomes: List of historical outcomes with price returns.

        Returns:
            List of EventImpactProfile, one per unique event type found.
        """
        if not outcomes:
            logger.debug("compute_profiles_empty_input")
            return []

        # Group outcomes by event type
        groups: dict[EventCategory, list[HistoricalOutcome]] = {}
        for outcome in outcomes:
            if outcome.event_type not in groups:
                groups[outcome.event_type] = []
            groups[outcome.event_type].append(outcome)

        profiles: list[EventImpactProfile] = []
        for event_type, group in groups.items():
            profile = self._compute_profile(event_type, group)
            profiles.append(profile)

        logger.info(
            "compute_profiles_complete",
            total_outcomes=len(outcomes),
            unique_event_types=len(profiles),
        )

        return profiles

    def _compute_profile(
        self, event_type: EventCategory, group: list[HistoricalOutcome]
    ) -> EventImpactProfile:
        """Compute an impact profile for a single event type group.

        Args:
            event_type: The event category for this group.
            group: List of outcomes belonging to this event type.

        Returns:
            EventImpactProfile with computed statistics.
        """
        sample_size = len(group)

        # Extract return series
        returns_1h = [o.return_1h for o in group]
        returns_4h = [o.return_4h for o in group]
        returns_24h = [o.return_24h for o in group]
        returns_7d = [o.return_7d for o in group]

        # Averages
        avg_return_1h = statistics.mean(returns_1h)
        avg_return_4h = statistics.mean(returns_4h)
        avg_return_24h = statistics.mean(returns_24h)
        avg_return_7d = statistics.mean(returns_7d)

        # Median 24h
        median_return_24h = statistics.median(returns_24h)

        # Standard deviation 24h (fallback to 0.0 for n < 2)
        if sample_size >= 2:
            std_dev_24h = statistics.stdev(returns_24h)
        else:
            std_dev_24h = 0.0

        # Win rate: percentage of positive 24h returns
        positive_count = sum(1 for r in returns_24h if r > 0.0)
        win_rate_24h = (positive_count / sample_size) * 100.0

        # Max and min impact (24h)
        max_impact = max(returns_24h)
        min_impact = min(returns_24h)

        # Impact by exchange tier
        impact_by_tier = self._compute_impact_by_tier(group)

        # Impact by market regime
        impact_by_regime = self._compute_impact_by_regime(group)

        # Confidence from sample size (log2 scaling)
        confidence = self._compute_sample_size_confidence(sample_size)

        logger.debug(
            "profile_computed",
            event_type=str(event_type),
            sample_size=sample_size,
            avg_return_24h=avg_return_24h,
            win_rate_24h=win_rate_24h,
            confidence=confidence,
        )

        return EventImpactProfile(
            event_type=event_type,
            sample_size=sample_size,
            avg_return_1h=avg_return_1h,
            avg_return_4h=avg_return_4h,
            avg_return_24h=avg_return_24h,
            avg_return_7d=avg_return_7d,
            median_return_24h=median_return_24h,
            std_dev_24h=std_dev_24h,
            win_rate_24h=win_rate_24h,
            max_impact=max_impact,
            min_impact=min_impact,
            impact_by_tier=impact_by_tier,
            impact_by_regime=impact_by_regime,
            confidence=confidence,
        )

    def _compute_impact_by_tier(
        self, group: list[HistoricalOutcome]
    ) -> dict[int, float]:
        """Compute average 24h return grouped by exchange tier.

        Args:
            group: List of outcomes for one event type.

        Returns:
            Dict mapping exchange tier to average 24h return.
        """
        tier_groups: dict[int, list[float]] = {}
        for outcome in group:
            if outcome.exchange_tier not in tier_groups:
                tier_groups[outcome.exchange_tier] = []
            tier_groups[outcome.exchange_tier].append(outcome.return_24h)

        return {
            tier: statistics.mean(returns)
            for tier, returns in tier_groups.items()
        }

    def _compute_impact_by_regime(
        self, group: list[HistoricalOutcome]
    ) -> dict[str, float]:
        """Compute average 24h return grouped by market regime.

        Args:
            group: List of outcomes for one event type.

        Returns:
            Dict mapping market regime to average 24h return.
        """
        regime_groups: dict[str, list[float]] = {}
        for outcome in group:
            if outcome.market_regime not in regime_groups:
                regime_groups[outcome.market_regime] = []
            regime_groups[outcome.market_regime].append(outcome.return_24h)

        return {
            regime: statistics.mean(returns)
            for regime, returns in regime_groups.items()
        }

    @staticmethod
    def _compute_sample_size_confidence(sample_size: int) -> float:
        """Compute confidence factor from sample size using log2 scaling.

        Replicates the pattern from ConfidenceEngine._compute_sample_size_factor:
            factor = min(1.0, log2(sample_size + 1) / log2(100))

        This means approximately 100 samples gives a confidence of 1.0.

        Args:
            sample_size: Number of historical events in the group.

        Returns:
            Confidence score between 0.0 and 1.0.
        """
        if sample_size <= 0:
            return 0.0
        return min(1.0, math.log2(sample_size + 1) / math.log2(100))
