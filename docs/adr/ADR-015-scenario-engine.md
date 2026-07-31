# ADR-015: Scenario Engine

## Status

Accepted

## Context

Analysts repeatedly ask forward-looking questions about events that have not
happened yet:

- "What happens if Binance lists TOKEN X?"
- "What if a 15% VC unlock lands during a bear market?"
- "What if a tier-1 exchange lists an AI-sector token during euphoria?"

The platform already knows what happened after thousands of comparable real
events. What it lacked was a way to point that record at a *hypothetical*.

Requirements driving this decision:

- **Analogy, not prediction.** The answer must be a summary of what historically
  happened in comparable situations, never a model forecast. There is no claim
  about the future, only a described base rate with its sample size attached.
- **Reproducibility.** The same scenario and the same historical set must always
  produce the same result, so an answer can be audited months later.
- **Honest degradation.** A scenario with three analogues must be visibly weaker
  than one with sixty, rather than presenting the same confident-looking output.
- **No LLM.** Scenario simulation stays in the deterministic NO LLM zone
  (ADR-003, ADR-004): zero API cost, zero nondeterminism, zero hallucinated
  history.

## Decision

Build a **Scenario Engine** that takes a `ScenarioDefinition`, finds historically
analogous events, and reports what actually happened to them.

`ScenarioEngine.run_scenario(scenario, historical_events)` performs nine steps:

1. Filter the historical set down to analogous events.
2. Build a synthetic `FeatureVector` representing the hypothetical.
3. Rank the analogues with `SimilarityEngine.find_similar` (top 10).
4. Compute the pump/dump/neutral `ProbabilityDistribution`.
5. Compute impact statistics: average 24h/7d return, win rate, max gain, max loss.
6. Compute a confidence score from the sample size via `ConfidenceEngine`.
7. Build a structured `Explanation` via `ExplanationBuilder`.
8. Assess a risk level.
9. Return a `ScenarioResult` carrying all of the above plus the regime context.

All sub-engines (`SimilarityEngine`, `MarketRegimeEngine`, `ConfidenceEngine`,
`EventImpactEngine`, `CorrelationEngine`, `ExplanationBuilder`) are
constructor-injected, so a scenario is composed from existing, individually
tested components rather than new analysis logic.

## Scenario Matching

`_filter_historical_events` applies filters in this order. Every filter is a hard
gate: an event must satisfy all of them.

| Filter | Rule |
|--------|------|
| `event_type` | Exact category match. Always applied. |
| `exchange` | Case-insensitive match on `event.source`; falls back to the tier when a tier is also given. |
| `exchange_tier` | Applied on its own when no specific exchange is named. |
| `market_regime` | Event's `market_context` is classified by the injected `MarketRegimeEngine` and must equal the requested regime. |
| `sector` | Case-insensitive match on the feature vector's sector. |
| `blockchain` | Case-insensitive match on the feature vector's blockchain. |
| `market_cap_category` | Case-insensitive match on the market-cap bucket. |
| `token_age_days` | Feature vector's `days_since_launch` must fall inside a ±30% band. Unknown age is rejected. |
| `custom_filters` | Each key is resolved against the `FeatureVector` first, then against `event.raw_data`. Non-resolvable or mismatching keys reject the event. |

The `custom_filters` fallback to `raw_data` matters: categorical attributes such
as `investor_type` only ever live in the raw event payload, never on the feature
vector. Resolving against the feature vector alone made
`create_unlock_scenario(investor_type="vc")` match 0 of 5 real VC unlock events.

For the same reason, `create_burn_scenario` does **not** put `burn_pct` into
`custom_filters`. A burn magnitude is not a categorical feature and no feature
vector or data source carries that key, so filtering on it could only ever
discard every candidate. The magnitude stays in the scenario name.

## Confidence Degradation

Confidence comes from `ConfidenceEngine`, whose sample-size factor is
`log2(n + 1) / log2(100)` blended with data age, source count and historical
accuracy. Measured values for an otherwise identical scenario:

| Matching events | Confidence |
|-----------------|-----------|
| 0 | 0.550 |
| 1 | 0.573 |
| 8 | 0.622 |
| 60 | 0.684 |

Two consequences worth stating plainly:

