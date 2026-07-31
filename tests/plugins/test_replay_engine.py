"""Unit tests for the Replay Engine.

Tests cover:
- Run replay with 20+ synthetic events
- Look-ahead bias prevention (prior_events only before current)
- All-pump scenario (high win rate)
- All-dump scenario (low win rate or AVOID decisions)
- Mixed outcomes
- Empty replay (no events)
- Single event replay
- Regime breakdown accuracy
- Baseline comparison (buy-and-hold vs Hermes)
- _make_decision logic
- _compute_max_drawdown edge cases
- _filter_events with date range, event type, and exchange filters
- No LLM calls verification (AST scan)

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from hermes.plugins.research_engine.audit import AuditTrail, DecisionRecord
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
from hermes.plugins.research_engine.regime import (
    MarketRegime,
    MarketRegimeEngine,
    RegimeClassification,
)
from hermes.plugins.research_engine.replay import (
    HistoricalReplayEvent,
    ReplayConfig,
    ReplayEngine,
    ReplayResult,
)
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
    SimilarityEngine,
)

# ---------------------------------------------------------------------------
# Helper factories
# ---------------------------------------------------------------------------

BASE_DATE = datetime(2024, 1, 15, tzinfo=UTC)


def _make_event(
    event_type: EventCategory = EventCategory.LISTING,
    token: str = "XYZ",
    title: str = "Test event",
    source: str = "binance",
    confidence: Decimal = Decimal("0.8"),
    event_date: datetime | None = None,
) -> ResearchEvent:
    """Create a test ResearchEvent."""
    return ResearchEvent(
        event_type=event_type,
        token_symbol=token,
        title=title,
        source=source,
        confidence=confidence,
        event_date=event_date or BASE_DATE,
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


def _make_replay_config(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    event_types: list[EventCategory] | None = None,
    exchanges: list[str] | None = None,
    min_confidence: float = 0.0,
    decision_threshold: float = 0.6,
) -> ReplayConfig:
    """Create a test ReplayConfig."""
    return ReplayConfig(
        start_date=start_date or BASE_DATE - timedelta(days=30),
        end_date=end_date or BASE_DATE + timedelta(days=30),
        event_types=event_types or [],
        exchanges=exchanges or [],
        min_confidence=min_confidence,
        decision_threshold=decision_threshold,
    )


def _make_historical_event(
    idx: int,
    outcome: str = "pump",
    return_pct: float = 5.0,
    event_type: EventCategory = EventCategory.LISTING,
    source: str = "binance",
    event_date: datetime | None = None,
    confidence: Decimal = Decimal("0.8"),
) -> HistoricalReplayEvent:
    """Create a test HistoricalReplayEvent."""
    date = event_date or (BASE_DATE + timedelta(hours=idx))
    return HistoricalReplayEvent(
        event=_make_event(
            event_type=event_type,
            token=f"TOKEN{idx}",
            title=f"Event {idx}",
            source=source,
            confidence=confidence,
            event_date=date,
        ),
        market_context=_make_market_context(),
        feature_vector=_make_features(event_id=f"feat_{idx}"),
        actual_outcome=outcome,
        actual_return_pct=return_pct,
        outcome_timeframe="24h",
    )


def _generate_events(
    count: int,
    outcomes: list[str] | None = None,
    returns: list[float] | None = None,
) -> list[HistoricalReplayEvent]:
    """Generate a batch of historical events."""
    events = []
    for i in range(count):
        outcome = (outcomes or ["pump"])[i % len(outcomes or ["pump"])]
        ret = (returns or [5.0])[i % len(returns or [5.0])]
        events.append(_make_historical_event(idx=i, outcome=outcome, return_pct=ret))
    return events


# ---------------------------------------------------------------------------
# Mock engine factory
# ---------------------------------------------------------------------------


def _build_replay_engine(
    pump_pct: float = 70.0,
    dump_pct: float = 10.0,
    neutral_pct: float = 20.0,
    confidence: float = 0.75,
    regime: MarketRegime = MarketRegime.BULL,
) -> ReplayEngine:
    """Build a ReplayEngine with mocked sub-engines."""
    # Similarity engine mock
    similarity_engine = MagicMock(spec=SimilarityEngine)
    similarity_engine.find_similar = MagicMock(
        return_value=[
            SimilarEvent(event_id="hist_1", similarity_score=0.9, outcome="pump"),
            SimilarEvent(event_id="hist_2", similarity_score=0.85, outcome="pump"),
        ]
    )
    similarity_engine.compute_probability_distribution = MagicMock(
        return_value=ProbabilityDistribution(
            pump_pct=pump_pct,
            dump_pct=dump_pct,
            neutral_pct=neutral_pct,
            average_return=5.0,
            sample_size=10,
        )
    )

    # Regime engine mock
    regime_engine = MagicMock(spec=MarketRegimeEngine)
    regime_engine.classify = MagicMock(
        return_value=RegimeClassification(
            regime=regime,
            confidence=0.8,
            evidence=["BTC up 10%"],
        )
    )

    # Confidence engine mock
    confidence_engine = MagicMock()
    confidence_engine.compute_confidence = MagicMock(
        return_value=ConfidenceAssessment(
            confidence=confidence,
            evidence=["freshness=0.9"],
            freshness=0.9,
            source_quality=0.85,
            uncertainty=1.0 - confidence,
        )
    )

    # Impact engine mock
    impact_engine = MagicMock()
    impact_engine.compute_profiles = MagicMock(
        return_value=[
            EventImpactProfile(
                event_type=EventCategory.LISTING,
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
            )
        ]
    )

    # Correlation engine mock
    correlation_engine = MagicMock()
    correlation_engine.compute_correlation = MagicMock(
        return_value=CorrelationResult(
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
    )

    # Explainability builder mock
    explainability_builder = MagicMock(spec=ExplanationBuilder)
    explainability_builder.build_composite_explanation = MagicMock(
        return_value=Explanation(
            conclusion="Strong signal",
            confidence=0.8,
            supporting_evidence=[
                Evidence(
                    factor="win_rate",
                    value="70%",
                    weight=0.7,
                    direction="supporting",
                    source="impact_engine",
                )
            ],
            data_quality=0.85,
            sample_size=50,
        )
    )

    # Audit trail
    audit_trail = AuditTrail()

    # Metrics registry mock
    metrics_registry = MagicMock()

    return ReplayEngine(
        similarity_engine=similarity_engine,
        regime_engine=regime_engine,
        confidence_engine=confidence_engine,
        impact_engine=impact_engine,
        correlation_engine=correlation_engine,
        explainability_builder=explainability_builder,
        audit_trail=audit_trail,
        metrics_registry=metrics_registry,
    )


# ---------------------------------------------------------------------------
# Tests: Look-Ahead Bias Prevention
# ---------------------------------------------------------------------------


class TestLookAheadBiasPrevention:
    """Verify that replay only uses prior events for similarity search."""

    def test_prior_events_exclude_future(self) -> None:
        """Events after current event must NOT appear in prior_events."""
        engine = _build_replay_engine()
        events = _generate_events(10)
        config = _make_replay_config()

        asyncio.run(engine.run_replay(config, events))

        # After processing, check similarity engine calls
        sim_engine = engine._similarity_engine
        calls = sim_engine.find_similar.call_args_list

        # The first event processed should have empty historical (no prior events)
        # Actually, the mock is called with keyword args
        if calls[0].kwargs:
            first_historical = calls[0].kwargs.get("historical", [])
        else:
            first_historical = calls[0][0][1]
        assert len(first_historical) == 0

        # Second event should have exactly 1 prior vector
        if calls[1].kwargs:
            second_historical = calls[1].kwargs.get("historical", [])
        else:
            second_historical = calls[1][0][1]
        assert len(second_historical) == 1

    def test_fifth_event_has_four_prior(self) -> None:
        """Fifth event should receive exactly 4 prior feature vectors."""
        engine = _build_replay_engine()
        events = _generate_events(10)
        config = _make_replay_config()

        asyncio.run(engine.run_replay(config, events))

        sim_engine = engine._similarity_engine
        calls = sim_engine.find_similar.call_args_list

        # 5th call (index 4) should have 4 historical vectors
        if calls[4].kwargs:
            historical = calls[4].kwargs.get("historical", [])
        else:
            historical = calls[4][0][1]
        assert len(historical) == 4


# ---------------------------------------------------------------------------
# Tests: All-Pump Scenario
# ---------------------------------------------------------------------------


class TestAllPumpScenario:
    """Replay with all events being pumps should yield high win rate."""

    def test_all_pumps_high_win_rate(self) -> None:
        """All pump outcomes with favorable signals should give 100% win rate."""
        # Configure mock to return high pump probability and high confidence
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = _generate_events(
            count=20,
            outcomes=["pump"] * 20,
            returns=[
                5.0,
                8.0,
                3.0,
                12.0,
                7.0,
                4.0,
                6.0,
                9.0,
                2.0,
                11.0,
                5.5,
                7.5,
                4.5,
                10.0,
                6.5,
                3.5,
                8.5,
                1.5,
                13.0,
                9.5,
            ],
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        # All events are pumps and engine returns BUY (pump > dump, conf > threshold)
        # So all BUY decisions should have positive returns = 100% win rate
        assert result.accuracy_metrics["win_rate"] == 100.0
        assert result.events_processed == 20

    def test_all_pumps_positive_avg_return(self) -> None:
        """Average return should be positive with all pump outcomes."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = _generate_events(
            count=20,
            outcomes=["pump"] * 20,
            returns=[5.0] * 20,
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        assert result.accuracy_metrics["avg_return"] > 0.0
        assert result.accuracy_metrics["profit_factor"] > 0.0


