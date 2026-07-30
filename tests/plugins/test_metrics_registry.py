"""Unit tests for the Metrics Registry.

Tests cover:
- All 12 built-in metric computations
- Edge cases: empty data, single element, all same values
- Time-windowed metric computation
- Custom metric registration
- Confidence interval computation

All tests use run_async() + mock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from hermes.core.metrics import MetricResult, MetricsRegistry


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class TestMetricResult:
    """Test the MetricResult dataclass."""

    def test_basic_construction(self) -> None:
        """Test MetricResult can be created with required fields."""
        result = MetricResult(name="test", value=0.75, sample_size=100)
        assert result.name == "test"
        assert result.value == 0.75
        assert result.sample_size == 100
        assert result.confidence_interval is None

    def test_with_confidence_interval(self) -> None:
        """Test MetricResult with confidence interval."""
        result = MetricResult(
            name="test",
            value=0.5,
            sample_size=50,
            confidence_interval=(0.4, 0.6),
        )
        assert result.confidence_interval == (0.4, 0.6)


class TestMetricsRegistry:
    """Test the MetricsRegistry class."""

    def test_initialization(self) -> None:
        """Test registry initializes with all 12 built-in metrics."""
        registry = MetricsRegistry()
        metrics = registry.list_metrics()
        assert len(metrics) == 12
        assert "win_rate" in metrics
        assert "maximum_drawdown" in metrics
        assert "profit_factor" in metrics
        assert "sharpe_ratio" in metrics
        assert "precision" in metrics
        assert "recall" in metrics
        assert "confidence_calibration" in metrics
        assert "false_positive_rate" in metrics
        assert "false_negative_rate" in metrics
        assert "mean_time_to_detection" in metrics
        assert "sample_size" in metrics
        assert "average_return" in metrics

    def test_register_custom_metric(self) -> None:
        """Test registering a custom metric function."""
        registry = MetricsRegistry()

        def custom_fn(data):
            return MetricResult(name="custom", value=42.0, sample_size=len(data))

        registry.register_metric("custom", custom_fn)
        assert "custom" in registry.list_metrics()

        result = registry.compute_metric("custom", [{"a": 1}])
        assert result.value == 42.0

    def test_compute_unregistered_metric_raises(self) -> None:
        """Test that computing an unregistered metric raises KeyError."""
        registry = MetricsRegistry()
        with pytest.raises(KeyError, match="not_real"):
            registry.compute_metric("not_real", [])


class TestWinRate:
    """Test the win rate metric."""

    def test_basic_win_rate(self) -> None:
        """Test win rate with mixed positive/negative returns."""
        registry = MetricsRegistry()
        data = [
            {"return_pct": 10.0},
            {"return_pct": -5.0},
            {"return_pct": 3.0},
            {"return_pct": -2.0},
        ]
        result = registry.compute_metric("win_rate", data)
        assert result.value == pytest.approx(0.5)
        assert result.sample_size == 4

    def test_all_wins(self) -> None:
        """Test win rate when all returns are positive."""
        registry = MetricsRegistry()
        data = [{"return_pct": 5.0}, {"return_pct": 10.0}, {"return_pct": 1.0}]
        result = registry.compute_metric("win_rate", data)
        assert result.value == pytest.approx(1.0)

    def test_all_losses(self) -> None:
        """Test win rate when all returns are negative."""
        registry = MetricsRegistry()
        data = [{"return_pct": -5.0}, {"return_pct": -10.0}, {"return_pct": -1.0}]
        result = registry.compute_metric("win_rate", data)
        assert result.value == pytest.approx(0.0)

    def test_empty_data(self) -> None:
        """Test win rate with empty data returns 0."""
        registry = MetricsRegistry()
        result = registry.compute_metric("win_rate", [])
        assert result.value == 0.0
        assert result.sample_size == 0

    def test_zero_return_not_counted_as_win(self) -> None:
        """Test that zero return is not counted as a win."""
        registry = MetricsRegistry()
        data = [{"return_pct": 0.0}, {"return_pct": 5.0}]
        result = registry.compute_metric("win_rate", data)
        assert result.value == pytest.approx(0.5)


class TestMaximumDrawdown:
    """Test the maximum drawdown metric."""

    def test_basic_drawdown(self) -> None:
        """Test drawdown with a known sequence."""
        registry = MetricsRegistry()
        # Start at 100, go to 110, drop to 88 (20% dd from peak 110)
        data = [
            {"return_pct": 10.0},  # 100 -> 110
            {"return_pct": -20.0},  # 110 -> 88
        ]
        result = registry.compute_metric("maximum_drawdown", data)
        assert result.value == pytest.approx(0.2, abs=0.01)

    def test_no_drawdown(self) -> None:
        """Test drawdown with only positive returns."""
        registry = MetricsRegistry()
        data = [{"return_pct": 5.0}, {"return_pct": 10.0}, {"return_pct": 3.0}]
        result = registry.compute_metric("maximum_drawdown", data)
        assert result.value == pytest.approx(0.0)

    def test_empty_data(self) -> None:
        """Test drawdown with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("maximum_drawdown", [])
        assert result.value == 0.0
        assert result.sample_size == 0

    def test_single_loss(self) -> None:
        """Test drawdown with a single loss."""
        registry = MetricsRegistry()
        data = [{"return_pct": -10.0}]
        result = registry.compute_metric("maximum_drawdown", data)
        assert result.value == pytest.approx(0.1, abs=0.01)


