# ADR-005: Event-Driven Architecture via MessageBus

## Status

Accepted

## Context

The Hermes platform is composed of multiple plugins that need to communicate:

- Exchange monitor detects a new listing and other plugins need to react
- Historical collector completes a data fetch and downstream processing should begin
- Event persistence stores a record and alerts need to be evaluated
- Research engine produces a signal and notification should be dispatched

Direct coupling between plugins creates a tangled dependency graph that is hard to test, extend, and maintain. Adding a new plugin should not require modifying existing ones.

## Decision

All inter-plugin communication goes through MessageBus channels using a publish/subscribe pattern:

- Plugins **publish** events to named channels (e.g., `events.listing.new`, `data.prices.updated`)
- Plugins **subscribe** to channels they are interested in
- The MessageBus implementation (InMemoryBus or RedisStreamsBus) handles delivery
- Plugins never import or call other plugins directly

Channel naming convention: `{domain}.{entity}.{action}` (e.g., `exchange.listing.detected`, `research.signal.generated`)

## Consequences

**Positive:**

- Loose coupling between plugins (plugins only know about channels, not each other)
- Easy to add new plugins without modifying existing code
- Testable in isolation using InMemoryBus (no infrastructure needed)
- Natural fit for async/await architecture
- Supports both single-process (InMemoryBus) and distributed (RedisStreamsBus) deployment
- Event replay possible with durable streams (Redis Streams)

**Negative:**

- Indirect communication makes control flow less obvious
- Must define and document channel contracts (message schemas)
- Eventual consistency between plugins (not instant state sharing)
- Debugging requires tracing through event chains

**Neutral:**

- Consistent with industry patterns (event sourcing, CQRS)
- Message schemas should be documented in a central registry as the system grows
- Monitoring and observability tooling can tap into the bus for system-wide visibility
