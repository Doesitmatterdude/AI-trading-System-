"""Source Reliability Engine for Hermes platform.

Dynamically scores every data source based on historical accuracy,
timeliness, coverage, false positive rate, and consistency. Applies
exponential decay weighting so recent performance is emphasized over
older records.

Designed to eventually replace the fixed SOURCE_RELIABILITY dict in
validation.py with dynamically computed, rolling reliability scores.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

from hermes.core.logging import get_logger

logger = get_logger(module="source_reliability")


@dataclass
class SourceValidationRecord:
    """A single validation record for a source's reported event.

    Attributes:
        source_id: Unique identifier for the source (e.g. "binance_api").
        source_type: Category of the source (e.g. "exchange_official").
        event_reported: Whether this source reported the event.
        event_validated: Whether the event was later validated as real.
        report_timestamp: When the source reported the event.
        validation_timestamp: When the event was validated (None if pending).
        is_false_positive: Whether the report was a false positive.
        contradicts_reliable: Whether the report contradicts other reliable sources.
        event_id: Optional shared event identifier used for cross-source
            timeliness comparison. When provided, timeliness is measured
            relative to the earliest report for the same event across all
            sources. When absent, falls back to report-to-validation delay.
    """

    source_id: str
    source_type: str
    event_reported: bool
    event_validated: bool
    report_timestamp: datetime
    validation_timestamp: datetime | None
    is_false_positive: bool
    contradicts_reliable: bool
    event_id: str | None = None


@dataclass
class SourceReliabilityScore:
    """Computed reliability score for a single data source.

    Attributes:
        source_id: Unique identifier for the source.
        source_type: Category of the source.
        reliability_score: Overall reliability (0.0 to 1.0).
        accuracy_rate: Weighted accuracy of validated events (0.0 to 1.0).
        timeliness_score: How quickly the source reports vs others (0.0 to 1.0).
        coverage_rate: Fraction of total events this source captured (0.0 to 1.0).
        false_positive_rate: Fraction of reports that were false positives (0.0 to 1.0).
        consistency_score: 1.0 minus fraction of contradictions (0.0 to 1.0).
        sample_size: Number of validation records analyzed.
        last_updated: Timestamp of the most recent record processed.
        trend: Direction of reliability change ("improving", "stable", "degrading").
    """

    source_id: str
    source_type: str
    reliability_score: float
    accuracy_rate: float
    timeliness_score: float
    coverage_rate: float
    false_positive_rate: float
    consistency_score: float
    sample_size: int
    last_updated: datetime
    trend: str


class SourceReliabilityEngine:
    """Engine for computing dynamic source reliability scores.

    Accepts historical validation records, computes per-source metrics
    using exponential decay weighting (recent performance weighted more
    heavily), and produces reliability rankings. Detects degrading
    sources that may warrant alerts.

    All computations are deterministic - no LLM or AI calls.

    Factor weights for combined reliability score:
        - accuracy_rate: 0.30
        - timeliness_score: 0.15
        - coverage_rate: 0.15
        - false_positive_rate: 0.25 (inverted: lower FP = higher contribution)
        - consistency_score: 0.15
    """

    FACTOR_WEIGHTS: dict[str, float] = {
        "accuracy": 0.30,
        "timeliness": 0.15,
        "coverage": 0.15,
        "false_positive": 0.25,
        "consistency": 0.15,
    }

    def __init__(
        self,
        decay_factor: float = 0.95,
        min_sample_size: int = 5,
    ) -> None:
        """Initialize the Source Reliability Engine.

        Args:
            decay_factor: Exponential decay factor for weighting recent records.
                Values closer to 1.0 give more equal weight; closer to 0.0
                gives much stronger preference to recent records.
            min_sample_size: Minimum records required before producing a
                meaningful reliability score. Sources below this threshold
                receive a default score of 0.5.
        """
        self._decay_factor = decay_factor
        self._min_sample_size = min_sample_size
        self._scores: list[SourceReliabilityScore] = []
        logger.info(
            "source_reliability_engine_initialized",
            decay_factor=decay_factor,
            min_sample_size=min_sample_size,
        )

    def compute_reliability(
        self,
        records: list[SourceValidationRecord],
        total_events: int | None = None,
    ) -> list[SourceReliabilityScore]:
        """Compute reliability scores for all sources in the records.

        Groups records by source_id, computes per-source metrics with
        exponential decay weighting, and returns a list of reliability scores.

        When records include ``event_id``, timeliness is computed relative to
        the earliest report timestamp for each event across all sources. This
        enables true cross-source comparison: a source that reports an event
        quickly relative to the first reporter scores higher than one that
        lags behind.

        Args:
            records: List of validation records for all sources.
            total_events: Total number of events in the system (used for
                coverage computation). If None, uses the total number of
                unique events across all records.

        Returns:
            List of SourceReliabilityScore, one per unique source_id.
        """
        if not records:
            logger.debug("compute_reliability_empty_input")
            self._scores = []
            return []

        # Group records by source_id
        groups: dict[str, list[SourceValidationRecord]] = {}
        for record in records:
            if record.source_id not in groups:
                groups[record.source_id] = []
            groups[record.source_id].append(record)

        # Build earliest-report-per-event map for relative timeliness
        earliest_report: dict[str, datetime] = {}
        for record in records:
            if record.event_id is not None and record.event_reported:
                if (
                    record.event_id not in earliest_report
                    or record.report_timestamp < earliest_report[record.event_id]
                ):
                    earliest_report[record.event_id] = record.report_timestamp

        # Determine total events for coverage calculation
        if total_events is None or total_events <= 0:
            total_events = len(records)

        scores: list[SourceReliabilityScore] = []
        for source_id, source_records in groups.items():
            score = self._compute_source_score(
                source_id, source_records, total_events, earliest_report
            )
            scores.append(score)

        self._scores = scores

        logger.info(
            "compute_reliability_complete",
            total_records=len(records),
            unique_sources=len(scores),
        )

        return scores

    def get_rankings(self) -> list[SourceReliabilityScore]:
        """Get all source reliability scores sorted by reliability descending.

        Returns:
            List of SourceReliabilityScore sorted from most to least reliable.
        """
        return sorted(
            self._scores,
            key=lambda s: s.reliability_score,
            reverse=True,
        )

    def detect_degrading(
        self, threshold: float = 0.5
    ) -> list[SourceReliabilityScore]:
        """Detect sources that are degrading or below reliability threshold.

        A source is considered degrading if:
        - Its reliability_score is below the threshold, OR
        - Its trend is "degrading"

        Args:
            threshold: Minimum acceptable reliability score.

        Returns:
            List of SourceReliabilityScore for problematic sources.
        """
        degrading: list[SourceReliabilityScore] = []
        for score in self._scores:
            if score.reliability_score < threshold or score.trend == "degrading":
                degrading.append(score)

        if degrading:
            logger.warning(
                "degrading_sources_detected",
                count=len(degrading),
                source_ids=[s.source_id for s in degrading],
            )

        return degrading

    def _compute_source_score(
        self,
        source_id: str,
        records: list[SourceValidationRecord],
        total_events: int,
        earliest_report: dict[str, datetime] | None = None,
    ) -> SourceReliabilityScore:
        """Compute reliability score for a single source.

        Args:
            source_id: The source identifier.
            records: All validation records for this source.
            total_events: Total events in the system for coverage calc.
            earliest_report: Map of event_id to earliest report timestamp
                across all sources, used for relative timeliness scoring.

        Returns:
            SourceReliabilityScore with computed metrics.
        """
        sample_size = len(records)
        source_type = records[0].source_type

        # Sort records by report_timestamp for decay weighting
        sorted_records = sorted(records, key=lambda r: r.report_timestamp)

        # Compute decay weights (most recent record gets weight 1.0)
        weights = self._compute_decay_weights(len(sorted_records))

        # Compute individual factors
        accuracy_rate = self._compute_accuracy_rate(sorted_records, weights)
        timeliness_score = self._compute_timeliness_score(
            sorted_records, earliest_report
        )
        coverage_rate = self._compute_coverage_rate(sample_size, total_events)
        false_positive_rate = self._compute_false_positive_rate(
            sorted_records, weights
        )
        consistency_score = self._compute_consistency_score(
            sorted_records, weights
        )

        # If below min sample size, use default score
        if sample_size < self._min_sample_size:
            reliability_score = 0.5
        else:
            # Weighted combination of factors
            # Note: false_positive_rate is inverted (lower FP = better)
            reliability_score = (
                self.FACTOR_WEIGHTS["accuracy"] * accuracy_rate
                + self.FACTOR_WEIGHTS["timeliness"] * timeliness_score
                + self.FACTOR_WEIGHTS["coverage"] * coverage_rate
                + self.FACTOR_WEIGHTS["false_positive"] * (1.0 - false_positive_rate)
                + self.FACTOR_WEIGHTS["consistency"] * consistency_score
            )

        # Clamp to [0.0, 1.0]
        reliability_score = max(0.0, min(1.0, reliability_score))

        # Determine trend
        trend = self._compute_trend(sorted_records, weights)

        # Last updated is the most recent record timestamp
        last_updated = sorted_records[-1].report_timestamp

        logger.debug(
            "source_score_computed",
            source_id=source_id,
            reliability_score=reliability_score,
            accuracy_rate=accuracy_rate,
            timeliness_score=timeliness_score,
            coverage_rate=coverage_rate,
            false_positive_rate=false_positive_rate,
            consistency_score=consistency_score,
            trend=trend,
            sample_size=sample_size,
        )

        return SourceReliabilityScore(
            source_id=source_id,
            source_type=source_type,
            reliability_score=reliability_score,
            accuracy_rate=accuracy_rate,
            timeliness_score=timeliness_score,
            coverage_rate=coverage_rate,
            false_positive_rate=false_positive_rate,
            consistency_score=consistency_score,
            sample_size=sample_size,
            last_updated=last_updated,
            trend=trend,
        )

    def _compute_decay_weights(self, n: int) -> list[float]:
        """Compute exponential decay weights for n records.

        The most recent record (index n-1) gets weight 1.0. Each earlier
        record is multiplied by decay_factor successively.

        Args:
            n: Number of records.

        Returns:
            List of weights from oldest (lowest weight) to newest (1.0).
        """
        if n <= 0:
            return []
        weights: list[float] = []
        for i in range(n):
            # i=0 is oldest, i=n-1 is newest
            exponent = n - 1 - i
            weights.append(self._decay_factor**exponent)
        return weights

    def _compute_accuracy_rate(
        self,
        records: list[SourceValidationRecord],
        weights: list[float],
    ) -> float:
        """Compute weighted accuracy rate.

        Accuracy = weighted sum of validated events / weighted sum of reported events.

        Args:
            records: Sorted validation records (oldest first).
            weights: Corresponding decay weights.

        Returns:
            Accuracy rate between 0.0 and 1.0.
        """
        weighted_validated = 0.0
        weighted_reported = 0.0

        for i, record in enumerate(records):
            w = weights[i]
            if record.event_reported:
                weighted_reported += w
                if record.event_validated:
                    weighted_validated += w

        if weighted_reported == 0.0:
            return 0.0

        return max(0.0, min(1.0, weighted_validated / weighted_reported))

    def _compute_timeliness_score(
        self,
        records: list[SourceValidationRecord],
        earliest_report: dict[str, datetime] | None = None,
    ) -> float:
        """Compute timeliness score based on reporting speed.

        When ``earliest_report`` is provided and records contain ``event_id``,
        timeliness is measured as the delay between this source's report and
        the earliest report for the same event across all sources. This
        enables relative cross-source comparison: a source reporting first
        gets delay 0; a source reporting 6 hours later gets delay 6h.

        When event_id is not available, falls back to measuring
        report-to-validation delay (absolute timeliness).

        Uses a sigmoid-like transformation: score = 1 / (1 + avg_delay_hours / 24).

        If no measurable delays are available, returns a neutral 0.5.

        Args:
            records: Sorted validation records.
            earliest_report: Optional map of event_id to earliest report
                timestamp across all sources.

        Returns:
            Timeliness score between 0.0 and 1.0.
        """
        delays: list[float] = []

        for record in records:
            if not record.event_reported:
                continue

            # Prefer relative timeliness (vs other sources) when event_id available
            if (
                earliest_report is not None
                and record.event_id is not None
                and record.event_id in earliest_report
            ):
                earliest = earliest_report[record.event_id]
                delta = record.report_timestamp - earliest
                delay_hours = delta.total_seconds() / 3600.0
                delays.append(max(0.0, delay_hours))
            elif record.validation_timestamp is not None:
                # Fallback: absolute delay (report-to-validation)
                delta = (
                    record.validation_timestamp - record.report_timestamp
                )
                delay_hours = delta.total_seconds() / 3600.0
                delays.append(max(0.0, delay_hours))

        if not delays:
            return 0.5

        avg_delay = sum(delays) / len(delays)

        # Transform: score = 1 / (1 + avg_delay / 24)
        # delay=0 -> score=1.0, delay=24 -> score=0.5, delay=inf -> score=0.0
        score = 1.0 / (1.0 + avg_delay / 24.0)
        return max(0.0, min(1.0, score))

    def _compute_coverage_rate(
        self, source_event_count: int, total_events: int
    ) -> float:
        """Compute coverage rate for the source.

        Coverage = events reported by this source / total events in system.

        Args:
            source_event_count: Number of events this source reported.
            total_events: Total events across all sources.

        Returns:
            Coverage rate between 0.0 and 1.0.
        """
        if total_events <= 0:
            return 0.0
        return max(0.0, min(1.0, source_event_count / total_events))

    def _compute_false_positive_rate(
        self,
        records: list[SourceValidationRecord],
        weights: list[float],
    ) -> float:
        """Compute weighted false positive rate.

        FP rate = weighted false positives / weighted total reported.

        Args:
            records: Sorted validation records.
            weights: Corresponding decay weights.

        Returns:
            False positive rate between 0.0 and 1.0.
        """
        weighted_fp = 0.0
        weighted_reported = 0.0

        for i, record in enumerate(records):
            w = weights[i]
            if record.event_reported:
                weighted_reported += w
                if record.is_false_positive:
                    weighted_fp += w

        if weighted_reported == 0.0:
            return 0.0

        return max(0.0, min(1.0, weighted_fp / weighted_reported))

    def _compute_consistency_score(
        self,
        records: list[SourceValidationRecord],
        weights: list[float],
    ) -> float:
        """Compute weighted consistency score.

        Consistency = 1.0 - (weighted contradictions / weighted total reported).

        Args:
            records: Sorted validation records.
            weights: Corresponding decay weights.

        Returns:
            Consistency score between 0.0 and 1.0.
        """
        weighted_contradictions = 0.0
        weighted_reported = 0.0

        for i, record in enumerate(records):
            w = weights[i]
            if record.event_reported:
                weighted_reported += w
                if record.contradicts_reliable:
                    weighted_contradictions += w

        if weighted_reported == 0.0:
            return 1.0

        contradiction_rate = weighted_contradictions / weighted_reported
        return max(0.0, min(1.0, 1.0 - contradiction_rate))

    def _compute_trend(
        self,
        records: list[SourceValidationRecord],
        weights: list[float],
    ) -> str:
        """Detect reliability trend by comparing recent vs overall performance.

        Uses decay-weighted accuracy for both overall and recent windows to
        maintain consistency with the main accuracy computation. Compares the
        weighted accuracy of the last 25% of records against the weighted
        accuracy of all records.

        If recent > overall + 0.05: "improving".
        If recent < overall - 0.05: "degrading".
        Otherwise: "stable".

        Args:
            records: Sorted validation records (oldest first).
            weights: Corresponding decay weights.

        Returns:
            One of "improving", "stable", or "degrading".
        """
        if len(records) < 4:
            return "stable"

        # Overall weighted accuracy
        overall_weighted_reported = 0.0
        overall_weighted_validated = 0.0
        for i, record in enumerate(records):
            w = weights[i]
            if record.event_reported:
                overall_weighted_reported += w
                if record.event_validated:
                    overall_weighted_validated += w

        if overall_weighted_reported == 0.0:
            return "stable"

        overall_accuracy = overall_weighted_validated / overall_weighted_reported

        # Recent weighted accuracy (last 25% of records)
        recent_start = len(records) - max(1, len(records) // 4)

        recent_weighted_reported = 0.0
        recent_weighted_validated = 0.0
        for i in range(recent_start, len(records)):
            w = weights[i]
            if records[i].event_reported:
                recent_weighted_reported += w
                if records[i].event_validated:
                    recent_weighted_validated += w

        if recent_weighted_reported == 0.0:
            return "stable"

        recent_accuracy = recent_weighted_validated / recent_weighted_reported

        # Compare
        if recent_accuracy > overall_accuracy + 0.05:
            return "improving"
        elif recent_accuracy < overall_accuracy - 0.05:
            return "degrading"
        else:
            return "stable"
