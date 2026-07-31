# ADR-011: Source Reliability Engine - Dynamic Source Scoring

## Status

Accepted

## Context

The Hermes platform ingests data from multiple source types: exchange APIs, RSS feeds, web scrapers, social media, community channels, and on-chain explorers. Currently, the `DataValidator` in `validation.py` uses a fixed `SOURCE_RELIABILITY` dictionary with hard-coded weights per source type. This approach has several limitations:

- Weights do not reflect actual source performance over time
- A source that degrades in quality continues to receive the same weight
- New sources start with arbitrary weights rather than earning trust
- There is no feedback loop to reward accurate sources or penalize unreliable ones

Requirements:
- Dynamically score sources based on historical performance
- Weight recent performance more heavily than older performance (exponential decay)
- Track five independent factors: accuracy, timeliness, coverage, false positive rate, consistency
- Detect degrading sources for alerting
- Provide ranked source listings
- Maintain full determinism (no LLM, no AI calls)
- Eventually replace the fixed SOURCE_RELIABILITY weights in DataValidator

## Decision

We implement a `SourceReliabilityEngine` that computes rolling reliability scores per source using exponential decay weighting and five scoring factors.

### Source Types Covered

| Source Type | Examples |
|---|---|
| exchange_official | binance_api, okx_api |
| rss | binance_rss, coindesk_rss |
| web_scrape | coingecko_scrape |
| social | twitter, discord |
| community | reddit, telegram_groups |
| on_chain | etherscan, bscscan |

### Input: SourceValidationRecord

Each record captures a single source-event interaction:
- `source_id`: Unique source identifier
- `source_type`: Category from the table above
- `event_reported`: Whether the source reported this event
- `event_validated`: Whether the event was later confirmed as real
- `report_timestamp`: When the source reported
- `validation_timestamp`: When validation occurred (if available)
- `is_false_positive`: Whether the report was a false alarm
- `contradicts_reliable`: Whether the report contradicts other trusted sources

### Scoring Factors

1. **Accuracy Rate** (weight: 0.30): Weighted ratio of validated events to reported events. Uses exponential decay so recent accuracy matters more.

2. **Timeliness Score** (weight: 0.15): Based on average delay between report and validation timestamps. Uses sigmoid transform: `score = 1 / (1 + avg_delay_hours / 24)`. Zero delay gives 1.0; 24-hour delay gives 0.5.

3. **Coverage Rate** (weight: 0.15): Fraction of total system events that this source captured. Higher coverage indicates a more comprehensive source.

4. **False Positive Rate** (weight: 0.25, inverted): Weighted ratio of false positive reports to total reports. Inverted in the combined score (lower FP = higher contribution). This factor has the second-highest weight because false positives erode trust quickly.

5. **Consistency Score** (weight: 0.15): `1.0 - contradiction_rate`. Sources that contradict other reliable sources receive lower scores.

### Combined Score

```
reliability = 0.30 * accuracy + 0.15 * timeliness + 0.15 * coverage
            + 0.25 * (1.0 - false_positive_rate) + 0.15 * consistency
```

Result is clamped to [0.0, 1.0].

### Exponential Decay Weighting

Records are sorted by timestamp. The most recent record receives weight 1.0; each successively older record is multiplied by `decay_factor` (default 0.95). This ensures recent behavior dominates the score while older history still contributes.

### Trend Detection

Compares accuracy of the last 25% of records against overall accuracy:
- Recent > overall + 0.05: "improving"
- Recent < overall - 0.05: "degrading"
- Otherwise: "stable"

### Minimum Sample Size

Sources with fewer than `min_sample_size` records (default 5) receive a neutral reliability score of 0.5 rather than a potentially misleading computed value.

### Integration with DataValidator

The engine is designed so its output (`SourceReliabilityScore.reliability_score`) can directly replace the fixed values in `DataValidator.SOURCE_RELIABILITY`. The integration path is:

1. Accumulate `SourceValidationRecord` entries as events are validated
2. Periodically call `compute_reliability()` to refresh scores
3. Pass resulting scores as the `source_weights` parameter to `ConfidenceEngine`
4. Eventually deprecate the fixed `SOURCE_RELIABILITY` dict

## Consequences

**Positive:**

- Sources earn trust dynamically based on actual performance
- Degrading sources are detected automatically for alerting
- Recent behavior is prioritized via exponential decay
- Five independent factors provide a nuanced reliability picture
- Fully deterministic and reproducible computation
- No external dependencies beyond Python stdlib
- Clear upgrade path from fixed weights to dynamic scoring

**Negative:**

- Requires accumulation of validation records before scores become meaningful
- Min sample size threshold means new sources start at neutral 0.5
- Exponential decay may discount valid historical patterns if decay factor is too aggressive
- Coverage rate depends on knowing total event count, which may not always be precise

**Neutral:**

- Decay factor and min sample size are configurable per deployment
- Factor weights can be tuned based on backtesting
- The engine does not persist state; callers provide records each computation
- Additional factors (e.g., source uptime) can be added by extending the weight dict
