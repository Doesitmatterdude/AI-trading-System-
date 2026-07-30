"""Decision Audit Trail for Hermes platform.

Every recommendation/intelligence output is fully reproducible. Stores the
complete chain from input to output so any decision can be replayed and
verified.

Supports:
- Recording complete decision records with all inputs and outputs
- Querying decisions by event type, token, or time range
- Recording outcomes for accuracy tracking
- Exporting decisions for replay
- Accuracy reporting (win rate, avg return of recommendations)

Storage uses a backend abstraction (ABC) so it can later be backed by
PostgreSQL. The default implementation is in-memory.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from hermes.core.logging import get_logger
from hermes.plugins.research_engine.confidence import ConfidenceAssessment
from hermes.plugins.research_engine.correlation import CorrelationResult
from hermes.plugins.research_engine.explainability import Explanation
from hermes.plugins.research_engine.impact import EventImpactProfile
from hermes.plugins.research_engine.models import (
    FeatureVector,
    MarketContext,
    ResearchEvent,
)
from hermes.plugins.research_engine.regime import MarketRegime
from hermes.plugins.research_engine.similarity import SimilarEvent

logger = get_logger(module="audit_trail")


@dataclass
class DecisionRecord:
    """Complete record of a single intelligence decision.

    Contains all inputs, intermediate results, and outputs needed
    to fully reproduce and audit the decision.

    Attributes:
        decision_id: Unique identifier for this decision.
        timestamp: When the decision was made.
        event: The triggering research event.
        input_features: The FeatureVector used for analysis.
        market_context: MarketContext at decision time.
        regime_at_decision: Market regime when the decision was made.
        similar_events: Similar historical events found.
        impact_profile: Historical impact profile used.
        correlation_results: Relevant correlation results.
        confidence_assessment: Confidence assessment for the decision.
        explanation: Structured explanation from ExplainabilityEngine.
        final_recommendation: The recommendation ("BUY", "WAIT", "AVOID").
        final_confidence: Confidence in the recommendation (0.0 to 1.0).
        outcome: Actual outcome description (filled later when known).
        outcome_return_pct: Typed return percentage for the outcome.
        outcome_measured_at: When the outcome was measured.
    """

    decision_id: str
    timestamp: datetime
    event: ResearchEvent
    input_features: FeatureVector
    market_context: MarketContext
    regime_at_decision: MarketRegime
    similar_events: list[SimilarEvent] = field(default_factory=list)
    impact_profile: EventImpactProfile | None = None
    correlation_results: list[CorrelationResult] = field(default_factory=list)
    confidence_assessment: ConfidenceAssessment | None = None
    explanation: Explanation | None = None
    final_recommendation: str = "WAIT"
    final_confidence: float = 0.0
    outcome: str | None = None
    outcome_return_pct: float | None = None
    outcome_measured_at: datetime | None = None


class StorageBackend(ABC):
    """Abstract storage backend for decision records.

    Defines the interface that any storage implementation must satisfy.
    Implementations can be in-memory, PostgreSQL, or any other store.
    """

    @abstractmethod
    def store(self, record: DecisionRecord) -> None:
        """Store a decision record.

        Args:
            record: The decision record to store.
        """

    @abstractmethod
    def get(self, decision_id: str) -> DecisionRecord | None:
        """Retrieve a decision record by ID.

        Args:
            decision_id: The unique decision identifier.

        Returns:
            The decision record, or None if not found.
        """

    @abstractmethod
    def query_by_event(
        self, event_type: str, token: str
    ) -> list[DecisionRecord]:
        """Query decisions by event type and token.

        Args:
            event_type: The event category to filter by.
            token: The token symbol to filter by.

        Returns:
            List of matching decision records.
        """

    @abstractmethod
    def query_by_range(
        self, start: datetime, end: datetime
    ) -> list[DecisionRecord]:
        """Query decisions within a time range.

        Args:
            start: Start of the time range (inclusive).
            end: End of the time range (inclusive).

        Returns:
            List of decision records within the range.
        """

    @abstractmethod
    def update_outcome(
        self, decision_id: str, outcome: str, outcome_measured_at: datetime,
        outcome_return_pct: float | None = None,
    ) -> bool:
        """Update the outcome for a decision record.

        Args:
            decision_id: The decision to update.
            outcome: The observed outcome.
            outcome_measured_at: When the outcome was measured.
            outcome_return_pct: The typed return percentage.

        Returns:
            True if the record was found and updated, False otherwise.
        """

    @abstractmethod
    def get_all(self) -> list[DecisionRecord]:
        """Get all stored decision records.

        Returns:
            List of all decision records.
        """


class InMemoryBackend(StorageBackend):
    """In-memory storage backend for decision records.

    Stores records in a list. Suitable for testing and development.
    Not suitable for production use with large volumes of data.
    """

    def __init__(self) -> None:
        """Initialize the in-memory backend."""
        self._records: list[DecisionRecord] = []
        self._index: dict[str, int] = {}

    def store(self, record: DecisionRecord) -> None:
        """Store a decision record in memory.

        If a record with the same decision_id already exists, it is
        replaced in-place to prevent index corruption.

        Args:
            record: The decision record to store.
        """
        existing_idx = self._index.get(record.decision_id)
        if existing_idx is not None:
            self._records[existing_idx] = record
        else:
            self._index[record.decision_id] = len(self._records)
            self._records.append(record)

    def get(self, decision_id: str) -> DecisionRecord | None:
        """Retrieve a decision record by ID.

        Args:
            decision_id: The unique decision identifier.

        Returns:
            The decision record, or None if not found.
        """
        idx = self._index.get(decision_id)
        if idx is None:
            return None
        return self._records[idx]

    def query_by_event(
        self, event_type: str, token: str
    ) -> list[DecisionRecord]:
        """Query decisions by event type and token.

        Args:
            event_type: The event category to filter by.
            token: The token symbol to filter by.

        Returns:
            List of matching decision records.
        """
        return [
            r
            for r in self._records
            if r.event.event_type.value == event_type
            and r.event.token_symbol == token
        ]

    def query_by_range(
        self, start: datetime, end: datetime
    ) -> list[DecisionRecord]:
        """Query decisions within a time range.

        Args:
            start: Start of the time range (inclusive).
            end: End of the time range (inclusive).

        Returns:
            List of decision records within the range.
        """
        return [
            r for r in self._records if start <= r.timestamp <= end
        ]

    def update_outcome(
        self, decision_id: str, outcome: str, outcome_measured_at: datetime,
        outcome_return_pct: float | None = None,
    ) -> bool:
        """Update the outcome for a decision record.

        Args:
            decision_id: The decision to update.
            outcome: The observed outcome.
            outcome_measured_at: When the outcome was measured.
            outcome_return_pct: The typed return percentage.

        Returns:
            True if the record was found and updated, False otherwise.
        """
        idx = self._index.get(decision_id)
        if idx is None:
            return False
        self._records[idx].outcome = outcome
        self._records[idx].outcome_return_pct = outcome_return_pct
        self._records[idx].outcome_measured_at = outcome_measured_at
        return True

    def get_all(self) -> list[DecisionRecord]:
        """Get all stored decision records.

        Returns:
            List of all decision records.
        """
        return list(self._records)


class AuditTrail:
    """Decision audit trail for tracking and replaying intelligence decisions.

    Provides methods to record decisions, query them, update outcomes,
    compute accuracy reports, and export for replay.

    Uses a pluggable StorageBackend for persistence. Defaults to
    InMemoryBackend if no backend is provided.

    All operations are deterministic - no LLM or AI calls.
    """

    def __init__(self, backend: StorageBackend | None = None) -> None:
        """Initialize the audit trail.

        Args:
            backend: Storage backend to use. Defaults to InMemoryBackend.
        """
        self._backend = backend if backend is not None else InMemoryBackend()
        logger.info("audit_trail_initialized", backend=type(self._backend).__name__)

    def record_decision(self, decision: DecisionRecord) -> str:
        """Record a decision in the audit trail.

        Args:
            decision: The complete decision record to store.

        Returns:
            The decision_id of the stored record.
        """
        self._backend.store(decision)
        logger.info(
            "decision_recorded",
            decision_id=decision.decision_id,
            event_type=decision.event.event_type.value,
            token=decision.event.token_symbol,
            recommendation=decision.final_recommendation,
            confidence=decision.final_confidence,
        )
        return decision.decision_id

    def get_decision(self, decision_id: str) -> DecisionRecord | None:
        """Retrieve a decision by its ID.

        Args:
            decision_id: The unique decision identifier.

        Returns:
            The decision record, or None if not found.
        """
        record = self._backend.get(decision_id)
        if record is None:
            logger.debug("decision_not_found", decision_id=decision_id)
        return record

    def get_decisions_for_event(
        self, event_type: str, token: str
    ) -> list[DecisionRecord]:
        """Get all decisions for a specific event type and token.

        Args:
            event_type: The event category (e.g., "listing").
            token: The token symbol (e.g., "BTC").

        Returns:
            List of matching decision records.
        """
        results = self._backend.query_by_event(event_type, token)
        logger.debug(
            "decisions_queried_by_event",
            event_type=event_type,
            token=token,
            count=len(results),
        )
        return results

    def get_decisions_in_range(
        self, start: datetime, end: datetime
    ) -> list[DecisionRecord]:
        """Get all decisions within a time range.

        Args:
            start: Start of the time range (inclusive).
            end: End of the time range (inclusive).

        Returns:
            List of decision records within the range.
        """
        results = self._backend.query_by_range(start, end)
        logger.debug(
            "decisions_queried_by_range",
            start=start.isoformat(),
            end=end.isoformat(),
            count=len(results),
        )
        return results

    def record_outcome(
        self, decision_id: str, outcome: str, return_pct: float
    ) -> None:
        """Record the actual outcome for a decision.

        Args:
            decision_id: The decision to update.
            outcome: The observed outcome description.
            return_pct: The actual return percentage observed.
        """
        outcome_str = f"{outcome} ({return_pct:+.2f}%)"
        now = datetime.now(UTC)
        updated = self._backend.update_outcome(
            decision_id, outcome_str, now, outcome_return_pct=return_pct
        )
        if updated:
            logger.info(
                "outcome_recorded",
                decision_id=decision_id,
                outcome=outcome_str,
                return_pct=return_pct,
            )
        else:
            logger.warning(
                "outcome_record_failed",
                decision_id=decision_id,
                reason="decision_not_found",
            )

    def get_accuracy_report(self) -> dict[str, Any]:
        """Compute accuracy report across all decisions with outcomes.

        Returns:
            Dictionary with:
            - total_decisions: Total number of decisions
            - decisions_with_outcome: Number with recorded outcomes
            - buy_count: Number of BUY recommendations
            - wait_count: Number of WAIT recommendations
            - avoid_count: Number of AVOID recommendations
            - win_rate: Percentage of BUY decisions with positive outcome
            - avg_confidence: Average confidence of all decisions
        """
        all_records = self._backend.get_all()
        total = len(all_records)

        if total == 0:
            return {
                "total_decisions": 0,
                "decisions_with_outcome": 0,
                "buy_count": 0,
                "wait_count": 0,
                "avoid_count": 0,
                "win_rate": 0.0,
                "avg_confidence": 0.0,
            }

        with_outcome = [r for r in all_records if r.outcome is not None]
        buy_records = [r for r in all_records if r.final_recommendation == "BUY"]
        wait_records = [r for r in all_records if r.final_recommendation == "WAIT"]
        avoid_records = [r for r in all_records if r.final_recommendation == "AVOID"]

        # Win rate: BUY decisions where outcome contains positive return
        buy_with_outcome = [r for r in buy_records if r.outcome is not None]
        wins = 0
        for record in buy_with_outcome:
            # Use typed return_pct field directly; fall back to string parse
            return_pct = record.outcome_return_pct
            if return_pct is None:
                return_pct = self._parse_return_from_outcome(record.outcome)
            if return_pct is not None and return_pct > 0:
                wins += 1

        win_rate = (wins / len(buy_with_outcome) * 100.0) if buy_with_outcome else 0.0
        avg_confidence = sum(r.final_confidence for r in all_records) / total

        report = {
            "total_decisions": total,
            "decisions_with_outcome": len(with_outcome),
            "buy_count": len(buy_records),
            "wait_count": len(wait_records),
            "avoid_count": len(avoid_records),
            "win_rate": win_rate,
            "avg_confidence": avg_confidence,
        }

        logger.info("accuracy_report_generated", **report)
        return report

    def export_for_replay(self, decision_id: str) -> dict[str, Any]:
        """Export a decision in a serializable format for replay.

        Converts the decision record into a dictionary that can be
        serialized to JSON and used to replay the decision pipeline.

        Args:
            decision_id: The decision to export.

        Returns:
            Serializable dictionary, or empty dict if not found.
        """
        record = self._backend.get(decision_id)
        if record is None:
            logger.warning(
                "export_failed",
                decision_id=decision_id,
                reason="decision_not_found",
            )
            return {}

        export = {
            "decision_id": record.decision_id,
            "timestamp": record.timestamp.isoformat(),
            "event": {
                "event_type": record.event.event_type.value,
                "token_symbol": record.event.token_symbol,
                "title": record.event.title,
                "description": record.event.description,
                "source": record.event.source,
                "confidence": str(record.event.confidence),
            },
            "input_features": {
                "event_id": record.input_features.event_id,
                "days_since_launch": record.input_features.days_since_launch,
                "market_cap_category": record.input_features.market_cap_category,
                "exchange_tier": record.input_features.exchange_tier,
                "btc_trend": record.input_features.btc_trend,
                "event_type": record.input_features.event_type,
                "sector": record.input_features.sector,
                "blockchain": record.input_features.blockchain,
            },
            "market_context": {
                "snapshot_time": record.market_context.snapshot_time.isoformat(),
                "btc_price": str(record.market_context.btc_price),
                "volatility": str(record.market_context.volatility),
            },
            "regime_at_decision": record.regime_at_decision.value,
            "similar_events": [
                {
                    "event_id": se.event_id,
                    "similarity_score": se.similarity_score,
                    "outcome": se.outcome,
                }
                for se in record.similar_events
            ],
            "impact_profile": self._serialize_impact_profile(
                record.impact_profile
            ),
            "correlation_results": [
                {
                    "factors": cr.factors,
                    "sample_size": cr.sample_size,
                    "avg_return": cr.avg_return,
                    "win_rate": cr.win_rate,
                    "baseline_avg_return": cr.baseline_avg_return,
                    "baseline_win_rate": cr.baseline_win_rate,
                    "lift": cr.lift,
                    "statistical_significance": cr.statistical_significance,
                    "confidence": cr.confidence,
                }
                for cr in record.correlation_results
            ],
            "confidence_assessment": self._serialize_confidence_assessment(
                record.confidence_assessment
            ),
            "explanation": self._serialize_explanation(record.explanation),
            "final_recommendation": record.final_recommendation,
            "final_confidence": record.final_confidence,
            "outcome": record.outcome,
            "outcome_return_pct": record.outcome_return_pct,
            "outcome_measured_at": (
                record.outcome_measured_at.isoformat()
                if record.outcome_measured_at
                else None
            ),
        }

        logger.debug("decision_exported", decision_id=decision_id)
        return export

    @staticmethod
    def _serialize_impact_profile(
        profile: EventImpactProfile | None,
    ) -> dict[str, Any] | None:
        """Serialize an EventImpactProfile to a dictionary.

        Args:
            profile: The impact profile to serialize.

        Returns:
            Serializable dictionary, or None if profile is None.
        """
        if profile is None:
            return None
        return {
            "event_type": profile.event_type.value
            if hasattr(profile.event_type, "value")
            else str(profile.event_type),
            "sample_size": profile.sample_size,
            "avg_return_1h": profile.avg_return_1h,
            "avg_return_4h": profile.avg_return_4h,
            "avg_return_24h": profile.avg_return_24h,
            "avg_return_7d": profile.avg_return_7d,
            "median_return_24h": profile.median_return_24h,
            "std_dev_24h": profile.std_dev_24h,
            "win_rate_24h": profile.win_rate_24h,
            "max_impact": profile.max_impact,
            "min_impact": profile.min_impact,
            "confidence": profile.confidence,
            "impact_by_tier": profile.impact_by_tier,
            "impact_by_regime": profile.impact_by_regime,
        }

    @staticmethod
    def _serialize_confidence_assessment(
        assessment: ConfidenceAssessment | None,
    ) -> dict[str, Any] | None:
        """Serialize a ConfidenceAssessment to a dictionary.

        Args:
            assessment: The confidence assessment to serialize.

        Returns:
            Serializable dictionary, or None if assessment is None.
        """
        if assessment is None:
            return None
        return {
            "confidence": assessment.confidence,
            "evidence": assessment.evidence,
            "freshness": assessment.freshness,
            "source_quality": assessment.source_quality,
            "uncertainty": assessment.uncertainty,
        }

    @staticmethod
    def _serialize_explanation(
        explanation: Explanation | None,
    ) -> dict[str, Any] | None:
        """Serialize an Explanation to a dictionary.

        Args:
            explanation: The explanation to serialize.

        Returns:
            Serializable dictionary, or None if explanation is None.
        """
        if explanation is None:
            return None
        return {
            "conclusion": explanation.conclusion,
            "confidence": explanation.confidence,
            "supporting_evidence": [
                {
                    "factor": e.factor,
                    "value": e.value,
                    "weight": e.weight,
                    "direction": e.direction,
                    "source": e.source,
                }
                for e in explanation.supporting_evidence
            ],
            "counter_evidence": [
                {
                    "factor": e.factor,
                    "value": e.value,
                    "weight": e.weight,
                    "direction": e.direction,
                    "source": e.source,
                }
                for e in explanation.counter_evidence
            ],
            "risk_factors": explanation.risk_factors,
            "assumptions": explanation.assumptions,
            "data_quality": explanation.data_quality,
            "sample_size": explanation.sample_size,
            "similar_events_summary": explanation.similar_events_summary,
        }

    @staticmethod
    def _parse_return_from_outcome(outcome: str | None) -> float | None:
        """Parse the return percentage from an outcome string.

        Expected format: "description (+X.XX%)" or "description (-X.XX%)"

        Args:
            outcome: The outcome string to parse.

        Returns:
            The return percentage, or None if parsing fails.
        """
        if outcome is None:
            return None
        try:
            # Find the last parenthesized value
            start = outcome.rfind("(")
            end = outcome.rfind(")")
            if start == -1 or end == -1:
                return None
            pct_str = outcome[start + 1 : end].replace("%", "").strip()
            return float(pct_str)
        except (ValueError, IndexError):
            return None

    @staticmethod
    def generate_decision_id() -> str:
        """Generate a unique decision ID.

        Returns:
            A UUID string for use as a decision_id.
        """
        return str(uuid.uuid4())
