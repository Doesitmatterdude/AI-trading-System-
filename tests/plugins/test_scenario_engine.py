"""Tests for the Scenario Engine ("what if?" simulation).

Tests cover:
- A basic Binance-listing-in-a-bull-market scenario
- No matching events (graceful degradation, low confidence, no exception)
- Many matching events (higher confidence than few/no matches)
- Every built-in scenario template factory
- Risk assessment at all four levels (low / medium / high / extreme)
- Batch scenario execution
- Scenario comparison, including the empty-input contract
- Filters for exchange, regime, sector and tier, independently and combined
- Edge cases: empty data, a single match, all outcomes identical
- custom_filters resolution against feature vector and raw_data
- No LLM calls verification (AST scan)

Every engine is the real production engine. The only exception is the market
regime engine in the BULL/BEAR cases: ``ScenarioEngine.run_scenario`` calls
``regime_engine.classify()`` without ``btc_price_7d_ago``, and BULL/BEAR are
only reachable from a 7-day change, so those regimes are unreachable with the
real engine. Those cases inject a deterministic regime stub (engines are
constructor-injected, so this is ordinary unit-test isolation), while
``TestFilters`` also exercises the *real* regime engine through a reachable
regime (EUPHORIA). See docs/adr/ADR-015-scenario-engine.md.

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from hermes.plugins.research_engine.confidence import ConfidenceEngine
from hermes.plugins.research_engine.correlation import CorrelationEngine
from hermes.plugins.research_engine.explainability import (
    Explanation,
    ExplanationBuilder,
)
from hermes.plugins.research_engine.impact import EventImpactEngine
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
from hermes.plugins.research_engine.replay import HistoricalReplayEvent
from hermes.plugins.research_engine.scenario import (
    ScenarioDefinition,
    ScenarioEngine,
    ScenarioResult,
    create_burn_scenario,
    create_listing_scenario,
    create_mainnet_scenario,
    create_unlock_scenario,
)
from hermes.plugins.research_engine.similarity import SimilarityEngine

SCENARIO_SOURCE = Path("src/hermes/plugins/research_engine/scenario.py")

BASE_DATE = datetime(2024, 1, 15, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helper factories
# ---------------------------------------------------------------------------


class _FixedRegimeEngine:
    """Deterministic regime engine returning one regime for every context.

    Needed for BULL/BEAR scenarios, which the real engine cannot reach from the
    data ``run_scenario`` gives it (no ``btc_price_7d_ago``).
    """

    def __init__(self, regime: MarketRegime) -> None:
        self._regime = regime

    def classify(self, **_kwargs: object) -> RegimeClassification:
        return RegimeClassification(
            regime=self._regime,
            confidence=1.0,
            evidence=[f"fixed regime stub: {self._regime.value}"],
        )


def _make_engine(regime_engine: object | None = None) -> ScenarioEngine:
    """Build a ScenarioEngine from the real sub-engines."""
    return ScenarioEngine(
        similarity_engine=SimilarityEngine(),
        regime_engine=regime_engine or MarketRegimeEngine(),  # type: ignore[arg-type]
        confidence_engine=ConfidenceEngine(),
        impact_engine=EventImpactEngine(),
        correlation_engine=CorrelationEngine(min_sample_size=5),
        explainability_builder=ExplanationBuilder(),
    )


def _make_historical_event(
    index: int = 0,
    return_pct: float = 10.0,
    outcome: str = "pump",
    source: str = "binance",
    exchange_tier: int | None = 1,
    sector: str | None = "ai",
    blockchain: str | None = "ethereum",
    event_type: EventCategory = EventCategory.LISTING,
    btc_24h_change: float | None = None,
    raw_data: dict[str, object] | None = None,
    days_since_launch: int | None = 100,
    market_cap_category: str | None = "mid",
) -> HistoricalReplayEvent:
    """Create a historical replay event with a known outcome."""
    return HistoricalReplayEvent(
        event=ResearchEvent(
            event_type=event_type,
            token_symbol=f"TKN{index}",
            title=f"{event_type.value} #{index}",
            source=source,
            event_date=BASE_DATE,
            raw_data=raw_data,
        ),
        market_context=MarketContext(
            snapshot_time=BASE_DATE,
            btc_price=Decimal("45000"),
            volatility=Decimal("0.05"),
            funding_rates=(
                {"btc_24h_change": btc_24h_change} if btc_24h_change is not None else None
            ),
        ),
        feature_vector=FeatureVector(
            event_id=f"evt-{index}",
            days_since_launch=days_since_launch,
            market_cap_category=market_cap_category,
            fdv_ratio=Decimal("2"),
            liquidity_score=Decimal("0.5"),
            exchange_tier=exchange_tier,
            btc_trend="up",
            volume_change=Decimal("50"),
            volatility=Decimal("0.05"),
            event_type=event_type.value,
            sector=sector,
            blockchain=blockchain,
        ),
        actual_outcome=outcome,
        actual_return_pct=return_pct,
        outcome_timeframe="24h",
    )


def _make_scenario(
    name: str = "Test scenario",
    event_type: EventCategory = EventCategory.LISTING,
    **kwargs: object,
) -> ScenarioDefinition:
    """Create a ScenarioDefinition with a stable id."""
    return ScenarioDefinition(
        scenario_id=f"scenario-{name.lower().replace(' ', '-')}",
        name=name,
        event_type=event_type,
        **kwargs,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# Tests: basic scenario
# ---------------------------------------------------------------------------


class TestBasicScenario:
    """A Binance listing in a bull market, with 8 analogous historical events."""

    def _run(self) -> ScenarioResult:
        engine = _make_engine(_FixedRegimeEngine(MarketRegime.BULL))
        events = [_make_historical_event(i) for i in range(8)]
        scenario = _make_scenario(
            name="Binance listing in bull market",
            exchange="binance",
            exchange_tier=1,
            sector="ai",
            market_regime=MarketRegime.BULL,
        )
        return engine.run_scenario(scenario, events)

    def test_all_analogous_events_match(self) -> None:
        """All 8 analogous historical events should match the scenario."""
        result = self._run()
        assert result.matching_events == 8
        assert len(result.similar_events) == 8

    def test_impact_statistics(self) -> None:
        """Impact statistics should be computed from the matching events."""
        result = self._run()
        assert result.win_rate == 100.0
        assert result.avg_return_24h == pytest.approx(10.0)
        assert result.avg_return_7d == pytest.approx(15.0)
        assert result.max_gain == pytest.approx(10.0)
        assert result.max_loss == pytest.approx(10.0)

    def test_probability_distribution_is_all_pump(self) -> None:
        """Every matching event pumped, so pump_pct must be 100."""
        result = self._run()
        assert result.probability_distribution.pump_pct == 100.0
        assert result.probability_distribution.dump_pct == 0.0
        assert result.probability_distribution.sample_size == 8

    def test_risk_and_context(self) -> None:
        """No losses and no dumps means low risk, in a bull regime context."""
        result = self._run()
        assert result.risk_assessment == "low"
        assert result.regime_context == "bull"

    def test_result_shape(self) -> None:
        """The result should carry the scenario, an explanation and a timestamp."""
        result = self._run()
        assert result.scenario.name == "Binance listing in bull market"
        assert isinstance(result.explanation, Explanation)
        assert result.explanation.conclusion
        assert result.comparable_scenarios == []
        assert result.timestamp.tzinfo is not None


# ---------------------------------------------------------------------------
# Tests: no matching events / confidence degradation
# ---------------------------------------------------------------------------


class TestNoMatchingEvents:
    """A scenario with zero analogous events must degrade gracefully."""

    def _run_no_match(self) -> ScenarioResult:
        engine = _make_engine()
        events = [_make_historical_event(i) for i in range(8)]
        # AIRDROP does not occur anywhere in the historical set.
        return engine.run_scenario(_make_scenario(event_type=EventCategory.AIRDROP), events)

    def test_no_exception_and_zero_matches(self) -> None:
        """Zero matches should produce an empty but well-formed result."""
        result = self._run_no_match()
        assert result.matching_events == 0
        assert result.similar_events == []
        assert result.probability_distribution.sample_size == 0
        assert result.probability_distribution.pump_pct == 0.0

    def test_statistics_are_zeroed(self) -> None:
        """With no evidence, all impact statistics are zero, not None."""
        result = self._run_no_match()
        assert result.avg_return_24h == 0.0
        assert result.avg_return_7d == 0.0
        assert result.win_rate == 0.0
        assert result.max_gain == 0.0
        assert result.max_loss == 0.0

    def test_explanation_still_built(self) -> None:
        """An explanation is still produced so the caller can show *why*."""
        result = self._run_no_match()
        assert isinstance(result.explanation, Explanation)
        assert "0 similar historical events" in result.explanation.conclusion

    def test_confidence_is_the_engine_floor(self) -> None:
        """Zero-sample confidence is the ConfidenceEngine floor, ~0.55.

        The confidence engine blends data age, source count, historical accuracy
        and sample size, so a zero-sample scenario does not collapse to ~0. The
        contract that matters is the *ordering* against better-evidenced runs,
        asserted in TestConfidenceScaling.
        """
        result = self._run_no_match()
        assert 0.5 < result.confidence < 0.6


class TestConfidenceScaling:
    """Confidence must increase monotonically with the amount of evidence."""

    @staticmethod
    def _confidence_for(event_count: int) -> float:
        engine = _make_engine(_FixedRegimeEngine(MarketRegime.BULL))
        events = [_make_historical_event(i) for i in range(event_count)]
        scenario = _make_scenario(exchange="binance", exchange_tier=1)
        return engine.run_scenario(scenario, events).confidence

    def test_confidence_increases_with_sample_size(self) -> None:
        """0 matches < 1 match < 60 matches."""
        zero = self._confidence_for(0)
        one = self._confidence_for(1)
        many = self._confidence_for(60)

        assert zero < one < many

    def test_measured_confidence_ladder(self) -> None:
        """The log2 sample-size factor gives a 0.550 -> 0.573 -> 0.684 ladder."""
        assert self._confidence_for(0) == pytest.approx(0.550, abs=0.005)
        assert self._confidence_for(1) == pytest.approx(0.573, abs=0.005)
        assert self._confidence_for(60) == pytest.approx(0.684, abs=0.005)

    def test_many_matches_reports_full_sample(self) -> None:
        """All 60 events match, even though only the top 10 are returned."""
        engine = _make_engine(_FixedRegimeEngine(MarketRegime.BULL))
        events = [_make_historical_event(i) for i in range(60)]
        result = engine.run_scenario(_make_scenario(exchange="binance"), events)

        assert result.matching_events == 60
        assert len(result.similar_events) == 10


# ---------------------------------------------------------------------------
# Tests: built-in scenario template factories
# ---------------------------------------------------------------------------


class TestScenarioFactories:
    """Every built-in template factory must produce a usable definition."""

    def test_create_listing_scenario(self) -> None:
        """A tier-1 exchange listing with sector and regime context."""
        scenario = create_listing_scenario(
            exchange="binance", sector="ai", regime=MarketRegime.BULL
        )

        assert scenario.name == "Binance Listing ai token in bull market"
        assert scenario.event_type is EventCategory.LISTING
        assert scenario.exchange == "binance"
        assert scenario.exchange_tier == 1
        assert scenario.sector == "ai"
        assert scenario.market_regime is MarketRegime.BULL
        assert scenario.custom_filters == {}
        assert scenario.scenario_id

    def test_create_listing_scenario_non_tier1_exchange(self) -> None:
        """A non-tier-1 exchange leaves the tier unconstrained."""
        scenario = create_listing_scenario(exchange="gate")
        assert scenario.name == "Gate Listing"
        assert scenario.exchange_tier is None

    def test_create_listing_scenario_defaults(self) -> None:
        """With no arguments, nothing but the event type is constrained."""
        scenario = create_listing_scenario()
        assert scenario.name == "Listing"
        assert scenario.exchange is None
        assert scenario.exchange_tier is None
        assert scenario.market_regime is None
        assert scenario.sector is None

    def test_create_unlock_scenario(self) -> None:
        """Unlock scenarios carry the percentage and an investor_type filter."""
        scenario = create_unlock_scenario(
            unlock_pct=15.0, investor_type="vc", regime=MarketRegime.BEAR
        )

        assert scenario.name == "Token unlock (15.0%) from vc in bear market"
        assert scenario.event_type is EventCategory.TOKEN_UNLOCK
        assert scenario.unlock_percentage == 15.0
        assert scenario.custom_filters == {"investor_type": "vc"}
        assert scenario.market_regime is MarketRegime.BEAR

    def test_create_unlock_scenario_without_investor_type(self) -> None:
        """Without an investor type there is no custom filter at all."""
        scenario = create_unlock_scenario(unlock_pct=5.0)
        assert scenario.name == "Token unlock (5.0%)"
        assert scenario.custom_filters == {}

    def test_create_burn_scenario(self) -> None:
        """Burn scenarios keep the magnitude in the name, not in the filters.

        burn_pct is not a categorical feature: no feature vector or data source
        carries it, so filtering on it would discard every candidate event.
        """
        scenario = create_burn_scenario(burn_pct=5.0)

        assert scenario.name == "Token burn (5.0%)"
        assert scenario.event_type is EventCategory.TOKEN_BURN
        assert scenario.custom_filters == {}

    def test_create_burn_scenario_with_regime(self) -> None:
        """The regime is reflected in both the name and the definition."""
        scenario = create_burn_scenario(burn_pct=2.5, regime=MarketRegime.PANIC)
        assert scenario.name == "Token burn (2.5%) in panic market"
        assert scenario.market_regime is MarketRegime.PANIC

    def test_create_mainnet_scenario(self) -> None:
        """Mainnet scenarios constrain the blockchain."""
        scenario = create_mainnet_scenario(blockchain="solana")

        assert scenario.name == "Mainnet launch on solana"
        assert scenario.event_type is EventCategory.MAINNET_LAUNCH
        assert scenario.blockchain == "solana"
        assert scenario.market_regime is None

    def test_every_factory_produces_a_unique_id(self) -> None:
        """Scenario ids are UUIDs, so two calls never collide."""
        ids = {
            create_listing_scenario().scenario_id,
            create_listing_scenario().scenario_id,
            create_unlock_scenario().scenario_id,
            create_burn_scenario().scenario_id,
            create_mainnet_scenario().scenario_id,
        }
        assert len(ids) == 5

    def test_factory_definitions_are_runnable(self) -> None:
        """A factory definition can be fed straight into run_scenario."""
        engine = _make_engine()
        events = [_make_historical_event(i) for i in range(5)]
        result = engine.run_scenario(create_listing_scenario(exchange="binance"), events)
        assert result.matching_events == 5


# ---------------------------------------------------------------------------
# Tests: risk assessment
# ---------------------------------------------------------------------------


class TestRiskAssessment:
    """_assess_risk is severity-ordered on max_loss and dump probability."""

    @pytest.mark.parametrize(
        ("max_loss", "dump_pct", "expected"),
        [
            (-5.0, 0.0, "low"),
            (-20.0, 0.0, "medium"),
            (-35.0, 0.0, "high"),
            (-60.0, 0.0, "extreme"),
        ],
    )
    def test_max_loss_thresholds(self, max_loss: float, dump_pct: float, expected: str) -> None:
        """Each loss band maps to its documented risk level."""
        assert ScenarioEngine._assess_risk(max_loss, dump_pct) == expected

    @pytest.mark.parametrize(
        ("dump_pct", "expected"),
        [(0.0, "low"), (25.0, "medium"), (45.0, "high"), (70.0, "extreme")],
    )
    def test_dump_probability_thresholds(self, dump_pct: float, expected: str) -> None:
        """Dump probability alone can drive the risk level."""
        assert ScenarioEngine._assess_risk(0.0, dump_pct) == expected

    def test_most_severe_signal_wins(self) -> None:
        """A small loss with a high dump probability is still extreme."""
        assert ScenarioEngine._assess_risk(-1.0, 65.0) == "extreme"

    def test_extreme_risk_end_to_end(self) -> None:
        """A scenario backed only by -60% dumps must report extreme risk."""
        engine = _make_engine()
        events = [_make_historical_event(i, return_pct=-60.0, outcome="dump") for i in range(6)]
        result = engine.run_scenario(_make_scenario(exchange="binance"), events)

        assert result.risk_assessment == "extreme"
        assert result.win_rate == 0.0
        assert result.max_loss == pytest.approx(-60.0)
        assert result.probability_distribution.dump_pct == 100.0


# ---------------------------------------------------------------------------
# Tests: batch execution and comparison
# ---------------------------------------------------------------------------


class TestBatchScenarios:
    """run_batch_scenarios runs each definition and preserves order."""

    def test_two_scenarios_two_results_in_order(self) -> None:
        """Results come back one per scenario, in the submitted order."""
        engine = _make_engine()
        events = [_make_historical_event(i) for i in range(5)]
        first = _make_scenario(name="Listings", event_type=EventCategory.LISTING)
        second = _make_scenario(name="Airdrops", event_type=EventCategory.AIRDROP)

        results = engine.run_batch_scenarios([first, second], events)

        assert len(results) == 2
        assert [r.scenario.name for r in results] == ["Listings", "Airdrops"]
        assert results[0].matching_events == 5
        assert results[1].matching_events == 0

    def test_empty_batch_returns_empty_list(self) -> None:
        """No scenarios means no results, and no exception."""
        assert _make_engine().run_batch_scenarios([], [_make_historical_event(0)]) == []


class TestCompareScenarios:
    """compare_scenarios ranks completed results side by side."""

    def _results(self) -> list[ScenarioResult]:
        engine = _make_engine()
        winners = [_make_historical_event(i, return_pct=20.0) for i in range(6)]
        losers = [
            _make_historical_event(i, return_pct=-10.0, outcome="dump", sector="defi")
            for i in range(3)
        ]
        good = engine.run_scenario(_make_scenario(name="Good", sector="ai"), winners)
        bad = engine.run_scenario(_make_scenario(name="Bad", sector="defi"), losers)
        return [good, bad]

    def test_all_five_keys_present(self) -> None:
        """The comparison payload always has the same five keys."""
        comparison = _make_engine().compare_scenarios(self._results())
        assert set(comparison) == {
            "highest_win_rate",
            "best_risk_reward",
            "most_evidence",
            "confidence_weighted_ranking",
            "side_by_side",
        }

    def test_winners_are_correct(self) -> None:
        """The profitable, better-evidenced scenario wins every ranking."""
        comparison = _make_engine().compare_scenarios(self._results())
        assert comparison["highest_win_rate"] == "Good"
        assert comparison["best_risk_reward"] == "Good"
        assert comparison["most_evidence"] == "Good"

    def test_confidence_weighted_ranking_is_sorted(self) -> None:
        """Ranking is (name, confidence * avg_return) sorted descending."""
        comparison = _make_engine().compare_scenarios(self._results())
        ranking = comparison["confidence_weighted_ranking"]

        assert [name for name, _ in ranking] == ["Good", "Bad"]
        assert ranking[0][1] > ranking[1][1]

    def test_side_by_side_rows(self) -> None:
        """Each row carries the full per-scenario summary."""
        comparison = _make_engine().compare_scenarios(self._results())
        rows = comparison["side_by_side"]

        assert len(rows) == 2
        assert rows[0]["scenario_name"] == "Good"
        assert rows[0]["matching_events"] == 6
        assert rows[0]["win_rate"] == 100.0
        assert rows[1]["scenario_name"] == "Bad"
        assert rows[1]["win_rate"] == 0.0
        assert set(rows[0]) == {
            "scenario_name",
            "scenario_id",
            "matching_events",
            "win_rate",
            "avg_return_24h",
            "avg_return_7d",
            "max_gain",
            "max_loss",
            "confidence",
            "risk_assessment",
            "regime_context",
        }

    def test_empty_input_contract(self) -> None:
        """No results means Nones and empty lists, never an exception."""
        assert _make_engine().compare_scenarios([]) == {
            "highest_win_rate": None,
            "best_risk_reward": None,
            "most_evidence": None,
            "confidence_weighted_ranking": [],
            "side_by_side": [],
        }


# ---------------------------------------------------------------------------
# Tests: filters
# ---------------------------------------------------------------------------


class TestFilters:
    """Each scenario filter narrows the historical set independently."""

    def test_event_type_filter(self) -> None:
        """Only events of the requested category are considered."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, event_type=EventCategory.LISTING),
            _make_historical_event(1, event_type=EventCategory.TOKEN_BURN),
        ]
        matched = engine._filter_historical_events(
            _make_scenario(event_type=EventCategory.TOKEN_BURN), events
        )
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_exchange_filter(self) -> None:
        """The exchange filter matches the event source, case-insensitively."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, source="binance"),
            _make_historical_event(1, source="Kraken"),
        ]
        matched = engine._filter_historical_events(_make_scenario(exchange="kraken"), events)
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_exchange_tier_filter(self) -> None:
        """With no exchange named, the tier filter applies on its own."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, exchange_tier=1),
            _make_historical_event(1, exchange_tier=2),
        ]
        matched = engine._filter_historical_events(_make_scenario(exchange_tier=2), events)
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_sector_filter(self) -> None:
        """The sector filter compares the feature vector's sector."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, sector="ai"),
            _make_historical_event(1, sector="DeFi"),
        ]
        matched = engine._filter_historical_events(_make_scenario(sector="defi"), events)
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_blockchain_filter(self) -> None:
        """The blockchain filter compares the feature vector's blockchain."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, blockchain="ethereum"),
            _make_historical_event(1, blockchain="solana"),
        ]
        matched = engine._filter_historical_events(_make_scenario(blockchain="solana"), events)
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_market_cap_category_filter(self) -> None:
        """The market-cap bucket filter is exact (case-insensitive)."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, market_cap_category="mid"),
            _make_historical_event(1, market_cap_category="large"),
        ]
        matched = engine._filter_historical_events(
            _make_scenario(market_cap_category="large"), events
        )
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_token_age_filter_uses_30_percent_band(self) -> None:
        """Token age matches within +/-30% of the requested age."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, days_since_launch=100),  # inside 70..130
            _make_historical_event(1, days_since_launch=130),  # boundary, inside
            _make_historical_event(2, days_since_launch=200),  # outside
            _make_historical_event(3, days_since_launch=None),  # unknown -> rejected
        ]
        matched = engine._filter_historical_events(_make_scenario(token_age_days=100), events)
        assert [e.event.token_symbol for e in matched] == ["TKN0", "TKN1"]

    def test_regime_filter_with_real_regime_engine(self) -> None:
        """A reachable regime (EUPHORIA) filters via the real regime engine.

        The real engine derives EUPHORIA from a >+15% BTC 24h move, which is
        available in the event's market context.
        """
        engine = _make_engine()
        events = [
            _make_historical_event(i, btc_24h_change=20.0 if i % 2 == 0 else None) for i in range(6)
        ]
        matched = engine._filter_historical_events(
            _make_scenario(market_regime=MarketRegime.EUPHORIA), events
        )
        assert len(matched) == 3
        assert [e.event.token_symbol for e in matched] == ["TKN0", "TKN2", "TKN4"]

    def test_bull_regime_is_unreachable_with_real_engine(self) -> None:
        """Documented limitation: BULL/BEAR need btc_price_7d_ago.

        run_scenario does not supply it, so the real engine can never classify
        BULL and a BULL scenario matches nothing. Recorded as a known gap in
        ADR-015; tests that need BULL inject a deterministic regime engine.
        """
        engine = _make_engine()
        events = [_make_historical_event(i) for i in range(4)]
        matched = engine._filter_historical_events(
            _make_scenario(market_regime=MarketRegime.BULL), events
        )
        assert matched == []

    def test_combined_filters_through_run_scenario(self) -> None:
        """Exchange + tier + sector + regime together select one event."""
        engine = _make_engine()
        events = [
            # Matches everything.
            _make_historical_event(
                0, source="binance", exchange_tier=1, sector="ai", btc_24h_change=20.0
            ),
            # Right regime and sector, wrong exchange/tier.
            _make_historical_event(
                1, source="gate", exchange_tier=3, sector="ai", btc_24h_change=20.0
            ),
            # Right exchange and tier, wrong sector.
            _make_historical_event(
                2, source="binance", exchange_tier=1, sector="gaming", btc_24h_change=20.0
            ),
            # Right exchange, tier and sector, but not euphoric.
            _make_historical_event(3, source="binance", exchange_tier=1, sector="ai"),
        ]
        scenario = _make_scenario(
            name="Binance tier-1 AI listing during euphoria",
            exchange="binance",
            exchange_tier=1,
            sector="ai",
            market_regime=MarketRegime.EUPHORIA,
        )

        result = engine.run_scenario(scenario, events)

        assert result.matching_events == 1
        assert result.similar_events[0].event_id == "evt-0"
        assert result.regime_context == "euphoria"


