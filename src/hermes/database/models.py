"""SQLAlchemy 2.0 async models for the Hermes database.

All models correspond to the schema defined in docs/DATABASE_SCHEMA.md.
Every table includes created_at and updated_at timestamps.
"""

import uuid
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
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


# =============================================================================
# Stage 2.5: Historical Research Engine Models
# =============================================================================
# All new models below use UUID primary keys and include:
# id (UUID PK), created_at, updated_at, source, confidence, validation_status
# =============================================================================


class ResearchBaseMixin(TimestampMixin):
    """Mixin for all research engine tables providing common fields."""

    source: Mapped[str | None] = mapped_column(String(200))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    validation_status: Mapped[str] = mapped_column(
        String(50), default="pending", index=True
    )


class HistoricalResearchEvent(ResearchBaseMixin, Base):
    """General historical research event covering all 18 event types."""

    __tablename__ = "historical_research_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    event_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    raw_data: Mapped[dict | None] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)

    # Relationships
    features: Mapped[list["HistoricalResearchEventFeature"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )
    labels: Mapped[list["HistoricalResearchEventLabel"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index(
            "idx_research_event_type_date", "event_type", "event_date"
        ),
        Index(
            "idx_research_event_symbol", "token_symbol", "event_type"
        ),
    )


class HistoricalResearchListing(ResearchBaseMixin, Base):
    """Historical listing events with full price timeframe data."""

    __tablename__ = "historical_research_listings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    trading_pair: Mapped[str] = mapped_column(String(20), nullable=False)
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    announcement_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trading_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    fdv: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    circulating_supply: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    opening_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    highest_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    lowest_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    closing_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    # Price changes at various timeframes (percentage)
    price_15m: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_30m: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_1h: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_4h: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_24h: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_7d: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_30d: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    price_90d: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    trading_volume: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    max_drawdown: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    max_rally: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    __table_args__ = (
        Index(
            "idx_research_listing_exchange_symbol", "exchange", "token_symbol"
        ),
        UniqueConstraint(
            "exchange", "trading_pair", "trading_start",
            name="uq_research_listing",
        ),
    )


class HistoricalResearchDelisting(ResearchBaseMixin, Base):
    """Historical delisting events."""

    __tablename__ = "historical_research_delistings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    trading_pair: Mapped[str] = mapped_column(String(20), nullable=False)
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    announcement_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delisting_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    last_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))

    __table_args__ = (
        Index(
            "idx_research_delisting_exchange_symbol", "exchange", "token_symbol"
        ),
        UniqueConstraint(
            "exchange", "trading_pair", "delisting_date",
            name="uq_research_delisting",
        ),
    )


class HistoricalResearchUnlock(ResearchBaseMixin, Base):
    """Historical token unlock events with investor type classification."""

    __tablename__ = "historical_research_unlocks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    unlock_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    unlock_amount: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    unlock_percentage: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    investor_type: Mapped[str | None] = mapped_column(String(50))
    price_before: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    price_after: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))

    __table_args__ = (
        Index(
            "idx_research_unlock_symbol_date", "token_symbol", "unlock_date"
        ),
    )


class HistoricalResearchBurn(ResearchBaseMixin, Base):
    """Historical token burn events with supply impact metrics."""

    __tablename__ = "historical_research_burns"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    burn_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    burn_amount: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    burn_percentage: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    supply_reduction: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    price_impact: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    __table_args__ = (
        Index(
            "idx_research_burn_symbol_date", "token_symbol", "burn_date"
        ),
    )


class HistoricalResearchMainnet(ResearchBaseMixin, Base):
    """Historical mainnet launch events."""

    __tablename__ = "historical_research_mainnets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    launch_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    network: Mapped[str | None] = mapped_column(String(100))
    gas_token: Mapped[str | None] = mapped_column(String(50))
    tps: Mapped[int | None] = mapped_column(Integer)
    validators: Mapped[int | None] = mapped_column(Integer)
    price_impact: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    __table_args__ = (
        Index(
            "idx_research_mainnet_symbol_date", "token_symbol", "launch_date"
        ),
    )


class HistoricalResearchPartnership(ResearchBaseMixin, Base):
    """Historical partnership announcement events."""

    __tablename__ = "historical_research_partnerships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    partner: Mapped[str | None] = mapped_column(String(200), index=True)
    industry: Mapped[str | None] = mapped_column(String(100))
    announcement_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    expected_impact: Mapped[str | None] = mapped_column(String(50))
    price_change: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    __table_args__ = (
        Index(
            "idx_research_partnership_symbol_date",
            "token_symbol",
            "announcement_date",
        ),
    )


