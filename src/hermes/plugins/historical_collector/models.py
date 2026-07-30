"""Data models for the historical price collector.

These models represent collection tasks and results used in-memory
during the collection pipeline. Uses stdlib dataclasses for zero
external dependencies in the collection pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class CollectionStatus(StrEnum):
    """Status of a collection task."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class CollectionTask:
    """A scheduled price collection task for a detected listing.

    Attributes:
        token: The token symbol (e.g., 'SOL').
        exchange: The exchange identifier (e.g., 'binance').
        pair: The trading pair (e.g., 'SOL/USDT').
        intervals_remaining: List of interval labels still to collect.
        start_time: When the listing was first detected.
        status: Current status of this task.
        task_id: Unique identifier for this task.
    """

    token: str
    exchange: str
    pair: str
    intervals_remaining: list[str] = field(default_factory=list)
    start_time: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: CollectionStatus = CollectionStatus.PENDING
    task_id: str = ""

    def __post_init__(self) -> None:
        """Generate task_id if not provided."""
        if not self.task_id:
            ts = self.start_time.strftime("%Y%m%d%H%M%S")
            self.task_id = f"{self.exchange}_{self.token}_{ts}"


@dataclass
class PriceSnapshot:
    """A single OHLCV candle snapshot at a point in time.

    Attributes:
        timestamp: Candle open time.
        open: Open price.
        high: High price.
        low: Low price.
        close: Close price.
        volume: Trading volume.
        interval_label: Which collection interval this belongs to.
    """

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    interval_label: str = ""


@dataclass
class CollectionResult:
    """Complete collection result for a listing event.

    Contains all snapshots collected across the configured intervals,
    plus aggregate metrics (high/low/total volume) over the period.

    Attributes:
        token: The token symbol.
        exchange: The exchange identifier.
        pair: The trading pair.
        start_time: When collection started (listing detection time).
        end_time: When the last snapshot was collected.
        snapshots: All OHLCV snapshots collected.
        highest_price: Highest price observed across all snapshots.
        lowest_price: Lowest price observed across all snapshots.
        total_volume: Total volume across all snapshots.
        status: Final status of the collection.
    """

    token: str
    exchange: str
    pair: str
    start_time: datetime = field(default_factory=lambda: datetime.now(UTC))
    end_time: datetime | None = None
    snapshots: list[PriceSnapshot] = field(default_factory=list)
    highest_price: float = 0.0
    lowest_price: float = float("inf")
    total_volume: float = 0.0
    status: CollectionStatus = CollectionStatus.IN_PROGRESS

    def add_snapshot(self, snapshot: PriceSnapshot) -> None:
        """Add a snapshot and update aggregate metrics."""
        self.snapshots.append(snapshot)
        if snapshot.high > self.highest_price:
            self.highest_price = snapshot.high
        if snapshot.low < self.lowest_price:
            self.lowest_price = snapshot.low
        self.total_volume += snapshot.volume

    def finalize(self) -> None:
        """Mark the collection as completed."""
        self.end_time = datetime.now(UTC)
        self.status = CollectionStatus.COMPLETED
        # Handle case where no snapshots were collected
        if self.lowest_price == float("inf"):
            self.lowest_price = 0.0