class TestCustomFilters:
    """custom_filters resolve against the feature vector, then raw_data."""

    def test_feature_vector_key_is_matched(self) -> None:
        """A key present on the feature vector is compared against it."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, sector="ai"),
            _make_historical_event(1, sector="defi"),
        ]
        matched = engine._filter_historical_events(
            _make_scenario(custom_filters={"sector": "defi"}), events
        )
        assert [e.event.token_symbol for e in matched] == ["TKN1"]

    def test_raw_data_fallback(self) -> None:
        """A key absent from the feature vector falls back to raw_data."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, raw_data={"investor_type": "vc"}),
            _make_historical_event(1, raw_data={"investor_type": "team"}),
            _make_historical_event(2, raw_data=None),
        ]
        matched = engine._filter_historical_events(
            _make_scenario(custom_filters={"investor_type": "vc"}), events
        )
        assert [e.event.token_symbol for e in matched] == ["TKN0"]

    def test_unlock_scenario_filters_by_investor_type(self) -> None:
        """Regression: create_unlock_scenario(investor_type=...) must match.

        investor_type only exists in raw_data, so before the raw_data fallback
        this scenario matched 0 of 5 real unlock events.
        """
        engine = _make_engine()
        events = [
            _make_historical_event(
                i,
                event_type=EventCategory.TOKEN_UNLOCK,
                raw_data={"investor_type": "vc"},
            )
            for i in range(5)
        ]
        scenario = create_unlock_scenario(unlock_pct=15.0, investor_type="vc")

        result = engine.run_scenario(scenario, events)

        assert result.matching_events == 5

    def test_unlock_scenario_rejects_other_investor_types(self) -> None:
        """The fallback still discriminates: team unlocks are not vc unlocks."""
        engine = _make_engine()
        events = [
            _make_historical_event(
                i,
                event_type=EventCategory.TOKEN_UNLOCK,
                raw_data={"investor_type": "team"},
            )
            for i in range(5)
        ]
        result = engine.run_scenario(create_unlock_scenario(investor_type="vc"), events)
        assert result.matching_events == 0

    def test_burn_scenario_matches_burn_events(self) -> None:
        """Regression: create_burn_scenario(burn_pct=...) must match burns.

        burn_pct used to be injected as a custom filter, which no feature vector
        or data source carries, so this scenario matched 0 of 5 real burns.
        """
        engine = _make_engine()
        events = [_make_historical_event(i, event_type=EventCategory.TOKEN_BURN) for i in range(5)]

        result = engine.run_scenario(create_burn_scenario(burn_pct=5.0), events)

        assert result.matching_events == 5


