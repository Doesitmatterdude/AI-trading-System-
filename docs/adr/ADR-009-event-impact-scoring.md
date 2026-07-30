# ADR-009: Event Impact Scoring - Historical Price Impact Quantification

## Status

Accepted

## Context

The Hermes platform treats all event types equally when assessing their potential market impact. In reality, different event categories (listings, delistings, airdrops, security incidents, etc.) have vastly different historical price impacts. A listing on a tier-1 exchange during a bull market behaves very differently from a listing on a tier-3 exchange during a bear market.

Requirements:
- Quantify how much each event type historically moves prices
- Compute per-event-type statistical profiles (mean, median, std dev, win rate)
- Break down impact by exchange tier and market regime
- Provide confidence scoring based on sample size
- Maintain full determinism (no LLM, no AI calls)
- Use only Python standard library for statistical computation

## Decision

We implement an Event Impact Engine that computes `EventImpactProfile` dataclasses for each event category present in the historical data.

### Input Model

`HistoricalOutcome` captures a single observed event with its price returns:
- `event_type`: EventCategory enum value
- `exchange_tier`: Integer (1 = top tier, 2 = mid tier, 3 = lower tier)
- `market_regime`: String identifier of the market state at event time
- `return_1h`, `return_4h`, `return_24h`, `return_7d`: Percentage price changes at each timeframe

### Output Model

`EventImpactProfile` provides a comprehensive statistical summary:
- Averages at four timeframes (1h, 4h, 24h, 7d)
- Median 24h return (robust to outliers)
- Standard deviation 24h (measures volatility of outcomes)
- Win rate (percentage of positive 24h outcomes)
- Max/min impact (extreme observations)
- Impact by exchange tier (dict mapping tier to avg 24h return)
- Impact by market regime (dict mapping regime to avg 24h return)
- Confidence score (log2 scaling from sample size)

### Statistical Methods

All statistics use Python's `statistics` module:
- `statistics.mean()` for averages
- `statistics.median()` for median
- `statistics.stdev()` for standard deviation (with fallback to 0.0 for n < 2)
- Simple percentage calculation for win rate

### Confidence Scoring

Confidence uses the same log2 scaling pattern established in the ConfidenceEngine:

```
confidence = min(1.0, log2(sample_size + 1) / log2(100))
```

This gives approximately 100 samples a confidence of 1.0, with logarithmic scaling for smaller samples. This penalizes event types with very few historical observations while avoiding requiring thousands of samples for full confidence.

### Grouping Strategy

The engine groups outcomes by `event_type` first, then within each group computes sub-aggregations by exchange tier and market regime. This produces a single profile per event type with drill-down capabilities.

### Why Standard Library Statistics

We use `statistics.mean`, `statistics.median`, and `statistics.stdev` rather than numpy/scipy because:
1. Zero external dependencies in the processing pipeline
2. The dataset sizes per event type are small (hundreds to low thousands)
3. The statistical operations are simple aggregations, not complex modeling
4. Matches the existing codebase convention of stdlib-only computation

### Why Not Per-Token Profiles

Event impact is computed per event category, not per token. Individual tokens have too few events for statistically meaningful profiles. Category-level aggregation provides sufficient sample sizes for reliable statistics while still capturing the fundamental behavioral differences between event types.

## Consequences

**Positive:**

- Enables differentiated treatment of event types based on historical evidence
- Statistical profiles provide actionable intelligence (e.g., listings on tier-1 exchanges historically produce X% returns)
- Confidence scoring prevents over-reliance on sparse data
- Exchange tier and market regime breakdowns reveal conditional behavior
- Fully deterministic and reproducible
- No external dependencies beyond Python standard library

**Negative:**

- Profiles are only as good as the historical data quality
- No handling of event-type drift (a category's behavior may change over time)
- Simple mean/median may not capture bimodal distributions
- Standard deviation assumes roughly normal distribution of returns

**Neutral:**

- Profiles should be recomputed periodically as new outcomes are collected
- Can be extended with additional timeframes or percentile breakdowns
- The engine is stateless and receives all data per invocation
- Integration with the Similarity Engine and Confidence Engine is through shared data models
