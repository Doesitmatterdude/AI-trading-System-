# ADR-014: Replay Engine

## Status

Accepted

## Context

The Hermes platform produces intelligence signals (BUY/WAIT/AVOID) for crypto
events such as exchange listings, airdrops, and token unlocks. To trust these
signals in production, we need a way to measure historical accuracy without
introducing any forward-looking information (look-ahead bias).

Key requirements driving this decision:

- **Validation of intelligence quality**: Before deploying a new pipeline version,
  we must prove it would have performed well on past events with known outcomes.
- **Reproducibility**: The same input data must always produce the same output,
  making the replay fully deterministic and auditable.
- **Regime-aware analysis**: Performance may differ across market conditions (bull,
  bear, high volatility, panic, etc.), so metrics must be broken down by regime.
- **Baseline comparison**: Raw metrics are meaningless without a reference point.
  Comparing against buy-and-hold and random strategies provides context.
- **No LLM dependency**: Replay must remain in the deterministic NO LLM zone to
  ensure exact reproducibility and zero API cost during backtesting.

## Decision

Build a **Replay Engine** that re-processes historical events through the current
intelligence pipeline and measures decision accuracy against known outcomes.

The engine:

1. Accepts a set of `HistoricalReplayEvent` objects, each containing the original
   event data, market context, feature vector, and known outcome (pump/dump/neutral
   with exact return percentage).
2. Processes events chronologically, passing each through the full pipeline:
   regime classification, similarity search, impact profiling, correlation analysis,
   confidence computation, explainability, and final decision-making.
3. Records every decision in the audit trail for post-hoc analysis.
4. Computes comprehensive accuracy metrics and breakdowns.

## Look-Ahead Bias Prevention

The most critical design constraint is preventing look-ahead bias. When replaying
event at time T:

- **Only events with timestamps before T** are available as similarity candidates.
- Events are sorted chronologically before processing.
- The `prior_events = filtered[:idx]` slice guarantees that only preceding events
  form the historical pool for similarity search.
- The similarity engine receives only feature vectors from prior events.
- The outcomes map (used for probability distribution) only contains outcomes of
  events that already occurred.

This ensures the replay faithfully simulates what the system would have known at
each decision point.

## Decision Logic During Replay

The replay uses the same threshold-based decision logic as the live pipeline:

| Condition | Decision |
|-----------|----------|
| `dump_pct > 50%` | **AVOID** |
| `confidence > threshold` AND `pump_pct > dump_pct` | **BUY** |
| Otherwise | **WAIT** |

The `decision_threshold` is configurable via `ReplayConfig` (default: 0.6).
AVOID takes priority over BUY to ensure capital preservation when dump signals
are strong.

## Metrics Computation

The replay produces the following metrics:

| Metric | Definition |
|--------|-----------|
| **win_rate** | % of BUY decisions where actual return was positive |
| **avg_return** | Mean return of BUY decisions |
| **sharpe_proxy** | avg_return / stdev(returns) for BUY decisions |
| **max_drawdown** | Worst peak-to-trough in cumulative BUY returns |
| **profit_factor** | Sum of gains / abs(sum of losses) for BUY decisions |
| **precision** | TP / (TP + FP) where TP = BUY with positive outcome |
| **recall** | TP / (TP + FN) where FN = non-BUY with positive outcome |
| **total_decisions** | Count of BUY + AVOID decisions (excludes WAIT) |
| **skip_rate** | % of events where Hermes decided WAIT |

All metrics are computed from `DecisionRecord` objects and do not require any
external computation or LLM assistance.

### Breakdowns

Metrics are also computed per:

- **Market regime** (bull, bear, sideways, etc.)
- **Event type** (listing, airdrop, token_unlock, etc.)
- **Exchange** (binance, coinbase, kraken, etc.)

### Baseline Comparison

Three strategies are compared:

- **Buy-and-hold**: Average return if you bought every event unconditionally.
- **Random**: Expected return of a 50/50 random BUY/WAIT strategy (0.5 x buy_and_hold).
- **Hermes**: Actual replay performance using the intelligence pipeline.

## Future: A/B Testing

The replay engine enables comparing pipeline versions by:

1. Running the same historical events through version A and version B.
2. Comparing their `ReplayResult` metrics side by side.
3. Determining whether a new version statistically outperforms the old one.

This forms the foundation for:

- **Canary deployments**: Test new model weights or thresholds on historical data
  before rolling out to live signals.
- **Parameter optimization**: Sweep decision thresholds to find optimal values.
- **Regression testing**: Ensure pipeline changes do not degrade accuracy.
- **Component isolation**: Swap one sub-engine (e.g., new similarity algorithm)
  and measure its impact on overall performance.

## Consequences

**Positive:**

- Provides quantitative proof of pipeline quality before production deployment.
- Prevents look-ahead bias through chronological enforcement.
- Fully deterministic and reproducible (NO LLM zone).
- Enables data-driven pipeline improvements via A/B testing.
- Regime-aware breakdowns expose hidden weaknesses in specific market conditions.
- Baseline comparisons provide objective context for performance metrics.
- Integrates with the audit trail for full traceability.

**Negative:**

- Replay accuracy depends on the quality and completeness of historical data.
- Adding new sub-engines requires updating the replay pipeline to include them.
- Replay runs can be slow for large historical datasets (mitigated by batch_size
  configuration and potential future parallelization).
- Historical outcomes are labeled after the fact, which introduces a labeling
  dependency and requires a separate outcome measurement process.

**Neutral:**

- The engine itself does not persist results; that responsibility belongs to the
  caller or a future replay storage layer.
- Replay does not account for execution costs (slippage, fees) which would need
  a separate simulation layer for full P&L estimation.
