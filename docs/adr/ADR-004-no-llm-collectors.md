# ADR-004: No LLM Usage in Collectors or Data Pipeline

## Status

Accepted

## Context

Data integrity is the foundation of the Hermes platform. The collectors gather market data from exchanges, news sources, and on-chain events. This data flows through validation, persistence, feature engineering, statistics, and indicator calculations.

Using LLMs in any part of this pipeline would introduce:

- Non-deterministic outputs that vary between runs
- Dependency on external API availability for critical operations
- Hallucination risk in extracted/transformed data
- Unpredictable per-request costs that scale with data volume
- Latency variability that affects real-time processing

## Decision

LLMs are permitted ONLY for:

- **Decision explanation**: Generating human-readable explanations of why an alert was triggered
- **Natural language reports**: Summarizing analysis results for end users

LLMs are NOT permitted in:

- Data collectors (exchange, news, on-chain)
- Data validation and normalization
- Persistence layer transformations
- Feature engineering and indicator calculations
- Research engine statistical computations
- Alert condition evaluation

All collectors, validation, persistence, feature engineering, statistics, and indicators use pure deterministic Python.

## Consequences

**Positive:**

- Lower operational cost (no per-token charges in high-volume data paths)
- Reproducible data at every stage of the pipeline
- No hallucination risk in stored data or computed features
- System operates independently of LLM provider availability
- Faster processing (no round-trip to external APIs)
- Simpler testing (deterministic inputs produce deterministic outputs)

**Negative:**

- Must build explicit parsers for each data source
- Cannot auto-adapt to format changes in source data
- Natural language processing in collectors requires manual rules

**Neutral:**

- This decision can be revisited per-component if deterministic LLM guarantees emerge
- Explanation features remain enhanced by LLM capabilities
