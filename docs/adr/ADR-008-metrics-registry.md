# ADR-008: Metrics Registry Framework

## Status

Accepted

## Context

The Hermes platform produces intelligence outputs from multiple engines (Similarity, Regime, Confidence, Research Notebook). Each engine needs a consistent way to:

- Report performance metrics
- Track accuracy over time
- Compare effectiveness across market regimes and time periods
- Support time-windowed analysis (last 30 days, 90 days, all-time)

Without a shared framework, each engine would implement its own metric computation, leading to inconsistency and duplication. A centralized metrics registry ensures uniform computation and a single source of truth for platform performance.

## Decision

We implement a shared `MetricsRegistry` in `src/hermes/core/metrics.py` with the following design:

### MetricResult Dataclass

```python
@dataclass
class MetricResult:
    name: str                                    # Metric identifier
    value: float                                 # Computed value
    sample_size: int                             # Number of data points
    confidence_interval: tuple[float, float] | None  # Optional 95% CI bounds
```

### 12 Built-in Metrics

| Metric | Description | Key Field(s) |
|--------|-------------|--------------|
| Win Rate | Proportion of positive-return events | return_pct |
| Maximum Drawdown | Largest peak-to-trough decline | return_pct (ordered) |
| Profit Factor | Gross profits / gross losses | return_pct |
| Sharpe Ratio | Mean return / std dev of returns | return_pct |
| Precision | TP / (TP + FP) | predicted, actual |
| Recall | TP / (TP + FN) | predicted, actual |
| Confidence Calibration | Mean abs diff between confidence and outcome rate | confidence, actual |
| False Positive Rate | FP / (FP + TN) | predicted, actual |
| False Negative Rate | FN / (FN + TP) | predicted, actual |
| Mean Time to Detection | Average detection latency in hours | detection_time |
| Sample Size | Count of data points | (any) |
| Average Return | Mean return percentage | return_pct |

### Time-Windowed Computation

The registry supports filtering data by time window before computing metrics:

```python
registry.compute_windowed_metric("win_rate", data, window_days=30)
registry.compute_windowed_metric("sharpe_ratio", data, window_days=90)
```

This enables tracking metric drift over time and comparing recent performance against historical baselines.

### Custom Metric Registration

Engines can register additional metrics:

```python
registry.register_metric("custom_metric", compute_fn)
```

Where `compute_fn` takes `list[dict[str, Any]]` and returns `MetricResult`.

### Data Contract

All metrics operate on `list[dict[str, Any]]` where each dict represents an event outcome. Expected fields vary by metric (documented in each metric's docstring).

## Consequences

**Positive:**

- Consistent metric computation across all engines
- Single registry enables dashboard and monitoring integration
- Time-windowed support enables temporal analysis and drift detection
- Extensible via custom metric registration
- All computations are deterministic (no LLM calls)
- Confidence intervals provide statistical rigor for small samples

**Negative:**

- All engines must conform to the dict-based data contract
- Adding new built-in metrics requires modifying the registry class
- Confidence interval computation uses approximation (t-value) for small samples

**Neutral:**

- The registry is stateless; it computes metrics on demand rather than storing results
- Future versions may add persistent metric storage for time-series tracking
- The 12 built-in metrics cover the most common financial and ML evaluation needs
