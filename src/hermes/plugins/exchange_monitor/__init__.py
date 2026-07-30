"""Exchange Monitor Plugin for the Hermes platform.

Monitors multiple cryptocurrency exchanges for new listings,
delistings, and trading pair changes using CCXT.

Supported exchanges:
- Binance
- Bitget
- KuCoin
- Bybit
- OKX
- Gate.io
- Bithumb
- MEXC

This is a NO LLM zone - all logic is purely deterministic.
"""

import logging
from typing import Any

from hermes.core.plugin import HermesPlugin

from .detector import ListingDetector
from .exchanges import get_supported_exchange_ids
from .models import (
    DetectedDelisting,
    DetectedListing,
    EventType,
    ExchangeMarketSnapshot,
    TradingPairChange,
)
from .scheduler import MonitorScheduler, RateLimiter

logger = logging.getLogger(__name__)

__all__ = [
    "ExchangeMonitorPlugin",
    "ListingDetector",
    "MonitorScheduler",
    "RateLimiter",
    "DetectedListing",
    "DetectedDelisting",
    "TradingPairChange",
    "ExchangeMarketSnapshot",
    "EventType",
    "get_supported_exchange_ids",
]


class ExchangeMonitorPlugin(HermesPlugin):
    """Exchange monitor plugin that detects market changes.

    This plugin monitors supported exchanges for:
    - New token listings
    - Token delistings (market removals)
    - Trading pair property changes (margin, status, etc.)

    It uses CCXT for exchange API access and runs on a configurable
    schedule (default: every 5 minutes).
    """

    def __init__(
        self,
        interval_seconds: int = 300,
        exchange_ids: list[str] | None = None,
        rate_limit_calls: int = 10,
        rate_limit_period: float = 60.0,
    ) -> None:
        """Initialize the ExchangeMonitorPlugin.

        Args:
            interval_seconds: Seconds between detection cycles.
            exchange_ids: Exchanges to monitor. Defaults to all supported.
            rate_limit_calls: Max API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
        """
        self._interval_seconds = interval_seconds
        self._exchange_ids = exchange_ids or get_supported_exchange_ids()
        self._rate_limit_calls = rate_limit_calls
        self._rate_limit_period = rate_limit_period
        self._scheduler: MonitorScheduler | None = None
        self._initialized = False

    @property
    def name(self) -> str:
        """Human-readable name of the plugin."""
        return "Exchange Monitor"

    @property
    def version(self) -> str:
        """Semantic version of the plugin."""
        return "0.1.0"

    @property
    def scheduler(self) -> MonitorScheduler | None:
        """Access the underlying scheduler (available after initialize)."""
        return self._scheduler

    async def initialize(self) -> None:
        """Initialize plugin resources.

        Creates the detector and scheduler instances.
        """
        detector = ListingDetector()
        self._scheduler = MonitorScheduler(
            detector=detector,
            interval_seconds=self._interval_seconds,
            rate_limit_calls=self._rate_limit_calls,
            rate_limit_period=self._rate_limit_period,
            exchange_ids=self._exchange_ids,
        )
        self._initialized = True
        logger.info(
            "ExchangeMonitorPlugin initialized (exchanges=%s, interval=%ds)",
            self._exchange_ids,
            self._interval_seconds,
        )

    async def start(self) -> None:
        """Start the exchange monitoring scheduler."""
        if not self._initialized or self._scheduler is None:
            raise RuntimeError("Plugin must be initialized before starting")

        await self._scheduler.start()
        logger.info("ExchangeMonitorPlugin started")

    async def stop(self) -> None:
        """Stop the exchange monitoring scheduler."""
        if self._scheduler is not None:
            await self._scheduler.stop()
        logger.info("ExchangeMonitorPlugin stopped")

    async def health_check(self) -> bool:
        """Check if the plugin is healthy.

        Returns:
            True if the scheduler is running, False otherwise.
        """
        if self._scheduler is None:
            return False
        return self._scheduler.is_running

    def register_listing_callback(self, callback: Any) -> None:
        """Register a callback for new listing events.

        Args:
            callback: Sync or async function to call on new listings.
        """
        if self._scheduler is not None:
            self._scheduler.on_listing(callback)

    def register_delisting_callback(self, callback: Any) -> None:
        """Register a callback for delisting events.

        Args:
            callback: Sync or async function to call on delistings.
        """
        if self._scheduler is not None:
            self._scheduler.on_delisting(callback)

    def register_change_callback(self, callback: Any) -> None:
        """Register a callback for trading pair change events.

        Args:
            callback: Sync or async function to call on changes.
        """
        if self._scheduler is not None:
            self._scheduler.on_change(callback)
