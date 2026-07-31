"""Historical Research Engine tables.

Revision ID: 002_research
Revises: 001_initial
Create Date: 2025-01-20

Creates the 14 ``historical_research_*`` tables that hermes.database.models has
declared since Stage 2.5 but that no migration ever created. Before this
revision ``alembic upgrade head`` produced 12 of the 26 tables the ORM declares,
so every research-engine write failed against a freshly migrated database with
UndefinedTableError. Found by MILESTONE 1 (see REALITY_CHECK_REPORT.md, P0-1).

Two deliberate points where this migration is stricter than the ORM:

1. UUID primary keys get ``server_default=gen_random_uuid()``. The ORM declares
   only a Python-side ``default=uuid.uuid4``, which means any writer that is not
   SQLAlchemy (psql, a raw asyncpg INSERT, ``COPY``) must supply the id itself.
   ``gen_random_uuid()`` is built into PostgreSQL 13+ and needs no extension.
2. ``validation_status`` and the ``historical_research_backfill_status`` counters
   get server defaults matching their ORM Python-side defaults, for the same
   reason.

Because of that, ``alembic revision --autogenerate`` will report these server
defaults as removable until the ORM declares them too. See TECH_DEBT.md TD-11.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "002_research"
down_revision: str | None = "001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Every research table carries these, via ResearchBaseMixin + TimestampMixin.
_RESEARCH_TABLES = (
    "historical_research_events",
    "historical_research_listings",
    "historical_research_delistings",
    "historical_research_unlocks",
    "historical_research_burns",
    "historical_research_mainnets",
    "historical_research_partnerships",
    "historical_research_governance",
    "historical_research_price_snapshots",
    "historical_research_volume_snapshots",
    "historical_research_market_snapshots",
    "historical_research_event_features",
    "historical_research_event_labels",
    "historical_research_backfill_status",
)


def _uuid_pk() -> sa.Column:
    """UUID primary key column with a server-side generator."""
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        nullable=False,
        server_default=sa.text("gen_random_uuid()"),
    )


def _research_common() -> list[sa.Column]:
    """The ResearchBaseMixin + TimestampMixin columns shared by all 14 tables."""
    return [
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column(
            "validation_status",
            sa.String(50),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    """Create the 14 historical research tables."""
    # historical_research_events -- parent of features and labels, so first.
    op.create_table(
        "historical_research_events",
        _uuid_pk(),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("event_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_events_event_type",
        "historical_research_events",
        ["event_type"],
    )
    op.create_index(
        "ix_historical_research_events_token_symbol",
        "historical_research_events",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_events_event_date",
        "historical_research_events",
        ["event_date"],
    )
    op.create_index(
        "ix_historical_research_events_validation_status",
        "historical_research_events",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_event_type_date",
        "historical_research_events",
        ["event_type", "event_date"],
    )
    op.create_index(
        "idx_research_event_symbol",
        "historical_research_events",
        ["token_symbol", "event_type"],
    )

    # historical_research_listings
    op.create_table(
        "historical_research_listings",
        _uuid_pk(),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("trading_pair", sa.String(20), nullable=False),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("announcement_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trading_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("market_cap", sa.Numeric(20, 2), nullable=True),
        sa.Column("fdv", sa.Numeric(20, 2), nullable=True),
        sa.Column("circulating_supply", sa.Numeric(30, 8), nullable=True),
        sa.Column("opening_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("highest_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("lowest_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("closing_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("price_15m", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_30m", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_1h", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_4h", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_24h", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_7d", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_30d", sa.Numeric(10, 4), nullable=True),
        sa.Column("price_90d", sa.Numeric(10, 4), nullable=True),
        sa.Column("trading_volume", sa.Numeric(30, 8), nullable=True),
        sa.Column("max_drawdown", sa.Numeric(10, 4), nullable=True),
        sa.Column("max_rally", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exchange",
            "trading_pair",
            "trading_start",
            name="uq_research_listing",
        ),
    )
    op.create_index(
        "ix_historical_research_listings_exchange",
        "historical_research_listings",
        ["exchange"],
    )
    op.create_index(
        "ix_historical_research_listings_token_symbol",
        "historical_research_listings",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_listings_validation_status",
        "historical_research_listings",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_listing_exchange_symbol",
        "historical_research_listings",
        ["exchange", "token_symbol"],
    )

    # historical_research_delistings
    op.create_table(
        "historical_research_delistings",
        _uuid_pk(),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("trading_pair", sa.String(20), nullable=False),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("announcement_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delisting_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("last_price", sa.Numeric(20, 8), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exchange",
            "trading_pair",
            "delisting_date",
            name="uq_research_delisting",
        ),
    )
    op.create_index(
        "ix_historical_research_delistings_exchange",
        "historical_research_delistings",
        ["exchange"],
    )
    op.create_index(
        "ix_historical_research_delistings_token_symbol",
        "historical_research_delistings",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_delistings_validation_status",
        "historical_research_delistings",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_delisting_exchange_symbol",
        "historical_research_delistings",
        ["exchange", "token_symbol"],
    )

    # historical_research_unlocks
    op.create_table(
        "historical_research_unlocks",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("unlock_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unlock_amount", sa.Numeric(30, 8), nullable=True),
        sa.Column("unlock_percentage", sa.Numeric(8, 4), nullable=True),
        sa.Column("investor_type", sa.String(50), nullable=True),
        sa.Column("price_before", sa.Numeric(20, 8), nullable=True),
        sa.Column("price_after", sa.Numeric(20, 8), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_unlocks_token_symbol",
        "historical_research_unlocks",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_unlocks_unlock_date",
        "historical_research_unlocks",
        ["unlock_date"],
    )
    op.create_index(
        "ix_historical_research_unlocks_validation_status",
        "historical_research_unlocks",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_unlock_symbol_date",
        "historical_research_unlocks",
        ["token_symbol", "unlock_date"],
    )

    # historical_research_burns
    op.create_table(
        "historical_research_burns",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("burn_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("burn_amount", sa.Numeric(30, 8), nullable=True),
        sa.Column("burn_percentage", sa.Numeric(8, 4), nullable=True),
        sa.Column("supply_reduction", sa.Numeric(30, 8), nullable=True),
        sa.Column("price_impact", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_burns_token_symbol",
        "historical_research_burns",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_burns_burn_date",
        "historical_research_burns",
        ["burn_date"],
    )
    op.create_index(
        "ix_historical_research_burns_validation_status",
        "historical_research_burns",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_burn_symbol_date",
        "historical_research_burns",
        ["token_symbol", "burn_date"],
    )

    # historical_research_mainnets
    op.create_table(
        "historical_research_mainnets",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("launch_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("network", sa.String(100), nullable=True),
        sa.Column("gas_token", sa.String(50), nullable=True),
        sa.Column("tps", sa.Integer(), nullable=True),
        sa.Column("validators", sa.Integer(), nullable=True),
        sa.Column("price_impact", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_mainnets_token_symbol",
        "historical_research_mainnets",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_mainnets_launch_date",
        "historical_research_mainnets",
        ["launch_date"],
    )
    op.create_index(
        "ix_historical_research_mainnets_validation_status",
        "historical_research_mainnets",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_mainnet_symbol_date",
        "historical_research_mainnets",
        ["token_symbol", "launch_date"],
    )

    # historical_research_partnerships
    op.create_table(
        "historical_research_partnerships",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("partner", sa.String(200), nullable=True),
        sa.Column("industry", sa.String(100), nullable=True),
        sa.Column("announcement_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expected_impact", sa.String(50), nullable=True),
        sa.Column("price_change", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_partnerships_token_symbol",
        "historical_research_partnerships",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_partnerships_partner",
        "historical_research_partnerships",
        ["partner"],
    )
    op.create_index(
        "ix_historical_research_partnerships_announcement_date",
        "historical_research_partnerships",
        ["announcement_date"],
    )
    op.create_index(
        "ix_historical_research_partnerships_validation_status",
        "historical_research_partnerships",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_partnership_symbol_date",
        "historical_research_partnerships",
        ["token_symbol", "announcement_date"],
    )

    # historical_research_governance
    op.create_table(
        "historical_research_governance",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("proposal_title", sa.String(500), nullable=True),
        sa.Column("proposal_type", sa.String(50), nullable=True),
        sa.Column("status", sa.String(50), nullable=True),
        sa.Column("voting_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voting_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.String(50), nullable=True),
        sa.Column("price_impact", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_governance_token_symbol",
        "historical_research_governance",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_governance_status",
        "historical_research_governance",
        ["status"],
    )
    op.create_index(
        "ix_historical_research_governance_validation_status",
        "historical_research_governance",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_governance_symbol",
        "historical_research_governance",
        ["token_symbol", "status"],
    )

    # historical_research_price_snapshots
    op.create_table(
        "historical_research_price_snapshots",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("open", sa.Numeric(20, 8), nullable=True),
        sa.Column("high", sa.Numeric(20, 8), nullable=True),
        sa.Column("low", sa.Numeric(20, 8), nullable=True),
        sa.Column("close", sa.Numeric(20, 8), nullable=True),
        sa.Column("volume", sa.Numeric(30, 8), nullable=True),
        sa.Column("timeframe", sa.String(10), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "token_symbol",
            "exchange",
            "timestamp",
            "timeframe",
            name="uq_research_price_snapshot",
        ),
    )
    op.create_index(
        "ix_historical_research_price_snapshots_token_symbol",
        "historical_research_price_snapshots",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_price_snapshots_exchange",
        "historical_research_price_snapshots",
        ["exchange"],
    )
    op.create_index(
        "ix_historical_research_price_snapshots_timestamp",
        "historical_research_price_snapshots",
        ["timestamp"],
    )
    op.create_index(
        "ix_historical_research_price_snapshots_validation_status",
        "historical_research_price_snapshots",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_price_snap_exchange_symbol",
        "historical_research_price_snapshots",
        ["exchange", "token_symbol"],
    )

    # historical_research_volume_snapshots
    op.create_table(
        "historical_research_volume_snapshots",
        _uuid_pk(),
        sa.Column("token_symbol", sa.String(20), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("volume_24h", sa.Numeric(30, 8), nullable=True),
        sa.Column("volume_change_pct", sa.Numeric(10, 4), nullable=True),
        sa.Column("trade_count", sa.Integer(), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "token_symbol",
            "exchange",
            "timestamp",
            name="uq_research_volume_snapshot",
        ),
    )
    op.create_index(
        "ix_historical_research_volume_snapshots_token_symbol",
        "historical_research_volume_snapshots",
        ["token_symbol"],
    )
    op.create_index(
        "ix_historical_research_volume_snapshots_exchange",
        "historical_research_volume_snapshots",
        ["exchange"],
    )
    op.create_index(
        "ix_historical_research_volume_snapshots_timestamp",
        "historical_research_volume_snapshots",
        ["timestamp"],
    )
    op.create_index(
        "ix_historical_research_volume_snapshots_validation_status",
        "historical_research_volume_snapshots",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_vol_snap_exchange_symbol",
        "historical_research_volume_snapshots",
        ["exchange", "token_symbol"],
    )

    # historical_research_market_snapshots
    op.create_table(
        "historical_research_market_snapshots",
        _uuid_pk(),
        sa.Column("snapshot_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("btc_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("eth_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("total_market_cap", sa.Numeric(20, 2), nullable=True),
        sa.Column("btc_dominance", sa.Numeric(6, 2), nullable=True),
        sa.Column("fear_greed_index", sa.Integer(), nullable=True),
        sa.Column("funding_rates", postgresql.JSONB(), nullable=True),
        sa.Column("open_interest", sa.Numeric(20, 2), nullable=True),
        sa.Column("stablecoin_market_cap", sa.Numeric(20, 2), nullable=True),
        sa.Column("average_funding", sa.Numeric(10, 6), nullable=True),
        sa.Column("volatility", sa.Numeric(10, 4), nullable=True),
        sa.Column("total_volume", sa.Numeric(20, 2), nullable=True),
        sa.Column("btc_trend", sa.String(20), nullable=True),
        sa.Column("eth_trend", sa.String(20), nullable=True),
        sa.Column("altcoin_trend", sa.String(20), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_historical_research_market_snapshots_snapshot_time",
        "historical_research_market_snapshots",
        ["snapshot_time"],
    )
    op.create_index(
        "ix_historical_research_market_snapshots_validation_status",
        "historical_research_market_snapshots",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_market_snap_time",
        "historical_research_market_snapshots",
        ["snapshot_time"],
    )

    # historical_research_event_features
    op.create_table(
        "historical_research_event_features",
        _uuid_pk(),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("days_since_launch", sa.Integer(), nullable=True),
        sa.Column("market_cap_category", sa.String(20), nullable=True),
        sa.Column("fdv_ratio", sa.Numeric(10, 4), nullable=True),
        sa.Column("liquidity_score", sa.Numeric(10, 4), nullable=True),
        sa.Column("exchange_tier", sa.Integer(), nullable=True),
        sa.Column("btc_trend", sa.String(20), nullable=True),
        sa.Column("volume_change", sa.Numeric(10, 4), nullable=True),
        sa.Column("volatility", sa.Numeric(10, 4), nullable=True),
        sa.Column("event_type", sa.String(50), nullable=True),
        sa.Column("sector", sa.String(50), nullable=True),
        sa.Column("blockchain", sa.String(50), nullable=True),
        sa.Column("community_score", sa.Numeric(10, 4), nullable=True),
        sa.Column("developer_activity", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["historical_research_events.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_historical_research_event_features_event_id",
        "historical_research_event_features",
        ["event_id"],
    )
    op.create_index(
        "ix_historical_research_event_features_validation_status",
        "historical_research_event_features",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_feature_event_id",
        "historical_research_event_features",
        ["event_id"],
    )

    # historical_research_event_labels
    op.create_table(
        "historical_research_event_labels",
        _uuid_pk(),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label_type", sa.String(50), nullable=True),
        sa.Column("label_value", sa.String(200), nullable=True),
        sa.Column("timeframe", sa.String(10), nullable=True),
        sa.Column("actual_price_change", sa.Numeric(10, 4), nullable=True),
        sa.Column("actual_volume_change", sa.Numeric(10, 4), nullable=True),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["historical_research_events.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_historical_research_event_labels_event_id",
        "historical_research_event_labels",
        ["event_id"],
    )
    op.create_index(
        "ix_historical_research_event_labels_validation_status",
        "historical_research_event_labels",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_label_event_id",
        "historical_research_event_labels",
        ["event_id"],
    )

    # historical_research_backfill_status
    op.create_table(
        "historical_research_backfill_status",
        _uuid_pk(),
        sa.Column("task_name", sa.String(200), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=True),
        sa.Column("event_type", sa.String(50), nullable=True),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_processed_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_records", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_records", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(50), nullable=False, server_default="pending"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("resumed_count", sa.Integer(), nullable=False, server_default="0"),
        *_research_common(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_name",
            "exchange",
            "event_type",
            name="uq_research_backfill_task",
        ),
    )
    op.create_index(
        "ix_historical_research_backfill_status_exchange",
        "historical_research_backfill_status",
        ["exchange"],
    )
    op.create_index(
        "ix_historical_research_backfill_status_event_type",
        "historical_research_backfill_status",
        ["event_type"],
    )
    op.create_index(
        "ix_historical_research_backfill_status_status",
        "historical_research_backfill_status",
        ["status"],
    )
    op.create_index(
        "ix_historical_research_backfill_status_validation_status",
        "historical_research_backfill_status",
        ["validation_status"],
    )
    op.create_index(
        "idx_research_backfill_exchange_type",
        "historical_research_backfill_status",
        ["exchange", "event_type"],
    )


def downgrade() -> None:
    """Drop the 14 historical research tables.

    Children before parents: features and labels hold a CASCADE foreign key onto
    historical_research_events.
    """
    for table in reversed(_RESEARCH_TABLES):
        op.drop_table(table)
