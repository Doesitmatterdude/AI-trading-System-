"""Scenario Engine for Hermes platform.

Answers "What if?" questions by simulating hypothetical events against
historical data. Filters historical events matching scenario parameters,
computes similarity, probability distributions, impact statistics,
confidence scores, and structured explanations.

Examples:
- "What happens if Binance lists TOKEN X?"
- "What if a 15% token unlock occurs during a bear market?"
- "What if BTC is above its 200-day moving average when a mainnet launches?"
- "What if a tier-1 exchange lists an AI sector token during euphoria?"

NO prediction -- only historical analysis of analogous situations.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from hermes.core.logging import get_logger
from hermes.plugins.research_engine.confidence import (
    ConfidenceEngine,
)
from hermes.plugins.research_engine.correlation import (
    CorrelationEngine,
    CorrelationEvent,
)
from hermes.plugins.research_engine.explainability import (
    Explanation,
    ExplanationBuilder,
)
from hermes.plugins.research_engine.impact import (
    EventImpactEngine,
    HistoricalOutcome,
)
from hermes.plugins.research_engine.models import (
    EventCategory,
    FeatureVector,
    ResearchEvent,
)
from hermes.plugins.research_engine.regime import (
    MarketRegime,
    MarketRegimeEngine,
    RegimeClassification,
)
from hermes.plugins.research_engine.replay import HistoricalReplayEvent
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
    SimilarityEngine,
)

logger = get_logger(module="scenario_engine")


@dataclass
class ScenarioDefinition:
    """Definition of a hypothetical scenario for simulation.

    Attributes:
        scenario_id: Unique identifier (UUID).
        name: Human-readable scenario name.
        event_type: The event category to simulate.
        exchange: Specific exchange name, or None for any.
        exchange_tier: Exchange tier (1, 2, or 3), or None for any.
        market_regime: Specific market regime, or None for any.
        sector: Token sector (e.g., "ai", "defi", "gaming"), or None for any.
        blockchain: Blockchain network (e.g., "ethereum", "solana"), or None for any.
        token_age_days: Approximate age of the token in days, or None for any.
        market_cap_category: Market cap bucket, or None for any.
        unlock_percentage: For unlock scenarios, percentage of supply, or None.
        custom_filters: Additional factor filters as key-value pairs.
    """

    scenario_id: str
    name: str
    event_type: EventCategory
    exchange: str | None = None
    exchange_tier: int | None = None
    market_regime: MarketRegime | None = None
    sector: str | None = None
    blockchain: str | None = None
    token_age_days: int | None = None
    market_cap_category: str | None = None
    unlock_percentage: float | None = None
    custom_filters: dict[str, str] = field(default_factory=dict)


@dataclass
class ScenarioResult:
    """Complete result of running a scenario simulation.

    Attributes:
        scenario: The scenario definition that was simulated.
        matching_events: How many historical events matched the scenario.
        similar_events: Top K most similar real events.
        probability_distribution: Pump/dump/neutral probability distribution.
        avg_return_24h: Average 24-hour return from matching events.
        avg_return_7d: Average 7-day return from matching events.
        win_rate: Percentage of matching events with positive return.
        max_gain: Maximum observed gain from matching events.
        max_loss: Maximum observed loss from matching events.
        regime_context: The market regime used for the scenario.
        confidence: Confidence score based on sample size and data quality.
        explanation: Structured explanation from ExplainabilityEngine.
        comparable_scenarios: IDs of similar predefined scenarios.
        risk_assessment: Risk level ("low", "medium", "high", "extreme").
        timestamp: When the scenario was run.
    """

    scenario: ScenarioDefinition
    matching_events: int
    similar_events: list[SimilarEvent]
    probability_distribution: ProbabilityDistribution
    avg_return_24h: float
    avg_return_7d: float
    win_rate: float
    max_gain: float
    max_loss: float
    regime_context: str
    confidence: float
    explanation: Explanation
    comparable_scenarios: list[str]
    risk_assessment: str
    timestamp: datetime


class ScenarioEngine:
    """Engine for simulating hypothetical event scenarios against historical data.

    Accepts a ScenarioDefinition, filters historical events to find analogous
    situations, computes similarity and probability distributions, impact stats,
    confidence, explanations, and risk assessment.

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
    ) -> None:
        """Initialize the Scenario Engine with all sub-engine dependencies.

        Args:
            similarity_engine: Engine for finding similar historical events.
            regime_engine: Engine for classifying market regimes.
            confidence_engine: Engine for computing confidence scores.
            impact_engine: Engine for computing event impact profiles.
            correlation_engine: Engine for multi-factor correlation analysis.
            explainability_builder: Builder for structured explanations.
        """
        self._similarity_engine = similarity_engine
        self._regime_engine = regime_engine
        self._confidence_engine = confidence_engine
        self._impact_engine = impact_engine
        self._correlation_engine = correlation_engine
        self._explainability_builder = explainability_builder
        logger.info("scenario_engine_initialized")

    def run_scenario(
        self,
        scenario: ScenarioDefinition,
        historical_events: list[HistoricalReplayEvent],
    ) -> ScenarioResult:
        """Run a scenario simulation against historical data.

        Steps:
        1. Filter historical events matching the scenario parameters.
        2. Build a synthetic FeatureVector for the scenario.
        3. Use similarity engine to find the most similar events.
        4. Compute probability distribution from matching events.
        5. Compute impact statistics (avg return, win rate, max gain/loss).
        6. Assess confidence based on sample size.
        7. Build explanation via explainability builder.
        8. Assess risk level based on max loss, volatility, and dump probability.
        9. Return complete ScenarioResult.

        Args:
            scenario: The hypothetical scenario to simulate.
            historical_events: List of historical events with known outcomes.

        Returns:
            ScenarioResult with full analysis of the scenario.
        """
        logger.info(
            "scenario_run_started",
            scenario_id=scenario.scenario_id,
            scenario_name=scenario.name,
            event_type=scenario.event_type.value,
        )

        # Step 1: Filter historical events matching scenario parameters
        filtered_events = self._filter_historical_events(scenario, historical_events)
        matching_count = len(filtered_events)

        logger.debug(
            "scenario_events_filtered",
            scenario_id=scenario.scenario_id,
            total_events=len(historical_events),
            matching_events=matching_count,
        )

        # Step 2: Build a synthetic FeatureVector for the scenario
        scenario_vector = self._build_scenario_feature_vector(scenario)

        # Step 3: Find similar events from filtered set
        historical_vectors = [e.feature_vector for e in filtered_events]
        outcomes_map = {e.feature_vector.event_id: e.actual_outcome for e in filtered_events}

        similar_events = self._similarity_engine.find_similar(
            target=scenario_vector,
            historical=historical_vectors,
            k=min(10, len(historical_vectors)),
            outcomes=outcomes_map,
        )

        # Step 4: Compute probability distribution
        probability_distribution = self._similarity_engine.compute_probability_distribution(
            similar_events
        )

        # Step 5: Compute impact statistics from filtered events
        avg_return_24h, avg_return_7d, win_rate, max_gain, max_loss = self._compute_impact_stats(
            filtered_events
        )

        # Step 6: Compute confidence based on sample size
        confidence_assessment = self._confidence_engine.compute_confidence(
            data_age_hours=0.0,
            sources=["historical_replay"],
            corroborating_sources=1,
            historical_accuracy=0.5,
            sample_size=matching_count,
        )
        confidence = confidence_assessment.confidence

        # Determine regime context
        regime_context = scenario.market_regime.value if scenario.market_regime else "any"

        # Step 7: Build explanation
        # Build correlation events for context
        correlation_events = [
            CorrelationEvent(
                event_type=e.event.event_type.value,
                market_regime=regime_context,
                exchange_tier=e.feature_vector.exchange_tier or 2,
                sector=e.feature_vector.sector,
                blockchain=e.feature_vector.blockchain,
                return_24h=e.actual_return_pct,
            )
            for e in filtered_events
        ]

        factors: dict[str, str] = {"event_type": scenario.event_type.value}
        if scenario.market_regime is not None:
            factors["market_regime"] = scenario.market_regime.value

        correlation_result = self._correlation_engine.compute_correlation(
            events=correlation_events,
            factors=factors,
        )

        # Build impact profile from filtered events for explanation
        historical_outcomes = [
            HistoricalOutcome(
                event_type=e.event.event_type,
                exchange_tier=e.feature_vector.exchange_tier or 2,
                market_regime=regime_context,
                return_1h=e.actual_return_pct * 0.3,
                return_4h=e.actual_return_pct * 0.6,
                return_24h=e.actual_return_pct,
                return_7d=e.actual_return_pct * 1.5,
            )
            for e in filtered_events
        ]

        impact_profiles = self._impact_engine.compute_profiles(historical_outcomes)
        impact_profile = impact_profiles[0] if impact_profiles else None

        # Classify regime for explanation
        regime_classification = RegimeClassification(
            regime=scenario.market_regime or MarketRegime.SIDEWAYS,
            confidence=0.8 if scenario.market_regime else 0.5,
            evidence=[f"Scenario assumes {regime_context} regime"],
        )

        explanation = self._explainability_builder.build_composite_explanation(
            similar_events=similar_events,
            probability_distribution=probability_distribution,
            impact_profile=impact_profile,
            current_event=ResearchEvent(
                event_type=scenario.event_type,
                token_symbol="SCENARIO",
                title=scenario.name,
                source=scenario.exchange or "",
            ),
            correlation_result=correlation_result,
            regime_classification=regime_classification,
            confidence_assessment=confidence_assessment,
        )

        # Step 8: Assess risk level
        dump_pct = probability_distribution.dump_pct
        risk_assessment = self._assess_risk(max_loss, dump_pct)

        # Step 9: Build and return ScenarioResult
        result = ScenarioResult(
            scenario=scenario,
            matching_events=matching_count,
            similar_events=similar_events,
            probability_distribution=probability_distribution,
            avg_return_24h=avg_return_24h,
            avg_return_7d=avg_return_7d,
            win_rate=win_rate,
            max_gain=max_gain,
            max_loss=max_loss,
            regime_context=regime_context,
            confidence=confidence,
            explanation=explanation,
            comparable_scenarios=[],
            risk_assessment=risk_assessment,
            timestamp=datetime.now(UTC),
        )

        logger.info(
            "scenario_run_completed",
            scenario_id=scenario.scenario_id,
            matching_events=matching_count,
            win_rate=win_rate,
            risk_assessment=risk_assessment,
            confidence=confidence,
        )

        return result

    def run_batch_scenarios(
        self,
        scenarios: list[ScenarioDefinition],
        historical_events: list[HistoricalReplayEvent],
    ) -> list[ScenarioResult]:
        """Run multiple scenarios against historical data.

        Iterates over each scenario definition and runs it individually.

        Args:
            scenarios: List of scenario definitions to simulate.
            historical_events: List of historical events with known outcomes.

        Returns:
            List of ScenarioResult, one per scenario.
        """
        logger.info(
            "batch_scenarios_started",
            scenario_count=len(scenarios),
            historical_events=len(historical_events),
        )

        results: list[ScenarioResult] = []
        for scenario in scenarios:
            result = self.run_scenario(scenario, historical_events)
            results.append(result)

        logger.info(
            "batch_scenarios_completed",
            scenario_count=len(scenarios),
            results_count=len(results),
        )

        return results

    def compare_scenarios(
        self,
        results: list[ScenarioResult],
    ) -> dict[str, Any]:
        """Compare multiple scenario results side-by-side.

        Produces rankings by win rate, risk/reward, evidence count,
        and confidence-weighted expected return.

        Args:
            results: List of completed ScenarioResult objects.

        Returns:
            Dictionary with comparison rankings and side-by-side data.
        """
        if not results:
            return {
                "highest_win_rate": None,
                "best_risk_reward": None,
                "most_evidence": None,
                "confidence_weighted_ranking": [],
                "side_by_side": [],
            }

        # Highest win rate
        highest_wr = max(results, key=lambda r: r.win_rate)

        # Best risk/reward ratio: avg_return_24h / abs(max_loss)
        # Avoid division by zero
        def risk_reward_ratio(r: ScenarioResult) -> float:
            abs_loss = abs(r.max_loss) if r.max_loss != 0.0 else 1.0
            return r.avg_return_24h / abs_loss

        best_rr = max(results, key=risk_reward_ratio)

        # Most evidence (most matching historical events)
        most_ev = max(results, key=lambda r: r.matching_events)

        # Confidence-weighted expected return ranking
        confidence_weighted: list[tuple[str, float]] = [
            (r.scenario.name, r.confidence * r.avg_return_24h) for r in results
        ]
        confidence_weighted.sort(key=lambda x: x[1], reverse=True)

        # Side-by-side comparison
        side_by_side: list[dict[str, Any]] = []
        for r in results:
            side_by_side.append(
                {
                    "scenario_name": r.scenario.name,
                    "scenario_id": r.scenario.scenario_id,
                    "matching_events": r.matching_events,
                    "win_rate": r.win_rate,
                    "avg_return_24h": r.avg_return_24h,
                    "avg_return_7d": r.avg_return_7d,
                    "max_gain": r.max_gain,
                    "max_loss": r.max_loss,
                    "confidence": r.confidence,
                    "risk_assessment": r.risk_assessment,
                    "regime_context": r.regime_context,
                }
            )

        comparison: dict[str, Any] = {
            "highest_win_rate": highest_wr.scenario.name,
            "best_risk_reward": best_rr.scenario.name,
            "most_evidence": most_ev.scenario.name,
            "confidence_weighted_ranking": confidence_weighted,
            "side_by_side": side_by_side,
        }

        logger.info(
            "scenarios_compared",
            scenario_count=len(results),
            highest_win_rate=highest_wr.scenario.name,
            best_risk_reward=best_rr.scenario.name,
            most_evidence=most_ev.scenario.name,
        )

        return comparison

    def _filter_historical_events(
        self,
        scenario: ScenarioDefinition,
        events: list[HistoricalReplayEvent],
    ) -> list[HistoricalReplayEvent]:
        """Filter historical events that match the scenario parameters.

        Applies filters for event_type, exchange/exchange_tier, regime,
        sector, blockchain, market_cap_category, token_age_days, and
        custom_filters.

        Args:
            scenario: The scenario definition with filter criteria.
            events: All available historical events.

        Returns:
            Filtered list of events matching the scenario parameters.
        """
        filtered: list[HistoricalReplayEvent] = []

        for event in events:
            # Event type must match
            if event.event.event_type != scenario.event_type:
                continue

            # Exchange filter: match exact exchange or same tier
            if scenario.exchange is not None:
                event_source = event.event.source or ""
                event_tier = event.feature_vector.exchange_tier
                if event_source.lower() != scenario.exchange.lower():
                    # Check if same exchange tier
                    if scenario.exchange_tier is not None and event_tier != scenario.exchange_tier:
                        continue
                    elif scenario.exchange_tier is None:
                        continue

            # Exchange tier filter (when no specific exchange is specified)
            if scenario.exchange is None and scenario.exchange_tier is not None:
                if event.feature_vector.exchange_tier != scenario.exchange_tier:
                    continue

            # Market regime filter
            if scenario.market_regime is not None:
                regime_classification = self._regime_engine.classify(
                    market_context=event.market_context,
                )
                if regime_classification.regime != scenario.market_regime:
                    continue

            # Sector filter
            if scenario.sector is not None:
                event_sector = event.feature_vector.sector or ""
                if event_sector.lower() != scenario.sector.lower():
                    continue

            # Blockchain filter
            if scenario.blockchain is not None:
                event_blockchain = event.feature_vector.blockchain or ""
                if event_blockchain.lower() != scenario.blockchain.lower():
                    continue

            # Market cap category filter
            if scenario.market_cap_category is not None:
                event_cap = event.feature_vector.market_cap_category or ""
                if event_cap.lower() != scenario.market_cap_category.lower():
                    continue

            # Token age filter: within +/-30% range
            if scenario.token_age_days is not None:
                event_age = event.feature_vector.days_since_launch
                if event_age is None:
                    continue
                lower_bound = scenario.token_age_days * 0.7
                upper_bound = scenario.token_age_days * 1.3
                if not (lower_bound <= event_age <= upper_bound):
                    continue

            # Custom filters: resolve each key against the feature vector
            # first, then fall back to the event's raw_data payload. Categorical
            # attributes such as investor_type only ever live in raw_data, so
            # looking at the feature vector alone rejected every event.
            if scenario.custom_filters:
                skip = False
                for key, value in scenario.custom_filters.items():
                    attr_val = getattr(event.feature_vector, key, None)
                    if attr_val is None:
                        raw_data = event.event.raw_data or {}
                        attr_val = raw_data.get(key)
                    if attr_val is None:
                        skip = True
                        break
                    if str(attr_val).lower() != value.lower():
                        skip = True
                        break
                if skip:
                    continue

            filtered.append(event)

        return filtered

    def _build_scenario_feature_vector(
        self,
        scenario: ScenarioDefinition,
    ) -> FeatureVector:
        """Build a synthetic FeatureVector from a ScenarioDefinition.

        Creates a feature vector representing the hypothetical scenario
        for use in similarity comparison against historical events.

        Args:
            scenario: The scenario definition to convert.

        Returns:
            FeatureVector with fields populated from the scenario.
        """
        return FeatureVector(
            event_id=scenario.scenario_id,
            days_since_launch=scenario.token_age_days,
            market_cap_category=scenario.market_cap_category,
            fdv_ratio=None,
            liquidity_score=None,
            exchange_tier=scenario.exchange_tier,
            btc_trend=(
                scenario.market_regime.value
                if scenario.market_regime in (MarketRegime.BULL, MarketRegime.BEAR)
                else None
            ),
            volume_change=None,
            volatility=None,
            event_type=scenario.event_type.value,
            sector=scenario.sector,
            blockchain=scenario.blockchain,
            community_score=None,
            developer_activity=None,
        )

    def _compute_impact_stats(
        self,
        events: list[HistoricalReplayEvent],
    ) -> tuple[float, float, float, float, float]:
        """Compute impact statistics from filtered historical events.

        Computes average 24h return, average 7d return, win rate,
        maximum gain, and maximum loss from actual return percentages.

        Args:
            events: Filtered historical events.

        Returns:
            Tuple of (avg_return_24h, avg_return_7d, win_rate, max_gain, max_loss).
        """
        if not events:
            return 0.0, 0.0, 0.0, 0.0, 0.0

        returns_24h = [e.actual_return_pct for e in events]

        # Estimate 7d return as 1.5x of 24h return (consistent with replay engine pattern)
        returns_7d = [r * 1.5 for r in returns_24h]

        avg_return_24h = sum(returns_24h) / len(returns_24h)
        avg_return_7d = sum(returns_7d) / len(returns_7d)

        # Win rate: percentage with positive 24h return
        positive_count = sum(1 for r in returns_24h if r > 0.0)
        win_rate = (positive_count / len(returns_24h)) * 100.0

        max_gain = max(returns_24h)
        max_loss = min(returns_24h)

        return avg_return_24h, avg_return_7d, win_rate, max_gain, max_loss

    @staticmethod
    def _assess_risk(max_loss: float, dump_pct: float) -> str:
        """Assess risk level based on maximum loss and dump probability.

        Evaluates from most severe to least severe:
        - "extreme": max_loss <= -50% OR dump_pct >= 60%
        - "high": max_loss <= -30% OR dump_pct >= 40%
        - "medium": max_loss <= -15% OR dump_pct >= 20%
        - "low": otherwise

        Args:
            max_loss: Maximum observed loss (negative percentage).
            dump_pct: Probability of dump outcome (0-100).

        Returns:
            Risk level string: "low", "medium", "high", or "extreme".
        """
        if max_loss <= -50.0 or dump_pct >= 60.0:
            return "extreme"
        if max_loss <= -30.0 or dump_pct >= 40.0:
            return "high"
        if max_loss <= -15.0 or dump_pct >= 20.0:
            return "medium"
        return "low"