class HistoricalResearchGovernance(ResearchBaseMixin, Base):
    """Historical governance proposal events."""

    __tablename__ = "historical_research_governance"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    proposal_title: Mapped[str | None] = mapped_column(String(500))
    proposal_type: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[str | None] = mapped_column(String(50), index=True)
    voting_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voting_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(String(50))
    price_impact: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    __table_args__ = (
        Index(
            "idx_research_governance_symbol", "token_symbol", "status"
        ),
    )


class HistoricalResearchPriceSnapshot(ResearchBaseMixin, Base):
    """Historical price snapshots for research analysis."""

    __tablename__ = "historical_research_price_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    exchange: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    open: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    high: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    low: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    close: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    volume: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    timeframe: Mapped[str | None] = mapped_column(String(10))

    __table_args__ = (
        Index(
            "idx_research_price_snap_exchange_symbol", "exchange", "token_symbol"
        ),
        UniqueConstraint(
            "token_symbol", "exchange", "timestamp", "timeframe",
            name="uq_research_price_snapshot",
        ),
    )


class HistoricalResearchVolumeSnapshot(ResearchBaseMixin, Base):
    """Historical volume snapshots for research analysis."""

    __tablename__ = "historical_research_volume_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    token_symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    exchange: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    volume_24h: Mapped[Decimal | None] = mapped_column(Numeric(30, 8))
    volume_change_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    trade_count: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        Index(
            "idx_research_vol_snap_exchange_symbol", "exchange", "token_symbol"
        ),
        UniqueConstraint(
            "token_symbol", "exchange", "timestamp",
            name="uq_research_volume_snapshot",
        ),
    )


class HistoricalResearchMarketSnapshot(ResearchBaseMixin, Base):
    """Market context snapshot with all 15 market state fields."""

    __tablename__ = "historical_research_market_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    snapshot_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    btc_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    eth_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    total_market_cap: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    btc_dominance: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    fear_greed_index: Mapped[int | None] = mapped_column(Integer)
    funding_rates: Mapped[dict | None] = mapped_column(JSONB)
    open_interest: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    stablecoin_market_cap: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    average_funding: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    volatility: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    total_volume: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    btc_trend: Mapped[str | None] = mapped_column(String(20))
    eth_trend: Mapped[str | None] = mapped_column(String(20))
    altcoin_trend: Mapped[str | None] = mapped_column(String(20))

    __table_args__ = (
        Index("idx_research_market_snap_time", "snapshot_time"),
    )


class HistoricalResearchEventFeature(ResearchBaseMixin, Base):
    """Feature vectors extracted from research events for ML analysis."""

    __tablename__ = "historical_research_event_features"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("historical_research_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    days_since_launch: Mapped[int | None] = mapped_column(Integer)
    market_cap_category: Mapped[str | None] = mapped_column(String(20))
    fdv_ratio: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    liquidity_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    exchange_tier: Mapped[int | None] = mapped_column(Integer)
    btc_trend: Mapped[str | None] = mapped_column(String(20))
    volume_change: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    volatility: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    event_type: Mapped[str | None] = mapped_column(String(50))
    sector: Mapped[str | None] = mapped_column(String(50))
    blockchain: Mapped[str | None] = mapped_column(String(50))
    community_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    developer_activity: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    # Relationships
    event: Mapped["HistoricalResearchEvent"] = relationship(back_populates="features")

    __table_args__ = (
        Index("idx_research_feature_event_id", "event_id"),
    )


class HistoricalResearchEventLabel(ResearchBaseMixin, Base):
    """Labels (outcomes) associated with research events for training."""

    __tablename__ = "historical_research_event_labels"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("historical_research_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label_type: Mapped[str | None] = mapped_column(String(50))
    label_value: Mapped[str | None] = mapped_column(String(200))
    timeframe: Mapped[str | None] = mapped_column(String(10))
    actual_price_change: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    actual_volume_change: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    # Relationships
    event: Mapped["HistoricalResearchEvent"] = relationship(back_populates="labels")

    __table_args__ = (
        Index("idx_research_label_event_id", "event_id"),
    )


class HistoricalResearchBackfillStatus(ResearchBaseMixin, Base):
    """Tracks status of historical data backfill tasks."""

    __tablename__ = "historical_research_backfill_status"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_name: Mapped[str] = mapped_column(String(200), nullable=False)
    exchange: Mapped[str | None] = mapped_column(String(50), index=True)
    event_type: Mapped[str | None] = mapped_column(String(50), index=True)
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_processed_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    total_records: Mapped[int] = mapped_column(Integer, default=0)
    processed_records: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(
        String(50), default="pending", index=True
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    resumed_count: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (
        Index(
            "idx_research_backfill_exchange_type", "exchange", "event_type"
        ),
        UniqueConstraint(
            "task_name", "exchange", "event_type",
            name="uq_research_backfill_task",
        ),
    )

