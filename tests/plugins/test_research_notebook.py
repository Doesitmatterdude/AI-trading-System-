"""Unit tests for the Research Notebook Engine.

Tests cover:
- ExchangeComparisonExperiment with mocked search results
- RegimeComparisonExperiment with mocked regime labels
- EventTypeAnalysisExperiment with mocked events
- ThresholdFilterExperiment with various thresholds
- Edge cases (empty results, single event, equal comparisons)
- ExperimentResult structure verification

All tests use run_async() + AsyncMock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from hermes.core.metrics import MetricResult
from hermes.plugins.research_engine.models import (
    EventCategory,
    ResearchEvent,
    SearchResult,
)
from hermes.plugins.research_engine.notebook import (
    EventTypeAnalysisExperiment,
    ExchangeComparisonExperiment,
    ExperimentResult,
    RegimeComparisonExperiment,
    ResearchExperiment,
    ThresholdFilterExperiment,
)
from hermes.plugins.research_engine.regime import MarketRegimeEngine


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _make_event(
    symbol: str = "TEST",
    raw_data: dict | None = None,
    event_type: EventCategory = EventCategory.LISTING,
) -> ResearchEvent:
    """Create a test ResearchEvent with optional raw_data."""
    return ResearchEvent(
        event_type=event_type,
        token_symbol=symbol,
        title=f"{symbol} listing",
        event_date=datetime.now(UTC),
        source="test",
        confidence=Decimal("0.8"),
        raw_data=raw_data,
    )


class TestExchangeComparisonExperiment:
    """Test ExchangeComparisonExperiment with mocked search results."""

    def test_exchange_comparison_experiment(self) -> None:
        """Test comparing two exchanges with different performance."""
        search_engine = MagicMock()

        # Exchange A: 2 wins, 1 loss
        events_a = [
            _make_event("AAA", {"price_24h": "15.0"}),
            _make_event("BBB", {"price_24h": "25.0"}),
            _make_event("CCC", {"price_24h": "-5.0"}),
        ]
        result_a = SearchResult(events=events_a, total_count=3)

        # Exchange B: 1 win, 2 losses
        events_b = [
            _make_event("DDD", {"price_24h": "10.0"}),
            _make_event("EEE", {"price_24h": "-8.0"}),
            _make_event("FFF", {"price_24h": "-3.0"}),
        ]
        result_b = SearchResult(events=events_b, total_count=3)

        search_engine.search_listings_by_exchange = AsyncMock(
            side_effect=[result_a, result_b]
        )

        experiment = ExchangeComparisonExperiment(
            exchange_a="bitget",
            exchange_b="kucoin",
            search_engine=search_engine,
        )

        result = run_async(experiment.run())

        assert isinstance(result, ExperimentResult)
        assert "bitget" in result.hypothesis
        assert "kucoin" in result.hypothesis
        assert result.results["bitget"]["win_rate"] > result.results["kucoin"]["win_rate"]
        assert result.results["winner"] == "bitget"
        assert len(result.metrics) == 4  # win_rate_a, win_rate_b, avg_return_a, avg_return_b

    def test_exchange_comparison_equal_performance(self) -> None:
        """Test comparing two exchanges with identical performance."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", {"price_24h": "10.0"}),
            _make_event("BBB", {"price_24h": "-5.0"}),
        ]
        result = SearchResult(events=events, total_count=2)

        search_engine.search_listings_by_exchange = AsyncMock(
            return_value=result
        )

        experiment = ExchangeComparisonExperiment(
            exchange_a="bitget",
            exchange_b="kucoin",
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert exp_result.results["bitget"]["win_rate"] == exp_result.results["kucoin"]["win_rate"]
        assert exp_result.results["winner"] == "tie"

    def test_exchange_comparison_empty_results(self) -> None:
        """Test exchange comparison with no results from either exchange."""
        search_engine = MagicMock()

        empty_result = SearchResult(events=[], total_count=0)
        search_engine.search_listings_by_exchange = AsyncMock(
            return_value=empty_result
        )

        experiment = ExchangeComparisonExperiment(
            exchange_a="bitget",
            exchange_b="kucoin",
            search_engine=search_engine,
        )

        result = run_async(experiment.run())

        assert isinstance(result, ExperimentResult)
        assert result.results["bitget"]["total_count"] == 0
        assert result.results["kucoin"]["total_count"] == 0
        assert result.results["bitget"]["win_rate"] == 0.0
        assert result.results["kucoin"]["win_rate"] == 0.0


class TestRegimeComparisonExperiment:
    """Test RegimeComparisonExperiment with mocked regime data."""

    def test_regime_comparison_experiment(self) -> None:
        """Test comparing event outcomes across market regimes."""
        search_engine = MagicMock()
        regime_engine = MarketRegimeEngine()

        # Bullish: good performance
        bullish_events = [
            _make_event("AAA", {"price_24h": "20.0"}),
            _make_event("BBB", {"price_24h": "15.0"}),
            _make_event("CCC", {"price_24h": "-5.0"}),
        ]
        bullish_result = SearchResult(events=bullish_events, total_count=3)

        # Bearish: poor performance
        bearish_events = [
            _make_event("DDD", {"price_24h": "-10.0"}),
            _make_event("EEE", {"price_24h": "-8.0"}),
            _make_event("FFF", {"price_24h": "3.0"}),
        ]
        bearish_result = SearchResult(events=bearish_events, total_count=3)

        # Neutral: mixed
        neutral_events = [
            _make_event("GGG", {"price_24h": "5.0"}),
            _make_event("HHH", {"price_24h": "-2.0"}),
        ]
        neutral_result = SearchResult(events=neutral_events, total_count=2)

        search_engine.search_by_market_condition = AsyncMock(
            side_effect=[bullish_result, bearish_result, neutral_result]
        )

        experiment = RegimeComparisonExperiment(
            event_type=EventCategory.LISTING,
            search_engine=search_engine,
            regime_engine=regime_engine,
        )

        result = run_async(experiment.run())

        assert isinstance(result, ExperimentResult)
        assert "bullish" in result.results
        assert "bearish" in result.results
        assert "neutral" in result.results
        # Bullish should have highest win rate (2/3 vs 1/3 vs 1/2)
        assert result.results["bullish"]["win_rate"] > result.results["bearish"]["win_rate"]
        assert len(result.metrics) == 6  # 2 metrics per regime * 3 regimes

    def test_regime_comparison_empty_regimes(self) -> None:
        """Test regime comparison when some regimes have no matching events."""
        search_engine = MagicMock()
        regime_engine = MarketRegimeEngine()

        # All regimes return empty for this event type
        empty_result = SearchResult(events=[], total_count=0)
        search_engine.search_by_market_condition = AsyncMock(
            return_value=empty_result
        )

        experiment = RegimeComparisonExperiment(
            event_type=EventCategory.TOKEN_BURN,
            search_engine=search_engine,
            regime_engine=regime_engine,
        )

        result = run_async(experiment.run())

        assert isinstance(result, ExperimentResult)
        for regime_data in result.results.values():
            assert regime_data["event_count"] == 0
            assert regime_data["win_rate"] == 0.0

    def test_regime_comparison_filters_event_type(self) -> None:
        """Test that regime comparison correctly filters by event type."""
        search_engine = MagicMock()
        regime_engine = MarketRegimeEngine()

        # Mix of event types returned by search
        mixed_events = [
            _make_event("AAA", {"price_24h": "20.0"}, EventCategory.LISTING),
            _make_event("BBB", {"price_24h": "10.0"}, EventCategory.TOKEN_BURN),
            _make_event("CCC", {"price_24h": "-5.0"}, EventCategory.LISTING),
        ]
        mixed_result = SearchResult(events=mixed_events, total_count=3)

        search_engine.search_by_market_condition = AsyncMock(
            return_value=mixed_result
        )

        experiment = RegimeComparisonExperiment(
            event_type=EventCategory.LISTING,
            search_engine=search_engine,
            regime_engine=regime_engine,
        )

        result = run_async(experiment.run())

        # Should only count LISTING events (2 out of 3)
        assert result.results["bullish"]["event_count"] == 2


class TestEventTypeAnalysisExperiment:
    """Test EventTypeAnalysisExperiment with mocked search results."""

    def test_event_type_analysis_experiment(self) -> None:
        """Test analyzing events of a specific type."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", {"price_24h": "20.0"}, EventCategory.TOKEN_BURN),
            _make_event("BBB", {"price_24h": "15.0"}, EventCategory.TOKEN_BURN),
            _make_event("CCC", {"price_24h": "-10.0"}, EventCategory.TOKEN_BURN),
            _make_event("DDD", {"price_24h": "5.0"}, EventCategory.TOKEN_BURN),
        ]
        result = SearchResult(events=events, total_count=4)

        search_engine.search = AsyncMock(return_value=result)

        experiment = EventTypeAnalysisExperiment(
            event_type=EventCategory.TOKEN_BURN,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        assert exp_result.results["event_type"] == "token_burn"
        assert exp_result.results["total_events"] == 4
        assert "win_rate" in exp_result.results["metrics"]
        assert "average_return" in exp_result.results["metrics"]
        assert "sharpe_ratio" in exp_result.results["metrics"]
        assert "profit_factor" in exp_result.results["metrics"]
        assert "maximum_drawdown" in exp_result.results["metrics"]
        assert "sample_size" in exp_result.results["metrics"]
        assert len(exp_result.metrics) == 6

    def test_event_type_analysis_with_return_pct_field(self) -> None:
        """Test that return_pct field is preferred over price_24h."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", {"return_pct": "30.0"}, EventCategory.LISTING),
            _make_event("BBB", {"return_pct": "-10.0"}, EventCategory.LISTING),
        ]
        result = SearchResult(events=events, total_count=2)

        search_engine.search = AsyncMock(return_value=result)

        experiment = EventTypeAnalysisExperiment(
            event_type=EventCategory.LISTING,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        # Average return should be (30 + -10) / 2 = 10.0
        assert exp_result.results["metrics"]["average_return"] == 10.0

    def test_event_type_analysis_empty(self) -> None:
        """Test event type analysis with no matching events."""
        search_engine = MagicMock()

        result = SearchResult(events=[], total_count=0)
        search_engine.search = AsyncMock(return_value=result)

        experiment = EventTypeAnalysisExperiment(
            event_type=EventCategory.AIRDROP,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        assert exp_result.results["total_events"] == 0
        assert exp_result.results["metrics"]["win_rate"] == 0.0
        assert exp_result.results["metrics"]["average_return"] == 0.0


class TestThresholdFilterExperiment:
    """Test ThresholdFilterExperiment with various thresholds."""

    def test_threshold_filter_experiment(self) -> None:
        """Test finding listings above a gain threshold."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", {"price_24h": "25.0"}),
            _make_event("BBB", {"price_24h": "30.0"}),
            _make_event("CCC", {"price_24h": "45.0"}),
        ]
        result = SearchResult(events=events, total_count=3)

        search_engine.search_listings_by_min_gain = AsyncMock(return_value=result)

        experiment = ThresholdFilterExperiment(
            threshold_pct=20.0,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        assert exp_result.results["threshold_pct"] == 20.0
        assert exp_result.results["matching_count"] == 3
        # All gains are positive, so win_rate should be 1.0
        assert exp_result.results["metrics"]["win_rate"] == 1.0
        assert len(exp_result.metrics) == 3  # win_rate, average_return, sample_size

    def test_threshold_filter_empty_results(self) -> None:
        """Test threshold filter with no listings above threshold."""
        search_engine = MagicMock()

        result = SearchResult(events=[], total_count=0)
        search_engine.search_listings_by_min_gain = AsyncMock(return_value=result)

        experiment = ThresholdFilterExperiment(
            threshold_pct=50.0,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        assert exp_result.results["matching_count"] == 0
        assert exp_result.results["metrics"]["win_rate"] == 0.0
        assert exp_result.results["metrics"]["average_return"] == 0.0

    def test_threshold_filter_single_event(self) -> None:
        """Test threshold filter with a single matching event."""
        search_engine = MagicMock()

        events = [_make_event("AAA", {"price_24h": "35.0"})]
        result = SearchResult(events=events, total_count=1)

        search_engine.search_listings_by_min_gain = AsyncMock(return_value=result)

        experiment = ThresholdFilterExperiment(
            threshold_pct=30.0,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        assert exp_result.results["matching_count"] == 1
        assert exp_result.results["metrics"]["win_rate"] == 1.0
        assert exp_result.results["metrics"]["average_return"] == 35.0


class TestExperimentResultStructure:
    """Test ExperimentResult dataclass structure."""

    def test_experiment_result_all_fields(self) -> None:
        """Test that ExperimentResult has all required fields populated."""
        metrics = [
            MetricResult(name="win_rate", value=0.75, sample_size=10),
            MetricResult(name="average_return", value=12.5, sample_size=10),
        ]

        result = ExperimentResult(
            hypothesis="Test hypothesis",
            methodology="Test methodology",
            results={"key": "value"},
            metrics=metrics,
            conclusion="Test conclusion",
        )

        assert result.hypothesis == "Test hypothesis"
        assert result.methodology == "Test methodology"
        assert result.results == {"key": "value"}
        assert len(result.metrics) == 2
        assert result.conclusion == "Test conclusion"

    def test_experiment_result_default_metrics(self) -> None:
        """Test ExperimentResult with default empty metrics list."""
        result = ExperimentResult(
            hypothesis="Test",
            methodology="Test",
            results={},
        )

        assert result.metrics == []
        assert result.conclusion == ""

    def test_experiment_result_from_real_experiment(self) -> None:
        """Test ExperimentResult produced by a real experiment run."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", {"price_24h": "10.0"}),
            _make_event("BBB", {"price_24h": "-5.0"}),
        ]
        result = SearchResult(events=events, total_count=2)

        search_engine.search_listings_by_exchange = AsyncMock(
            return_value=result
        )

        experiment = ExchangeComparisonExperiment(
            exchange_a="exchange_a",
            exchange_b="exchange_b",
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        # Verify all fields are populated
        assert exp_result.hypothesis != ""
        assert exp_result.methodology != ""
        assert exp_result.results != {}
        assert exp_result.metrics != []
        assert exp_result.conclusion != ""

        # Verify metric instances
        for metric in exp_result.metrics:
            assert isinstance(metric, MetricResult)
            assert metric.name != ""
            assert isinstance(metric.value, float)
            assert isinstance(metric.sample_size, int)


class TestResearchExperimentABC:
    """Test the ResearchExperiment abstract base class."""

    def test_cannot_instantiate_abc(self) -> None:
        """Test that ResearchExperiment cannot be instantiated directly."""
        with pytest.raises(TypeError):
            ResearchExperiment()  # type: ignore[abstract]

    def test_subclass_must_implement_run(self) -> None:
        """Test that subclasses must implement the run() method."""

        class IncompleteExperiment(ResearchExperiment):
            pass

        with pytest.raises(TypeError):
            IncompleteExperiment()  # type: ignore[abstract]

    def test_valid_subclass(self) -> None:
        """Test that a properly implemented subclass can be instantiated."""

        class ValidExperiment(ResearchExperiment):
            async def run(self) -> ExperimentResult:
                return ExperimentResult(
                    hypothesis="test",
                    methodology="test",
                    results={},
                )

        exp = ValidExperiment()
        result = run_async(exp.run())
        assert isinstance(result, ExperimentResult)


class TestEdgeCases:
    """Test edge cases across all experiments."""

    def test_events_without_raw_data(self) -> None:
        """Test experiments when events have no raw_data."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", None),
            _make_event("BBB", None),
        ]
        result = SearchResult(events=events, total_count=2)

        search_engine.search_listings_by_exchange = AsyncMock(
            return_value=result
        )

        experiment = ExchangeComparisonExperiment(
            exchange_a="bitget",
            exchange_b="kucoin",
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        # No raw_data means 0.0 returns - should all be 0 win rate
        assert exp_result.results["bitget"]["win_rate"] == 0.0
        assert exp_result.results["kucoin"]["win_rate"] == 0.0

    def test_events_with_invalid_price_data(self) -> None:
        """Test that invalid price_24h values are handled gracefully."""
        search_engine = MagicMock()

        events = [
            _make_event("AAA", {"price_24h": "not_a_number"}),
            _make_event("BBB", {"price_24h": None}),
            _make_event("CCC", {"price_24h": "10.0"}),
        ]
        result = SearchResult(events=events, total_count=3)

        search_engine.search_listings_by_min_gain = AsyncMock(return_value=result)

        experiment = ThresholdFilterExperiment(
            threshold_pct=5.0,
            search_engine=search_engine,
        )

        exp_result = run_async(experiment.run())

        assert isinstance(exp_result, ExperimentResult)
        # Only "CCC" has a valid positive return
        assert exp_result.results["metrics"]["win_rate"] == pytest.approx(1.0 / 3.0)

    def test_single_event_all_experiments(self) -> None:
        """Test all experiment types with a single event."""
        search_engine = MagicMock()

        single_event = [_make_event("AAA", {"price_24h": "12.0"})]
        single_result = SearchResult(events=single_event, total_count=1)

        # Test ThresholdFilterExperiment
        search_engine.search_listings_by_min_gain = AsyncMock(
            return_value=single_result
        )
        exp = ThresholdFilterExperiment(threshold_pct=10.0, search_engine=search_engine)
        result = run_async(exp.run())
        assert result.results["matching_count"] == 1

        # Test EventTypeAnalysisExperiment
        search_engine.search = AsyncMock(return_value=single_result)
        exp2 = EventTypeAnalysisExperiment(
            event_type=EventCategory.LISTING,
            search_engine=search_engine,
        )
        result2 = run_async(exp2.run())
        assert result2.results["total_events"] == 1

    def test_no_llm_imports_in_notebook(self) -> None:
        """AST scan to verify no LLM-related imports in notebook.py.

        Uses the same AST + provider-name scan as ``test_replay_engine.py``. A
        raw substring scan for ``"llm"`` cannot work: every NO LLM ZONE module
        declares that fact in its own docstring.
        """
        import ast
        import inspect

        import hermes.plugins.research_engine.notebook as notebook_module

        source = inspect.getsource(notebook_module)
        tree = ast.parse(source)

        forbidden_modules = {
            "openai",
            "anthropic",
            "langchain",
            "transformers",
            "torch",
            "tensorflow",
            "llm",
            "gpt",
            "chatgpt",
            "claude",
            "gemini",
        }

        for node in ast.walk(tree):
            imported: list[str] = []
            if isinstance(node, ast.Import):
                imported = [alias.name.lower() for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported = [node.module.lower()]
            for module_name in imported:
                assert not any(
                    forbidden in module_name.split(".") for forbidden in forbidden_modules
                ), f"Forbidden import found in notebook.py: {module_name}"

        lowered = source.lower()
        for provider in ("openai", "anthropic", "claude", "gemini", "chatgpt", "gpt-4"):
            assert provider not in lowered, (
                f"Forbidden provider reference found in notebook.py: {provider}"
            )
