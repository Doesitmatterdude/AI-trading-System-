"""Replay Engine for Hermes platform.

Re-processes historical events through the current intelligence pipeline
and measures performance. Computes accuracy metrics, regime breakdowns,
and baseline comparisons to validate prediction quality.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
import statistics
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from hermes.core.logging import get_logger
from hermes.core.metrics import MetricsRegistry
from hermes.plugins.research_engine.audit import AuditTrail, DecisionRecord
from hermes.plugins.research_engine.confidence import ConfidenceEngine
from hermes.plugins.research_engine.correlation import (
    CorrelationEngine,
    CorrelationEvent,
)
from hermes.plugins.research_engine.explainability import ExplanationBuilder
from hermes.plugins.research_engine.impact import (
    EventImpactEngine,
    HistoricalOutcome,
)
from hermes.plugins.research_engine.models import (
    EventCategory,
    FeatureVector,
    MarketContext,
    ResearchEvent,
)
from hermes.plugins.research_engine.regime import (
    MarketRegime,
    MarketRegimeEngine,
)
from hermes.plugins.research_engine.similarity import SimilarityEngine

logger = get_logger(module="replay_engine")


@dataclass
class ReplayConfig:
    """Configuration for a replay run.

    Attributes:
        start_date: Replay window start (inclusive).
        end_date: Replay window end (inclusive).
        event_types: Which event types to replay. Empty list means all.
        exchanges: Which exchanges to include. Empty list means all.
        min_confidence: Only replay events above this confidence threshold.
        decision_threshold: Confidence threshold for BUY vs WAIT.
        batch_size: Events per processing batch.
    """

    start_date: datetime
    end_date: datetime
    event_types: list[EventCategory] = field(default_factory=list)
    exchanges: list[str] = field(default_factory=list)
    min_confidence: float = 0.0
    decision_threshold: float = 0.6
    batch_size: int = 100


@dataclass
class HistoricalReplayEvent:
    """A historical event packaged for replay with known outcome.

    Attributes:
        event: The original research event.
        market_context: Market state at event time.
        feature_vector: Pre-computed feature vector for the event.
        actual_outcome: Known outcome ("pump", "dump", "neutral").
        actual_return_pct: What actually happened (percentage).
        outcome_timeframe: Timeframe of the outcome (e.g., "24h", "7d").
    """

    event: ResearchEvent
    market_context: MarketContext
    feature_vector: FeatureVector
    actual_outcome: str
    actual_return_pct: float
    outcome_timeframe: str


@dataclass
class ReplayResult:
    """Complete result of a replay run.

    Attributes:
        config: The replay configuration used.
        total_events: Total events in the input set.
        events_processed: Events successfully processed.
        events_skipped: Events skipped (below threshold or missing data).
        decisions_made: All decision records produced.
        accuracy_metrics: Computed performance metrics.
        regime_breakdown: Performance metrics per market regime.
        event_type_breakdown: Performance metrics per event type.
        exchange_breakdown: Performance metrics per exchange.
        duration_seconds: How long the replay took.
        pipeline_version: Hermes version used for the replay.
        started_at: When the replay started.
        completed_at: When the replay finished.
    """

    config: ReplayConfig
    total_events: int
    events_processed: int
    events_skipped: int
    decisions_made: list[DecisionRecord] = field(default_factory=list)
    accuracy_metrics: dict[str, Any] = field(default_factory=dict)
    regime_breakdown: dict[MarketRegime, dict[str, Any]] = field(default_factory=dict)
    event_type_breakdown: dict[EventCategory, dict[str, Any]] = field(default_factory=dict)
    exchange_breakdown: dict[str, dict[str, Any]] = field(default_factory=dict)
    duration_seconds: float = 0.0
    pipeline_version: str = ""
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class ReplayEngine:
    """Engine for replaying historical events through the intelligence pipeline.

    Re-processes events with known outcomes to measure pipeline accuracy.
    Uses all sub-engines (regime, similarity, impact, correlation, confidence,
    explainability) in sequence to produce decisions, then compares against
    actual outcomes.

    CRITICAL: Prevents look-ahead bias by only using events that occurred
    before the event being replayed as similarity candidates.

    All computations are deterministic - no LLM or AI calls.
    """

    def __init__(
        self,
        similarity_engine: SimilarityEngine,
        regime_engine: MarketRegimeEngine,
        confidence_engine: ConfidenceEngine,
        impact_engine: EventImpactEngine,
        correlation_engine: CorrelationEngine,
        explainability_builder: ExplanationBuilder,
        audit_trail: AuditTrail,
        metrics_registry: MetricsRegistry,
    ) -> None:
        """Initialize the Replay Engine with all sub-engine dependencies.

        Args:
            similarity_engine: Engine for finding similar historical events.
            regime_engine: Engine for classifying market regimes.
            confidence_engine: Engine for computing confidence scores.
            impact_engine: Engine for computing event impact profiles.
            correlation_engine: Engine for multi-factor correlation analysis.
            explainability_builder: Builder for structured explanations.
            audit_trail: Audit trail for recording decisions.
            metrics_registry: Registry for metrics computation.
        """
        self._similarity_engine = similarity_engine
        self._regime_engine = regime_engine
        self._confidence_engine = confidence_engine
        self._impact_engine = impact_engine
        self._correlation_engine = correlation_engine
        self._explainability_builder = explainability_builder
        self._audit_trail = audit_trail
        self._metrics_registry = metrics_registry
        logger.info("replay_engine_initialized")

    async def run_replay(
        self,
        config: ReplayConfig,
        events: list[HistoricalReplayEvent],
    ) -> ReplayResult:
        """Run a full replay of historical events through the pipeline.

        Filters events by the config parameters, sorts chronologically,
        and processes each event in order. Only events occurring before
        the current event are available as similarity candidates (no
        look-ahead bias).

        Args:
            config: Replay configuration specifying filters and thresholds.
            events: List of historical events with known outcomes.

        Returns:
            ReplayResult with all metrics and breakdowns computed.
        """
        started_at = datetime.now(UTC)
        start_time = time.monotonic()

        total_events = len(events)

        # Filter events by config
        filtered = self._filter_events(events, config)

        # Sort chronologically by event date (or detected_at as fallback)
        filtered.sort(key=lambda e: e.event.event_date or e.event.detected_at)

        decisions: list[DecisionRecord] = []
        events_processed = 0
        events_skipped = 0

        logger.info(
            "replay_started",
            total_events=total_events,
            filtered_events=len(filtered),
            config_start=config.start_date.isoformat(),
            config_end=config.end_date.isoformat(),
        )

        for idx, replay_event in enumerate(filtered):
            # Confidence filter
            event_confidence = float(replay_event.event.confidence)
            if event_confidence < config.min_confidence:
                events_skipped += 1
                continue

            # Prior events: only events before this one (look-ahead bias prevention)
            prior_events = filtered[:idx]

            try:
                decision = await self.replay_single_event(
                    replay_event, prior_events, config.decision_threshold
                )
                decisions.append(decision)
                events_processed += 1
            except Exception as exc:
                logger.warning(
                    "replay_event_failed",
                    event_id=replay_event.feature_vector.event_id,
                    error=str(exc),
                )
                events_skipped += 1

        end_time = time.monotonic()
        completed_at = datetime.now(UTC)
        duration_seconds = end_time - start_time

        # Compute metrics
        accuracy_metrics = self.compute_replay_metrics(decisions)

        # Compute breakdowns
        regime_breakdown = self._compute_regime_breakdown(decisions)
        event_type_breakdown = self._compute_event_type_breakdown(decisions)
        exchange_breakdown = self._compute_exchange_breakdown(decisions)

        logger.info(
            "replay_completed",
            events_processed=events_processed,
            events_skipped=events_skipped,
            duration_seconds=duration_seconds,
            win_rate=accuracy_metrics.get("win_rate", 0.0),
        )

        return ReplayResult(
            config=config,
            total_events=total_events,
            events_processed=events_processed,
            events_skipped=events_skipped,
            decisions_made=decisions,
            accuracy_metrics=accuracy_metrics,
            regime_breakdown=regime_breakdown,
            event_type_breakdown=event_type_breakdown,
            exchange_breakdown=exchange_breakdown,
            duration_seconds=duration_seconds,
            pipeline_version="hermes-0.1.0",
            started_at=started_at,
            completed_at=completed_at,
        )

    async def replay_single_event(
        self,
        event: HistoricalReplayEvent,
        prior_events: list[HistoricalReplayEvent],
        decision_threshold: float = 0.6,
    ) -> DecisionRecord:
        """Replay a single historical event through the full pipeline.

        Steps:
        1. Classify market regime from market_context
        2. Find similar historical events (only from prior_events, no look-ahead)
        3. Compute impact profile for this event type
        4. Run correlation analysis
        5. Compute confidence assessment
        6. Build composite explanation
        7. Make decision (BUY/AVOID/WAIT)
        8. Record in audit trail with known outcome

        Args:
            event: The historical event to replay.
            prior_events: Events that occurred before this one (for similarity).
            decision_threshold: Confidence threshold for BUY decision.

        Returns:
            DecisionRecord capturing the full pipeline output.
        """
        # Step 1: Classify market regime
        regime_classification = self._regime_engine.classify(
            market_context=event.market_context
        )

        # Step 2: Find similar historical events (look-ahead bias prevention)
        # Only use events that occurred BEFORE this event
        historical_vectors = [pe.feature_vector for pe in prior_events]
        outcomes_map = {
            pe.feature_vector.event_id: pe.actual_outcome
            for pe in prior_events
        }

        similar_events = self._similarity_engine.find_similar(
            target=event.feature_vector,
            historical=historical_vectors,
            k=10,
            outcomes=outcomes_map,
        )

        # Compute probability distribution from similar events
        probability_distribution = self._similarity_engine.compute_probability_distribution(
            similar_events
        )

        # Step 3: Compute impact profile for this event type
        historical_outcomes = [
            HistoricalOutcome(
                event_type=pe.event.event_type,
                exchange_tier=pe.feature_vector.exchange_tier or 2,
                market_regime=regime_classification.regime.value,
                return_1h=pe.actual_return_pct * 0.3,
                return_4h=pe.actual_return_pct * 0.6,
                return_24h=pe.actual_return_pct,
                return_7d=pe.actual_return_pct * 1.5,
            )
            for pe in prior_events
            if pe.event.event_type == event.event.event_type
        ]

        impact_profiles = self._impact_engine.compute_profiles(historical_outcomes)
        impact_profile = impact_profiles[0] if impact_profiles else None

        # Step 4: Run correlation analysis
        correlation_events = [
            CorrelationEvent(
                event_type=pe.event.event_type.value,
                market_regime=regime_classification.regime.value,
                exchange_tier=pe.feature_vector.exchange_tier or 2,
                sector=pe.feature_vector.sector,
                blockchain=pe.feature_vector.blockchain,
                return_24h=pe.actual_return_pct,
            )
            for pe in prior_events
        ]

        factors = {
            "event_type": event.event.event_type.value,
            "market_regime": regime_classification.regime.value,
        }

        correlation_result = self._correlation_engine.compute_correlation(
            events=correlation_events,
            factors=factors,
        )

        # Step 5: Compute confidence assessment
        data_age_hours = 0.0
        if event.event.event_date:
            age_delta = datetime.now(UTC) - event.event.event_date
            data_age_hours = age_delta.total_seconds() / 3600.0

        confidence_assessment = self._confidence_engine.compute_confidence(
            data_age_hours=data_age_hours,
            sources=[event.event.source] if event.event.source else [],
            corroborating_sources=1,
            historical_accuracy=0.5,
            sample_size=probability_distribution.sample_size,
        )

        # Step 6: Build composite explanation
        explanation = self._explainability_builder.build_composite_explanation(
            similar_events=similar_events,
            probability_distribution=probability_distribution,
            impact_profile=impact_profile,
            current_event=event.event,
            correlation_result=correlation_result,
            regime_classification=regime_classification,
            confidence_assessment=confidence_assessment,
        )

        # Step 7: Make decision
        final_recommendation, final_confidence = self._make_decision(
            confidence_assessment=confidence_assessment,
            probability_distribution=probability_distribution,
            decision_threshold=decision_threshold,
        )

        # Step 8: Record in audit trail
        decision_id = str(uuid.uuid4())
        decision_record = DecisionRecord(
            decision_id=decision_id,
            timestamp=event.event.event_date or event.event.detected_at,
            event=event.event,
            input_features=event.feature_vector,
            market_context=event.market_context,
            regime_at_decision=regime_classification.regime,
            similar_events=similar_events,
            impact_profile=impact_profile,
            correlation_results=[correlation_result],
            confidence_assessment=confidence_assessment,
            explanation=explanation,
            final_recommendation=final_recommendation,
            final_confidence=final_confidence,
            outcome=event.actual_outcome,
            outcome_return_pct=event.actual_return_pct,
        )

        self._audit_trail.record_decision(decision_record)

        logger.debug(
            "single_event_replayed",
            event_id=event.feature_vector.event_id,
            recommendation=final_recommendation,
            confidence=final_confidence,
            actual_outcome=event.actual_outcome,
        )

        return decision_record

    def compute_replay_metrics(self, decisions: list[DecisionRecord]) -> dict[str, Any]:
        """Compute accuracy metrics from a list of replay decisions.

        Metrics computed:
        - win_rate: % of BUY decisions where actual outcome was positive
        - avg_return: mean return of BUY decisions
        - sharpe_proxy: avg_return / std_dev_returns (if std_dev > 0)
        - max_drawdown: worst peak-to-trough sequence
        - profit_factor: sum of gains / abs(sum of losses)
        - precision: true positives / (true positives + false positives)
        - recall: true positives / (true positives + false negatives)
        - total_decisions: how many events triggered BUY or AVOID
        - skip_rate: % of events where Hermes said WAIT

        Args:
            decisions: List of decision records from the replay.

        Returns:
            Dictionary with all computed metrics.
        """
        if not decisions:
            return {
                "win_rate": 0.0,
                "avg_return": 0.0,
                "sharpe_proxy": 0.0,
                "max_drawdown": 0.0,
                "profit_factor": 0.0,
                "precision": 0.0,
                "recall": 0.0,
                "total_decisions": 0,
                "skip_rate": 0.0,
            }

        total = len(decisions)
        buy_decisions = [d for d in decisions if d.final_recommendation == "BUY"]
        avoid_decisions = [d for d in decisions if d.final_recommendation == "AVOID"]
        wait_decisions = [d for d in decisions if d.final_recommendation == "WAIT"]

        # Win rate: % of BUY decisions where actual return was positive
        buy_returns = [
            d.outcome_return_pct for d in buy_decisions
            if d.outcome_return_pct is not None
        ]
        wins = sum(1 for r in buy_returns if r > 0.0)
        win_rate = (wins / len(buy_returns) * 100.0) if buy_returns else 0.0

        # Average return of BUY decisions
        avg_return = statistics.mean(buy_returns) if buy_returns else 0.0

        # Sharpe proxy: avg_return / std_dev
        if len(buy_returns) >= 2:
            std_dev = statistics.stdev(buy_returns)
            sharpe_proxy = (avg_return / std_dev) if std_dev > 0.0 else 0.0
        else:
            sharpe_proxy = 0.0

        # Maximum drawdown: worst peak-to-trough in cumulative returns
        max_drawdown = self._compute_max_drawdown(buy_returns)

        # Profit factor: sum of gains / abs(sum of losses)
        gains = sum(r for r in buy_returns if r > 0.0)
        losses = sum(r for r in buy_returns if r < 0.0)
        profit_factor = (gains / abs(losses)) if losses != 0.0 else (gains if gains > 0.0 else 0.0)

        # Precision and Recall
        # True Positive: BUY decision and actual outcome is positive
        # False Positive: BUY decision and actual outcome is not positive
        # False Negative: non-BUY decision but actual outcome was positive
        true_positives = sum(
            1 for d in buy_decisions
            if d.outcome_return_pct is not None and d.outcome_return_pct > 0.0
        )
        false_positives = sum(
            1 for d in buy_decisions
            if d.outcome_return_pct is not None and d.outcome_return_pct <= 0.0
        )
        false_negatives = sum(
            1 for d in decisions
            if d.final_recommendation != "BUY"
            and d.outcome_return_pct is not None
            and d.outcome_return_pct > 0.0
        )

        precision = (
            (true_positives / (true_positives + false_positives) * 100.0)
            if (true_positives + false_positives) > 0
            else 0.0
        )
        recall = (
            (true_positives / (true_positives + false_negatives) * 100.0)
            if (true_positives + false_negatives) > 0
            else 0.0
        )

        # Total decisions (BUY + AVOID, not WAIT)
        total_decisions = len(buy_decisions) + len(avoid_decisions)

        # Skip rate: percentage that said WAIT
        skip_rate = (len(wait_decisions) / total * 100.0) if total > 0 else 0.0

        metrics = {
            "win_rate": win_rate,
            "avg_return": avg_return,
            "sharpe_proxy": sharpe_proxy,
            "max_drawdown": max_drawdown,
            "profit_factor": profit_factor,
            "precision": precision,
            "recall": recall,
            "total_decisions": total_decisions,
            "skip_rate": skip_rate,
        }

        logger.debug("replay_metrics_computed", **metrics)
        return metrics

    def compare_with_baseline(self, replay_result: ReplayResult) -> dict[str, Any]:
        """Compare replay performance against baseline strategies.

        Baselines:
        - Buy-and-hold: average return if you bought every event
        - Random: expected return of random 50/50 BUY/WAIT decisions
        - Hermes: actual replay performance

        Args:
            replay_result: Completed replay result to compare.

        Returns:
            Dictionary with performance of each strategy.
        """
        decisions = replay_result.decisions_made

        if not decisions:
            return {
                "buy_and_hold": {"avg_return": 0.0, "total_events": 0},
                "random": {"expected_return": 0.0, "total_events": 0},
                "hermes": {"avg_return": 0.0, "win_rate": 0.0, "total_decisions": 0},
            }

        # Buy-and-hold: average return of ALL events (buy everything)
        all_returns = [
            d.outcome_return_pct for d in decisions
            if d.outcome_return_pct is not None
        ]
        buy_hold_avg = statistics.mean(all_returns) if all_returns else 0.0

        # Random baseline: 50/50 chance of buying each event
        # Expected return = 0.5 * average return of all events
        random_expected = buy_hold_avg * 0.5

        # Hermes performance from the replay metrics
        hermes_metrics = replay_result.accuracy_metrics
        hermes_avg_return = hermes_metrics.get("avg_return", 0.0)
        hermes_win_rate = hermes_metrics.get("win_rate", 0.0)
        hermes_total_decisions = hermes_metrics.get("total_decisions", 0)

        comparison = {
            "buy_and_hold": {
                "avg_return": buy_hold_avg,
                "total_events": len(all_returns),
            },
            "random": {
                "expected_return": random_expected,
                "total_events": len(all_returns),
            },
            "hermes": {
                "avg_return": hermes_avg_return,
                "win_rate": hermes_win_rate,
                "total_decisions": hermes_total_decisions,
            },
        }

        logger.info(
            "baseline_comparison_computed",
            buy_hold_avg=buy_hold_avg,
            random_expected=random_expected,
            hermes_avg=hermes_avg_return,
        )

        return comparison

    def _make_decision(
        self,
        confidence_assessment: Any,
        probability_distribution: Any,
        decision_threshold: float,
    ) -> tuple[str, float]:
        """Make a BUY/AVOID/WAIT decision from pipeline outputs.

        Decision logic:
        - BUY if confidence > threshold AND pump probability > dump probability
        - AVOID if dump probability > 50%
        - WAIT otherwise

        Args:
            confidence_assessment: Confidence assessment from the pipeline.
            probability_distribution: Probability distribution from similarity.
            decision_threshold: Confidence threshold for BUY.

        Returns:
            Tuple of (recommendation, confidence).
        """
        confidence = confidence_assessment.confidence
        pump_pct = probability_distribution.pump_pct
        dump_pct = probability_distribution.dump_pct

        # AVOID if dump probability is high
        if dump_pct > 50.0:
            return "AVOID", confidence

        # BUY if confidence exceeds threshold and pump favored
        if confidence > decision_threshold and pump_pct > dump_pct:
            return "BUY", confidence

        # WAIT otherwise
        return "WAIT", confidence

    def _filter_events(
        self,
        events: list[HistoricalReplayEvent],
        config: ReplayConfig,
    ) -> list[HistoricalReplayEvent]:
        """Filter events based on replay configuration.

        Applies date range, event type, and exchange filters.

        Args:
            events: All available historical events.
            config: Replay configuration with filter criteria.

        Returns:
            Filtered list of events matching the configuration.
        """
        filtered: list[HistoricalReplayEvent] = []

        for event in events:
            event_date = event.event.event_date or event.event.detected_at

            # Date range filter
            if event_date < config.start_date or event_date > config.end_date:
                continue

            # Event type filter (empty list = all)
            if config.event_types and event.event.event_type not in config.event_types:
                continue

            # Exchange filter (empty list = all)
            if config.exchanges and event.event.source not in config.exchanges:
                continue

            filtered.append(event)

        return filtered

    @staticmethod
    def _compute_max_drawdown(returns: list[float]) -> float:
        """Compute maximum drawdown from a sequence of returns.

        Simulates cumulative equity curve and finds the worst
        peak-to-trough decline.

        Args:
            returns: List of individual trade returns (percentages).

        Returns:
            Maximum drawdown as a negative percentage (0.0 if no drawdown).
        """
        if not returns:
            return 0.0

        cumulative = 0.0
        peak = 0.0
        max_dd = 0.0

        for ret in returns:
            cumulative += ret
            if cumulative > peak:
                peak = cumulative
            drawdown = cumulative - peak
            if drawdown < max_dd:
                max_dd = drawdown

        return max_dd

    def _compute_regime_breakdown(
        self,
        decisions: list[DecisionRecord],
    ) -> dict[MarketRegime, dict[str, Any]]:
        """Compute performance metrics grouped by market regime.

        Args:
            decisions: All decisions from the replay.

        Returns:
            Dictionary mapping MarketRegime to performance metrics.
        """
        regime_groups: dict[MarketRegime, list[DecisionRecord]] = {}

        for decision in decisions:
            regime = decision.regime_at_decision
            if regime not in regime_groups:
                regime_groups[regime] = []
            regime_groups[regime].append(decision)

        breakdown: dict[MarketRegime, dict[str, Any]] = {}
        for regime, group in regime_groups.items():
            breakdown[regime] = self.compute_replay_metrics(group)

        return breakdown

    def _compute_event_type_breakdown(
        self,
        decisions: list[DecisionRecord],
    ) -> dict[EventCategory, dict[str, Any]]:
        """Compute performance metrics grouped by event type.

        Args:
            decisions: All decisions from the replay.

        Returns:
            Dictionary mapping EventCategory to performance metrics.
        """
        type_groups: dict[EventCategory, list[DecisionRecord]] = {}

        for decision in decisions:
            event_type = decision.event.event_type
            if event_type not in type_groups:
                type_groups[event_type] = []
            type_groups[event_type].append(decision)

        breakdown: dict[EventCategory, dict[str, Any]] = {}
        for event_type, group in type_groups.items():
            breakdown[event_type] = self.compute_replay_metrics(group)

        return breakdown

    def _compute_exchange_breakdown(
        self,
        decisions: list[DecisionRecord],
    ) -> dict[str, dict[str, Any]]:
        """Compute performance metrics grouped by exchange (source).

        Args:
            decisions: All decisions from the replay.

        Returns:
            Dictionary mapping exchange name to performance metrics.
        """
        exchange_groups: dict[str, list[DecisionRecord]] = {}

        for decision in decisions:
            exchange = decision.event.source or "unknown"
            if exchange not in exchange_groups:
                exchange_groups[exchange] = []
            exchange_groups[exchange].append(decision)

        breakdown: dict[str, dict[str, Any]] = {}
        for exchange, group in exchange_groups.items():
            breakdown[exchange] = self.compute_replay_metrics(group)

        return breakdown
