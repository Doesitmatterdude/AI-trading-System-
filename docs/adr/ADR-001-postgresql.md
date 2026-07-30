# ADR-001: Use PostgreSQL as Primary Datastore

## Status

Accepted

## Context

The Hermes Crypto Intelligence Platform needs a reliable, ACID-compliant datastore for event data, token metadata, historical prices, exchange listings, and alerts. The system requires:

- Strong consistency guarantees for financial data
- Support for complex queries across related entities
- JSONB support for flexible, semi-structured data (event metadata, API responses)
- Scalability to handle millions of rows of time-series and event data
- Mature async driver support for Python 3.12+

## Decision

Use PostgreSQL 16 as the primary relational datastore with the asyncpg driver for asynchronous access. SQLAlchemy 2.0 provides the ORM layer with Mapped[] type annotations. Alembic manages schema migrations.

## Consequences

**Positive:**

- ACID compliance ensures data integrity for financial event records
- JSONB columns enable flexible storage without schema changes for every new field
- Mature ecosystem with excellent tooling (pgAdmin, monitoring, backups)
- asyncpg provides high-performance async access, well-suited to our async architecture
- Rich indexing (B-tree, GIN for JSONB, partial indexes) supports complex queries
- Proven at scale for time-series workloads with table partitioning

**Negative:**

- Requires a managed database instance in production (operational overhead)
- Connection pooling must be carefully managed in async context
- Schema migrations require coordination during deployments

**Neutral:**

- Team has existing PostgreSQL expertise
- All major cloud providers offer managed PostgreSQL (RDS, Cloud SQL, etc.)
