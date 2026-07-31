# ADR-007: Market Regime Classification Engine

## Status

Accepted

## Context

The Hermes platform needs to contextualize historical events within their market environment. Different market conditions (bull runs, crashes, low-volatility periods) significantly affect event outcomes. To make similarity-based predictions accurate, each event must be labeled with the market regime that was active when it occurred.

Requirements:
- Classify current market state into one of several regimes
- Label historical events retroactively with their regime
- Support regime-aware filtering for research experiments
- Maintain full determinism (no LLM, no AI calls)
- Handle missing or incomplete data gracefully

## Decision

We implement a deterministic, rule-based Market Regime Engine with 8 regimes and a strict priority ordering.

### Regimes (StrEnum)

1. **BULL** - Strong upward 7-day BTC trend (> +10%)
2. **BEAR** - Strong downward 7-day BTC trend (< -10%)
3. **SIDEWAYS** - Minimal 7-day movement (between -3% and +3%)
4. **RECOVERY** - Positive reversal after BEAR regime (> +5% after BEAR)
5. **HIGH_VOLATILITY** - Volatility > 2 standard deviations above historical mean
6. **LOW_VOLATILITY** - Volatility < 0.5 standard deviations below historical mean
7. **PANIC** - Extreme negative 24h BTC move (< -15%)
8. **EUPHORIA** - Extreme positive 24h BTC move (> +15%)

### Classification Rules

| Rule | Condition | Regime |
|------|-----------|--------|
| 1 | BTC 24h change < -15% | PANIC |
| 2 | BTC 24h change > +15% | EUPHORIA |
| 3 | Volatility z-score > 2.0 | HIGH_VOLATILITY |
| 4 | Volatility z-score < -0.5 | LOW_VOLATILITY |
| 5 | BTC 7d change > +5% AND previous = BEAR | RECOVERY |
| 6 | BTC 7d change > +10% | BULL |
| 7 | BTC 7d change < -10% | BEAR |
| 8 | Default (none of above) | SIDEWAYS |

### Priority Ordering (highest to lowest)

1. PANIC / EUPHORIA (24h extremes take absolute priority)
2. HIGH_VOLATILITY / LOW_VOLATILITY (volatility extremes)
3. RECOVERY (transition detection)
4. BULL / BEAR (7-day trend)
5. SIDEWAYS (default when no strong signal)

### Interface

```python
class MarketRegimeEngine:
    def classify(
        market_context: MarketContext,
        btc_price_7d_ago: float | None = None,
        historical_volatility: list[float] | None = None,
        previous_regime: MarketRegime | None = None,
    ) -> RegimeClassification

    def label_event(
        event: ResearchEvent,
        market_context: MarketContext,
        ...
    ) -> MarketRegime
```

### Output

`RegimeClassification` includes:
- `regime`: The classified MarketRegime
- `confidence`: Float (0.0 to 1.0) indicating classification certainty
- `evidence`: List of strings explaining the classification

## Consequences

**Positive:**

- Fully deterministic and reproducible classification
- Every historical event can be labeled for regime-aware analysis
- Priority ordering prevents conflicting classifications
- Confidence scores indicate strength of signal
- Evidence list provides auditability

**Negative:**

- Fixed thresholds may not capture all market nuances
- Requires historical volatility data for vol-based regimes
- RECOVERY detection requires knowledge of previous regime state

**Neutral:**

- Thresholds can be tuned in future iterations based on backtesting
- Additional regimes can be added without breaking existing classifications
- The engine does not store state; callers must provide previous regime
