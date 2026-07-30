"""Research Notebook Engine for running reusable experiments.

Provides an abstract base class for research experiments and built-in
experiment implementations for common research tasks:
- Exchange comparison (e.g., Bitget vs KuCoin listings)
- Regime comparison (e.g., bull vs bear market outcomes)
- Event type analysis (e.g., all token burns)
- Threshold filtering (e.g., listings with > 20% first-day gains)

All experiments use the SearchEngine for data retrieval and
MetricsRegistry for computing results.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from hermes.core.logging import get_logger
from hermes.core.metrics import MetricResult, MetricsRegistry
from hermes.plugins.research_engine.models import (
    EventCategory,
    SearchQuery,
    SearchResult,
)
from hermes.plugins.research_engine.regime import MarketRegimeEngine
from hermes.plugins.research_engine.search import SearchEngine

logger = get_logger(module="research_notebook")


@dataclass
class ExperimentResult:
    """Result of a research experiment.

    Attributes:
        hypothesis: The hypothesis being tested.
        methodology: Description of how the experiment was conducted.
        results: Raw result data as key-value pairs.
        metrics: List of computed MetricResult instances.
        conclusion: Summary conclusion from the experiment.
    """

    hypothesis: str
    methodology: str
    results: dict[str, Any]
    metrics: list[MetricResult] = field(default_factory=list)
    conclusion: str = ""


class ResearchExperiment(ABC):
    """Abstract base class for research experiments.

    All experiment subclasses must implement the async run() method
    which executes the experiment logic and returns an ExperimentResult.
    """

    @abstractmethod
    async def run(self) -> ExperimentResult:
        """Execute the experiment and return results."""
        ...


class ExchangeComparisonExperiment(ResearchExperiment):
    """Compare listing outcomes between two exchanges.

    Retrieves listings from each exchange via SearchEngine, then
    computes win rate and average return metrics for comparison.
    """

    def __init__(
        self,
        exchange_a: str,
        exchange_b: str,
        search_engine: SearchEngine,
    ) -> None:
        """Initialize the exchange comparison experiment.

        Args:
            exchange_a: First exchange name (e.g., "bitget").
            exchange_b: Second exchange name (e.g., "kucoin").
            search_engine: SearchEngine instance for data retrieval.
        """
        self.exchange_a = exchange_a
        self.exchange_b = exchange_b
        self.search_engine = search_engine

    async def run(self) -> ExperimentResult:
        """Execute exchange comparison experiment.

        Searches listings for both exchanges, computes win_rate
        and average_return metrics, and compares the results.

        Returns:
            ExperimentResult with comparison data and metrics.
        """
        logger.info(
            "exchange_comparison_started",
            exchange_a=self.exchange_a,
            exchange_b=self.exchange_b,
        )

        results_a = await self.search_engine.search_listings_by_exchange(self.exchange_a)
        results_b = await self.search_engine.search_listings_by_exchange(self.exchange_b)

        registry = MetricsRegistry()

        # Convert events to outcome data for metric computation
        data_a = self._events_to_outcome_data(results_a)
        data_b = self._events_to_outcome_data(results_b)

        # Compute metrics for each exchange
        metrics: list[MetricResult] = []

        win_rate_a = registry.compute_metric("win_rate", data_a)
        win_rate_b = registry.compute_metric("win_rate", data_b)
        avg_return_a = registry.compute_metric("average_return", data_a)
        avg_return_b = registry.compute_metric("average_return", data_b)

        metrics.extend([win_rate_a, win_rate_b, avg_return_a, avg_return_b])

        # Determine winner
        winner = self.exchange_a if win_rate_a.value > win_rate_b.value else self.exchange_b
        if win_rate_a.value == win_rate_b.value:
            winner = "tie"

        conclusion = (
            f"{self.exchange_a} win_rate={win_rate_a.value:.2%} avg_return={avg_return_a.value:.2f}% "
            f"vs {self.exchange_b} win_rate={win_rate_b.value:.2%} avg_return={avg_return_b.value:.2f}%. "
            f"Winner: {winner}"
        )

        logger.info(
            "exchange_comparison_completed",
            exchange_a=self.exchange_a,
            exchange_b=self.exchange_b,
            winner=winner,
        )

        return ExperimentResult(
            hypothesis=f"Listings on {self.exchange_a} outperform listings on {self.exchange_b}",
            methodology=(
                f"Retrieved listings from {self.exchange_a} (n={results_a.total_count}) "
                f"and {self.exchange_b} (n={results_b.total_count}). "
                "Compared win rates and average returns."
            ),
            results={
                self.exchange_a: {
                    "total_count": results_a.total_count,
                    "win_rate": win_rate_a.value,
                    "average_return": avg_return_a.value,
                },
                self.exchange_b: {
                    "total_count": results_b.total_count,
                    "win_rate": win_rate_b.value,
                    "average_return": avg_return_b.value,
                },
                "winner": winner,
            },
            metrics=metrics,
            conclusion=conclusion,
        )

    @staticmethod
    def _events_to_outcome_data(result: SearchResult) -> list[dict[str, Any]]:
        """Convert SearchResult events to outcome dictionaries for metric computation.

        Extracts return_pct from event raw_data. If raw_data is missing or
        does not contain price_24h, defaults to 0.0.
        """
        outcomes: list[dict[str, Any]] = []
        for event in result.events:
            return_pct = 0.0
            if event.raw_data and "price_24h" in event.raw_data:
                try:
                    return_pct = float(event.raw_data["price_24h"])
                except (ValueError, TypeError):
                    pass
            outcomes.append({"return_pct": return_pct})
        return outcomes


class RegimeComparisonExperiment(ResearchExperiment):
    """Compare event outcomes across different market regimes.

    Uses SearchEngine.search_by_market_condition() to retrieve events
    during different BTC trends (bullish, bearish, neutral), then
    compares win rates and average returns across regimes.
    """

    def __init__(
        self,
        event_type: EventCategory,
        search_engine: SearchEngine,
        regime_engine: MarketRegimeEngine,
    ) -> None:
        """Initialize the regime comparison experiment.

        Args:
            event_type: The event category to analyze.
            search_engine: SearchEngine instance for data retrieval.
            regime_engine: MarketRegimeEngine for regime classification.
        """
        self.event_type = event_type
        self.search_engine = search_engine
        self.regime_engine = regime_engine

    async def run(self) -> ExperimentResult:
        """Execute regime comparison experiment.

        Searches for events under bullish, bearish, and neutral BTC trends,
        then compares win_rate and average_return across conditions.

        Returns:
            ExperimentResult with per-regime comparison data and metrics.
        """
        logger.info("regime_comparison_started", event_type=str(self.event_type))

        regimes = ["bullish", "bearish", "neutral"]
        registry = MetricsRegistry()
        metrics: list[MetricResult] = []
        regime_results: dict[str, dict[str, Any]] = {}

        for regime in regimes:
            result = await self.search_engine.search_by_market_condition(regime)

            # Filter to specific event type
            filtered_events = [
                e for e in result.events if e.event_type == self.event_type
            ]

            data = self._events_to_outcome_data(filtered_events)

            win_rate = registry.compute_metric("win_rate", data)
            avg_return = registry.compute_metric("average_return", data)

            metrics.extend([win_rate, avg_return])

            regime_results[regime] = {
                "event_count": len(filtered_events),
                "win_rate": win_rate.value,
                "average_return": avg_return.value,
            }

        # Determine best regime
        best_regime = max(
            regime_results.keys(),
            key=lambda r: regime_results[r]["win_rate"],
        )

        conclusion = (
            f"Event type '{self.event_type}' performance by regime: "
            + ", ".join(
                f"{r}: win_rate={regime_results[r]['win_rate']:.2%}"
                for r in regimes
            )
            + f". Best performing regime: {best_regime}"
        )

        logger.info(
            "regime_comparison_completed",
            event_type=str(self.event_type),
            best_regime=best_regime,
        )

        return ExperimentResult(
            hypothesis=(
                f"Event type '{self.event_type}' performs differently "
                "across market regimes (bullish vs bearish vs neutral)"
            ),
            methodology=(
                f"Searched events during bullish, bearish, and neutral BTC trends. "
                f"Filtered to event type '{self.event_type}'. "
                "Compared win rates and average returns per regime."
            ),
            results=regime_results,
            metrics=metrics,
            conclusion=conclusion,
        )

    @staticmethod
    def _events_to_outcome_data(events: list[Any]) -> list[dict[str, Any]]:
        """Convert events to outcome dictionaries for metric computation."""
        outcomes: list[dict[str, Any]] = []
        for event in events:
            return_pct = 0.0
            if event.raw_data and "price_24h" in event.raw_data:
                try:
                    return_pct = float(event.raw_data["price_24h"])
                except (ValueError, TypeError):
                    pass
            outcomes.append({"return_pct": return_pct})
        return outcomes


class EventTypeAnalysisExperiment(ResearchExperiment):
    """Analyze outcomes for a specific event category.

    Retrieves all events of a given type and computes comprehensive
    metrics including win rate, average return, Sharpe ratio, profit
    factor, and maximum drawdown.
    """

    def __init__(
        self,
        event_type: EventCategory,
        search_engine: SearchEngine,
    ) -> None:
        """Initialize the event type analysis experiment.

        Args:
            event_type: The event category to analyze.
            search_engine: SearchEngine instance for data retrieval.
        """
        self.event_type = event_type
        self.search_engine = search_engine

    async def run(self) -> ExperimentResult:
        """Execute event type analysis experiment.

        Searches for all events of the specified type and computes
        win rate, average return, Sharpe ratio, profit factor, and
        maximum drawdown metrics.

        Returns:
            ExperimentResult with comprehensive event analysis.
        """
        logger.info("event_type_analysis_started", event_type=str(self.event_type))

        query = SearchQuery(event_types=[self.event_type], limit=200)
        result = await self.search_engine.search(query)

        registry = MetricsRegistry()
        data = self._events_to_outcome_data(result)

        # Compute multiple metrics
        metric_names = [
            "win_rate",
            "average_return",
            "sharpe_ratio",
            "profit_factor",
            "maximum_drawdown",
            "sample_size",
        ]
        metrics: list[MetricResult] = []
        metric_values: dict[str, float] = {}

        for name in metric_names:
            metric = registry.compute_metric(name, data)
            metrics.append(metric)
            metric_values[name] = metric.value

        conclusion = (
            f"Event type '{self.event_type}' analysis (n={result.total_count}): "
            f"win_rate={metric_values['win_rate']:.2%}, "
            f"avg_return={metric_values['average_return']:.2f}%, "
            f"sharpe={metric_values['sharpe_ratio']:.2f}, "
            f"profit_factor={metric_values['profit_factor']:.2f}, "
            f"max_drawdown={metric_values['maximum_drawdown']:.2%}"
        )

        logger.info(
            "event_type_analysis_completed",
            event_type=str(self.event_type),
            total_events=result.total_count,
        )

        return ExperimentResult(
            hypothesis=f"Event type '{self.event_type}' provides positive expected returns",
            methodology=(
                f"Retrieved all events of type '{self.event_type}' (n={result.total_count}). "
                "Computed win rate, average return, Sharpe ratio, profit factor, "
                "and maximum drawdown metrics."
            ),
            results={
                "event_type": str(self.event_type),
                "total_events": result.total_count,
                "metrics": metric_values,
            },
            metrics=metrics,
            conclusion=conclusion,
        )

    @staticmethod
    def _events_to_outcome_data(result: SearchResult) -> list[dict[str, Any]]:
        """Convert SearchResult events to outcome dictionaries for metric computation."""
        outcomes: list[dict[str, Any]] = []
        for event in result.events:
            return_pct = 0.0
            if event.raw_data and "return_pct" in event.raw_data:
                try:
                    return_pct = float(event.raw_data["return_pct"])
                except (ValueError, TypeError):
                    pass
            elif event.raw_data and "price_24h" in event.raw_data:
                try:
                    return_pct = float(event.raw_data["price_24h"])
                except (ValueError, TypeError):
                    pass
            outcomes.append({"return_pct": return_pct})
        return outcomes


class ThresholdFilterExperiment(ResearchExperiment):
    """Find and analyze events meeting a numeric threshold.

    Uses SearchEngine.search_listings_by_min_gain() to find listings
    that achieved at least a specified first-day gain percentage,
    then computes metrics on the filtered set.
    """

    def __init__(
        self,
        threshold_pct: float,
        search_engine: SearchEngine,
    ) -> None:
        """Initialize the threshold filter experiment.

        Args:
            threshold_pct: Minimum gain percentage threshold (e.g., 20.0 for 20%).
            search_engine: SearchEngine instance for data retrieval.
        """
        self.threshold_pct = threshold_pct
        self.search_engine = search_engine

    async def run(self) -> ExperimentResult:
        """Execute threshold filter experiment.

        Searches for listings with first-day gains above the threshold,
        then computes win rate, average return, and sample size metrics.

        Returns:
            ExperimentResult with threshold analysis data.
        """
        logger.info("threshold_filter_started", threshold_pct=self.threshold_pct)

        result = await self.search_engine.search_listings_by_min_gain(self.threshold_pct)

        registry = MetricsRegistry()
        data = self._events_to_outcome_data(result)

        # Compute metrics
        metric_names = ["win_rate", "average_return", "sample_size"]
        metrics: list[MetricResult] = []
        metric_values: dict[str, float] = {}

        for name in metric_names:
            metric = registry.compute_metric(name, data)
            metrics.append(metric)
            metric_values[name] = metric.value

        conclusion = (
            f"Found {result.total_count} listings with >= {self.threshold_pct}% first-day gains. "
            f"win_rate={metric_values['win_rate']:.2%}, "
            f"avg_return={metric_values['average_return']:.2f}%"
        )

        logger.info(
            "threshold_filter_completed",
            threshold_pct=self.threshold_pct,
            matching_count=result.total_count,
        )

        return ExperimentResult(
            hypothesis=(
                f"Listings with >= {self.threshold_pct}% first-day gains "
                "have sustained positive returns"
            ),
            methodology=(
                f"Filtered listings by minimum {self.threshold_pct}% first-day gain. "
                f"Found {result.total_count} matching listings. "
                "Computed win rate and average return metrics."
            ),
            results={
                "threshold_pct": self.threshold_pct,
                "matching_count": result.total_count,
                "metrics": metric_values,
            },
            metrics=metrics,
            conclusion=conclusion,
        )

    @staticmethod
    def _events_to_outcome_data(result: SearchResult) -> list[dict[str, Any]]:
        """Convert SearchResult events to outcome dictionaries for metric computation."""
        outcomes: list[dict[str, Any]] = []
        for event in result.events:
            return_pct = 0.0
            if event.raw_data and "price_24h" in event.raw_data:
                try:
                    return_pct = float(event.raw_data["price_24h"])
                except (ValueError, TypeError):
                    pass
            outcomes.append({"return_pct": return_pct})
        return outcomes
