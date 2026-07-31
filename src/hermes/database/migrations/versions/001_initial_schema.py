"""Initial schema - baseline migration.

Revision ID: 001_initial
Revises: None
Create Date: 2025-01-20

Creates all tables defined in hermes.database.models as of the
Architecture Freeze baseline.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create all baseline tables."""
    # tokens
    op.create_table(
        "tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("slug", sa.String(100), nullable=True),
        sa.Column("coingecko_id", sa.String(100), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True, default=True),
        sa.Column("market_cap_rank", sa.Integer(), nullable=True),
        sa.Column("category", sa.String(50), nullable=True),
        sa.Column("website_url", sa.String(500), nullable=True),
        sa.Column("github_url", sa.String(500), nullable=True),
        sa.Column("twitter_url", sa.String(500), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_tokens_symbol", "tokens", ["symbol"])
    op.create_index("ix_tokens_is_active", "tokens", ["is_active"])

    # events
    op.create_table(
        "events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("severity", sa.String(20), nullable=True, default="medium"),
        sa.Column("confidence_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("is_processed", sa.Boolean(), nullable=True, default=False),
        sa.Column("event_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_events_token_id", "events", ["token_id"])
    op.create_index("ix_events_event_type", "events", ["event_type"])
    op.create_index("ix_events_is_processed", "events", ["is_processed"])
    op.create_index("ix_events_event_date", "events", ["event_date"])

    # exchange_listings
    op.create_table(
        "exchange_listings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("trading_pair", sa.String(20), nullable=False),
        sa.Column("listing_type", sa.String(20), nullable=False, default="new"),
        sa.Column("listing_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("announcement_url", sa.String(1000), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True, default=True),
        sa.Column("spot_enabled", sa.Boolean(), nullable=True, default=True),
        sa.Column("futures_enabled", sa.Boolean(), nullable=True, default=False),
        sa.Column("leverage_max", sa.Integer(), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("token_id", "exchange", "trading_pair", name="uq_exchange_listing"),
    )
    op.create_index("ix_exchange_listings_token_id", "exchange_listings", ["token_id"])
    op.create_index("ix_exchange_listings_exchange", "exchange_listings", ["exchange"])
    op.create_index("ix_exchange_listings_listing_date", "exchange_listings", ["listing_date"])

    # token_unlocks
    op.create_table(
        "token_unlocks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("unlock_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount", sa.Numeric(30, 8), nullable=False),
        sa.Column("amount_usd", sa.Numeric(20, 2), nullable=True),
        sa.Column("percentage_of_supply", sa.Numeric(8, 4), nullable=True),
        sa.Column("unlock_type", sa.String(50), nullable=True),
        sa.Column("beneficiary", sa.String(200), nullable=True),
        sa.Column("is_completed", sa.Boolean(), nullable=True, default=False),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_token_unlocks_token_id", "token_unlocks", ["token_id"])
    op.create_index("ix_token_unlocks_unlock_date", "token_unlocks", ["unlock_date"])
    op.create_index("ix_token_unlocks_is_completed", "token_unlocks", ["is_completed"])

    # token_burns
    op.create_table(
        "token_burns",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("burn_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount", sa.Numeric(30, 8), nullable=False),
        sa.Column("amount_usd", sa.Numeric(20, 2), nullable=True),
        sa.Column("percentage_of_supply", sa.Numeric(8, 4), nullable=True),
        sa.Column("burn_type", sa.String(50), nullable=True),
        sa.Column("transaction_hash", sa.String(200), nullable=True),
        sa.Column("is_verified", sa.Boolean(), nullable=True, default=False),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_token_burns_token_id", "token_burns", ["token_id"])
    op.create_index("ix_token_burns_burn_date", "token_burns", ["burn_date"])
    op.create_index("ix_token_burns_is_verified", "token_burns", ["is_verified"])

    # mainnet_events
    op.create_table(
        "mainnet_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("event_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("version", sa.String(50), nullable=True),
        sa.Column("is_completed", sa.Boolean(), nullable=True, default=False),
        sa.Column("github_release_url", sa.String(1000), nullable=True),
        sa.Column("documentation_url", sa.String(1000), nullable=True),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_mainnet_events_token_id", "mainnet_events", ["token_id"])
    op.create_index("ix_mainnet_events_event_type", "mainnet_events", ["event_type"])
    op.create_index("ix_mainnet_events_event_date", "mainnet_events", ["event_date"])

    # partnerships
    op.create_table(
        "partnerships",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("partner_name", sa.String(200), nullable=False),
        sa.Column("partner_type", sa.String(50), nullable=True),
        sa.Column("partnership_type", sa.String(50), nullable=True),
        sa.Column("announcement_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("announcement_url", sa.String(1000), nullable=True),
        sa.Column("is_verified", sa.Boolean(), nullable=True, default=False),
        sa.Column("significance", sa.String(20), nullable=True, default="medium"),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_partnerships_token_id", "partnerships", ["token_id"])
    op.create_index("ix_partnerships_partner_name", "partnerships", ["partner_name"])
    op.create_index("ix_partnerships_announcement_date", "partnerships", ["announcement_date"])

    # governance
    op.create_table(
        "governance",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("proposal_id", sa.String(100), nullable=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("proposal_type", sa.String(50), nullable=True),
        sa.Column("status", sa.String(50), nullable=True, default="active"),
        sa.Column("voting_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voting_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("votes_for", sa.Numeric(30, 8), nullable=True),
        sa.Column("votes_against", sa.Numeric(30, 8), nullable=True),
        sa.Column("quorum_reached", sa.Boolean(), nullable=True, default=False),
        sa.Column("result", sa.String(50), nullable=True),
        sa.Column("governance_platform", sa.String(100), nullable=True),
        sa.Column("proposal_url", sa.String(1000), nullable=True),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_governance_token_id", "governance", ["token_id"])
    op.create_index("ix_governance_status", "governance", ["status"])
    op.create_index("ix_governance_voting_end", "governance", ["voting_end"])

    # historical_prices
    op.create_table(
        "historical_prices",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("trading_pair", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(10), nullable=False, default="1h"),
        sa.Column("open_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("high_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("low_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("close_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("volume", sa.Numeric(30, 8), nullable=False),
        sa.Column("candle_timestamp", sa.DateTime(timezone=True), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "token_id",
            "exchange",
            "trading_pair",
            "timeframe",
            "candle_timestamp",
            name="uq_historical_price",
        ),
    )
    op.create_index("ix_historical_prices_token_id", "historical_prices", ["token_id"])
    op.create_index("ix_historical_prices_timeframe", "historical_prices", ["timeframe"])
    op.create_index(
        "ix_historical_prices_candle_timestamp", "historical_prices", ["candle_timestamp"]
    )

    # historical_volumes
    op.create_table(
        "historical_volumes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("trading_pair", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(10), nullable=False, default="1h"),
        sa.Column("volume", sa.Numeric(30, 8), nullable=False),
        sa.Column("volume_usd", sa.Numeric(20, 2), nullable=True),
        sa.Column("trade_count", sa.Integer(), nullable=True),
        sa.Column("buy_volume", sa.Numeric(30, 8), nullable=True),
        sa.Column("sell_volume", sa.Numeric(30, 8), nullable=True),
        sa.Column("volume_timestamp", sa.DateTime(timezone=True), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "token_id",
            "exchange",
            "trading_pair",
            "timeframe",
            "volume_timestamp",
            name="uq_historical_volume",
        ),
    )
    op.create_index("ix_historical_volumes_token_id", "historical_volumes", ["token_id"])
    op.create_index("ix_historical_volumes_timeframe", "historical_volumes", ["timeframe"])
    op.create_index(
        "ix_historical_volumes_volume_timestamp", "historical_volumes", ["volume_timestamp"]
    )

    # historical_predictions
    op.create_table(
        "historical_predictions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("event_id", sa.Integer(), nullable=True),
        sa.Column("prediction_type", sa.String(50), nullable=False),
        sa.Column("predicted_direction", sa.String(10), nullable=False),
        sa.Column("predicted_magnitude", sa.Numeric(8, 4), nullable=True),
        sa.Column("confidence_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("time_horizon_hours", sa.Integer(), nullable=False, default=24),
        sa.Column("reasoning", sa.Text(), nullable=True),
        sa.Column("model_used", sa.String(100), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("llm_cost_usd", sa.Numeric(10, 6), nullable=True),
        sa.Column("actual_direction", sa.String(10), nullable=True),
        sa.Column("actual_magnitude", sa.Numeric(8, 4), nullable=True),
        sa.Column("is_correct", sa.Boolean(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("similar_historical_events", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_historical_predictions_token_id", "historical_predictions", ["token_id"])
    op.create_index("ix_historical_predictions_event_id", "historical_predictions", ["event_id"])
    op.create_index(
        "ix_historical_predictions_prediction_type", "historical_predictions", ["prediction_type"]
    )
    op.create_index(
        "ix_historical_predictions_is_correct", "historical_predictions", ["is_correct"]
    )
    op.create_index(
        "idx_historical_predictions_created_at", "historical_predictions", ["created_at"]
    )

    # alerts
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=True),
        sa.Column("event_id", sa.Integer(), nullable=True),
        sa.Column("prediction_id", sa.Integer(), nullable=True),
        sa.Column("alert_type", sa.String(50), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False, default="telegram"),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(20), nullable=True, default="medium"),
        sa.Column("confidence_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("is_sent", sa.Boolean(), nullable=True, default=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=True, default=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_action", sa.String(50), nullable=True),
        sa.Column("user_action_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("telegram_message_id", sa.BigInteger(), nullable=True),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["token_id"], ["tokens.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["prediction_id"], ["historical_predictions.id"], ondelete="SET NULL"
        ),
    )
    op.create_index("ix_alerts_token_id", "alerts", ["token_id"])
    op.create_index("ix_alerts_event_id", "alerts", ["event_id"])
    op.create_index("ix_alerts_alert_type", "alerts", ["alert_type"])
    op.create_index("ix_alerts_severity", "alerts", ["severity"])
    op.create_index("ix_alerts_is_sent", "alerts", ["is_sent"])
    op.create_index("idx_alerts_created_at", "alerts", ["created_at"])


def downgrade() -> None:
    """Drop all baseline tables in reverse order."""
    op.drop_table("alerts")
    op.drop_table("historical_predictions")
    op.drop_table("historical_volumes")
    op.drop_table("historical_prices")
    op.drop_table("governance")
    op.drop_table("partnerships")
    op.drop_table("mainnet_events")
    op.drop_table("token_burns")
    op.drop_table("token_unlocks")
    op.drop_table("exchange_listings")
    op.drop_table("events")
    op.drop_table("tokens")
