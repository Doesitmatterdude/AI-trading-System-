# ADR-002: MessageBus Abstraction Over Transport Layer

## Status

Accepted

## Context

The Hermes platform uses event-driven communication between plugins. The system must not depend directly on any specific message broker technology. Different deployment environments have different requirements:

- Development and testing: no external infrastructure needed
- Single-process mode: minimal overhead, in-memory communication
- Production: durable, distributed messaging with consumer groups
- Future: potential migration to NATS or Kafka as scale demands change

Directly coupling to Redis Streams (or any broker) would make testing difficult, increase infrastructure requirements for development, and lock the architecture to a single technology.

## Decision

Define an abstract `MessageBus` base class (ABC) with the following interface:

- `publish(channel, message)` - send a message to a channel
- `subscribe(channel, handler)` - register a handler for a channel
- `unsubscribe(channel)` - remove all handlers for a channel
- `start()` / `stop()` - lifecycle management
- `health_check()` - operational status

Provide concrete implementations:

1. **InMemoryBus** - for testing and single-process mode (no external deps)
2. **RedisStreamsBus** - for production with Redis Streams (XADD/XREADGROUP)
3. Future: **NatsBus**, **KafkaBus** as needed

The `redis` package is imported conditionally so the core module does not fail without it installed.

## Consequences

**Positive:**

- Plugins are testable in complete isolation using InMemoryBus
- Transport layer is swappable without modifying any plugin code
- Development environment requires zero external infrastructure
- Consumer group semantics in RedisStreamsBus provide at-least-once delivery
- Graceful degradation if redis package is not installed

**Negative:**

- Slight overhead from the abstraction layer (negligible for our throughput)
- Must ensure all implementations maintain consistent semantics
- Testing RedisStreamsBus requires mocking or integration test environment

**Neutral:**

- Design follows the same ABC + abstractmethod pattern used by HermesPlugin
- Future implementations (NATS, Kafka) slot in without architecture changes
