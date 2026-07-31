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
from pathlib import Path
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

#: Where detector snapshots are checkpointed when no explicit path is given.
#: Relative to the process working directory so a container bind-mount or a
#: local run both work without configuration.
DEFAULT_STATE_PATH = Path("var/hermes/exchange_monitor_state.json")

__all__ = [
    "DEFAULT_STATE_PATH",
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
        state_path: Path | None = DEFAULT_STATE_PATH,
        max_concurrent_exchanges: int = 5,
    ) -> None:
        """Initialize the ExchangeMonitorPlugin.

        Args:
            interval_seconds: Seconds between detection cycles.
            exchange_ids: Exchanges to monitor. Defaults to all supported.
            rate_limit_calls: Max API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
            state_path: Where the detector checkpoints its market snapshots so
                detection resumes after a restart instead of re-baselining.
                Defaults to :data:`DEFAULT_STATE_PATH`. Pass ``None`` to make
                the state memory-only, which means every restart silently loses
                whatever changed while the process was down.
            max_concurrent_exchanges: Maximum exchanges checked concurrently.
        """
        self._interval_seconds = interval_seconds
        self._exchange_ids = exchange_ids or get_supported_exchange_ids()
        self._rate_limit_calls = rate_limit_calls
        self._rate_limit_period = rate_limit_period
        self._state_path = state_path
        self._max_concurrent_exchanges = max_concurrent_exchanges
        self._scheduler: MonitorScheduler | None = None
        self._initialized = False
        # Callbacks registered before initialize() would otherwise be dropped
        # silently, because the scheduler that holds them does not exist yet.
        self._pending_listing_callbacks: list[Any] = []
        self._pending_delisting_callbacks: list[Any] = []
        self._pending_change_callbacks: list[Any] = []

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

    @property
    def state_path(self) -> Path | None:
        """Where the detector checkpoints its snapshots (None = memory only)."""
        return self._state_path

    async def initialize(self) -> None:
        """Initialize plugin resources.

        Creates the detector and scheduler instances, restores any previously
        checkpointed detector state, and attaches callbacks that were
        registered before this call.
        """
        detector = ListingDetector(state_path=self._state_path)
        await detector.load_state()
        self._scheduler = MonitorScheduler(
            detector=detector,
            interval_seconds=self._interval_seconds,
            rate_limit_calls=self._rate_limit_calls,
            rate_limit_period=self._rate_limit_period,
            exchange_ids=self._exchange_ids,
            max_concurrent_exchanges=self._max_concurrent_exchanges,
        )
        self._drain_pending_callbacks()
        self._initialized = True
        logger.info(
            "ExchangeMonitorPlugin initialized (exchanges=%s, interval=%ds, state=%s)",
            self._exchange_ids,
            self._interval_seconds,
            self._state_path or "memory-only",
        )

    def _drain_pending_callbacks(self) -> None:
        """Move callbacks registered before initialize() onto the scheduler."""
        if self._scheduler is None:
            return
        for callback in self._pending_listing_callbacks:
            self._scheduler.on_listing(callback)
        for callback in self._pending_delisting_callbacks:
            self._scheduler.on_delisting(callback)
        for callback in self._pending_change_callbacks:
            self._scheduler.on_change(callback)
        self._pending_listing_callbacks.clear()
        self._pending_delisting_callbacks.clear()
        self._pending_change_callbacks.clear()

    async def start(self) -> None:
        """Start the exchange monitoring scheduler."""
        if not self._initialized or self._scheduler is None:
            raise RuntimeError("Plugin must be initialized before starting")

        await self._scheduler.start()
        logger.info("ExchangeMonitorPlugin started")

    async def stop(self) -> None:
        """Stop the scheduler and checkpoint the detector state."""
        if self._scheduler is not None:
            await self._scheduler.stop()
            try:
                await self._scheduler.detector.save_state()
            except Exception as e:  # a failed checkpoint must not block shutdown
                logger.error("Failed to checkpoint detector state on stop: %s", e)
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

        Safe to call before or after initialize(): a callback registered early
        is queued and attached when the scheduler is created.

        Args:
            callback: Sync or async function to call on new listings.
        """
        if self._scheduler is not None:
            self._scheduler.on_listing(callback)
        else:
            self._pending_listing_callbacks.append(callback)

    def register_delisting_callback(self, callback: Any) -> None:
        """Register a callback for delisting events.

        Safe to call before or after initialize(); see
        :meth:`register_listing_callback`.

        Args:
            callback: Sync or async function to call on delistings.
        """
        if self._scheduler is not None:
            self._scheduler.on_delisting(callback)
        else:
            self._pending_delisting_callbacks.append(callback)

    def register_change_callback(self, callback: Any) -> None:
        """Register a callback for trading pair change events.

        Safe to call before or after initialize(); see
        :meth:`register_listing_callback`.

        Args:
            callback: Sync or async function to call on changes.
        """
        if self._scheduler is not None:
            self._scheduler.on_change(callback)
        else:
            self._pending_change_callbacks.append(callback)