# ---------------------------------------------------------------------------
# Factory functions for built-in scenario templates
# ---------------------------------------------------------------------------


def create_listing_scenario(
    exchange: str | None = None,
    sector: str | None = None,
    regime: MarketRegime | None = None,
) -> ScenarioDefinition:
    """Create a scenario for a token listing event.

    Args:
        exchange: Specific exchange (e.g., "binance"), or None for any.
        sector: Token sector (e.g., "ai", "defi"), or None for any.
        regime: Market regime context, or None for any.

    Returns:
        ScenarioDefinition configured for a listing scenario.
    """
    parts = ["Listing"]
    if exchange:
        parts.insert(0, exchange.capitalize())
    if sector:
        parts.append(f"{sector} token")
    if regime:
        parts.append(f"in {regime.value} market")

    name = " ".join(parts)

    return ScenarioDefinition(
        scenario_id=str(uuid.uuid4()),
        name=name,
        event_type=EventCategory.LISTING,
        exchange=exchange,
        exchange_tier=(
            1 if exchange and exchange.lower() in ("binance", "coinbase", "kraken") else None
        ),
        market_regime=regime,
        sector=sector,
    )


def create_unlock_scenario(
    unlock_pct: float | None = None,
    investor_type: str | None = None,
    regime: MarketRegime | None = None,
) -> ScenarioDefinition:
    """Create a scenario for a token unlock event.

    Args:
        unlock_pct: Percentage of supply being unlocked, or None.
        investor_type: Type of investor (e.g., "vc", "team"), or None.
        regime: Market regime context, or None for any.

    Returns:
        ScenarioDefinition configured for a token unlock scenario.
    """
    parts = ["Token unlock"]
    if unlock_pct is not None:
        parts.append(f"({unlock_pct:.1f}%)")
    if investor_type:
        parts.append(f"from {investor_type}")
    if regime:
        parts.append(f"in {regime.value} market")

    name = " ".join(parts)

    custom_filters: dict[str, str] = {}
    if investor_type:
        custom_filters["investor_type"] = investor_type

    return ScenarioDefinition(
        scenario_id=str(uuid.uuid4()),
        name=name,
        event_type=EventCategory.TOKEN_UNLOCK,
        market_regime=regime,
        unlock_percentage=unlock_pct,
        custom_filters=custom_filters,
    )


