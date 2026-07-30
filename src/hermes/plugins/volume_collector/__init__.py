"""Volume Collector Plugin for the Hermes platform.

Monitors volume for tracked tokens on configurable intervals,
detects volume anomalies using z-score statistical analysis,
and persists data to the HistoricalVolume ORM model.

This is a NO LLM zone - all logic is purely deterministic.
"""

import logging
from typing import Any

from hermes.core.plugin import HermesPlugin

from .collector import VolumeCollector
from .models import AnomalyType, VolumeAnomaly, VolumeDataPoint
from .persistence import VolumePersistence
from .scheduler import VolumeRateLimiter, VolumeScheduler

logger = logging.getLogger(__name__)

__all__ = [
    "VolumeCollectorPlugin",
    "VolumeCollector",
    "VolumeScheduler",
    "VolumeRateLimiter",
    "VolumePersistence",
    "VolumeDataPoint",
    "VolumeAnomaly",
    "AnomalyType",
]


class VolumeCollectorPlugin(HermesPlugin):
    """Volume collector plugin that monitors volume and detects anomalies.

    This plugin monitors tracked tokens for:
    - 24h volume data collection via CCXT
    - Volume spikes (z-score above threshold)
    - Volume drops (z-score below negative threshold)

    It persists collected volume data to the HistoricalVolume table
    and fires callbacks when anomalies are detected.
    """

    def __init__(
        self,
        interval_seconds: int = 3600,
        anomaly_threshold: float = 2.0,
        window_size: int = 24,
        rate_limit_calls: int = 5,
        rate_limit_period: float = 60.0,
        tracked_pairs: list[tuple[str, str]] | None = None,
        session_factory: Any = None,
    ) -> None:
        """Initialize the VolumeCollectorPlugin.

        Args:
            interval_seconds: Seconds between volume check cycles.
            anomaly_threshold: Z-score threshold for anomaly detection.
            window_size: Rolling window size for baseline calculation.
            rate_limit_calls: Max API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
            tracked_pairs: List of (exchange_id, pair) tuples to monitor.
            session_factory: Optional async session factory for persistence.
        """
        self._interval_seconds = interval_seconds
        self._anomaly_threshold = anomaly_threshold
        self._window_size = window_size
        self._rate_limit_calls = rate_limit_calls
        self._rate_limit_period = rate_limit_period
        self._tracked_pairs = tracked_pairs or []
        self._session_factory = session_factory
        self._collector: VolumeCollector | None = None
        self._scheduler: VolumeScheduler | None = None
        self._persistence: VolumePersistence | None = None
        self._initialized = False

    @property
    def name(self) -> str:
        """Human-readable name of the plugin."""
        return "Volume Collector"

    @property
    def version(self) -> str:
        """Semantic version of the plugin."""
        return "0.1.0"

    @property
    def scheduler(self) -> VolumeScheduler | None:
        """Access the underlying scheduler (available after initialize)."""
        return self._scheduler

    @property
    def collector(self) -> VolumeCollector | None:
        """Access the underlying collector (available after initialize)."""
        return self._collector

    @property
    def persistence(self) -> VolumePersistence | None:
        """Access the persistence layer (available after initialize)."""
        return self._persistence

    async def initialize(self) -> None:
        """Initialize plugin resources.

        Creates the collector, scheduler, and persistence instances.
        """
        self._collector = VolumeCollector(
            anomaly_threshold=self._anomaly_threshold,
            window_size=self._window_size,
        )
        self._persistence = VolumePersistence(
            session_factory=self._session_factory,
        )
        self._scheduler = VolumeScheduler(
            collector=self._collector,
            interval_seconds=self._interval_seconds,
            rate_limit_calls=self._rate_limit_calls,
            rate_limit_period=self._rate_limit_period,
            tracked_pairs=self._tracked_pairs,
            on_data_point=self._on_data_point,
            on_anomaly=self._on_anomaly,
        )
        self._initialized = True
        logger.info(
            "VolumeCollectorPlugin initialized "
            "(interval=%ds, threshold=%.1f, pairs=%d)",
            self._interval_seconds,
            self._anomaly_threshold,
            len(self._tracked_pairs),
        )

    async def start(self) -> None:
        """Start the volume collection scheduler."""
        if not self._initialized or self._scheduler is None:
            raise RuntimeError("Plugin must be initialized before starting")

        await self._scheduler.start()
        logger.info("VolumeCollectorPlugin started")

    async def stop(self) -> None:
        """Stop the volume collection scheduler."""
        if self._scheduler is not None:
            await self._scheduler.stop()
        logger.info("VolumeCollectorPlugin stopped")

    async def health_check(self) -> bool:
        """Check if the plugin is healthy.

        Returns:
            True if the scheduler is running, False otherwise.
        """
        if self._scheduler is None:
            return False
        return self._scheduler.is_running

    def add_tracked_pair(self, exchange_id: str, pair: str) -> None:
        """Add a trading pair to monitor.

        Args:
            exchange_id: Exchange identifier.
            pair: Trading pair symbol.
        """
        if self._scheduler is not None:
            self._scheduler.add_tracked_pair(exchange_id, pair)

    async def _on_data_point(self, data_point: VolumeDataPoint) -> None:
        """Handle collected volume data points.

        Persists the data point to the database.

        Args:
            data_point: The collected volume data point.
        """
        if self._persistence and self._session_factory:
            try:
                token_id = await self._persistence.find_token_id_by_pair(
                    data_point.pair, data_point.exchange
                )
                await self._persistence.persist(
                    data_point, token_id=token_id
                )
            except Exception as e:
                logger.error(
                    "Failed to persist volume for %s: %s",
                    data_point.pair,
                    str(e),
                )

    async def _on_anomaly(self, anomaly: VolumeAnomaly) -> None:
        """Handle detected volume anomalies.

        Logs the anomaly. Additional handling (alerts, etc.) can be
        added via scheduler callbacks.

        Args:
            anomaly: The detected volume anomaly.
        """
        logger.warning(
            "Volume anomaly: %s on %s - %s (z=%.2f, baseline=%.2f, current=%.2f)",
            anomaly.pair,
            anomaly.exchange,
            anomaly.anomaly_type.value,
            anomaly.z_score,
            anomaly.baseline_volume,
            anomaly.current_volume,
        )