# ---------------------------------------------------------------------------
# Tests: edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Degenerate inputs must not raise."""

    def test_empty_historical_data(self) -> None:
        """An empty historical set behaves like a zero-match scenario."""
        engine = _make_engine()
        result = engine.run_scenario(_make_scenario(), [])

        assert result.matching_events == 0
        assert result.similar_events == []
        assert result.win_rate == 0.0
        assert result.risk_assessment == "low"
        assert 0.5 < result.confidence < 0.6

    def test_single_matching_event(self) -> None:
        """One match yields a fully populated, if thin, result."""
        engine = _make_engine()
        result = engine.run_scenario(
            _make_scenario(exchange="binance"),
            [_make_historical_event(0, return_pct=12.0)],
        )

        assert result.matching_events == 1
        assert len(result.similar_events) == 1
        assert result.win_rate == 100.0
        assert result.avg_return_24h == pytest.approx(12.0)
        assert result.max_gain == pytest.approx(12.0)
        assert result.max_loss == pytest.approx(12.0)
        assert result.probability_distribution.sample_size == 1

    def test_all_outcomes_identical(self) -> None:
        """Identical outcomes give a degenerate but consistent distribution."""
        engine = _make_engine()
        events = [_make_historical_event(i, return_pct=0.0, outcome="neutral") for i in range(5)]
        result = engine.run_scenario(_make_scenario(exchange="binance"), events)

        assert result.matching_events == 5
        assert result.probability_distribution.neutral_pct == 100.0
        assert result.probability_distribution.pump_pct == 0.0
        assert result.probability_distribution.dump_pct == 0.0
        assert result.probability_distribution.average_return == 0.0
        assert result.win_rate == 0.0
        assert result.avg_return_24h == 0.0
        assert result.risk_assessment == "low"

    def test_scenario_with_no_filters_matches_by_event_type_only(self) -> None:
        """An unconstrained scenario still gates on the event type."""
        engine = _make_engine()
        events = [
            _make_historical_event(0, source="gate", exchange_tier=3, sector="gaming"),
            _make_historical_event(1, event_type=EventCategory.AIRDROP),
        ]
        result = engine.run_scenario(_make_scenario(), events)

        assert result.matching_events == 1


# ---------------------------------------------------------------------------
# Tests: No LLM Calls Verification (AST Scan)
# ---------------------------------------------------------------------------


class TestNoLLMCalls:
    """Verify no LLM/AI imports or calls exist in the scenario module."""

    def test_no_llm_imports_in_scenario(self) -> None:
        """AST scan to verify no LLM-related imports in scenario.py."""
        tree = ast.parse(SCENARIO_SOURCE.read_text())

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

    def test_no_llm_string_references_in_scenario(self) -> None:
        """Verify no LLM provider string literals in scenario.py source."""
        source = SCENARIO_SOURCE.read_text().lower()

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
            ), f"Forbidden string reference found in scenario.py: {forbidden}"

    def test_no_async_api_calls_to_llm_providers(self) -> None:
        """AST scan for function calls that might be LLM API calls."""
        tree = ast.parse(SCENARIO_SOURCE.read_text())

        forbidden_call_patterns = {
            "chat",
            "completion",
            "completions",
            "generate",
            "invoke",
            "create_message",
            "messages_create",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr.lower()
                assert (
                    attr not in forbidden_call_patterns
                ), f"Suspicious LLM-style call found in scenario.py: {attr}"
