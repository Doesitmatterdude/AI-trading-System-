"""Market Regime Engine for classifying market states.

Implements deterministic, rule-based classification of market regimes
based on BTC price changes, volatility metrics, and trend analysis.
Each historical event can be labeled with its corresponding regime.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from hermes.core.logging import get_logger
from hermes.plugins.research_engine.models import MarketContext, ResearchEvent

logger = get_logger(module="market_regime")


class MarketRegime(StrEnum):
    """Market regime classifications.

    Eight distinct market states used to contextualize events
    and adjust confidence/similarity calculations.
    """

    BULL = "bull"
    BEAR = "bear"
    SIDEWAYS = "sideways"
    RECOVERY = "recovery"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"
    PANIC = "panic"
    EUPHORIA = "euphoria"


@dataclass
class RegimeClassification:
    """Result of a market regime classification.

    Attributes:
        regime: The classified market regime.
        confidence: Confidence in the classification (0.0 to 1.0).
        evidence: List of supporting factors for the classification.
    """

    regime: MarketRegime
    confidence: float
    evidence: list[str] = field(default_factory=list)


class MarketRegimeEngine:
    """Deterministic engine for classifying market regimes.

    Classification priority (highest to lowest):
    1. PANIC / EUPHORIA (24h extremes)
    2. HIGH_VOLATILITY / LOW_VOLATILITY (volatility extremes)
    3. RECOVERY (transition from BEAR)
    4. BULL / BEAR (7-day trend)
    5. SIDEWAYS (default when no strong signal)

    All classification is rule-based with no LLM or AI calls.
    """

    def __init__(self) -> None:
        """Initialize the market regime engine."""
        logger.info("market_regime_engine_initialized")

    def classify(
        self,
        market_context: MarketContext,
        btc_price_7d_ago: float | None = None,
        historical_volatility: list[float] | None = None,
        previous_regime: MarketRegime | None = None,
    ) -> RegimeClassification:
        """Classify the current market regime from context data.

        Uses a priority-based rule system:
        1. Check for PANIC/EUPHORIA (24h extreme moves)
        2. Check for HIGH_VOLATILITY/LOW_VOLATILITY
        3. Check for RECOVERY (after BEAR)
        4. Check for BULL/BEAR (7-day change)
        5. Default to SIDEWAYS

        Args:
            market_context: Current market snapshot with BTC price and volatility.
            btc_price_7d_ago: BTC price 7 days ago for computing 7-day change.
            historical_volatility: List of historical volatility values for std dev computation.
            previous_regime: The previous market regime (used for RECOVERY detection).

        Returns:
            RegimeClassification with regime, confidence, and evidence.
        """
        btc_price = self._to_float(market_context.btc_price)

        # Compute 7-day BTC change percentage
        btc_7d_change: float | None = None
        if btc_price is not None and btc_price_7d_ago is not None and btc_price_7d_ago > 0:
            btc_7d_change = ((btc_price - btc_price_7d_ago) / btc_price_7d_ago) * 100.0

        # Compute 24h change from market context volatility or raw data
        btc_24h_change: float | None = self._extract_24h_change(market_context)

        # Current volatility
        current_volatility = self._to_float(market_context.volatility)

        # Compute volatility stats
        vol_mean: float | None = None
        vol_std: float | None = None
        if historical_volatility and len(historical_volatility) >= 2:
            vol_mean = statistics.mean(historical_volatility)
            vol_std = statistics.stdev(historical_volatility)

        # Priority 1: PANIC / EUPHORIA (24h extremes)
        if btc_24h_change is not None:
            if btc_24h_change < -15.0:
                evidence = [
                    f"BTC 24h change: {btc_24h_change:.2f}% (threshold: < -15%)",
                    "Extreme negative 24h move detected",
                ]
                logger.info("regime_classified", regime="panic", btc_24h_change=btc_24h_change)
                return RegimeClassification(
                    regime=MarketRegime.PANIC,
                    confidence=min(1.0, abs(btc_24h_change) / 20.0),
                    evidence=evidence,
                )

            if btc_24h_change > 15.0:
                evidence = [
                    f"BTC 24h change: +{btc_24h_change:.2f}% (threshold: > +15%)",
                    "Extreme positive 24h move detected",
                ]
                logger.info("regime_classified", regime="euphoria", btc_24h_change=btc_24h_change)
                return RegimeClassification(
                    regime=MarketRegime.EUPHORIA,
                    confidence=min(1.0, btc_24h_change / 20.0),
                    evidence=evidence,
                )

        # Priority 2: HIGH_VOLATILITY / LOW_VOLATILITY
        if (
            current_volatility is not None
            and vol_mean is not None
            and vol_std is not None
            and vol_std > 0
        ):
            vol_z_score = (current_volatility - vol_mean) / vol_std

            if vol_z_score > 2.0:
                evidence = [
                    f"Current volatility: {current_volatility:.4f}",
                    f"Volatility z-score: {vol_z_score:.2f} (threshold: > 2.0 std devs)",
                    f"Historical mean: {vol_mean:.4f}, std: {vol_std:.4f}",
                ]
                logger.info("regime_classified", regime="high_volatility", vol_z_score=vol_z_score)
                return RegimeClassification(
                    regime=MarketRegime.HIGH_VOLATILITY,
                    confidence=min(1.0, vol_z_score / 3.0),
                    evidence=evidence,
                )

            if vol_z_score < -0.5:
                evidence = [
                    f"Current volatility: {current_volatility:.4f}",
                    f"Volatility z-score: {vol_z_score:.2f} (threshold: < -0.5 std devs)",
                    f"Historical mean: {vol_mean:.4f}, std: {vol_std:.4f}",
                ]
                logger.info("regime_classified", regime="low_volatility", vol_z_score=vol_z_score)
                return RegimeClassification(
                    regime=MarketRegime.LOW_VOLATILITY,
                    confidence=min(1.0, abs(vol_z_score) / 1.5),
                    evidence=evidence,
                )

        # Priority 3: RECOVERY (after BEAR with positive momentum)
        if btc_7d_change is not None and previous_regime == MarketRegime.BEAR:
            if btc_7d_change > 5.0:
                evidence = [
                    f"BTC 7d change: +{btc_7d_change:.2f}% (threshold: > +5% after BEAR)",
                    "Previous regime was BEAR, now showing recovery",
                ]
                logger.info("regime_classified", regime="recovery", btc_7d_change=btc_7d_change)
                return RegimeClassification(
                    regime=MarketRegime.RECOVERY,
                    confidence=min(1.0, btc_7d_change / 15.0),
                    evidence=evidence,
                )

        # Priority 4: BULL / BEAR (7-day trend)
        if btc_7d_change is not None:
            if btc_7d_change > 10.0:
                evidence = [
                    f"BTC 7d change: +{btc_7d_change:.2f}% (threshold: > +10%)",
                    "Strong upward 7-day trend",
                ]
                logger.info("regime_classified", regime="bull", btc_7d_change=btc_7d_change)
                return RegimeClassification(
                    regime=MarketRegime.BULL,
                    confidence=min(1.0, btc_7d_change / 20.0),
                    evidence=evidence,
                )

            if btc_7d_change < -10.0:
                evidence = [
                    f"BTC 7d change: {btc_7d_change:.2f}% (threshold: < -10%)",
                    "Strong downward 7-day trend",
                ]
                logger.info("regime_classified", regime="bear", btc_7d_change=btc_7d_change)
                return RegimeClassification(
                    regime=MarketRegime.BEAR,
                    confidence=min(1.0, abs(btc_7d_change) / 20.0),
                    evidence=evidence,
                )

        # Priority 5: SIDEWAYS (default)
        evidence_parts: list[str] = []
        if btc_7d_change is not None:
            evidence_parts.append(f"BTC 7d change: {btc_7d_change:+.2f}% (within -3% to +3% range)")
        else:
            evidence_parts.append("Insufficient data for trend classification")
        evidence_parts.append("No strong directional signal detected")

        logger.info("regime_classified", regime="sideways", btc_7d_change=btc_7d_change)
        return RegimeClassification(
            regime=MarketRegime.SIDEWAYS,
            confidence=0.5 if btc_7d_change is not None and -3.0 <= btc_7d_change <= 3.0 else 0.3,
            evidence=evidence_parts,
        )

    def label_event(
        self,
        event: ResearchEvent,
        market_context: MarketContext,
        btc_price_7d_ago: float | None = None,
        historical_volatility: list[float] | None = None,
        previous_regime: MarketRegime | None = None,
    ) -> MarketRegime:
        """Label a historical event with its market regime.

        Convenience method that classifies the regime and returns just the enum value.

        Args:
            event: The research event to label.
            market_context: Market context at the time of the event.
            btc_price_7d_ago: BTC price 7 days before the event.
            historical_volatility: Historical volatility values for context.
            previous_regime: The previous market regime.

        Returns:
            The MarketRegime enum value for this event's context.
        """
        classification = self.classify(
            market_context=market_context,
            btc_price_7d_ago=btc_price_7d_ago,
            historical_volatility=historical_volatility,
            previous_regime=previous_regime,
        )
        logger.debug(
            "event_labeled",
            event_type=str(event.event_type),
            token=event.token_symbol,
            regime=str(classification.regime),
        )
        return classification.regime

    @staticmethod
    def _to_float(value: Any) -> float | None:
        """Safely convert a value to float, returning None on failure."""
        if value is None:
            return None
        try:
            return float(value)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _extract_24h_change(market_context: MarketContext) -> float | None:
        """Extract 24h BTC change from market context raw data.

        Looks for btc_24h_change in the raw_data or funding_rates dict,
        as this is typically stored there by the market snapshot collector.
        """
        # Check funding_rates dict for btc_24h_change key
        if market_context.funding_rates and isinstance(market_context.funding_rates, dict):
            change = market_context.funding_rates.get("btc_24h_change")
            if change is not None:
                try:
                    return float(change)
                except (ValueError, TypeError):
                    pass
        return None
