# ADR-006: Similarity Engine - Weighted Feature Comparison

## Status

Accepted

## Context

The Hermes platform needs to find historically similar events for any new crypto event. By identifying what happened in the past when similar conditions existed, the platform can provide probability-based predictions without relying on LLM inference.

Requirements:
- Find K most similar historical events given a target event
- Compute similarity using configurable feature weights
- Provide probability distribution based on historical outcomes
- Handle missing/None data gracefully
- Maintain full determinism (no LLM, no AI calls)
- Work in-memory without requiring a vector database

## Decision

We implement a deterministic weighted feature comparison engine using two encoding strategies: categorical exact-match and numeric normalized-distance.

### Feature Encoding

**Categorical features** (event_type, market_cap_category, btc_trend, sector, blockchain):
- Encoded as 1.0 if target value matches historical value exactly
- Encoded as 0.0 if values differ
- Skipped entirely if either value is None

**Numeric features** (exchange_tier, volume_change, volatility, days_since_launch, fdv_ratio, liquidity_score):
- Normalized to [0, 1] using min-max scaling from the historical dataset
- Per-feature similarity = 1.0 - abs(normalized_target - normalized_historical)
- If range is zero (all same values), similarity = 1.0
- Skipped entirely if either value is None

### Similarity Computation

The overall similarity score is computed as:

```
similarity = sum(weight_i * feature_similarity_i) / sum(weight_i)
```

where the sum is taken only over features where both target and historical values are non-None.

### Default Feature Weights

| Feature | Weight | Rationale |
|---------|--------|-----------|
| event_type | 2.0 | Most important: same type of event |
| exchange_tier | 1.5 | Exchange quality significantly affects outcomes |
| market_cap_category | 1.5 | Market cap tier drives volatility patterns |
| btc_trend | 1.0 | Market condition context |
| volume_change | 1.0 | Trading activity indicator |
| volatility | 1.0 | Risk environment |
| days_since_launch | 0.8 | Token maturity factor |
| fdv_ratio | 0.8 | Tokenomics indicator |
| liquidity_score | 1.2 | Liquidity affects price impact |
| sector | 1.0 | Sector context |
| blockchain | 0.5 | Chain matters less than other factors |

Weights are fully configurable per query.

### Probability Distribution

After finding the top K similar events, the engine computes:
- Percentage of events with "pump" outcome
- Percentage of events with "dump" outcome
- Percentage of events with "neutral" outcome
- Average return across similar events
- Sample size (events with known outcomes)

### Why Not a Vector Database

At this stage, the historical dataset is expected to be small enough (thousands of events) for in-memory computation. A vector database would add infrastructure complexity without meaningful performance benefit. This decision can be revisited when the dataset exceeds 100K events.

### Why Not Cosine Similarity on Raw Vectors

Pure cosine similarity assumes all features are on the same scale and type. Our features mix categorical (string) and numeric (float) types with different scales. The weighted comparison approach handles this heterogeneity naturally while still producing a normalized [0, 1] similarity score.

## Consequences

**Positive:**

- Fully deterministic and reproducible similarity computation
- Configurable weights allow tuning for different use cases
- Graceful handling of missing data (None values skipped)
- No external dependencies (no vector DB, no ML library)
- Clear probability distribution output for downstream consumption
- Simple to test and validate

**Negative:**

- O(n*k) complexity for each query (linear scan of all historical events)
- Min-max normalization is sensitive to outliers in the historical set
- No embedding-based semantic similarity for text features
- Fixed outcome categories (pump/dump/neutral)

**Neutral:**

- Weights can be tuned based on backtesting results
- Can migrate to vector DB later without changing the interface
- Additional features can be added by extending FeatureVector and weights
- The engine does not store state; callers provide historical data each time