# ---------------------------------------------------------------------------
# Tests: All-Dump Scenario
# ---------------------------------------------------------------------------


class TestAllDumpScenario:
    """Replay with all dump outcomes should yield AVOID decisions or low win rate."""

    def test_all_dumps_avoid_decisions(self) -> None:
        """High dump probability should produce AVOID decisions."""
        # Configure mock: dump > 50% triggers AVOID
        engine = _build_replay_engine(pump_pct=20.0, dump_pct=60.0, confidence=0.75)
        events = _generate_events(
            count=20,
            outcomes=["dump"] * 20,
            returns=[
                -5.0,
                -8.0,
                -3.0,
                -12.0,
                -7.0,
                -4.0,
                -6.0,
                -9.0,
                -2.0,
                -11.0,
                -5.5,
                -7.5,
                -4.5,
                -10.0,
                -6.5,
                -3.5,
                -8.5,
                -1.5,
                -13.0,
                -9.5,
            ],
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        # With dump_pct > 50, all decisions should be AVOID
        buy_count = sum(1 for d in result.decisions_made if d.final_recommendation == "BUY")
        assert buy_count == 0
        # Win rate should be 0 (no BUY decisions)
        assert result.accuracy_metrics["win_rate"] == 0.0

    def test_all_dumps_low_win_rate_when_buying(self) -> None:
        """If engine still buys during dumps, win rate should be 0%."""
        # Configure: pump > dump but low, confidence > threshold, so BUY triggered
        engine = _build_replay_engine(pump_pct=40.0, dump_pct=30.0, confidence=0.75)
        events = _generate_events(
            count=20,
            outcomes=["dump"] * 20,
            returns=[-5.0] * 20,
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        # BUY decisions on dump events => 0% win rate
        assert result.accuracy_metrics["win_rate"] == 0.0


# ---------------------------------------------------------------------------
# Tests: Mixed Outcomes
# ---------------------------------------------------------------------------


class TestMixedOutcomes:
    """Replay with mixed outcomes should produce reasonable metrics."""

    def test_mixed_outcomes_reasonable_metrics(self) -> None:
        """Mixed pump/dump/neutral events should produce mid-range metrics."""
        engine = _build_replay_engine(pump_pct=60.0, dump_pct=20.0, confidence=0.75)
        events = _generate_events(
            count=20,
            outcomes=["pump", "dump", "neutral", "pump", "dump"] * 4,
            returns=[5.0, -5.0, 0.5, 8.0, -3.0] * 4,
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        # Should have processed all events
        assert result.events_processed == 20
        # Win rate should be between 0 and 100 (mix of positive and negative)
        assert 0.0 <= result.accuracy_metrics["win_rate"] <= 100.0
        # Should have made decisions
        assert result.accuracy_metrics["total_decisions"] > 0

    def test_mixed_with_twenty_plus_events(self) -> None:
        """Verify at least 20 events are processed successfully."""
        engine = _build_replay_engine(pump_pct=55.0, dump_pct=25.0, confidence=0.75)
        outcomes = [
            "pump",
            "dump",
            "neutral",
            "pump",
            "pump",
            "dump",
            "neutral",
            "pump",
            "dump",
            "pump",
            "pump",
            "dump",
            "neutral",
            "pump",
            "dump",
            "neutral",
            "pump",
            "pump",
            "dump",
            "pump",
            "pump",
            "neutral",
            "dump",
            "pump",
            "dump",
        ]
        returns = [
            5.0,
            -3.0,
            0.2,
            8.0,
            4.0,
            -7.0,
            0.1,
            6.0,
            -2.0,
            10.0,
            3.0,
            -5.0,
            0.3,
            7.0,
            -4.0,
            0.0,
            9.0,
            2.0,
            -6.0,
            11.0,
            4.5,
            0.5,
            -3.5,
            6.5,
            -8.0,
        ]
        events = _generate_events(count=25, outcomes=outcomes, returns=returns)
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        assert result.events_processed >= 20
        assert result.total_events == 25


# ---------------------------------------------------------------------------
# Tests: Empty Replay
# ---------------------------------------------------------------------------


class TestEmptyReplay:
    """Replay with no events should handle gracefully."""

    def test_empty_events_list(self) -> None:
        """Empty event list should produce zero counts."""
        engine = _build_replay_engine()
        config = _make_replay_config()

        result = asyncio.run(engine.run_replay(config, []))

        assert result.total_events == 0
        assert result.events_processed == 0
        assert result.events_skipped == 0
        assert result.decisions_made == []
        assert result.accuracy_metrics["win_rate"] == 0.0
        assert result.accuracy_metrics["total_decisions"] == 0

    def test_empty_after_filter(self) -> None:
        """Events all outside date range should produce empty result."""
        engine = _build_replay_engine()
        events = _generate_events(5)
        # Config with date range that excludes all events
        config = _make_replay_config(
            start_date=BASE_DATE + timedelta(days=100),
            end_date=BASE_DATE + timedelta(days=200),
        )

        result = asyncio.run(engine.run_replay(config, events))

        assert result.events_processed == 0
        assert result.accuracy_metrics["win_rate"] == 0.0


# ---------------------------------------------------------------------------
# Tests: Single Event Replay
# ---------------------------------------------------------------------------


class TestSingleEventReplay:
    """Replay with a single event should work correctly."""

    def test_single_event_processed(self) -> None:
        """Single event should be processed without errors."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = [_make_historical_event(idx=0, outcome="pump", return_pct=10.0)]
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        assert result.total_events == 1
        assert result.events_processed == 1
        assert len(result.decisions_made) == 1

    def test_single_event_correct_decision(self) -> None:
        """Single pump event with high confidence should produce BUY."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = [_make_historical_event(idx=0, outcome="pump", return_pct=10.0)]
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        decision = result.decisions_made[0]
        assert decision.final_recommendation == "BUY"
        assert decision.outcome_return_pct == 10.0

    def test_single_event_no_prior_events(self) -> None:
        """First event should have zero prior events for similarity."""
        engine = _build_replay_engine()
        events = [_make_historical_event(idx=0)]
        config = _make_replay_config()

        asyncio.run(engine.run_replay(config, events))

        sim_calls = engine._similarity_engine.find_similar.call_args_list
        if sim_calls[0].kwargs:
            historical = sim_calls[0].kwargs.get("historical", [])
        else:
            historical = sim_calls[0][0][1]
        assert len(historical) == 0


# ---------------------------------------------------------------------------
# Tests: Regime Breakdown
# ---------------------------------------------------------------------------


class TestRegimeBreakdown:
    """Verify performance is correctly broken down by market regime."""

    def test_single_regime_breakdown(self) -> None:
        """All events in same regime should produce one regime entry."""
        engine = _build_replay_engine(
            pump_pct=80.0, dump_pct=5.0, confidence=0.75, regime=MarketRegime.BULL
        )
        events = _generate_events(count=10, outcomes=["pump"] * 10, returns=[5.0] * 10)
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        assert MarketRegime.BULL in result.regime_breakdown
        bull_metrics = result.regime_breakdown[MarketRegime.BULL]
        assert bull_metrics["win_rate"] == 100.0

    def test_multiple_regime_breakdown(self) -> None:
        """Different regimes should produce separate breakdown entries."""
        # We need to vary regime per event - use side_effect
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)

        # Make regime engine return alternating regimes
        regimes = [
            RegimeClassification(regime=MarketRegime.BULL, confidence=0.8, evidence=["up"]),
            RegimeClassification(regime=MarketRegime.BEAR, confidence=0.7, evidence=["down"]),
        ]
        engine._regime_engine.classify = MagicMock(
            side_effect=lambda **kwargs: regimes[engine._regime_engine.classify.call_count % 2]
        )
        # Reset to use a simple counter approach
        call_count = {"n": 0}

        def classify_side_effect(**kwargs):
            idx = call_count["n"]
            call_count["n"] += 1
            return regimes[idx % 2]

        engine._regime_engine.classify = MagicMock(side_effect=classify_side_effect)

        events = _generate_events(
            count=10,
            outcomes=["pump", "dump"] * 5,
            returns=[5.0, -3.0] * 5,
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        # Should have both regimes in breakdown
        assert len(result.regime_breakdown) == 2
        assert MarketRegime.BULL in result.regime_breakdown
        assert MarketRegime.BEAR in result.regime_breakdown


# ---------------------------------------------------------------------------
# Tests: Baseline Comparison
# ---------------------------------------------------------------------------


class TestBaselineComparison:
    """Verify baseline comparison computes correct values."""

    def test_baseline_with_decisions(self) -> None:
        """Should compute buy_and_hold, random, and hermes baselines."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = _generate_events(
            count=10,
            outcomes=["pump", "dump"] * 5,
            returns=[10.0, -5.0] * 5,
        )
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))
        comparison = engine.compare_with_baseline(result)

        assert "buy_and_hold" in comparison
        assert "random" in comparison
        assert "hermes" in comparison
        # Buy-and-hold: avg of all returns (10 + -5) / 2 = 2.5
        assert comparison["buy_and_hold"]["avg_return"] == pytest.approx(2.5)
        assert comparison["buy_and_hold"]["total_events"] == 10
        # Random: 0.5 * buy_and_hold_avg
        assert comparison["random"]["expected_return"] == pytest.approx(1.25)

    def test_baseline_empty(self) -> None:
        """Empty replay should produce zeroed baselines."""
        engine = _build_replay_engine()
        empty_result = ReplayResult(
            config=_make_replay_config(),
            total_events=0,
            events_processed=0,
            events_skipped=0,
        )

        comparison = engine.compare_with_baseline(empty_result)

        assert comparison["buy_and_hold"]["avg_return"] == 0.0
        assert comparison["random"]["expected_return"] == 0.0
        assert comparison["hermes"]["avg_return"] == 0.0

    def test_baseline_hermes_uses_replay_metrics(self) -> None:
        """Hermes baseline should reflect actual replay performance."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = _generate_events(count=10, outcomes=["pump"] * 10, returns=[5.0] * 10)
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))
        comparison = engine.compare_with_baseline(result)

        assert comparison["hermes"]["win_rate"] == result.accuracy_metrics["win_rate"]
        assert comparison["hermes"]["avg_return"] == result.accuracy_metrics["avg_return"]


# ---------------------------------------------------------------------------
# Tests: _make_decision Logic
# ---------------------------------------------------------------------------


class TestMakeDecisionLogic:
    """Test the _make_decision method directly."""

    def test_buy_when_confidence_above_threshold_and_pump_favored(self) -> None:
        """BUY when confidence > threshold AND pump > dump."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.8
        prob = MagicMock()
        prob.pump_pct = 70.0
        prob.dump_pct = 10.0

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        assert recommendation == "BUY"
        assert confidence == 0.8

    def test_avoid_when_dump_above_50(self) -> None:
        """AVOID when dump probability > 50%."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.9
        prob = MagicMock()
        prob.pump_pct = 30.0
        prob.dump_pct = 55.0

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        assert recommendation == "AVOID"
        assert confidence == 0.9

    def test_wait_when_confidence_below_threshold(self) -> None:
        """WAIT when confidence is below the threshold."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.4
        prob = MagicMock()
        prob.pump_pct = 70.0
        prob.dump_pct = 10.0

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        assert recommendation == "WAIT"
        assert confidence == 0.4

    def test_wait_when_pump_not_greater_than_dump(self) -> None:
        """WAIT when pump is not greater than dump (but dump <= 50%)."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.8
        prob = MagicMock()
        prob.pump_pct = 30.0
        prob.dump_pct = 40.0

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        assert recommendation == "WAIT"
        assert confidence == 0.8

    def test_avoid_takes_priority_over_buy(self) -> None:
        """AVOID should trigger even when confidence > threshold and pump > dump."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.9
        prob = MagicMock()
        prob.pump_pct = 60.0
        prob.dump_pct = 55.0  # > 50% triggers AVOID first

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        assert recommendation == "AVOID"

    def test_boundary_dump_exactly_50_no_avoid(self) -> None:
        """dump_pct exactly 50.0 should NOT trigger AVOID."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.8
        prob = MagicMock()
        prob.pump_pct = 60.0
        prob.dump_pct = 50.0  # not > 50

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        # pump > dump and confidence > threshold => BUY
        assert recommendation == "BUY"

    def test_boundary_confidence_exactly_threshold(self) -> None:
        """Confidence exactly equal to threshold should NOT trigger BUY (needs >)."""
        engine = _build_replay_engine()
        conf = MagicMock()
        conf.confidence = 0.6
        prob = MagicMock()
        prob.pump_pct = 70.0
        prob.dump_pct = 10.0

        recommendation, confidence = engine._make_decision(conf, prob, 0.6)

        # confidence == threshold, not > threshold => WAIT
        assert recommendation == "WAIT"


# ---------------------------------------------------------------------------
# Tests: _compute_max_drawdown
# ---------------------------------------------------------------------------


class TestComputeMaxDrawdown:
    """Test the _compute_max_drawdown static method."""

    def test_empty_returns(self) -> None:
        """Empty returns list should return 0.0."""
        assert ReplayEngine._compute_max_drawdown([]) == 0.0

    def test_all_positive_returns(self) -> None:
        """All positive returns => no drawdown (0.0)."""
        result = ReplayEngine._compute_max_drawdown([5.0, 3.0, 2.0, 8.0, 1.0])
        assert result == 0.0

    def test_all_negative_returns(self) -> None:
        """All negative returns => drawdown equals sum of all returns."""
        result = ReplayEngine._compute_max_drawdown([-5.0, -3.0, -2.0])
        # Cumulative: -5, -8, -10. Peak stays at 0. Max dd = -10
        assert result == -10.0

    def test_peak_then_trough(self) -> None:
        """Typical peak-to-trough scenario."""
        returns = [10.0, 5.0, -8.0, -4.0, 3.0]
        # Cumulative: 10, 15, 7, 3, 6
        # Peak at 15, trough at 3, drawdown = 3 - 15 = -12
        result = ReplayEngine._compute_max_drawdown(returns)
        assert result == -12.0

    def test_multiple_drawdowns(self) -> None:
        """Should return the worst drawdown among multiple."""
        returns = [10.0, -5.0, 8.0, -15.0, 2.0]
        # Cumulative: 10, 5, 13, -2, 0
        # Peak 10, trough 5 => dd = -5
        # Peak 13, trough -2 => dd = -15
        # Max drawdown is -15
        result = ReplayEngine._compute_max_drawdown(returns)
        assert result == -15.0

    def test_single_positive(self) -> None:
        """Single positive return => no drawdown."""
        assert ReplayEngine._compute_max_drawdown([10.0]) == 0.0

    def test_single_negative(self) -> None:
        """Single negative return => drawdown equals that return."""
        assert ReplayEngine._compute_max_drawdown([-5.0]) == -5.0

    def test_zero_returns(self) -> None:
        """All zero returns => no drawdown."""
        assert ReplayEngine._compute_max_drawdown([0.0, 0.0, 0.0]) == 0.0


# ---------------------------------------------------------------------------
# Tests: _filter_events
# ---------------------------------------------------------------------------


class TestFilterEvents:
    """Test _filter_events with various filter criteria."""

    def test_date_range_filter(self) -> None:
        """Should only include events within date range."""
        engine = _build_replay_engine()
        events = [
            _make_historical_event(idx=0, event_date=BASE_DATE - timedelta(days=5)),
            _make_historical_event(idx=1, event_date=BASE_DATE),
            _make_historical_event(idx=2, event_date=BASE_DATE + timedelta(days=5)),
            _make_historical_event(idx=3, event_date=BASE_DATE + timedelta(days=20)),
        ]
        config = _make_replay_config(
            start_date=BASE_DATE - timedelta(days=1),
            end_date=BASE_DATE + timedelta(days=10),
        )

        filtered = engine._filter_events(events, config)

        assert len(filtered) == 2  # events at BASE_DATE and BASE_DATE+5

    def test_event_type_filter(self) -> None:
        """Should filter by event type when specified."""
        engine = _build_replay_engine()
        events = [
            _make_historical_event(idx=0, event_type=EventCategory.LISTING),
            _make_historical_event(idx=1, event_type=EventCategory.DELISTING),
            _make_historical_event(idx=2, event_type=EventCategory.LISTING),
            _make_historical_event(idx=3, event_type=EventCategory.AIRDROP),
        ]
        config = _make_replay_config(event_types=[EventCategory.LISTING])

        filtered = engine._filter_events(events, config)

        assert len(filtered) == 2
        assert all(e.event.event_type == EventCategory.LISTING for e in filtered)

    def test_exchange_filter(self) -> None:
        """Should filter by exchange (source) when specified."""
        engine = _build_replay_engine()
        events = [
            _make_historical_event(idx=0, source="binance"),
            _make_historical_event(idx=1, source="coinbase"),
            _make_historical_event(idx=2, source="binance"),
            _make_historical_event(idx=3, source="kraken"),
        ]
        config = _make_replay_config(exchanges=["binance"])

        filtered = engine._filter_events(events, config)

        assert len(filtered) == 2
        assert all(e.event.source == "binance" for e in filtered)

    def test_empty_filters_include_all(self) -> None:
        """Empty event_types and exchanges should include all events."""
        engine = _build_replay_engine()
        events = _generate_events(5)
        config = _make_replay_config(event_types=[], exchanges=[])

        filtered = engine._filter_events(events, config)

        assert len(filtered) == 5

    def test_combined_filters(self) -> None:
        """Multiple filters should be applied together (AND logic)."""
        engine = _build_replay_engine()
        events = [
            _make_historical_event(idx=0, event_type=EventCategory.LISTING, source="binance"),
            _make_historical_event(idx=1, event_type=EventCategory.LISTING, source="coinbase"),
            _make_historical_event(idx=2, event_type=EventCategory.DELISTING, source="binance"),
            _make_historical_event(idx=3, event_type=EventCategory.LISTING, source="binance"),
        ]
        config = _make_replay_config(
            event_types=[EventCategory.LISTING],
            exchanges=["binance"],
        )

        filtered = engine._filter_events(events, config)

        assert len(filtered) == 2  # idx 0 and 3


# ---------------------------------------------------------------------------
# Tests: compute_replay_metrics
# ---------------------------------------------------------------------------


class TestComputeReplayMetrics:
    """Test compute_replay_metrics with known data."""

    def test_empty_decisions(self) -> None:
        """Empty decisions should produce zeroed metrics."""
        engine = _build_replay_engine()
        metrics = engine.compute_replay_metrics([])

        assert metrics["win_rate"] == 0.0
        assert metrics["avg_return"] == 0.0
        assert metrics["sharpe_proxy"] == 0.0
        assert metrics["max_drawdown"] == 0.0
        assert metrics["profit_factor"] == 0.0
        assert metrics["precision"] == 0.0
        assert metrics["recall"] == 0.0
        assert metrics["total_decisions"] == 0
        assert metrics["skip_rate"] == 0.0

    def test_all_buy_wins(self) -> None:
        """All BUY decisions with positive returns => 100% win rate."""
        engine = _build_replay_engine()
        decisions = [
            DecisionRecord(
                decision_id=f"d{i}",
                timestamp=BASE_DATE + timedelta(hours=i),
                event=_make_event(),
                input_features=_make_features(f"f{i}"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BULL,
                final_recommendation="BUY",
                final_confidence=0.8,
                outcome="pump",
                outcome_return_pct=5.0 + i,
            )
            for i in range(5)
        ]

        metrics = engine.compute_replay_metrics(decisions)

        assert metrics["win_rate"] == 100.0
        assert metrics["avg_return"] == pytest.approx(7.0)  # (5+6+7+8+9)/5
        assert metrics["total_decisions"] == 5
        assert metrics["skip_rate"] == 0.0
        assert metrics["precision"] == 100.0
        assert metrics["recall"] == 100.0
        assert metrics["profit_factor"] > 0.0
        assert metrics["max_drawdown"] == 0.0  # all positive

    def test_mixed_buy_decisions(self) -> None:
        """Mixed BUY results should compute correct precision/recall."""
        engine = _build_replay_engine()
        decisions = [
            # BUY with positive outcome (TP)
            DecisionRecord(
                decision_id="d1",
                timestamp=BASE_DATE,
                event=_make_event(),
                input_features=_make_features("f1"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BULL,
                final_recommendation="BUY",
                final_confidence=0.8,
                outcome="pump",
                outcome_return_pct=10.0,
            ),
            # BUY with negative outcome (FP)
            DecisionRecord(
                decision_id="d2",
                timestamp=BASE_DATE + timedelta(hours=1),
                event=_make_event(),
                input_features=_make_features("f2"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BULL,
                final_recommendation="BUY",
                final_confidence=0.7,
                outcome="dump",
                outcome_return_pct=-5.0,
            ),
            # WAIT with positive outcome (FN)
            DecisionRecord(
                decision_id="d3",
                timestamp=BASE_DATE + timedelta(hours=2),
                event=_make_event(),
                input_features=_make_features("f3"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BULL,
                final_recommendation="WAIT",
                final_confidence=0.5,
                outcome="pump",
                outcome_return_pct=8.0,
            ),
            # AVOID with negative outcome (TN for avoid)
            DecisionRecord(
                decision_id="d4",
                timestamp=BASE_DATE + timedelta(hours=3),
                event=_make_event(),
                input_features=_make_features("f4"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BEAR,
                final_recommendation="AVOID",
                final_confidence=0.6,
                outcome="dump",
                outcome_return_pct=-7.0,
            ),
        ]

        metrics = engine.compute_replay_metrics(decisions)

        # Win rate: 1 win out of 2 BUY decisions = 50%
        assert metrics["win_rate"] == 50.0
        # Avg return of BUY decisions: (10 + -5) / 2 = 2.5
        assert metrics["avg_return"] == pytest.approx(2.5)
        # Precision: TP / (TP + FP) = 1 / (1 + 1) = 50%
        assert metrics["precision"] == 50.0
        # Recall: TP / (TP + FN) = 1 / (1 + 1) = 50%
        assert metrics["recall"] == 50.0
        # Total decisions: BUY(2) + AVOID(1) = 3
        assert metrics["total_decisions"] == 3
        # Skip rate: WAIT(1) / total(4) = 25%
        assert metrics["skip_rate"] == 25.0

    def test_profit_factor_computation(self) -> None:
        """Profit factor = sum of gains / abs(sum of losses)."""
        engine = _build_replay_engine()
        decisions = [
            DecisionRecord(
                decision_id=f"d{i}",
                timestamp=BASE_DATE + timedelta(hours=i),
                event=_make_event(),
                input_features=_make_features(f"f{i}"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BULL,
                final_recommendation="BUY",
                final_confidence=0.8,
                outcome="pump" if r > 0 else "dump",
                outcome_return_pct=r,
            )
            for i, r in enumerate([10.0, -5.0, 8.0, -3.0])
        ]

        metrics = engine.compute_replay_metrics(decisions)

        # gains = 10 + 8 = 18, losses = -5 + -3 = -8
        # profit_factor = 18 / 8 = 2.25
        assert metrics["profit_factor"] == pytest.approx(2.25)

    def test_sharpe_proxy(self) -> None:
        """Sharpe proxy = avg / std when std > 0."""
        engine = _build_replay_engine()
        decisions = [
            DecisionRecord(
                decision_id=f"d{i}",
                timestamp=BASE_DATE + timedelta(hours=i),
                event=_make_event(),
                input_features=_make_features(f"f{i}"),
                market_context=_make_market_context(),
                regime_at_decision=MarketRegime.BULL,
                final_recommendation="BUY",
                final_confidence=0.8,
                outcome="pump",
                outcome_return_pct=r,
            )
            for i, r in enumerate([10.0, 6.0, 8.0])
        ]

        metrics = engine.compute_replay_metrics(decisions)

        import statistics

        expected_mean = statistics.mean([10.0, 6.0, 8.0])
        expected_std = statistics.stdev([10.0, 6.0, 8.0])
        expected_sharpe = expected_mean / expected_std
        assert metrics["sharpe_proxy"] == pytest.approx(expected_sharpe)


# ---------------------------------------------------------------------------
# Tests: No LLM Calls Verification (AST Scan)
# ---------------------------------------------------------------------------


class TestNoLLMCalls:
    """Verify no LLM/AI imports or calls exist in replay module."""

    def test_no_llm_imports_in_replay(self) -> None:
        """AST scan to verify no LLM-related imports in replay.py."""
        source_path = Path("src/hermes/plugins/research_engine/replay.py")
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
            "gemini",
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

    def test_no_llm_string_references_in_replay(self) -> None:
        """Verify no LLM-related string literals in replay.py source."""
        source_path = Path("src/hermes/plugins/research_engine/replay.py")
        source = source_path.read_text().lower()

        # These strings should not appear in the source
        forbidden_strings = [
            "openai",
            "anthropic",
            "claude",
            "gemini",
            "gpt-4",
            "gpt-3",
            "chatgpt",
        ]

        for forbidden in forbidden_strings:
            assert (
                forbidden not in source
            ), f"Forbidden string reference found in replay.py: {forbidden}"

    def test_no_async_api_calls_to_llm_providers(self) -> None:
        """AST scan for function calls that might be LLM API calls."""
        source_path = Path("src/hermes/plugins/research_engine/replay.py")
        source = source_path.read_text()
        tree = ast.parse(source)

        forbidden_call_patterns = {
            "chat",
            "completion",
            "generate",
            "invoke",
            "create_message",
            "messages_create",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    attr_name = node.func.attr.lower()
                    # These are common LLM API patterns
                    if attr_name in forbidden_call_patterns:
                        # Allow internal method calls that happen to match
                        # Only flag if the object looks like an API client
                        if isinstance(node.func.value, ast.Name):
                            obj_name = node.func.value.id.lower()
                            if any(p in obj_name for p in ["client", "openai", "anthropic"]):
                                pytest.fail(f"Possible LLM API call: {obj_name}.{attr_name}")


# ---------------------------------------------------------------------------
# Tests: Event Type and Exchange Breakdown
# ---------------------------------------------------------------------------


class TestEventTypeBreakdown:
    """Verify performance is correctly broken down by event type."""

    def test_event_type_breakdown(self) -> None:
        """Should produce separate metrics per event type."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = [
            _make_historical_event(
                idx=0, event_type=EventCategory.LISTING, return_pct=5.0, outcome="pump"
            ),
            _make_historical_event(
                idx=1, event_type=EventCategory.LISTING, return_pct=3.0, outcome="pump"
            ),
            _make_historical_event(
                idx=2, event_type=EventCategory.AIRDROP, return_pct=-2.0, outcome="dump"
            ),
            _make_historical_event(
                idx=3, event_type=EventCategory.AIRDROP, return_pct=-4.0, outcome="dump"
            ),
        ]
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        assert EventCategory.LISTING in result.event_type_breakdown
        assert EventCategory.AIRDROP in result.event_type_breakdown


class TestExchangeBreakdown:
    """Verify performance is correctly broken down by exchange."""

    def test_exchange_breakdown(self) -> None:
        """Should produce separate metrics per exchange."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = [
            _make_historical_event(idx=0, source="binance", return_pct=5.0, outcome="pump"),
            _make_historical_event(idx=1, source="coinbase", return_pct=3.0, outcome="pump"),
            _make_historical_event(idx=2, source="binance", return_pct=-2.0, outcome="dump"),
            _make_historical_event(idx=3, source="kraken", return_pct=-4.0, outcome="dump"),
        ]
        config = _make_replay_config(decision_threshold=0.6)

        result = asyncio.run(engine.run_replay(config, events))

        assert "binance" in result.exchange_breakdown
        assert "coinbase" in result.exchange_breakdown
        assert "kraken" in result.exchange_breakdown


# ---------------------------------------------------------------------------
# Tests: ReplayConfig and ReplayResult Dataclasses
# ---------------------------------------------------------------------------


class TestReplayConfigDefaults:
    """Test ReplayConfig dataclass default values."""

    def test_default_values(self) -> None:
        """Should have sensible defaults."""
        config = ReplayConfig(
            start_date=BASE_DATE,
            end_date=BASE_DATE + timedelta(days=30),
        )
        assert config.event_types == []
        assert config.exchanges == []
        assert config.min_confidence == 0.0
        assert config.decision_threshold == 0.6
        assert config.batch_size == 100


class TestReplayResultDefaults:
    """Test ReplayResult dataclass default values."""

    def test_default_values(self) -> None:
        """Should initialize with empty lists and defaults."""
        result = ReplayResult(
            config=_make_replay_config(),
            total_events=0,
            events_processed=0,
            events_skipped=0,
        )
        assert result.decisions_made == []
        assert result.accuracy_metrics == {}
        assert result.regime_breakdown == {}
        assert result.event_type_breakdown == {}
        assert result.exchange_breakdown == {}
        assert result.duration_seconds == 0.0
        assert result.pipeline_version == ""


# ---------------------------------------------------------------------------
# Tests: Min Confidence Filter
# ---------------------------------------------------------------------------


class TestMinConfidenceFilter:
    """Test min_confidence filtering during replay."""

    def test_events_below_min_confidence_skipped(self) -> None:
        """Events with confidence below min_confidence should be skipped."""
        engine = _build_replay_engine(pump_pct=80.0, dump_pct=5.0, confidence=0.75)
        events = [
            _make_historical_event(idx=0, confidence=Decimal("0.3")),
            _make_historical_event(idx=1, confidence=Decimal("0.9")),
            _make_historical_event(idx=2, confidence=Decimal("0.2")),
            _make_historical_event(idx=3, confidence=Decimal("0.85")),
        ]
        config = _make_replay_config(min_confidence=0.5)

        result = asyncio.run(engine.run_replay(config, events))

        # Only events with confidence >= 0.5 should be processed
        assert result.events_processed == 2
        assert result.events_skipped == 2
