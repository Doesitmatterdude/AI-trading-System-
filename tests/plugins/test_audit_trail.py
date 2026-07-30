"""Unit tests for the Decision Audit Trail.

Tests cover:
- Recording and retrieving decisions
- Querying decisions by event type and token
- Querying decisions by time range
- Recording outcomes
- Accuracy report generation
- Export for replay
- Edge cases (no decisions, not found, empty range)
- Full integration flow (event -> engines -> explanation -> audit)
- No LLM calls verification (AST scan)

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from hermes.plugins.research_engine.audit import (
    AuditTrail,
    DecisionRecord,
    InMemoryBackend,
    StorageBackend,
)
from hermes.plugins.research_engine.confidence import ConfidenceAssessment
from hermes.plugins.research_engine.correlation import CorrelationResult
from hermes.plugins.research_engine.explainability import (
    Evidence,
    Explanation,
    ExplanationBuilder,
)
from hermes.plugins.research_engine.impact import EventImpactProfile
from hermes.plugins.research_engine.models import (
    EventCategory,
    FeatureVector,
    MarketContext,
    ResearchEvent,
)
from hermes.plugins.research_engine.regime import MarketRegime, RegimeClassification
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
)


def _make_event(
    event_type: EventCategory = EventCategory.LISTING,
    token: str = "XYZ",
    title: str = "Test event",
) -> ResearchEvent:
    """Create a test ResearchEvent."""
    return ResearchEvent(
        event_type=event_type,
        token_symbol=token,
        title=title,
        source="test_source",
        confidence=Decimal("0.8"),
    )


def _make_features(event_id: str = "feat_1") -> FeatureVector:
    """Create a test FeatureVector."""
    return FeatureVector(
        event_id=event_id,
        days_since_launch=100,
        market_cap_category="mid_cap",
        exchange_tier=1,
        btc_trend="up",
        event_type="listing",
        sector="defi",
        blockchain="ethereum",
    )


def _make_market_context() -> MarketContext:
    """Create a test MarketContext."""
    return MarketContext(
        snapshot_time=datetime.now(UTC),
        btc_price=Decimal("45000"),
        volatility=Decimal("0.05"),
    )


def _make_decision(
    decision_id: str = "test-decision-001",
    event_type: EventCategory = EventCategory.LISTING,
    token: str = "XYZ",
    recommendation: str = "BUY",
    confidence: float = 0.8,
    timestamp: datetime | None = None,
) -> DecisionRecord:
    """Create a test DecisionRecord."""
    return DecisionRecord(
        decision_id=decision_id,
        timestamp=timestamp or datetime.now(UTC),
        event=_make_event(event_type=event_type, token=token),
        input_features=_make_features(),
        market_context=_make_market_context(),
        regime_at_decision=MarketRegime.BULL,
        similar_events=[
            SimilarEvent(event_id="hist_1", similarity_score=0.9, outcome="pump"),
        ],
        impact_profile=EventImpactProfile(
            event_type=event_type,
            sample_size=50,
            avg_return_1h=2.0,
            avg_return_4h=3.0,
            avg_return_24h=5.0,
            avg_return_7d=3.0,
            median_return_24h=4.0,
            std_dev_24h=7.0,
            win_rate_24h=70.0,
            max_impact=20.0,
            min_impact=-8.0,
            confidence=0.85,
        ),
        correlation_results=[
            CorrelationResult(
                factors={"event_type": "listing", "market_regime": "bull"},
                sample_size=30,
                avg_return=7.0,
                win_rate=72.0,
                baseline_avg_return=4.0,
                baseline_win_rate=60.0,
                lift=75.0,
                statistical_significance=True,
                confidence=0.75,
            ),
        ],
        confidence_assessment=ConfidenceAssessment(
            confidence=0.82,
            evidence=["freshness=0.95"],
            freshness=0.95,
            source_quality=0.9,
            uncertainty=0.18,
        ),
        explanation=Explanation(
            conclusion="Strong buy signal",
            confidence=0.82,
            supporting_evidence=[
                Evidence(
                    factor="win_rate",
                    value="70%",
                    weight=0.7,
                    direction="supporting",
                    source="impact_engine",
                ),
            ],
            data_quality=0.85,
            sample_size=50,
        ),
        final_recommendation=recommendation,
        final_confidence=confidence,
    )


class TestDecisionRecordDataclass:
    """Test DecisionRecord dataclass creation."""

    def test_creation_with_defaults(self) -> None:
        """DecisionRecord should create with list defaults."""
        record = DecisionRecord(
            decision_id="test-001",
            timestamp=datetime.now(UTC),
            event=_make_event(),
            input_features=_make_features(),
            market_context=_make_market_context(),
            regime_at_decision=MarketRegime.BULL,
        )
        assert record.decision_id == "test-001"
        assert record.similar_events == []
        assert record.correlation_results == []
        assert record.outcome is None
        assert record.outcome_measured_at is None
        assert record.final_recommendation == "WAIT"
        assert record.final_confidence == 0.0

    def test_full_record(self) -> None:
        """DecisionRecord should store all fields."""
        record = _make_decision()
        assert record.decision_id == "test-decision-001"
        assert record.final_recommendation == "BUY"
        assert record.final_confidence == 0.8
        assert len(record.similar_events) == 1
        assert record.impact_profile is not None


class TestInMemoryBackend:
    """Test InMemoryBackend storage operations."""

    def test_store_and_get(self) -> None:
        """Should store and retrieve a record."""
        backend = InMemoryBackend()
        record = _make_decision()
        backend.store(record)
        retrieved = backend.get("test-decision-001")
        assert retrieved is not None
        assert retrieved.decision_id == "test-decision-001"

    def test_get_not_found(self) -> None:
        """Should return None for non-existent ID."""
        backend = InMemoryBackend()
        assert backend.get("nonexistent") is None

    def test_query_by_event(self) -> None:
        """Should find records by event type and token."""
        backend = InMemoryBackend()
        backend.store(_make_decision(decision_id="d1", token="BTC"))
        backend.store(_make_decision(decision_id="d2", token="ETH"))
        backend.store(_make_decision(decision_id="d3", token="BTC"))
        results = backend.query_by_event("listing", "BTC")
        assert len(results) == 2

    def test_query_by_range(self) -> None:
        """Should find records within time range."""
        backend = InMemoryBackend()
        now = datetime.now(UTC)
        backend.store(_make_decision(
            decision_id="d1", timestamp=now - timedelta(hours=2)
        ))
        backend.store(_make_decision(
            decision_id="d2", timestamp=now - timedelta(hours=1)
        ))
        backend.store(_make_decision(
            decision_id="d3", timestamp=now + timedelta(hours=1)
        ))
        results = backend.query_by_range(
            now - timedelta(hours=3), now
        )
        assert len(results) == 2

    def test_update_outcome(self) -> None:
        """Should update outcome for existing record."""
        backend = InMemoryBackend()
        backend.store(_make_decision(decision_id="d1"))
        now = datetime.now(UTC)
        updated = backend.update_outcome("d1", "pump (+5.00%)", now)
        assert updated is True
        record = backend.get("d1")
        assert record is not None
        assert record.outcome == "pump (+5.00%)"
        assert record.outcome_measured_at == now

    def test_update_outcome_not_found(self) -> None:
        """Should return False for non-existent record."""
        backend = InMemoryBackend()
        now = datetime.now(UTC)
        updated = backend.update_outcome("nonexistent", "pump", now)
        assert updated is False

    def test_get_all(self) -> None:
        """Should return all stored records."""
        backend = InMemoryBackend()
        backend.store(_make_decision(decision_id="d1"))
        backend.store(_make_decision(decision_id="d2"))
        all_records = backend.get_all()
        assert len(all_records) == 2


class TestAuditTrailRecordDecision:
    """Test AuditTrail.record_decision."""

    def test_record_returns_id(self) -> None:
        """Should return the decision_id."""
        trail = AuditTrail()
        record = _make_decision(decision_id="my-id")
        result_id = trail.record_decision(record)
        assert result_id == "my-id"

    def test_record_and_retrieve(self) -> None:
        """Should store and allow retrieval."""
        trail = AuditTrail()
        record = _make_decision()
        trail.record_decision(record)
        retrieved = trail.get_decision("test-decision-001")
        assert retrieved is not None
        assert retrieved.final_recommendation == "BUY"


class TestAuditTrailGetDecision:
    """Test AuditTrail.get_decision."""

    def test_get_existing(self) -> None:
        """Should retrieve existing decision."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        assert trail.get_decision("d1") is not None

    def test_get_not_found(self) -> None:
        """Should return None for non-existent decision."""
        trail = AuditTrail()
        assert trail.get_decision("nonexistent") is None


