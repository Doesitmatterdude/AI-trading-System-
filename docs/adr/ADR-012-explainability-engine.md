# ADR-012: Explainability Engine - Structured Explanation Generation

## Status

Accepted

## Context

The Hermes platform produces intelligence outputs from multiple engines: SimilarityEngine, EventImpactEngine, CorrelationEngine, MarketRegimeEngine, and ConfidenceEngine. Each engine produces a specialized result, but there is no unified mechanism to explain WHY the system reached a particular conclusion.

For trust, auditability, and future LLM rendering (Stage 4), every intelligence output must carry a structured explanation showing:
- What evidence supports the conclusion
- What evidence argues against it
- What risks exist
- What assumptions were made
- How much data informed the conclusion

Requirements:
- Produce structured explanations, not natural language prose
- Combine evidence from multiple engines into composite explanations
- Support programmatic consumption (dataclass-based)
- Remain fully deterministic (no LLM, no AI calls)
- Quantify data quality and sample size
- Track both supporting and counter-evidence

## Decision

We implement an `ExplanationBuilder` class in `src/hermes/plugins/research_engine/explainability.py` that assembles `Explanation` dataclass instances from engine outputs.

### Evidence Dataclass

Each piece of evidence is represented as:
- `factor`: The factor name (e.g., "exchange_tier", "market_regime", "historical_win_rate")
- `value`: The factor value (e.g., "tier_1", "bull", "72%")
- `weight`: Contribution weight (0.0 to 1.0)
- `direction`: "supporting" or "opposing"
- `source`: Which engine/module produced this evidence

### Explanation Dataclass

Each explanation contains:
- `conclusion`: The finding (structured string, not prose)
- `confidence`: Overall confidence (0.0 to 1.0)
- `supporting_evidence`: List of Evidence instances that support the conclusion
- `counter_evidence`: List of Evidence instances that argue against it
- `risk_factors`: What could go wrong (list of strings)
- `assumptions`: What the conclusion depends on (list of strings)
- `data_quality`: Aggregate quality score based on sample size (log2 scaling)
- `sample_size`: Number of historical events informing this conclusion
- `similar_events_summary`: Optional summary of top similar events

### ExplanationBuilder Pattern

The builder provides specialized methods for each engine type:
- `build_similarity_explanation()`: Explains similarity-based predictions
- `build_impact_explanation()`: Explains historical impact analysis
- `build_correlation_explanation()`: Explains multi-factor correlations
- `build_regime_explanation()`: Explains market regime classification
- `build_composite_explanation()`: Merges all engine outputs into one unified explanation

### Composite Explanation Strategy

The composite method:
1. Calls individual build methods for each available engine output
2. Merges all supporting and counter evidence into unified lists
3. Deduplicates risk factors and assumptions
4. Uses ConfidenceAssessment confidence if available, otherwise averages individual confidences
5. Takes maximum sample size across engines
6. Joins individual conclusions with semicolons

### Data Quality Scoring

Uses the same log2 scaling pattern as ConfidenceEngine:
```
quality = min(1.0, log2(sample_size + 1) / log2(100))
```

This gives approximately 1.0 quality at 100 samples.

## Consequences

**Positive:**

- Every intelligence output is explainable and auditable
- Structured format enables both programmatic and future LLM-rendered consumption
- Counter-evidence explicitly tracked, preventing overconfidence
- Risk factors surfaced proactively
- Fully deterministic and reproducible
- No external dependencies beyond Python stdlib
- Clean separation between structure (this engine) and rendering (future Stage 4)

**Negative:**

- Explanations are verbose for programmatic consumers who only need the conclusion
- Composite explanations may contain many evidence items that need filtering for display
- Conclusion strings are structured but not human-friendly without rendering

**Neutral:**

- Weight values in Evidence are relative, not absolute
- The builder does not persist state; each call is independent
- Additional engines can be integrated by adding new build methods
- The Explanation dataclass can be extended with new fields without breaking consumers
