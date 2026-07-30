# ADR-003: Deterministic-First Architecture for All Data Processing

## Status

Accepted

## Context

The Hermes platform processes market data through collectors, validation, persistence, feature engineering, and research calculations. For a financial intelligence system, reproducibility is paramount:

- The same input data must always produce the same output
- Results must be auditable and explainable without ambiguity
- Backtesting requires deterministic replay of historical data
- Debugging requires the ability to reproduce any past result exactly
- Regulatory and compliance considerations demand auditability

LLMs are inherently non-deterministic (temperature, model updates, API availability) and introduce unpredictable latency and cost in critical data paths.

## Decision

All data processing components use only deterministic Python code:

- **Collectors**: Pure HTTP/WebSocket clients with deterministic parsing
- **Validation**: Rule-based validation with explicit schemas
- **Persistence**: Deterministic transformation before storage
- **Feature engineering**: Mathematical computations (indicators, statistics)
- **Research calculations**: Reproducible algorithms with fixed seeds where needed

No LLM is used in the data pipeline. LLMs are restricted to:

- Decision explanation (post-hoc, non-critical path)
- Natural language report generation
- User-facing Q&A interfaces

## Consequences

**Positive:**

- Fully reproducible results for any given input
- Testable with standard unit/integration tests
- Auditable processing for compliance requirements
- No API cost in the critical data path
- No latency spikes from external LLM API calls
- No hallucination risk in data processing
- Works offline/air-gapped after initial data collection

**Negative:**

- Cannot leverage LLM capabilities for complex text understanding in collectors
- Must manually implement parsing logic for unstructured sources
- More upfront development effort for rule-based systems

**Neutral:**

- LLMs remain available for non-critical explanation features
- Architecture does not preclude future selective LLM use if determinism guarantees improve
