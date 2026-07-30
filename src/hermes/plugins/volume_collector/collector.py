"""Volume data collector with anomaly detection.

Fetches 24h volume from exchanges via CCXT and detects anomalies
using z-score statistical analysis against a rolling average.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from datetime import UTC, datetime
from typing import Any

from hermes.plugins.exchange_monitor.exchanges import (
    close_exchange_instance,
    create_exchange_instance,
)

from .models import AnomalyType, VolumeAnomaly, VolumeDataPoint

logger = logging.getLogger(__name__)

# Default rolling window size for baseline calculation
DEFAULT_WINDOW_SIZE = 24


class VolumeCollector:
    """Collects volume data and detects anomalies using statistical methods.

    Uses a rolling window of historical volume observations to compute
    mean and standard deviation. Flags anomalies when current volume
    deviates beyond a configurable z-score threshold from the mean.

    All math is pure Python - no external ML or LLM dependencies.
    """

    def __init__(
        self,
        anomaly_threshold: float = 2.0,
        window_size: int = DEFAULT_WINDOW_SIZE,
    ) -> None:
        """Initialize the VolumeCollector.

        Args:
            anomaly_threshold: Z-score threshold for anomaly detection.
            window_size: Number of data points in the rolling window.
        """
        self._anomaly_threshold = anomaly_threshold
        self._window_size = window_size
        # Key: (exchange, pair) -> deque of volume values
        self._history: dict[tuple[str, str], deque[float]] = {}

    @property
    def anomaly_threshold(self) -> float:
        """Current anomaly detection threshold (z-score)."""
        return self._anomaly_threshold

    @property
    def window_size(self) -> int:
        """Rolling window size for baseline calculation."""
        return self._window_size

    def get_history(self, exchange: str, pair: str) -> list[float]:
        """Get the volume history for a specific exchange/pair.

        Args:
            exchange: Exchange identifier.
            pair: Trading pair symbol.

        Returns:
            List of historical volume values.
        """
        key = (exchange, pair)
        if key in self._history:
            return list(self._history[key])
        return []

    async def fetch_volume(
        self,
        exchange_id: str,
        pair: str,
    ) -> VolumeDataPoint | None:
        """Fetch current 24h volume for a trading pair.

        Uses CCXT fetch_ticker() to get 24h volume data.

        Args:
            exchange_id: Exchange identifier (e.g., 'binance').
            pair: Trading pair symbol (e.g., 'BTC/USDT').

        Returns:
            VolumeDataPoint if successful, None on error.
        """
        exchange = None
        try:
            exchange = await create_exchange_instance(exchange_id)
            ticker = await exchange.fetch_ticker(pair)

            base_volume = float(ticker.get("baseVolume", 0) or 0)
            quote_volume = float(ticker.get("quoteVolume", 0) or 0)
            # quoteVolume is typically in USD/USDT for most pairs
            volume_usd = quote_volume
            # CCXT does not always provide trade count in ticker
            info: dict[str, Any] = ticker.get("info", {})
            trade_count = int(info.get("count", 0) or 0)

            data_point = VolumeDataPoint(
                exchange=exchange_id,
                pair=pair,
                volume=base_volume,
                volume_usd=volume_usd,
                trade_count=trade_count,
                timestamp=datetime.now(UTC),
            )
            logger.debug(
                "Fetched volume for %s on %s: %.4f (USD: %.2f)",
                pair,
                exchange_id,
                base_volume,
                volume_usd,
            )
            return data_point

        except Exception as e:
            logger.error(
                "Failed to fetch volume for %s on %s: %s",
                pair,
                exchange_id,
                str(e),
            )
            return None
        finally:
            if exchange is not None:
                await close_exchange_instance(exchange)

    def add_data_point(self, data_point: VolumeDataPoint) -> None:
        """Add a volume data point to the rolling history.

        Args:
            data_point: The volume data point to record.
        """
        key = (data_point.exchange, data_point.pair)
        if key not in self._history:
            self._history[key] = deque(maxlen=self._window_size)
        self._history[key].append(data_point.volume)

    def calculate_rolling_stats(
        self, exchange: str, pair: str
    ) -> tuple[float, float]:
        """Calculate rolling mean and standard deviation.

        Args:
            exchange: Exchange identifier.
            pair: Trading pair symbol.

        Returns:
            Tuple of (mean, std_dev). Returns (0.0, 0.0) if not enough data.
        """
        key = (exchange, pair)
        history = self._history.get(key)
        if not history or len(history) < 2:
            return 0.0, 0.0

        n = len(history)
        mean = sum(history) / n
        variance = sum((x - mean) ** 2 for x in history) / (n - 1)
        std_dev = math.sqrt(variance)

        return mean, std_dev

    def calculate_z_score(
        self, current_volume: float, mean: float, std_dev: float
    ) -> float:
        """Calculate the z-score for a given volume value.

        Args:
            current_volume: Current volume value.
            mean: Rolling mean of historical volumes.
            std_dev: Rolling standard deviation.

        Returns:
            Z-score value. Returns 0.0 if std_dev is zero.
        """
        if std_dev == 0.0:
            return 0.0
        return (current_volume - mean) / std_dev

    def detect_anomaly(
        self, data_point: VolumeDataPoint
    ) -> VolumeAnomaly | None:
        """Detect if a volume data point is anomalous.

        Compares the current volume against the rolling baseline using
        z-score. An anomaly is flagged when |z_score| > threshold.

        Args:
            data_point: The current volume data point to evaluate.

        Returns:
            VolumeAnomaly if anomalous, None otherwise.
        """
        mean, std_dev = self.calculate_rolling_stats(
            data_point.exchange, data_point.pair
        )

        # Need sufficient history for anomaly detection
        if mean == 0.0 and std_dev == 0.0:
            return None

        z_score = self.calculate_z_score(data_point.volume, mean, std_dev)

        if abs(z_score) >= self._anomaly_threshold:
            if z_score > 0:
                anomaly_type = AnomalyType.VOLUME_SPIKE
            else:
                anomaly_type = AnomalyType.VOLUME_DROP

            anomaly = VolumeAnomaly(
                pair=data_point.pair,
                exchange=data_point.exchange,
                anomaly_type=anomaly_type,
                z_score=z_score,
                baseline_volume=mean,
                current_volume=data_point.volume,
                detected_at=data_point.timestamp,
            )
            logger.info(
                "Volume anomaly detected: %s on %s - %s (z=%.2f)",
                data_point.pair,
                data_point.exchange,
                anomaly_type.value,
                z_score,
            )
            return anomaly

        return None

    async def collect_and_analyze(
        self, exchange_id: str, pair: str
    ) -> tuple[VolumeDataPoint | None, VolumeAnomaly | None]:
        """Fetch volume data, detect anomalies, and update history.

        This is the main entry point for a single collection cycle
        for one exchange/pair combination.

        Args:
            exchange_id: Exchange identifier.
            pair: Trading pair symbol.

        Returns:
            Tuple of (data_point, anomaly). Either may be None.
        """
        data_point = await self.fetch_volume(exchange_id, pair)
        if data_point is None or not data_point.is_valid:
            return data_point, None

        # Detect anomaly BEFORE adding to history (compare against baseline)
        anomaly = self.detect_anomaly(data_point)

        # Add to rolling history
        self.add_data_point(data_point)

        return data_point, anomaly
