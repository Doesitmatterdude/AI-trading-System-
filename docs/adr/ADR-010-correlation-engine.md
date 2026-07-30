# ADR-010: Correlation Engine - Multi-Factor Event Pattern Analysis

## Status

Accepted

## Context

The Hermes platform needs to identify compound patterns where combinations of factors (event type, market regime, exchange tier, sector, blockchain) produce materially different outcomes compared to individual factors alone. Raw event impact profiles (ADR-009) show what happens on average for a given event type, but they do not reveal conditional patterns such as "listings during bull markets on tier-1 exchanges outperform baseline significantly."

Requirements:
- Accept multi-factor queries combining event_type + market_regime + exchange_tier + optional sector/blockchain
- Filter historical events matching ALL specified criteria
- Compute outcome statistics (average return, win rate) for the filtered set
- Compare against a baseline of all events sharing the same event_type
- Compute "lift" as percentage improvement over baseline
- Determine statistical significance (sufficient sample AND large effect)
- Support 2-factor and 3-factor correlations
- Provide a correlation matrix for factor pairs
- Rank factor combinations by absolute lift
- Maintain full determinism (no LLM, no AI calls)
- Use configurable minimum sample size threshold

## Decision

We implement a deterministic Correlation Engine that filters historical events by multi-factor criteria, computes outcome statistics, and quantifies the difference from baseline via a "lift" metric.

### Data Model

**CorrelationEvent** - Input dataclass representing a historical event with:
- `event_type`: Event category (e.g., "listing", "token_unlock")
- `market_regime`: Market state (e.g., "bull", "bear", "sideways")
- `exchange_tier`: Exchange quality tier (1, 2, or 3)
- `sector`: Optional sector (e.g., "defi", "gaming")
- `blockchain`: Optional chain (e.g., "ethereum", "solana")
- `return_24h`: Observed 24-hour price return (percentage)

**CorrelationResult** - Output dataclass with:
- `factors`: The factor combination queried
- `sample_size`: Number of events matching all factors
- `avg_return` / `win_rate`: Statistics for the filtered set
- `baseline_avg_return` / `baseline_win_rate`: Statistics for all events of same event_type
- `lift`: Percentage improvement over baseline
- `statistical_significance`: Boolean flag
- `confidence`: Sample-size-based confidence (log2 scaling)

**CorrelationMatrix** - Factor pair correlation entry with Pearson coefficient

### Lift Computation

```
lift = ((avg_return - baseline_avg_return) / abs(baseline_avg_return)) * 100
```

When baseline_avg_return is zero, lift defaults to 0.0 to avoid division by zero.

### Statistical Significance

A result is statistically significant when BOTH conditions hold:
1. `sample_size >= min_sample_size` (configurable, default 10)
2. `abs(avg_return - baseline_avg_return) > stdev(baseline_returns)`

This ensures we have enough data AND the observed effect is larger than normal variation.

### Confidence Scoring

Uses the established log2 scaling pattern from ConfidenceEngine:

```
confidence = min(1.0, log2(sample_size + 1) / log2(100))
```

Approximately 100 matching events yields maximum confidence of 1.0.

### Top Correlations Discovery

The `find_top_correlations` method:
1. Collects all unique values for each factor from the dataset
2. Generates all 2-factor and 3-factor combinations using itertools
3. Computes correlation for each combination
4. Returns top N results sorted by absolute lift

### Correlation Matrix

For each pair of factor names:
1. Encodes factor values as sequential numeric categories (0-indexed)
2. Computes Pearson correlation coefficient between encoded values
3. Returns coefficients indicating how strongly factors co-vary

### Why Pearson on Categorical Encodings

While Pearson correlation is typically used for continuous variables, applying it to ordinally encoded categories still reveals linear associations between factor distributions. For the intended use case (identifying which factors tend to appear together), this approach is sufficient and avoids external statistical library dependencies.

### Why Not Chi-Square or Mutual Information

More sophisticated statistical tests would require scipy or similar external dependencies. The stdlib-only constraint means we use Pearson correlation as a lightweight proxy. The primary analytical value comes from the lift computation, not the matrix.

## Consequences

**Positive:**

- Fully deterministic and reproducible multi-factor analysis
- Lift metric clearly quantifies "how much better/worse" a combination performs
- Statistical significance prevents false conclusions from small samples
- Configurable min_sample_size adapts to different dataset sizes
- No external dependencies (stdlib only: math, statistics, itertools)
- Consistent with ConfidenceEngine log2 scaling pattern
- Top correlations discovery automates pattern finding

**Negative:**

- Combinatorial explosion: 5 factors with many values produces many combinations
- Pearson correlation on categorical encodings has theoretical limitations
- find_top_correlations is O(n * C) where C is number of factor combinations
- No multiple-testing correction (Bonferroni, FDR) for many simultaneous comparisons
- Statistical significance test is simplified (not a proper t-test or permutation test)

**Neutral:**

- Can add more sophisticated statistical tests later without interface changes
- Factor set is extensible (add new factors to CorrelationEvent)
- min_sample_size can be tuned based on dataset characteristics
- Results can be cached if computation becomes a bottleneck
- The engine is stateless; callers provide event data each time