class TestAuditTrailGetDecisionsForEvent:
    """Test AuditTrail.get_decisions_for_event."""

    def test_find_by_event_and_token(self) -> None:
        """Should find decisions by event type and token."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1", token="BTC"))
        trail.record_decision(_make_decision(decision_id="d2", token="ETH"))
        trail.record_decision(_make_decision(
            decision_id="d3", token="BTC",
            event_type=EventCategory.DELISTING,
        ))
        results = trail.get_decisions_for_event("listing", "BTC")
        assert len(results) == 1

    def test_no_matches(self) -> None:
        """Should return empty list when no matches."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1", token="BTC"))
        results = trail.get_decisions_for_event("listing", "SOL")
        assert results == []


class TestAuditTrailGetDecisionsInRange:
    """Test AuditTrail.get_decisions_in_range."""

    def test_range_query(self) -> None:
        """Should find decisions within time range."""
        trail = AuditTrail()
        now = datetime.now(UTC)
        trail.record_decision(_make_decision(
            decision_id="d1", timestamp=now - timedelta(days=2)
        ))
        trail.record_decision(_make_decision(
            decision_id="d2", timestamp=now - timedelta(hours=5)
        ))
        trail.record_decision(_make_decision(
            decision_id="d3", timestamp=now + timedelta(days=1)
        ))
        results = trail.get_decisions_in_range(
            now - timedelta(days=1), now
        )
        assert len(results) == 1
        assert results[0].decision_id == "d2"

    def test_empty_range(self) -> None:
        """Should return empty list for empty range."""
        trail = AuditTrail()
        now = datetime.now(UTC)
        trail.record_decision(_make_decision(
            decision_id="d1", timestamp=now
        ))
        results = trail.get_decisions_in_range(
            now + timedelta(days=1), now + timedelta(days=2)
        )
        assert results == []


