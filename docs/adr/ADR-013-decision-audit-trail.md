# ADR-013: Decision Audit Trail - Full Decision Reproducibility

## Status

Accepted

## Context

The Hermes platform makes intelligence-based recommendations (BUY, WAIT, AVOID) for crypto events. For regulatory compliance, debugging, accuracy tracking, and system improvement, every decision must be fully reproducible. We need to answer:

- "Show me every decision Hermes made about token X"
- "What was the win rate of BUY recommendations in the last 30 days?"
- "Replay decision #123 with the current pipeline version"
- "Why did Hermes recommend AVOID for this event?"

Requirements:
- Store the complete chain from input to output for every decision
- Enable querying by event type, token, and time range
- Track actual outcomes to measure prediction accuracy
- Export decisions in a format suitable for pipeline replay
- Design for future PostgreSQL backing without API changes
- Remain fully deterministic (no LLM, no AI calls)

## Decision

We implement a `DecisionRecord` dataclass and `AuditTrail` class in `src/hermes/plugins/research_engine/audit.py`.

### DecisionRecord Completeness

Each record captures the full decision context:
- `decision_id`: UUID for unique identification
- `timestamp`: When the decision was made
- `event`: The triggering ResearchEvent
- `input_features`: The FeatureVector used for analysis
- `market_context`: MarketContext at decision time
- `regime_at_decision`: MarketRegime classification
- `similar_events`: List of SimilarEvent found by SimilarityEngine
- `impact_profile`: EventImpactProfile from EventImpactEngine
- `correlation_results`: Relevant CorrelationResult entries
- `confidence_assessment`: ConfidenceAssessment from ConfidenceEngine
- `explanation`: Structured Explanation from ExplanationBuilder
- `final_recommendation`: "BUY", "WAIT", or "AVOID"
- `final_confidence`: Confidence in the recommendation (0.0 to 1.0)
- `outcome`: Actual outcome (filled later)
- `outcome_measured_at`: When the outcome was observed

### Storage Backend Abstraction

The `StorageBackend` ABC defines the persistence interface:
- `store(record)`: Persist a decision record
- `get(decision_id)`: Retrieve by ID
- `query_by_event(event_type, token)`: Query by event criteria
- `query_by_range(start, end)`: Query by time range
- `update_outcome(decision_id, outcome, timestamp)`: Record actual outcome
- `get_all()`: Retrieve all records

The `InMemoryBackend` implementation stores records in a Python list with a dictionary index for O(1) lookups by ID. This is suitable for testing and development.

### Replay Capability

The `export_for_replay()` method serializes a decision record into a plain dictionary that can be:
1. Serialized to JSON for storage
2. Passed to a replay engine to re-run the decision pipeline
3. Compared against current pipeline outputs for regression testing

### Accuracy Tracking

The `get_accuracy_report()` method computes:
- Total decisions and decisions with recorded outcomes
- Recommendation distribution (BUY/WAIT/AVOID counts)
- Win rate: percentage of BUY decisions with positive return outcomes
- Average confidence across all decisions

Win rate is computed by parsing the return percentage from the outcome string format: "description (+X.XX%)" or "description (-X.XX%)".

### Outcome Recording

The `record_outcome()` method accepts:
- `decision_id`: Which decision to update
- `outcome`: Description of what happened
- `return_pct`: The actual return percentage

The outcome is stored as a formatted string combining the description and return percentage, along with a timestamp of when the outcome was measured.

## Consequences

**Positive:**

- Every decision is fully reproducible from stored inputs
- Accuracy can be measured objectively over time
- Decisions can be replayed against updated pipeline versions
- Storage backend is swappable (in-memory for dev, PostgreSQL for production)
- Querying by event type, token, or time range supports common investigations
- No external dependencies for the core logic

**Negative:**

- In-memory backend does not survive process restarts
- DecisionRecord is large due to storing all engine outputs
- Outcome recording requires a separate process to fill in actual returns
- Win rate only measures BUY decisions (WAIT and AVOID not tracked)

**Neutral:**

- The StorageBackend ABC makes PostgreSQL migration straightforward
- Export format is JSON-serializable but does not include all nested objects
- Decision IDs are UUIDs generated externally (not auto-incremented)
- The audit trail does not enforce any business logic on recommendations
