"""Application composition root for the Hermes platform.

This module is the single place where Hermes's components are constructed and
connected to each other. Before it existed, ``python -m hermes run-monitor``
built an :class:`~hermes.plugins.exchange_monitor.ExchangeMonitorPlugin` and
nothing else: detections were logged and discarded, and no code path led from a
collector to PostgreSQL (TECH_DEBT.md TD-01).

What it wires, using only the plugin APIs that already exist:

* one shared ``AsyncEngine`` and one shared ``async_sessionmaker`` from
  :mod:`hermes.database.session`;
* a :class:`~hermes.core.bus.MessageBus` -- :class:`InMemoryBus` by default,
  :class:`RedisStreamsBus` when ``bus_backend="redis"``;
* :class:`~hermes.plugins.exchange_monitor.ExchangeMonitorPlugin` with a
  ``state_path``, so detector snapshots survive a restart;
* :class:`~hermes.plugins.event_persistence.EventPersistencePlugin`, which owns
  the :class:`~hermes.plugins.event_persistence.EventPipeline` and registers
  ``process_listing`` / ``process_delisting`` / ``process_change`` on the
  monitor's ``on_listing`` / ``on_delisting`` / ``on_change`` seam;
* :class:`~hermes.plugins.historical_collector.HistoricalCollectorPlugin` and
  :class:`~hermes.plugins.volume_collector.VolumeCollectorPlugin`, the
  collectors, both given the shared session factory so their persistence layers
  can write;
* :class:`~hermes.plugins.research_engine.ResearchEnginePlugin`, which owns the
  validation layer (``DataValidator``) and the research persistence layer.

Everything is constructor-injected. The only shared state is the cached
``Settings`` and the engine singleton that :mod:`hermes.database.session`
already maintains; both are injectable here for tests.

Startup is ordered: infrastructure, then consumers, then the monitor last, so
no detection can fire before something is listening. Shutdown is the exact
reverse and runs to completion even when a step raises, so an exception or a
signal still closes every plugin, the bus and the engine.

Binance only by default. No exchange is added implicitly.

This is a NO LLM zone - purely deterministic wiring.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from hermes.core.bus import InMemoryBus, MessageBus, RedisStreamsBus
from hermes.core.config import Settings, get_settings
from hermes.core.logging import get_logger
from hermes.core.plugin import HermesPlugin
from hermes.database.session import dispose_engine, get_engine, get_session_factory
from hermes.plugins.event_persistence import (
    DEFAULT_DEDUP_WINDOW_SECONDS,
    EventPersistencePlugin,
)
from hermes.plugins.exchange_monitor import DEFAULT_STATE_PATH, ExchangeMonitorPlugin
from hermes.plugins.historical_collector import HistoricalCollectorPlugin
from hermes.plugins.research_engine import ResearchEnginePlugin
from hermes.plugins.volume_collector import VolumeCollectorPlugin

logger = get_logger(module="hermes.app")

#: Exchanges monitored when none are named. Binance only, deliberately.
DEFAULT_EXCHANGE_IDS: tuple[str, ...] = ("binance",)

#: Accepted values for :attr:`AppConfig.bus_backend`.
BUS_BACKENDS: tuple[str, ...] = ("memory", "redis")

__all__ = [
    "BUS_BACKENDS",
    "DEFAULT_EXCHANGE_IDS",
    "AppConfig",
    "HermesApplication",
]


@dataclass(frozen=True)
class AppConfig:
    """Fully resolved configuration for one :class:`HermesApplication`.

    Frozen on purpose: the composition root reads its configuration once, at
    construction, so a running application cannot be reconfigured underneath
    itself.
    """

    exchange_ids: tuple[str, ...] = DEFAULT_EXCHANGE_IDS
    interval_seconds: int = 300
    state_path: Path | None = DEFAULT_STATE_PATH
    bus_backend: str = "memory"
    redis_url: str = "redis://localhost:6379/0"
    dedup_window_seconds: int = DEFAULT_DEDUP_WINDOW_SECONDS
    historical_collector_enabled: bool = True
    historical_collector_intervals: str = "15m,30m,1h,4h,24h,7d"
    volume_collector_enabled: bool = True
    volume_interval_seconds: int = 3600
    volume_anomaly_threshold: float = 2.0
    research_engine_enabled: bool = True
    research_snapshot_interval_seconds: int = 300
    research_backfill_batch_size: int = 500

    def __post_init__(self) -> None:
        """Reject configuration that cannot produce a working application."""
        if self.bus_backend not in BUS_BACKENDS:
            raise ValueError(
                f"unknown bus backend {self.bus_backend!r}; expected one of {BUS_BACKENDS}"
            )
        if not self.exchange_ids:
            raise ValueError("at least one exchange id is required")
        if self.interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")

    @classmethod
    def from_settings(
        cls,
        settings: Settings | None = None,
        *,
        exchange_ids: tuple[str, ...] | list[str] | None = None,
        interval_seconds: int | None = None,
        state_path: Path | None = DEFAULT_STATE_PATH,
        bus_backend: str = "memory",
    ) -> AppConfig:
        """Build a config from ``Settings``, with explicit overrides.

        Args:
            settings: Settings instance. Defaults to the cached ``get_settings()``.
            exchange_ids: Exchanges to monitor. Defaults to Binance only.
            interval_seconds: Detection cycle interval. Defaults to
                ``settings.exchange_check_interval_seconds``.
            state_path: Detector checkpoint file, or None for memory-only state.
            bus_backend: ``"memory"`` or ``"redis"``.

        Returns:
            A frozen :class:`AppConfig`.
        """
        settings = settings or get_settings()
        return cls(
            exchange_ids=tuple(exchange_ids) if exchange_ids else DEFAULT_EXCHANGE_IDS,
            interval_seconds=(
                interval_seconds
                if interval_seconds is not None
                else settings.exchange_check_interval_seconds
            ),
            state_path=state_path,
            bus_backend=bus_backend,
            redis_url=settings.redis_url,
            historical_collector_enabled=settings.historical_collector_enabled,
            historical_collector_intervals=settings.historical_collector_intervals,
            volume_collector_enabled=settings.volume_collector_enabled,
            volume_interval_seconds=settings.volume_check_interval_seconds,
            volume_anomaly_threshold=settings.volume_anomaly_threshold,
            research_engine_enabled=settings.research_engine_enabled,
            research_snapshot_interval_seconds=settings.research_snapshot_interval_seconds,
            research_backfill_batch_size=settings.research_backfill_batch_size,
        )

    def with_overrides(self, **changes: Any) -> AppConfig:
        """Return a copy with the given fields replaced."""
        return replace(self, **changes)


class HermesApplication:
    """Constructs, starts and stops the whole Hermes process.

    Args:
        config: Resolved application configuration.
        engine: Optional pre-built engine. When omitted the shared engine from
            :func:`hermes.database.session.get_engine` is used and disposed on
            shutdown. When supplied, the application disposes exactly that
            engine and never touches the module singleton.
        session_factory: Optional pre-built session factory. Derived from the
            engine when omitted.
        bus: Optional pre-built message bus. Built from ``config.bus_backend``
            when omitted.
    """

    def __init__(
        self,
        config: AppConfig | None = None,
        *,
        engine: AsyncEngine | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        bus: MessageBus | None = None,
    ) -> None:
        self._config = config or AppConfig()
        self._engine = engine
        self._owns_engine = engine is None
        self._session_factory = session_factory
        self._bus = bus
        self._owns_bus = bus is None

        self._monitor: ExchangeMonitorPlugin | None = None
        self._persistence: EventPersistencePlugin | None = None
        self._historical: HistoricalCollectorPlugin | None = None
        self._volume: VolumeCollectorPlugin | None = None
        self._research: ResearchEnginePlugin | None = None

        #: Plugins that reached start(), in start order. Stopped in reverse.
        self._started: list[HermesPlugin] = []
        self._bus_started = False
        self._running = False
        self._shutdown_done = False

    # -- accessors ---------------------------------------------------------

    @property
    def config(self) -> AppConfig:
        """The resolved configuration this application was built from."""
        return self._config

    @property
    def engine(self) -> AsyncEngine | None:
        """The shared engine (available after :meth:`startup`)."""
        return self._engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession] | None:
        """The shared session factory (available after :meth:`startup`)."""
        return self._session_factory

    @property
    def bus(self) -> MessageBus | None:
        """The message bus (available after :meth:`startup`)."""
        return self._bus

    @property
    def monitor(self) -> ExchangeMonitorPlugin | None:
        """The exchange monitor plugin (available after :meth:`startup`)."""
        return self._monitor

    @property
    def persistence(self) -> EventPersistencePlugin | None:
        """The event persistence plugin (available after :meth:`startup`)."""
        return self._persistence

    @property
    def historical_collector(self) -> HistoricalCollectorPlugin | None:
        """The historical price collector (None when disabled)."""
        return self._historical

    @property
    def volume_collector(self) -> VolumeCollectorPlugin | None:
        """The volume collector (None when disabled)."""
        return self._volume

    @property
    def research_engine(self) -> ResearchEnginePlugin | None:
        """The research engine, which owns the validation layer (None when disabled)."""
        return self._research

    @property
    def is_running(self) -> bool:
        """True between a successful :meth:`startup` and :meth:`shutdown`."""
        return self._running

    # -- lifecycle ---------------------------------------------------------

    async def startup(self) -> None:
        """Build and start every component, in dependency order.

        Order matters. Database and bus first, then every consumer, then the
        exchange monitor last so that no detection can fire before its
        subscribers exist.

        If any step raises, everything already started is shut down before the
        exception is re-raised, so a failed startup leaks nothing.
        """
        if self._running:
            raise RuntimeError("Application is already running")

        self._shutdown_done = False
        try:
            self._build_database()
            await self._build_bus()
            await self._build_plugins()
            await self._start_plugins()
        except Exception:
            logger.error("startup failed, rolling back", exc_info=True)
            await self.shutdown()
            raise

        self._running = True
        logger.info(
            "hermes started",
            exchanges=list(self._config.exchange_ids),
            interval_seconds=self._config.interval_seconds,
            bus=self._config.bus_backend,
            state_path=str(self._config.state_path) if self._config.state_path else None,
        )

    async def shutdown(self) -> None:
        """Stop everything and release every resource.

        Idempotent: calling it twice stops each plugin exactly once. Every step
        runs even if an earlier one raised, so a failure while stopping one
        plugin cannot leak the engine or the bus.
        """
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self._running = False

        for plugin in reversed(self._started):
            try:
                await plugin.stop()
            except Exception:
                logger.error("plugin stop failed", plugin=plugin.name, exc_info=True)
        self._started.clear()

        if self._bus is not None and self._bus_started:
            try:
                await self._bus.stop()
            except Exception:
                logger.error("bus stop failed", exc_info=True)
            finally:
                self._bus_started = False

        await self._dispose_engine()
        logger.info("hermes stopped")

    async def run(self, shutdown_event: asyncio.Event | None = None) -> None:
        """Start, wait for shutdown, then stop -- the whole process lifetime.

        SIGINT and SIGTERM set the shutdown event where the platform supports
        it. Shutdown runs from a ``finally`` block, so it also happens when the
        wait is cancelled or the body raises.

        Args:
            shutdown_event: Event that ends the run. Created if not supplied.
        """
        stop = shutdown_event or asyncio.Event()
        removers = self._install_signal_handlers(stop)
        try:
            await self.startup()
            logger.info("hermes running; send SIGINT or SIGTERM to stop")
            await stop.wait()
        finally:
            for remove in removers:
                remove()
            await self.shutdown()

    async def health_check(self) -> dict[str, bool]:
        """Report the health of the bus and every constructed plugin."""
        health: dict[str, bool] = {}
        if self._bus is not None:
            health["bus"] = await self._bus.health_check()
        for plugin in self._plugins():
            health[plugin.name] = await plugin.health_check()
        return health

    # -- construction steps ------------------------------------------------

    def _build_database(self) -> None:
        """Create (or adopt) the shared engine and session factory."""
        if self._engine is None:
            self._engine = get_engine()
        if self._session_factory is None:
            self._session_factory = get_session_factory(self._engine)
        logger.info("database wired", owns_engine=self._owns_engine)

    async def _build_bus(self) -> None:
        """Create (or adopt) the message bus and start it."""
        if self._bus is None:
            if self._config.bus_backend == "redis":
                self._bus = RedisStreamsBus(redis_url=self._config.redis_url)
            else:
                self._bus = InMemoryBus()
        await self._bus.start()
        self._bus_started = True
        logger.info("bus started", backend=self._config.bus_backend)

    async def _build_plugins(self) -> None:
        """Construct every plugin and connect the event callbacks.

        The monitor is initialized first because its scheduler is the seam the
        other plugins register on.
        """
        config = self._config

        self._monitor = ExchangeMonitorPlugin(
            interval_seconds=config.interval_seconds,
            exchange_ids=list(config.exchange_ids),
            state_path=config.state_path,
        )
        await self._monitor.initialize()

        # EventPersistencePlugin owns the EventPipeline and registers its
        # process_listing / process_delisting / process_change on the monitor.
        self._persistence = EventPersistencePlugin(
            session_factory=self._session_factory,
            exchange_monitor=self._monitor,
            dedup_window_seconds=config.dedup_window_seconds,
        )
        await self._persistence.initialize()

        if config.historical_collector_enabled:
            self._historical = HistoricalCollectorPlugin(
                intervals_str=config.historical_collector_intervals,
                session_factory=self._session_factory,
            )
            await self._historical.initialize()
            self._monitor.register_listing_callback(self._historical.on_listing_detected)

        if config.volume_collector_enabled:
            self._volume = VolumeCollectorPlugin(
                interval_seconds=config.volume_interval_seconds,
                anomaly_threshold=config.volume_anomaly_threshold,
                session_factory=self._session_factory,
            )
            await self._volume.initialize()
            self._monitor.register_listing_callback(self._track_listing_volume)

        if config.research_engine_enabled:
            self._research = ResearchEnginePlugin(
                session_factory=self._session_factory,
                snapshot_interval=config.research_snapshot_interval_seconds,
                backfill_batch_size=config.research_backfill_batch_size,
            )
            await self._research.initialize()

        logger.info("plugins wired", plugins=[p.name for p in self._plugins()])

    async def _start_plugins(self) -> None:
        """Start every plugin, monitor last, recording what actually started."""
        for plugin in self._start_order():
            await plugin.start()
            self._started.append(plugin)

    def _start_order(self) -> list[HermesPlugin]:
        """Plugins in start order: consumers first, the monitor last."""
        ordered: list[HermesPlugin] = []
        for plugin in (self._persistence, self._research, self._historical, self._volume):
            if plugin is not None:
                ordered.append(plugin)
        if self._monitor is not None:
            ordered.append(self._monitor)
        return ordered

    def _plugins(self) -> list[HermesPlugin]:
        """Every constructed plugin, in wiring order."""
        return [
            plugin
            for plugin in (
                self._monitor,
                self._persistence,
                self._historical,
                self._volume,
                self._research,
            )
            if plugin is not None
        ]

    async def _track_listing_volume(self, listing: Any) -> None:
        """Add a newly listed pair to the volume collector's watch list.

        Args:
            listing: A ``DetectedListing`` from the exchange monitor.
        """
        if self._volume is None:
            return
        self._volume.add_tracked_pair(listing.exchange, listing.trading_pair)

    async def _dispose_engine(self) -> None:
        """Close the connection pool, whether the engine is ours or injected."""
        try:
            if self._owns_engine:
                await dispose_engine()
            elif self._engine is not None:
                await self._engine.dispose()
        except Exception:
            logger.error("engine disposal failed", exc_info=True)
        finally:
            if self._owns_engine:
                self._engine = None
                self._session_factory = None

    def _install_signal_handlers(self, stop: asyncio.Event) -> list[Any]:
        """Route SIGINT and SIGTERM to ``stop``.

        Returns:
            Callables that remove the handlers again, safe to call always.
        """
        removers: list[Any] = []
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return removers

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError, ValueError, AttributeError):
                # Windows and some embedded loops do not support this.
                continue

            def _remove(sig: Any = sig, loop: Any = loop) -> None:
                with contextlib.suppress(Exception):
                    loop.remove_signal_handler(sig)

            removers.append(_remove)
        return removers
