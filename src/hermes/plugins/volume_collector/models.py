"""Data models for volume collector detected events.

These models represent volume data points and anomalies detected
by the volume collector. Uses stdlib dataclasses for zero external
dependencies in the detection pipeline.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class AnomalyType(StrEnum):
    """Type of volume anomaly detected."""

    VOLUME_SPIKE = "volume_spike"
    VOLUME_DROP = "volume_drop"


@dataclass
class VolumeDataPoint:
    """A single volume data measurement for a trading pair."""

    exchange: str
    pair: str
    volume: float
    volume_usd: float
    trade_count: int
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_valid(self) -> bool:
        """Check if the data point has valid positive volume."""
        return self.volume > 0.0


@dataclass
class VolumeAnomaly:
    """A detected volume anomaly for a trading pair."""

    pair: str
    exchange: str
    anomaly_type: AnomalyType
    z_score: float
    baseline_volume: float
    current_volume: float
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def severity(self) -> str:
        """Determine severity based on z-score magnitude."""
        abs_z = abs(self.z_score)
        if abs_z >= 4.0:
            return "critical"
        elif abs_z >= 3.0:
            return "high"
        else:
            return "medium"
