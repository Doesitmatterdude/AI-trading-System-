"""Metrics Registry for Hermes platform.

Provides a shared metrics framework that all engines report through.
Supports 12 built-in metrics, custom metric registration, and
time-windowed computation for performance tracking.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from hermes.core.logging import get_logger

logger = get_logger(module="metrics")


@dataclass
class MetricResult:
    """Result of a metric computation.

    Attributes:
        name: The metric identifier.
        value: The computed metric value.
        sample_size: Number of data points used in the computation.
        confidence_interval: Optional (lower, upper) confidence bounds.
    """

    name: str
    value: float
    sample_size: int
    confidence_interval: tuple[float, float] | None = None


# Type alias for metric computation functions
MetricComputeFn = Callable[[list[dict[str, Any]]], MetricResult]


class MetricsRegistry:
    """Registry for computing and managing performance metrics.

    Provides built-in computations for 12 standard metrics and supports
    registration of custom metrics. Supports time-windowed metric
    computation for temporal analysis (last 30d, 90d, all-time).

    All computations are deterministic - no LLM or AI calls.
    """

    def __init__(self) -> None:
        """Initialize the metrics registry with built-in metrics."""
        self._metrics: dict[str, MetricComputeFn] = {}
        self._register_builtins()
        logger.info("metrics_registry_initialized", builtin_count=len(self._metrics))

    def _register_builtins(self) -> None:
        """Register all 12 built-in metric computation functions."""
        self._metrics["win_rate"] = self._compute_win_rate
        self._metrics["maximum_drawdown"] = self._compute_maximum_drawdown
        self._metrics["profit_factor"] = self._compute_profit_factor
        self._metrics["sharpe_ratio"] = self._compute_sharpe_ratio
        self._metrics["precision"] = self._compute_precision
        self._metrics["recall"] = self._compute_recall
        self._metrics["confidence_calibration"] = self._compute_confidence_calibration
        self._metrics["false_positive_rate"] = self._compute_false_positive_rate
        self._metrics["false_negative_rate"] = self._compute_false_negative_rate
        self._metrics["mean_time_to_detection"] = self._compute_mean_time_to_detection
        self._metrics["sample_size"] = self._compute_sample_size
        self._metrics["average_return"] = self._compute_average_return

    def register_metric(self, name: str, compute_fn: MetricComputeFn) -> None:
        """Register a custom metric computation function.

        Args:
            name: Unique metric identifier.
            compute_fn: Function that takes event outcome data and returns MetricResult.
        """
        self._metrics[name] = compute_fn
        logger.info("metric_registered", metric_name=name)

    def compute_metric(self, name: str, data: list[dict[str, Any]]) -> MetricResult:
        """Compute a named metric from event outcome data.

        Args:
            name: The metric to compute (must be registered).
            data: List of event outcome dictionaries.

        Returns:
            MetricResult with the computed value.

        Raises:
            KeyError: If the metric name is not registered.
        """
        if name not in self._metrics:
            raise KeyError(f"Metric '{name}' is not registered")

        result = self._metrics[name](data)
        logger.debug(
            "metric_computed", metric_name=name, value=result.value, sample_size=result.sample_size
        )
        return result

    def compute_windowed_metric(
        self,
        name: str,
        data: list[dict[str, Any]],
        window_days: int,
        timestamp_field: str = "timestamp",
    ) -> MetricResult:
        """Compute a metric using only data within the time window.

        Filters data to include only records where the timestamp field
        falls within the last `window_days` days from now.

        Args:
            name: The metric to compute.
            data: Full list of event outcome dictionaries.
            window_days: Number of days to look back from now.
            timestamp_field: Name of the timestamp field in data dicts.

        Returns:
            MetricResult computed from filtered data.

        Raises:
            KeyError: If the metric name is not registered.
        """
        cutoff = datetime.now(UTC) - timedelta(days=window_days)
        filtered: list[dict[str, Any]] = []

        for record in data:
            ts = record.get(timestamp_field)
            if ts is None:
                continue
            if isinstance(ts, datetime):
                if ts >= cutoff:
                    filtered.append(record)
            elif isinstance(ts, str):
                try:
                    parsed = datetime.fromisoformat(ts)
                    if parsed >= cutoff:
                        filtered.append(record)
                except (ValueError, TypeError):
                    continue

        logger.debug(
            "windowed_metric_filter",
            metric_name=name,
            window_days=window_days,
            total_records=len(data),
            filtered_records=len(filtered),
        )

        return self.compute_metric(name, filtered)

    def list_metrics(self) -> list[str]:
        """Return a list of all registered metric names."""
        return sorted(self._metrics.keys())

    # ─── Built-in Metric Implementations ────────────────────────────────────────

    @staticmethod
    def _compute_confidence_interval(values: list[float]) -> tuple[float, float] | None:
        """Compute 95% confidence interval using t-approximation.

        For small samples uses a wider interval approximation.
        Returns None if fewer than 2 data points.
        """
        n = len(values)
        if n < 2:
            return None

        mean = statistics.mean(values)
        stdev = statistics.stdev(values)
        # Approximate t-value for 95% CI (good for n > 5)
        t_value = 1.96 if n > 30 else 2.0
        margin = t_value * (stdev / math.sqrt(n))
        return (mean - margin, mean + margin)

    @staticmethod
    def _compute_win_rate(data: list[dict[str, Any]]) -> MetricResult:
        """Compute win rate: proportion of positive-return events.

        Expects each record to have 'return_pct' field.
        """
        if not data:
            return MetricResult(name="win_rate", value=0.0, sample_size=0)

        returns = [r.get("return_pct", 0.0) for r in data]
        wins = sum(1 for r in returns if r > 0)
        rate = wins / len(returns) if returns else 0.0

        return MetricResult(
            name="win_rate",
            value=rate,
            sample_size=len(returns),
            confidence_interval=MetricsRegistry._compute_confidence_interval(
                [1.0 if r > 0 else 0.0 for r in returns]
            ),
        )

    @staticmethod
    def _compute_maximum_drawdown(data: list[dict[str, Any]]) -> MetricResult:
        """Compute maximum drawdown from cumulative returns.

        Expects records to have 'return_pct' field, ordered chronologically.
        """
        if not data:
            return MetricResult(name="maximum_drawdown", value=0.0, sample_size=0)

        returns = [r.get("return_pct", 0.0) for r in data]
        # Compute cumulative equity curve starting at 1.0
        equity = 1.0
        peak = 1.0
        max_dd = 0.0

        for ret in returns:
            equity *= 1 + ret / 100.0
            if equity > peak:
                peak = equity
            dd = (peak - equity) / peak if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd

        return MetricResult(
            name="maximum_drawdown",
            value=max_dd,
            sample_size=len(returns),
        )

    @staticmethod
    def _compute_profit_factor(data: list[dict[str, Any]]) -> MetricResult:
        """Compute profit factor: gross profits / gross losses.

        Returns infinity representation (999.99) if no losses.
        Expects 'return_pct' field in each record.
        """
        if not data:
            return MetricResult(name="profit_factor", value=0.0, sample_size=0)

        returns = [r.get("return_pct", 0.0) for r in data]
        gross_profit = sum(r for r in returns if r > 0)
        gross_loss = abs(sum(r for r in returns if r < 0))

        if gross_loss == 0:
            value = 999.99 if gross_profit > 0 else 0.0
        else:
            value = gross_profit / gross_loss

        return MetricResult(
            name="profit_factor",
            value=value,
            sample_size=len(returns),
        )

    @staticmethod
    def _compute_sharpe_ratio(data: list[dict[str, Any]]) -> MetricResult:
        """Compute Sharpe ratio: mean excess return / std dev of returns.

        Uses risk-free rate of 0 for simplicity (crypto market convention).
        Expects 'return_pct' field in each record.
        """
        if not data:
            return MetricResult(name="sharpe_ratio", value=0.0, sample_size=0)

        returns = [r.get("return_pct", 0.0) for r in data]

        if len(returns) < 2:
            return MetricResult(name="sharpe_ratio", value=0.0, sample_size=len(returns))

        mean_return = statistics.mean(returns)
        std_return = statistics.stdev(returns)

        if std_return == 0:
            value = 0.0
        else:
            value = mean_return / std_return

        return MetricResult(
            name="sharpe_ratio",
            value=value,
            sample_size=len(returns),
            confidence_interval=MetricsRegistry._compute_confidence_interval(returns),
        )

    @staticmethod
    def _compute_precision(data: list[dict[str, Any]]) -> MetricResult:
        """Compute precision: true positives / (true positives + false positives).

        Expects 'predicted' (bool) and 'actual' (bool) fields.
        """
        if not data:
            return MetricResult(name="precision", value=0.0, sample_size=0)

        tp = sum(1 for r in data if r.get("predicted") and r.get("actual"))
        fp = sum(1 for r in data if r.get("predicted") and not r.get("actual"))

        denominator = tp + fp
        value = tp / denominator if denominator > 0 else 0.0

        return MetricResult(
            name="precision",
            value=value,
            sample_size=len(data),
        )

    @staticmethod
    def _compute_recall(data: list[dict[str, Any]]) -> MetricResult:
        """Compute recall: true positives / (true positives + false negatives).

        Expects 'predicted' (bool) and 'actual' (bool) fields.
        """
        if not data:
            return MetricResult(name="recall", value=0.0, sample_size=0)

        tp = sum(1 for r in data if r.get("predicted") and r.get("actual"))
        fn = sum(1 for r in data if not r.get("predicted") and r.get("actual"))

        denominator = tp + fn
        value = tp / denominator if denominator > 0 else 0.0

        return MetricResult(
            name="recall",
            value=value,
            sample_size=len(data),
        )

    @staticmethod
    def _compute_confidence_calibration(data: list[dict[str, Any]]) -> MetricResult:
        """Compute confidence calibration: how well predicted confidence matches actual rate.

        Measures the mean absolute difference between predicted confidence
        and the actual outcome rate in confidence bins.
        Expects 'confidence' (float 0-1) and 'actual' (bool) fields.
        Lower value means better calibration.
        """
        if not data:
            return MetricResult(name="confidence_calibration", value=0.0, sample_size=0)

        # Bin by confidence decile
        bins: dict[int, list[dict[str, Any]]] = {}
        for record in data:
            conf = record.get("confidence", 0.5)
            bin_idx = min(int(conf * 10), 9)
            if bin_idx not in bins:
                bins[bin_idx] = []
            bins[bin_idx].append(record)

        if not bins:
            return MetricResult(name="confidence_calibration", value=0.0, sample_size=len(data))

        total_error = 0.0
        bin_count = 0
        for bin_idx, records in bins.items():
            expected_rate = (bin_idx + 0.5) / 10.0
            actual_rate = sum(1 for r in records if r.get("actual")) / len(records)
            total_error += abs(expected_rate - actual_rate)
            bin_count += 1

        calibration_error = total_error / bin_count if bin_count > 0 else 0.0

        return MetricResult(
            name="confidence_calibration",
            value=calibration_error,
            sample_size=len(data),
        )

    @staticmethod
    def _compute_false_positive_rate(data: list[dict[str, Any]]) -> MetricResult:
        """Compute false positive rate: FP / (FP + TN).

        Expects 'predicted' (bool) and 'actual' (bool) fields.
        """
        if not data:
            return MetricResult(name="false_positive_rate", value=0.0, sample_size=0)

        fp = sum(1 for r in data if r.get("predicted") and not r.get("actual"))
        tn = sum(1 for r in data if not r.get("predicted") and not r.get("actual"))

        denominator = fp + tn
        value = fp / denominator if denominator > 0 else 0.0

        return MetricResult(
            name="false_positive_rate",
            value=value,
            sample_size=len(data),
        )

    @staticmethod
    def _compute_false_negative_rate(data: list[dict[str, Any]]) -> MetricResult:
        """Compute false negative rate: FN / (FN + TP).

        Expects 'predicted' (bool) and 'actual' (bool) fields.
        """
        if not data:
            return MetricResult(name="false_negative_rate", value=0.0, sample_size=0)

        fn = sum(1 for r in data if not r.get("predicted") and r.get("actual"))
        tp = sum(1 for r in data if r.get("predicted") and r.get("actual"))

        denominator = fn + tp
        value = fn / denominator if denominator > 0 else 0.0

        return MetricResult(
            name="false_negative_rate",
            value=value,
            sample_size=len(data),
        )

    @staticmethod
    def _compute_mean_time_to_detection(data: list[dict[str, Any]]) -> MetricResult:
        """Compute mean time to detection in hours.

        Expects 'detection_time' field (float, in hours).
        """
        if not data:
            return MetricResult(name="mean_time_to_detection", value=0.0, sample_size=0)

        times = [r.get("detection_time", 0.0) for r in data if r.get("detection_time") is not None]

        if not times:
            return MetricResult(name="mean_time_to_detection", value=0.0, sample_size=0)

        mean_time = statistics.mean(times)

        return MetricResult(
            name="mean_time_to_detection",
            value=mean_time,
            sample_size=len(times),
            confidence_interval=MetricsRegistry._compute_confidence_interval(times),
        )

    @staticmethod
    def _compute_sample_size(data: list[dict[str, Any]]) -> MetricResult:
        """Return the sample size (number of records).

        Simple count metric useful for understanding data volume.
        """
        return MetricResult(
            name="sample_size",
            value=float(len(data)),
            sample_size=len(data),
        )

    @staticmethod
    def _compute_average_return(data: list[dict[str, Any]]) -> MetricResult:
        """Compute average return percentage across all events.

        Expects 'return_pct' field in each record.
        """
        if not data:
            return MetricResult(name="average_return", value=0.0, sample_size=0)

        returns = [r.get("return_pct", 0.0) for r in data]
        avg = statistics.mean(returns) if returns else 0.0

        return MetricResult(
            name="average_return",
            value=avg,
            sample_size=len(returns),
            confidence_interval=MetricsRegistry._compute_confidence_interval(returns),
        )