class TestAuditTrailRecordOutcome:
    """Test AuditTrail.record_outcome."""

    def test_record_positive_outcome(self) -> None:
        """Should record positive outcome."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        trail.record_outcome("d1", "pump", 8.5)
        record = trail.get_decision("d1")
        assert record is not None
        assert record.outcome is not None
        assert "+8.50%" in record.outcome
        assert record.outcome_measured_at is not None

    def test_record_negative_outcome(self) -> None:
        """Should record negative outcome."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        trail.record_outcome("d1", "dump", -5.0)
        record = trail.get_decision("d1")
        assert record is not None
        assert "-5.00%" in record.outcome

    def test_record_outcome_not_found(self) -> None:
        """Should handle non-existent decision gracefully."""
        trail = AuditTrail()
        # Should not raise
        trail.record_outcome("nonexistent", "pump", 5.0)


class TestAuditTrailAccuracyReport:
    """Test AuditTrail.get_accuracy_report."""

    def test_empty_report(self) -> None:
        """Should return zeros for empty trail."""
        trail = AuditTrail()
        report = trail.get_accuracy_report()
        assert report["total_decisions"] == 0
        assert report["win_rate"] == 0.0

    def test_report_with_decisions(self) -> None:
        """Should compute correct counts."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(
            decision_id="d1", recommendation="BUY", confidence=0.8
        ))
        trail.record_decision(_make_decision(
            decision_id="d2", recommendation="WAIT", confidence=0.5
        ))
        trail.record_decision(_make_decision(
            decision_id="d3", recommendation="AVOID", confidence=0.3
        ))
        report = trail.get_accuracy_report()
        assert report["total_decisions"] == 3
        assert report["buy_count"] == 1
        assert report["wait_count"] == 1
        assert report["avoid_count"] == 1
        assert report["avg_confidence"] == pytest.approx((0.8 + 0.5 + 0.3) / 3.0)

    def test_win_rate_computation(self) -> None:
        """Should compute win rate from BUY decisions with outcomes."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(
            decision_id="d1", recommendation="BUY"
        ))
        trail.record_decision(_make_decision(
            decision_id="d2", recommendation="BUY"
        ))
        trail.record_decision(_make_decision(
            decision_id="d3", recommendation="BUY"
        ))
        trail.record_outcome("d1", "pump", 10.0)  # win
        trail.record_outcome("d2", "dump", -5.0)  # loss
        trail.record_outcome("d3", "pump", 3.0)   # win
        report = trail.get_accuracy_report()
        assert report["win_rate"] == pytest.approx(66.666, rel=0.01)

    def test_win_rate_no_buy_decisions(self) -> None:
        """Win rate should be 0.0 with no BUY decisions."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(
            decision_id="d1", recommendation="WAIT"
        ))
        report = trail.get_accuracy_report()
        assert report["win_rate"] == 0.0


class TestAuditTrailExportForReplay:
    """Test AuditTrail.export_for_replay."""

    def test_export_existing(self) -> None:
        """Should export decision as serializable dict."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        export = trail.export_for_replay("d1")
        assert export["decision_id"] == "d1"
        assert export["final_recommendation"] == "BUY"
        assert export["regime_at_decision"] == "bull"
        assert "event" in export
        assert "input_features" in export
        assert "similar_events" in export
        assert len(export["similar_events"]) == 1

    def test_export_not_found(self) -> None:
        """Should return empty dict for non-existent decision."""
        trail = AuditTrail()
        export = trail.export_for_replay("nonexistent")
        assert export == {}

    def test_export_event_fields(self) -> None:
        """Should include event details in export."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1", token="BTC"))
        export = trail.export_for_replay("d1")
        assert export["event"]["token_symbol"] == "BTC"
        assert export["event"]["event_type"] == "listing"


class TestAuditTrailGenerateDecisionId:
    """Test AuditTrail.generate_decision_id."""

    def test_generates_uuid(self) -> None:
        """Should generate a valid UUID string."""
        id1 = AuditTrail.generate_decision_id()
        id2 = AuditTrail.generate_decision_id()
        assert isinstance(id1, str)
        assert len(id1) == 36  # UUID format: 8-4-4-4-12
        assert id1 != id2


class TestAuditTrailCustomBackend:
    """Test AuditTrail with custom storage backend."""

    def test_uses_provided_backend(self) -> None:
        """Should use the provided storage backend."""
        backend = InMemoryBackend()
        trail = AuditTrail(backend=backend)
        trail.record_decision(_make_decision(decision_id="d1"))
        # Verify via direct backend access
        assert backend.get("d1") is not None

    def test_storage_backend_is_abc(self) -> None:
        """StorageBackend should be an abstract base class."""
        import inspect
        assert inspect.isabstract(StorageBackend)


class TestIntegrationFlow:
    """Integration test: full flow from event to audit record."""

    def test_full_pipeline(self) -> None:
        """Full flow: event -> explanation -> audit record."""
        # 1. Create event and context
        event = _make_event(token="SOL", title="SOL listing on Binance")
        features = _make_features("sol_listing_1")
        market_ctx = _make_market_context()

        # 2. Build explanation
        builder = ExplanationBuilder()
        similar_events = [
            SimilarEvent(event_id="hist_sol_1", similarity_score=0.92, outcome="pump"),
            SimilarEvent(event_id="hist_sol_2", similarity_score=0.85, outcome="pump"),
            SimilarEvent(event_id="hist_sol_3", similarity_score=0.78, outcome="neutral"),
        ]
        distribution = ProbabilityDistribution(
            pump_pct=66.7, dump_pct=0.0, neutral_pct=33.3,
            average_return=6.67, sample_size=3,
        )
        explanation = builder.build_composite_explanation(
            similar_events=similar_events,
            probability_distribution=distribution,
            regime_classification=RegimeClassification(
                regime=MarketRegime.BULL,
                confidence=0.8,
                evidence=["BTC up 12%"],
            ),
        )

        # 3. Record decision
        trail = AuditTrail()
        decision_id = AuditTrail.generate_decision_id()
        record = DecisionRecord(
            decision_id=decision_id,
            timestamp=datetime.now(UTC),
            event=event,
            input_features=features,
            market_context=market_ctx,
            regime_at_decision=MarketRegime.BULL,
            similar_events=similar_events,
            explanation=explanation,
            final_recommendation="BUY",
            final_confidence=0.78,
        )
        returned_id = trail.record_decision(record)
        assert returned_id == decision_id

        # 4. Retrieve and verify
        retrieved = trail.get_decision(decision_id)
        assert retrieved is not None
        assert retrieved.final_recommendation == "BUY"
        assert retrieved.explanation is not None
        assert len(retrieved.explanation.supporting_evidence) > 0

        # 5. Query by event
        results = trail.get_decisions_for_event("listing", "SOL")
        assert len(results) == 1

        # 6. Record outcome
        trail.record_outcome(decision_id, "pump", 12.5)
        updated = trail.get_decision(decision_id)
        assert updated is not None
        assert updated.outcome is not None
        assert "+12.50%" in updated.outcome

        # 7. Accuracy report
        report = trail.get_accuracy_report()
        assert report["total_decisions"] == 1
        assert report["buy_count"] == 1
        assert report["win_rate"] == 100.0

        # 8. Export for replay
        export = trail.export_for_replay(decision_id)
        assert export["event"]["token_symbol"] == "SOL"
        assert export["final_recommendation"] == "BUY"


class TestInMemoryBackendDuplicateHandling:
    """Test InMemoryBackend handles duplicate decision_id correctly."""

    def test_duplicate_id_replaces_in_place(self) -> None:
        """Storing a duplicate ID should replace the existing record."""
        backend = InMemoryBackend()
        record1 = _make_decision(decision_id="dup-1", recommendation="WAIT")
        record2 = _make_decision(decision_id="dup-1", recommendation="BUY")
        backend.store(record1)
        backend.store(record2)
        # get returns the latest
        retrieved = backend.get("dup-1")
        assert retrieved is not None
        assert retrieved.final_recommendation == "BUY"
        # get_all should contain only one entry with this id
        all_records = backend.get_all()
        ids = [r.decision_id for r in all_records]
        assert ids.count("dup-1") == 1

    def test_duplicate_does_not_grow_list(self) -> None:
        """Replacing should not append a second entry."""
        backend = InMemoryBackend()
        backend.store(_make_decision(decision_id="x"))
        backend.store(_make_decision(decision_id="y"))
        backend.store(_make_decision(decision_id="x"))  # replace
        assert len(backend.get_all()) == 2


class TestOutcomeReturnPctField:
    """Test that outcome_return_pct is stored as a typed float."""

    def test_outcome_return_pct_default_none(self) -> None:
        """DecisionRecord should default outcome_return_pct to None."""
        record = _make_decision()
        assert record.outcome_return_pct is None

    def test_record_outcome_stores_typed_return(self) -> None:
        """record_outcome should set outcome_return_pct on the record."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        trail.record_outcome("d1", "pump", 12.5)
        record = trail.get_decision("d1")
        assert record is not None
        assert record.outcome_return_pct == pytest.approx(12.5)

    def test_accuracy_report_uses_typed_field(self) -> None:
        """Win rate should work with typed field, not string parsing."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(
            decision_id="d1", recommendation="BUY"
        ))
        trail.record_outcome("d1", "pump", 5.0)
        report = trail.get_accuracy_report()
        assert report["win_rate"] == 100.0


class TestExportForReplayCompleteness:
    """Test that export_for_replay includes all decision context."""

    def test_export_includes_market_context(self) -> None:
        """Export should include market_context."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        export = trail.export_for_replay("d1")
        assert "market_context" in export
        assert "btc_price" in export["market_context"]
        assert "volatility" in export["market_context"]

    def test_export_includes_impact_profile(self) -> None:
        """Export should include impact_profile."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        export = trail.export_for_replay("d1")
        assert "impact_profile" in export
        assert export["impact_profile"] is not None
        assert export["impact_profile"]["sample_size"] == 50

    def test_export_includes_correlation_results(self) -> None:
        """Export should include correlation_results."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        export = trail.export_for_replay("d1")
        assert "correlation_results" in export
        assert len(export["correlation_results"]) == 1
        assert export["correlation_results"][0]["confidence"] == 0.75

    def test_export_includes_confidence_assessment(self) -> None:
        """Export should include confidence_assessment."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        export = trail.export_for_replay("d1")
        assert "confidence_assessment" in export
        assert export["confidence_assessment"] is not None
        assert export["confidence_assessment"]["confidence"] == 0.82

    def test_export_includes_explanation(self) -> None:
        """Export should include the structured explanation."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        export = trail.export_for_replay("d1")
        assert "explanation" in export
        assert export["explanation"] is not None
        assert export["explanation"]["conclusion"] == "Strong buy signal"
        assert len(export["explanation"]["supporting_evidence"]) == 1

    def test_export_includes_outcome_return_pct(self) -> None:
        """Export should include outcome_return_pct."""
        trail = AuditTrail()
        trail.record_decision(_make_decision(decision_id="d1"))
        trail.record_outcome("d1", "pump", 7.5)
        export = trail.export_for_replay("d1")
        assert export["outcome_return_pct"] == pytest.approx(7.5)


class TestNoLLMCalls:
    """Verify no LLM/AI imports or calls exist in audit module."""

    def test_no_llm_imports_in_audit(self) -> None:
        """AST scan to verify no LLM-related imports."""
        source_path = Path("src/hermes/plugins/research_engine/audit.py")
        source = source_path.read_text()
        tree = ast.parse(source)

        forbidden_modules = {
            "openai", "anthropic", "langchain", "transformers",
            "torch", "tensorflow", "keras", "huggingface",
            "llm", "gpt", "chatgpt", "claude",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module_name = alias.name.lower()
                    assert not any(
                        forbidden in module_name
                        for forbidden in forbidden_modules
                    ), f"Forbidden import found: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    module_name = node.module.lower()
                    assert not any(
                        forbidden in module_name
                        for forbidden in forbidden_modules
                    ), f"Forbidden import found: {node.module}"
