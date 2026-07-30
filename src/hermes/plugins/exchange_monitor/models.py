"""Data models for exchange monitor detected events.

These models represent events detected by the exchange monitor,
before they are persisted to the database. Uses stdlib dataclasses
for zero external dependencies in the detection pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class EventType(StrEnum):
    """Type of exchange event detected."""

    NEW_LISTING = "new_listing"
    DELISTING = "delisting"
    TRADING_PAIR_CHANGE = "trading_pair_change"


@dataclass
class DetectedListing:
    """A newly detected listing on an exchange."""

    exchange: str
    symbol: str
    trading_pair: str
    base_currency: str
    quote_currency: str
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    spot_enabled: bool = True
    futures_enabled: bool = False
    raw_market_data: dict[str, Any] | None = None

    @property
    def event_type(self) -> EventType:
        """Return the event type for this model."""
        return EventType.NEW_LISTING


@dataclass
class DetectedDelisting:
    """A detected delisting (market removal) on an exchange."""

    exchange: str
    symbol: str
    trading_pair: str
    base_currency: str
    quote_currency: str
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    was_spot: bool = True
    was_futures: bool = False

    @property
    def event_type(self) -> EventType:
        """Return the event type for this model."""
        return EventType.DELISTING


@dataclass
class TradingPairChange:
    """A detected change in a trading pair's properties."""

    exchange: str
    trading_pair: str
    change_type: str
    old_value: str | None = None
    new_value: str | None = None
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def event_type(self) -> EventType:
        """Return the event type for this model."""
        return EventType.TRADING_PAIR_CHANGE


@dataclass
class ExchangeMarketSnapshot:
    """Snapshot of all markets on an exchange at a point in time."""

    exchange: str
    markets: dict[str, dict[str, Any]] = field(default_factory=dict)
    fetched_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    market_count: int = 0

    def __post_init__(self) -> None:
        """Set market_count after initialization."""
        if self.market_count == 0:
            self.market_count = len(self.markets)