def create_burn_scenario(
    burn_pct: float | None = None,
    regime: MarketRegime | None = None,
) -> ScenarioDefinition:
    """Create a scenario for a token burn event.

    Args:
        burn_pct: Percentage of supply being burned, or None.
        regime: Market regime context, or None for any.

    Returns:
        ScenarioDefinition configured for a token burn scenario.
    """
    parts = ["Token burn"]
    if burn_pct is not None:
        parts.append(f"({burn_pct:.1f}%)")
    if regime:
        parts.append(f"in {regime.value} market")

    name = " ".join(parts)

    # burn_pct is a magnitude, not a categorical feature: no feature vector or
    # data source carries that key, so filtering on it could only ever discard
    # every candidate event. It stays in the scenario name for readability.
    return ScenarioDefinition(
        scenario_id=str(uuid.uuid4()),
        name=name,
        event_type=EventCategory.TOKEN_BURN,
        market_regime=regime,
    )


def create_mainnet_scenario(
    blockchain: str | None = None,
    regime: MarketRegime | None = None,
) -> ScenarioDefinition:
    """Create a scenario for a mainnet launch event.

    Args:
        blockchain: Target blockchain (e.g., "ethereum", "solana"), or None.
        regime: Market regime context, or None for any.

    Returns:
        ScenarioDefinition configured for a mainnet launch scenario.
    """
    parts = ["Mainnet launch"]
    if blockchain:
        parts.append(f"on {blockchain}")
    if regime:
        parts.append(f"in {regime.value} market")

    name = " ".join(parts)

    return ScenarioDefinition(
        scenario_id=str(uuid.uuid4()),
        name=name,
        event_type=EventCategory.MAINNET_LAUNCH,
        blockchain=blockchain,
        market_regime=regime,
    )
