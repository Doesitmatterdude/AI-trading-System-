"""Data models for the Historical Research Engine.

These models represent research events, market context, and analysis
primitives used throughout the research engine pipeline. Uses stdlib
dataclasses for zero external dependencies in the processing pipeline.

Follows the same pattern as src/hermes/plugins/exchange_monitor/models.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class EventCategory(StrEnum):
    """All 18 supported historical event categories."""

    LISTING = "listing"
    DELISTING = "delisting"
    TRADING_PAIR_CHANGE = "trading_pair_change"
    TOKEN_UNLOCK = "token_unlock"
    TOKEN_BURN = "token_burn"
    MAINNET_LAUNCH = "mainnet_launch"
    TESTNET_LAUNCH = "testnet_launch"
    PARTNERSHIP = "partnership"
    GOVERNANCE = "governance"
    PROTOCOL_UPGRADE = "protocol_upgrade"
    AIRDROP = "airdrop"
    TOKEN_MIGRATION = "token_migration"
    HARD_FORK = "hard_fork"
    SECURITY_INCIDENT = "security_incident"
    EXCHANGE_HACK = "exchange_hack"
    REGULATORY_EVENT = "regulatory_event"
    ETF_NEWS = "etf_news"
    ECOSYSTEM_ANNOUNCEMENT = "ecosystem_announcement"


class ValidationStatus(StrEnum):
    """Validation status for research records."""

    PENDING = "pending"
    VALIDATED = "validated"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"


class BackfillTaskStatus(StrEnum):
    """Status of a backfill task."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


class InvestorType(StrEnum):
    """Investor type for token unlock categorization."""

    VC = "vc"
    FOUNDATION = "foundation"
    TEAM = "team"
    COMMUNITY = "community"
    TREASURY = "treasury"


@dataclass
class ResearchEvent:
    """A detected research event before persistence."""

    event_type: EventCategory
    token_symbol: str
    title: str
    description: str | None = None
    event_date: datetime | None = None
    source: str = ""
    confidence: Decimal = Decimal("0.0")
    raw_data: dict[str, Any] | None = None
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def category(self) -> EventCategory:
        """Return the event category."""
        return self.event_type


@dataclass
class MarketContext:
    """Market context snapshot captured alongside an event."""

    snapshot_time: datetime
    btc_price: Decimal | None = None
    eth_price: Decimal | None = None
    total_market_cap: Decimal | None = None
    btc_dominance: Decimal | None = None
    fear_greed_index: int | None = None
    funding_rates: dict[str, Any] | None = None
    open_interest: Decimal | None = None
    stablecoin_market_cap: Decimal | None = None
    average_funding: Decimal | None = None
    volatility: Decimal | None = None
    total_volume: Decimal | None = None
    btc_trend: str | None = None
    eth_trend: str | None = None
    altcoin_trend: str | None = None


@dataclass
class BackfillTask:
    """Represents a backfill task for historical data collection."""

    task_name: str
    exchange: str
    event_type: EventCategory
    start_date: datetime
    end_date: datetime
    status: BackfillTaskStatus = BackfillTaskStatus.PENDING
    last_processed_date: datetime | None = None
    total_records: int = 0
    processed_records: int = 0
    error_message: str | None = None
    resumed_count: int = 0
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class ValidationResult:
    """Result of validating a research record against multiple sources."""

    is_valid: bool
    confidence: Decimal
    sources_checked: int = 0
    sources_confirmed: int = 0
    discrepancies: list[str] = field(default_factory=list)
    validated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class FeatureVector:
    """Feature vector extracted from an event for ML analysis."""

    event_id: str
    days_since_launch: int | None = None
    market_cap_category: str | None = None
    fdv_ratio: Decimal | None = None
    liquidity_score: Decimal | None = None
    exchange_tier: int | None = None
    btc_trend: str | None = None
    volume_change: Decimal | None = None
    volatility: Decimal | None = None
    event_type: str | None = None
    sector: str | None = None
    blockchain: str | None = None
    community_score: Decimal | None = None
    developer_activity: Decimal | None = None


@dataclass
class SearchQuery:
    """Query parameters for searching historical events."""

    event_types: list[EventCategory] = field(default_factory=list)
    token_symbols: list[str] = field(default_factory=list)
    exchanges: list[str] = field(default_factory=list)
    start_date: datetime | None = None
    end_date: datetime | None = None
    min_confidence: Decimal = Decimal("0.0")
    limit: int = 100
    offset: int = 0


@dataclass
class SearchResult:
    """Result from a historical event search."""

    events: list[ResearchEvent] = field(default_factory=list)
    total_count: int = 0
    query: SearchQuery | None = None
    executed_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def has_more(self) -> bool:
        """Check if there are more results available."""
        if self.query is None:
            return False
        return (self.query.offset + self.query.limit) < self.total_count
