"""SQLAlchemy 2.0 async models for the Hermes database.

All models correspond to the schema defined in docs/DATABASE_SCHEMA.md.
Every table includes created_at and updated_at timestamps.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    pass


class TimestampMixin:
    """Mixin providing created_at and updated_at timestamps."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Token(TimestampMixin, Base):
    """Cryptocurrency token metadata."""

    __tablename__ = "tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str | None] = mapped_column(String(100), unique=True)
    coingecko_id: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    market_cap_rank: Mapped[int | None] = mapped_column(Integer)
    category: Mapped[str | None] = mapped_column(String(50))
    website_url: Mapped[str | None] = mapped_column(String(500))
    github_url: Mapped[str | None] = mapped_column(String(500))
    twitter_url: Mapped[str | None] = mapped_column(String(500))

    # Relationships
    events: Mapped[list["Event"]] = relationship(back_populates="token", cascade="all, delete-orphan")
    exchange_listings: Mapped[list["ExchangeListing"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    token_unlocks: Mapped[list["TokenUnlock"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    token_burns: Mapped[list["TokenBurn"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    mainnet_events: Mapped[list["MainnetEvent"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    partnerships: Mapped[list["Partnership"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    governance_proposals: Mapped[list["Governance"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    historical_prices: Mapped[list["HistoricalPrice"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    historical_volumes: Mapped[list["HistoricalVolume"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    historical_predictions: Mapped[list["HistoricalPrediction"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )
    alerts: Mapped[list["Alert"]] = relationship(
        back_populates="token", cascade="all, delete-orphan"
    )


class Event(TimestampMixin, Base):
    """General event log for all detected events."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    severity: Mapped[str] = mapped_column(String(20), default="medium")
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    is_processed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    event_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="events")
    historical_predictions: Mapped[list["HistoricalPrediction"]] = relationship(
        back_populates="event"
    )
    alerts: Mapped[list["Alert"]] = relationship(back_populates="event")


class ExchangeListing(TimestampMixin, Base):
    """Token listings and delistings on exchanges."""

    __tablename__ = "exchange_listings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    trading_pair: Mapped[str] = mapped_column(String(20), nullable=False)
    listing_type: Mapped[str] = mapped_column(String(20), nullable=False, default="new")
    listing_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    announcement_url: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    spot_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    futures_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    leverage_max: Mapped[int | None] = mapped_column(Integer)
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="exchange_listings")

    __table_args__ = (
        UniqueConstraint("token_id", "exchange", "trading_pair", name="uq_exchange_listing"),
    )


class TokenUnlock(TimestampMixin, Base):
    """Scheduled and completed token unlock events."""

    __tablename__ = "token_unlocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    unlock_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    amount_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    percentage_of_supply: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    unlock_type: Mapped[str | None] = mapped_column(String(50))
    beneficiary: Mapped[str | None] = mapped_column(String(200))
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    source: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="token_unlocks")


class TokenBurn(TimestampMixin, Base):
    """Token burn events (permanent supply reduction)."""

    __tablename__ = "token_burns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    burn_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    amount_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    percentage_of_supply: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    burn_type: Mapped[str | None] = mapped_column(String(50))
    transaction_hash: Mapped[str | None] = mapped_column(String(200))
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    source: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="token_burns")


class MainnetEvent(TimestampMixin, Base):
    """Mainnet launches, upgrades, and hard forks."""

    __tablename__ = "mainnet_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    event_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    version: Mapped[str | None] = mapped_column(String(50))
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    github_release_url: Mapped[str | None] = mapped_column(String(1000))
    documentation_url: Mapped[str | None] = mapped_column(String(1000))
    source: Mapped[str | None] = mapped_column(String(200))
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="mainnet_events")


class Partnership(TimestampMixin, Base):
    """Partnership announcements between projects and organizations."""

    __tablename__ = "partnerships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    partner_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    partner_type: Mapped[str | None] = mapped_column(String(50))
    partnership_type: Mapped[str | None] = mapped_column(String(50))
    announcement_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    announcement_url: Mapped[str | None] = mapped_column(String(1000))
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    significance: Mapped[str] = mapped_column(String(20), default="medium")
    source: Mapped[str | None] = mapped_column(String(200))
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="partnerships")


class Governance(TimestampMixin, Base):
    """Governance proposals and voting events."""

    __tablename__ = "governance"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    proposal_id: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    proposal_type: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(50), default="active", index=True)
    voting_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voting_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    votes_for: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    votes_against: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    quorum_reached: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[str | None] = mapped_column(String(50))
    governance_platform: Mapped[str | None] = mapped_column(String(100))
    proposal_url: Mapped[str | None] = mapped_column(String(1000))
    source: Mapped[str | None] = mapped_column(String(200))
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="governance_proposals")


class HistoricalPrice(TimestampMixin, Base):
    """Historical OHLCV price data for tracked tokens."""

    __tablename__ = "historical_prices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    trading_pair: Mapped[str] = mapped_column(String(20), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False, default="1h", index=True)
    open_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    high_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    low_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    close_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    candle_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="historical_prices")

    __table_args__ = (
        UniqueConstraint(
            "token_id", "exchange", "trading_pair", "timeframe", "candle_timestamp",
            name="uq_historical_price",
        ),
    )


class HistoricalVolume(TimestampMixin, Base):
    """Aggregated volume data for trend analysis."""

    __tablename__ = "historical_volumes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    trading_pair: Mapped[str] = mapped_column(String(20), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False, default="1h", index=True)
    volume: Mapped[Decimal] = mapped_column(Numeric(30, 8), nullable=False)
    volume_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    trade_count: Mapped[int | None] = mapped_column(Integer)
    buy_volume: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    sell_volume: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    volume_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="historical_volumes")

    __table_args__ = (
        UniqueConstraint(
            "token_id", "exchange", "trading_pair", "timeframe", "volume_timestamp",
            name="uq_historical_volume",
        ),
    )


class HistoricalPrediction(TimestampMixin, Base):
    """AI predictions and their outcomes for model evaluation."""

    __tablename__ = "historical_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), index=True
    )
    prediction_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    predicted_direction: Mapped[str] = mapped_column(String(10), nullable=False)
    predicted_magnitude: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    confidence_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    time_horizon_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    reasoning: Mapped[str | None] = mapped_column(Text)
    model_used: Mapped[str | None] = mapped_column(String(100))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    llm_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    actual_direction: Mapped[str | None] = mapped_column(String(10))
    actual_magnitude: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    is_correct: Mapped[bool | None] = mapped_column(Boolean, index=True)
    evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    similar_historical_events: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="historical_predictions")
    event: Mapped["Event | None"] = relationship(back_populates="historical_predictions")
    alerts: Mapped[list["Alert"]] = relationship(back_populates="prediction")

    __table_args__ = (
        Index("idx_historical_predictions_created_at", "created_at"),
    )


class Alert(TimestampMixin, Base):
    """Alerts sent to users and their status."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tokens.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), index=True
    )
    prediction_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("historical_predictions.id", ondelete="SET NULL")
    )
    alert_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="telegram")
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), default="medium", index=True)
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    is_sent: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_action: Mapped[str | None] = mapped_column(String(50))
    user_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    token: Mapped["Token | None"] = relationship(back_populates="alerts")
    event: Mapped["Event | None"] = relationship(back_populates="alerts")
    prediction: Mapped["HistoricalPrediction | None"] = relationship(back_populates="alerts")

    __table_args__ = (
        Index("idx_alerts_created_at", "created_at"),
    )