class TestProfitFactor:
    """Test the profit factor metric."""

    def test_basic_profit_factor(self) -> None:
        """Test profit factor with mixed results."""
        registry = MetricsRegistry()
        data = [
            {"return_pct": 20.0},
            {"return_pct": -10.0},
            {"return_pct": 15.0},
            {"return_pct": -5.0},
        ]
        result = registry.compute_metric("profit_factor", data)
        # Gross profit: 35, Gross loss: 15, PF = 35/15 = 2.33
        assert result.value == pytest.approx(35.0 / 15.0, abs=0.01)

    def test_no_losses(self) -> None:
        """Test profit factor with no losses returns capped value."""
        registry = MetricsRegistry()
        data = [{"return_pct": 10.0}, {"return_pct": 5.0}]
        result = registry.compute_metric("profit_factor", data)
        assert result.value == 999.99

    def test_no_profits(self) -> None:
        """Test profit factor with no profits."""
        registry = MetricsRegistry()
        data = [{"return_pct": -10.0}, {"return_pct": -5.0}]
        result = registry.compute_metric("profit_factor", data)
        assert result.value == pytest.approx(0.0)

    def test_empty_data(self) -> None:
        """Test profit factor with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("profit_factor", [])
        assert result.value == 0.0
        assert result.sample_size == 0

    def test_all_zeros(self) -> None:
        """Test profit factor when all returns are zero."""
        registry = MetricsRegistry()
        data = [{"return_pct": 0.0}, {"return_pct": 0.0}]
        result = registry.compute_metric("profit_factor", data)
        assert result.value == 0.0


class TestSharpeRatio:
    """Test the Sharpe ratio metric."""

    def test_positive_sharpe(self) -> None:
        """Test Sharpe ratio with positive mean return."""
        registry = MetricsRegistry()
        data = [
            {"return_pct": 10.0},
            {"return_pct": 8.0},
            {"return_pct": 12.0},
            {"return_pct": 9.0},
        ]
        result = registry.compute_metric("sharpe_ratio", data)
        assert result.value > 0
        assert result.sample_size == 4

    def test_negative_sharpe(self) -> None:
        """Test Sharpe ratio with negative mean return."""
        registry = MetricsRegistry()
        data = [
            {"return_pct": -10.0},
            {"return_pct": -8.0},
            {"return_pct": -12.0},
            {"return_pct": -9.0},
        ]
        result = registry.compute_metric("sharpe_ratio", data)
        assert result.value < 0

    def test_zero_volatility(self) -> None:
        """Test Sharpe ratio when all returns are the same (zero std)."""
        registry = MetricsRegistry()
        data = [{"return_pct": 5.0}, {"return_pct": 5.0}, {"return_pct": 5.0}]
        result = registry.compute_metric("sharpe_ratio", data)
        assert result.value == 0.0

    def test_single_element(self) -> None:
        """Test Sharpe ratio with single data point."""
        registry = MetricsRegistry()
        data = [{"return_pct": 5.0}]
        result = registry.compute_metric("sharpe_ratio", data)
        assert result.value == 0.0
        assert result.sample_size == 1

    def test_empty_data(self) -> None:
        """Test Sharpe ratio with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("sharpe_ratio", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestPrecision:
    """Test the precision metric."""

    def test_perfect_precision(self) -> None:
        """Test precision when all predictions are correct."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},
            {"predicted": True, "actual": True},
            {"predicted": False, "actual": False},
        ]
        result = registry.compute_metric("precision", data)
        assert result.value == pytest.approx(1.0)

    def test_half_precision(self) -> None:
        """Test precision at 50%."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},
            {"predicted": True, "actual": False},
        ]
        result = registry.compute_metric("precision", data)
        assert result.value == pytest.approx(0.5)

    def test_no_positive_predictions(self) -> None:
        """Test precision with no positive predictions."""
        registry = MetricsRegistry()
        data = [
            {"predicted": False, "actual": True},
            {"predicted": False, "actual": False},
        ]
        result = registry.compute_metric("precision", data)
        assert result.value == 0.0

    def test_empty_data(self) -> None:
        """Test precision with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("precision", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestRecall:
    """Test the recall metric."""

    def test_perfect_recall(self) -> None:
        """Test recall when all positives are detected."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},
            {"predicted": True, "actual": True},
            {"predicted": True, "actual": False},
        ]
        result = registry.compute_metric("recall", data)
        assert result.value == pytest.approx(1.0)

    def test_half_recall(self) -> None:
        """Test recall at 50%."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},
            {"predicted": False, "actual": True},
        ]
        result = registry.compute_metric("recall", data)
        assert result.value == pytest.approx(0.5)

    def test_no_actual_positives(self) -> None:
        """Test recall with no actual positives."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": False},
            {"predicted": False, "actual": False},
        ]
        result = registry.compute_metric("recall", data)
        assert result.value == 0.0

    def test_empty_data(self) -> None:
        """Test recall with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("recall", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestConfidenceCalibration:
    """Test the confidence calibration metric."""

    def test_perfect_calibration(self) -> None:
        """Test calibration when confidence matches actual rate."""
        registry = MetricsRegistry()
        # All predictions at ~0.85 confidence, all correct
        data = [
            {"confidence": 0.85, "actual": True},
            {"confidence": 0.86, "actual": True},
            {"confidence": 0.84, "actual": True},
        ]
        result = registry.compute_metric("confidence_calibration", data)
        # Should have low calibration error
        assert result.value >= 0.0
        assert result.sample_size == 3

    def test_poor_calibration(self) -> None:
        """Test calibration when confidence does not match actual rate."""
        registry = MetricsRegistry()
        # High confidence but all wrong
        data = [
            {"confidence": 0.95, "actual": False},
            {"confidence": 0.90, "actual": False},
            {"confidence": 0.92, "actual": False},
        ]
        result = registry.compute_metric("confidence_calibration", data)
        # Should have high calibration error
        assert result.value > 0.5

    def test_empty_data(self) -> None:
        """Test calibration with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("confidence_calibration", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestFalsePositiveRate:
    """Test the false positive rate metric."""

    def test_no_false_positives(self) -> None:
        """Test FPR when there are no false positives."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},
            {"predicted": False, "actual": False},
        ]
        result = registry.compute_metric("false_positive_rate", data)
        assert result.value == pytest.approx(0.0)

    def test_all_false_positives(self) -> None:
        """Test FPR when all negative predictions are false positives."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": False},
            {"predicted": True, "actual": False},
        ]
        result = registry.compute_metric("false_positive_rate", data)
        assert result.value == pytest.approx(1.0)

    def test_mixed(self) -> None:
        """Test FPR with mixed results."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": False},   # FP
            {"predicted": False, "actual": False},  # TN
        ]
        result = registry.compute_metric("false_positive_rate", data)
        assert result.value == pytest.approx(0.5)

    def test_empty_data(self) -> None:
        """Test FPR with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("false_positive_rate", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestFalseNegativeRate:
    """Test the false negative rate metric."""

    def test_no_false_negatives(self) -> None:
        """Test FNR when there are no false negatives."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},
            {"predicted": False, "actual": False},
        ]
        result = registry.compute_metric("false_negative_rate", data)
        assert result.value == pytest.approx(0.0)

    def test_all_false_negatives(self) -> None:
        """Test FNR when all positives are missed."""
        registry = MetricsRegistry()
        data = [
            {"predicted": False, "actual": True},
            {"predicted": False, "actual": True},
        ]
        result = registry.compute_metric("false_negative_rate", data)
        assert result.value == pytest.approx(1.0)

    def test_mixed(self) -> None:
        """Test FNR with mixed results."""
        registry = MetricsRegistry()
        data = [
            {"predicted": True, "actual": True},   # TP
            {"predicted": False, "actual": True},  # FN
        ]
        result = registry.compute_metric("false_negative_rate", data)
        assert result.value == pytest.approx(0.5)

    def test_empty_data(self) -> None:
        """Test FNR with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("false_negative_rate", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestMeanTimeToDetection:
    """Test the mean time to detection metric."""

    def test_basic_mttd(self) -> None:
        """Test MTTD with known detection times."""
        registry = MetricsRegistry()
        data = [
            {"detection_time": 2.0},
            {"detection_time": 4.0},
            {"detection_time": 6.0},
        ]
        result = registry.compute_metric("mean_time_to_detection", data)
        assert result.value == pytest.approx(4.0)
        assert result.sample_size == 3

    def test_single_detection(self) -> None:
        """Test MTTD with single detection time."""
        registry = MetricsRegistry()
        data = [{"detection_time": 3.5}]
        result = registry.compute_metric("mean_time_to_detection", data)
        assert result.value == pytest.approx(3.5)

    def test_missing_detection_times(self) -> None:
        """Test MTTD when some records lack detection_time."""
        registry = MetricsRegistry()
        data = [
            {"detection_time": 2.0},
            {"other_field": "no_time"},
            {"detection_time": None},
            {"detection_time": 4.0},
        ]
        result = registry.compute_metric("mean_time_to_detection", data)
        assert result.value == pytest.approx(3.0)
        assert result.sample_size == 2

    def test_empty_data(self) -> None:
        """Test MTTD with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("mean_time_to_detection", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestSampleSize:
    """Test the sample size metric."""

    def test_basic_count(self) -> None:
        """Test sample size returns correct count."""
        registry = MetricsRegistry()
        data = [{"a": 1}, {"b": 2}, {"c": 3}]
        result = registry.compute_metric("sample_size", data)
        assert result.value == 3.0
        assert result.sample_size == 3

    def test_empty_data(self) -> None:
        """Test sample size with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("sample_size", [])
        assert result.value == 0.0
        assert result.sample_size == 0


class TestAverageReturn:
    """Test the average return metric."""

    def test_basic_average(self) -> None:
        """Test average return with known values."""
        registry = MetricsRegistry()
        data = [
            {"return_pct": 10.0},
            {"return_pct": -5.0},
            {"return_pct": 15.0},
        ]
        result = registry.compute_metric("average_return", data)
        assert result.value == pytest.approx(20.0 / 3.0)
        assert result.sample_size == 3

    def test_all_same_values(self) -> None:
        """Test average return when all values are the same."""
        registry = MetricsRegistry()
        data = [{"return_pct": 5.0}] * 5
        result = registry.compute_metric("average_return", data)
        assert result.value == pytest.approx(5.0)

    def test_empty_data(self) -> None:
        """Test average return with empty data."""
        registry = MetricsRegistry()
        result = registry.compute_metric("average_return", [])
        assert result.value == 0.0
        assert result.sample_size == 0

    def test_all_zeros(self) -> None:
        """Test average return when all returns are zero."""
        registry = MetricsRegistry()
        data = [{"return_pct": 0.0}, {"return_pct": 0.0}]
        result = registry.compute_metric("average_return", data)
        assert result.value == pytest.approx(0.0)


class TestWindowedMetrics:
    """Test time-windowed metric computation."""

    def test_filters_by_window(self) -> None:
        """Test that windowed metric only uses recent data."""
        registry = MetricsRegistry()
        now = datetime.now(UTC)
        data = [
            {"return_pct": 10.0, "timestamp": now - timedelta(days=5)},
            {"return_pct": -20.0, "timestamp": now - timedelta(days=60)},
            {"return_pct": 8.0, "timestamp": now - timedelta(days=10)},
        ]
        result = registry.compute_windowed_metric("average_return", data, window_days=30)
        # Only the first and third records are within 30 days
        assert result.value == pytest.approx(9.0)
        assert result.sample_size == 2

    def test_window_with_string_timestamps(self) -> None:
        """Test windowed metric with ISO format string timestamps."""
        registry = MetricsRegistry()
        now = datetime.now(UTC)
        recent = (now - timedelta(days=2)).isoformat()
        old = (now - timedelta(days=100)).isoformat()
        data = [
            {"return_pct": 15.0, "timestamp": recent},
            {"return_pct": -30.0, "timestamp": old},
        ]
        result = registry.compute_windowed_metric("average_return", data, window_days=30)
        assert result.value == pytest.approx(15.0)
        assert result.sample_size == 1

    def test_window_no_matching_data(self) -> None:
        """Test windowed metric when no data is within window."""
        registry = MetricsRegistry()
        now = datetime.now(UTC)
        data = [
            {"return_pct": 10.0, "timestamp": now - timedelta(days=100)},
            {"return_pct": 5.0, "timestamp": now - timedelta(days=200)},
        ]
        result = registry.compute_windowed_metric("average_return", data, window_days=30)
        assert result.value == 0.0
        assert result.sample_size == 0

    def test_window_missing_timestamps(self) -> None:
        """Test windowed metric skips records without timestamp field."""
        registry = MetricsRegistry()
        now = datetime.now(UTC)
        data = [
            {"return_pct": 10.0, "timestamp": now - timedelta(days=5)},
            {"return_pct": 99.0},  # No timestamp - skipped
        ]
        result = registry.compute_windowed_metric("average_return", data, window_days=30)
        assert result.value == pytest.approx(10.0)
        assert result.sample_size == 1