- Confidence is **monotonic in evidence**, which is the property callers and
  tests should rely on.
- Zero matches do **not** produce a near-zero score, because the other confidence
  inputs still contribute. A zero-sample answer is identified by
  `matching_events == 0` and `probability_distribution.sample_size == 0`, not by a
  low confidence number. Any UI must surface the sample size alongside the score.

A zero-match scenario is not an error: it returns a fully formed `ScenarioResult`
with zeroed statistics and an explanation saying so.

## Risk Assessment

`_assess_risk(max_loss, dump_pct)` is evaluated most-severe-first, so the worst
signal wins:

| Level | Condition |
|-------|-----------|
| `extreme` | `max_loss <= -50%` OR `dump_pct >= 60%` |
| `high` | `max_loss <= -30%` OR `dump_pct >= 40%` |
| `medium` | `max_loss <= -15%` OR `dump_pct >= 20%` |
| `low` | otherwise |

Worst observed loss is used rather than an average, because the point of the risk
field is downside exposure, not central tendency.

## Batch Execution and Comparison

- `run_batch_scenarios` runs a list of definitions against one historical set and
  returns results in submission order.
- `compare_scenarios` ranks completed results by win rate, risk/reward
  (`avg_return_24h / abs(max_loss)`), evidence count, and confidence-weighted
  expected return, plus a `side_by_side` table. Empty input returns `None`s and
  empty lists rather than raising, so a caller can render an empty comparison.

## Known Limitation: BULL and BEAR Regimes Are Unreachable

`MarketRegimeEngine` derives BULL and BEAR from a 7-day BTC change, which it
computes from a `btc_price_7d_ago` argument. `run_scenario` calls
`regime_engine.classify(market_context=...)` without that argument, so:

- A scenario with `market_regime=BULL` or `market_regime=BEAR` matches **zero**
  events under the real regime engine. This is measured and asserted in
  `tests/plugins/test_scenario_engine.py::TestFilters::test_bull_regime_is_unreachable_with_real_engine`.
- Regimes reachable from the event's own market context still work correctly:
  EUPHORIA and PANIC from the 24h change, HIGH/LOW volatility from volatility
  statistics, and SIDEWAYS as the default. The EUPHORIA path is exercised against
  the real engine in the same test class.

**Named follow-up:** plumb a 7-day BTC price reference through
`run_scenario` into `_filter_historical_events` (either on
`HistoricalReplayEvent` or as a per-scenario market-history argument) so BULL,
BEAR and RECOVERY become reachable. Until then, unit tests that need BULL/BEAR
inject a deterministic regime engine, and callers should treat those two regimes
as unsupported rather than as "no historical analogues".

This is documented rather than papered over: silently returning zero matches for
a plausible-looking scenario is the more dangerous outcome.

## Future: User-Defined Scenarios Over an API

The current entry point is a Python dataclass. The path to user-defined scenarios:

1. Accept validated `ScenarioDefinition` payloads over HTTP (event type from the
   `EventCategory` enum, regime from `MarketRegime`, bounded `custom_filters`).
2. Persist a scenario library so named scenarios can be re-run as new history
   accumulates and results can be tracked over time.
3. Use `compare_scenarios` output as the response shape for multi-scenario
   requests, which already contains the ranking and side-by-side table a UI needs.

## Consequences

**Positive:**

- Answers "what if?" questions from the historical record, with sample size and
  an explanation attached to every answer.
- Fully deterministic and reproducible; no LLM, no API cost.
- Reuses existing tested engines instead of adding a parallel analysis path.
- Zero-match and empty-input cases are well-defined contracts, not exceptions.
- Risk assessment is explicit and severity-ordered.

**Negative:**

- Answer quality is bounded by how many comparable events exist; thin scenarios
  produce thin answers, which callers must present honestly.
- BULL/BEAR regime scenarios are currently unreachable (see above).
- The 7-day return is estimated as 1.5× the 24h return, consistent with the
  replay engine but not a measured value.
- Filters are hard gates, so an over-specified scenario collapses to zero matches
  with no partial-match relaxation.

**Neutral:**

- `ScenarioResult` is not persisted; storage is left to the caller.
- `comparable_scenarios` is returned empty; a scenario library is future work.
