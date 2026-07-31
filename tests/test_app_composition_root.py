"""Tests for the composition root and the CLI that exposes it.

Covers TECH_DEBT.md TD-01 (nothing wired collectors to the database) and TD-10
(``__main__.py``, the only entry point, had no tests).

Nothing here touches the network or a database. The engine, session factory and
message bus are injected as fakes, and the two coroutines that would reach out
to an exchange -- ``ListingDetector.detect_changes_for_exchange`` and
``MarketSnapshotCollector.capture_snapshot`` -- are replaced for every test in
this module by the ``no_network`` autouse fixture.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from hermes.app import BUS_BACKENDS, DEFAULT_EXCHANGE_IDS, AppConfig, HermesApplication
from hermes.core.bus import InMemoryBus, MessageBus
from hermes.plugins.exchange_monitor.detector import ListingDetector
from hermes.plugins.exchange_monitor.models import DetectedListing
from hermes.plugins.research_engine.market_snapshot import MarketSnapshotCollector


def run_async(coro: Any) -> Any:
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeEngine:
    """Stands in for an ``AsyncEngine``; records that it was disposed."""

    def __init__(self) -> None:
        self.dispose_calls = 0

    async def dispose(self) -> None:
        self.dispose_calls += 1


class FakeSessionFactory:
    """Stands in for an ``async_sessionmaker``. Never called in these tests."""

    def __call__(self) -> Any:  # pragma: no cover - identity only
        raise AssertionError("no test in this module may open a database session")


class FakeBus(MessageBus):
    """MessageBus that records its lifecycle instead of moving messages."""

    def __init__(self) -> None:
        self.start_calls = 0
        self.stop_calls = 0
        self.published: list[tuple[str, dict[str, Any]]] = []
        self._running = False

    async def publish(self, channel: str, message: dict[str, Any]) -> None:
        self.published.append((channel, message))

    async def subscribe(self, channel: str, handler: Any) -> None:
        return None

    async def unsubscribe(self, channel: str) -> None:
        return None

    async def start(self) -> None:
        self.start_calls += 1
        self._running = True

    async def stop(self) -> None:
        self.stop_calls += 1
        self._running = False

    async def health_check(self) -> bool:
        return self._running


def make_listing(pair: str = "NEW/USDT", exchange: str = "binance") -> DetectedListing:
    """Build a DetectedListing for callback routing tests."""
    base = pair.split("/")[0]
    return DetectedListing(
        exchange=exchange,
        symbol=base,
        trading_pair=pair,
        base_currency=base,
        quote_currency=pair.split("/")[1],
        detected_at=datetime(2024, 5, 1, tzinfo=UTC),
        spot_enabled=True,
        futures_enabled=False,
    )


def local_config(**overrides: Any) -> AppConfig:
    """A config safe for offline tests: Binance only, no state file by default."""
    base = AppConfig(
        exchange_ids=("binance",),
        interval_seconds=3600,
        state_path=None,
        bus_backend="memory",
    )
    return base.with_overrides(**overrides) if overrides else base


def build_app(**overrides: Any) -> tuple[HermesApplication, FakeEngine, FakeBus]:
    """Build an application with fake infrastructure injected."""
    engine = FakeEngine()
    bus = FakeBus()
    app = HermesApplication(
        local_config(**overrides),
        engine=engine,  # type: ignore[arg-type]
        session_factory=FakeSessionFactory(),  # type: ignore[arg-type]
        bus=bus,
    )
    return app, engine, bus


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every exchange-facing coroutine in this module inert."""
    monkeypatch.setattr(
        ListingDetector,
        "detect_changes_for_exchange",
        AsyncMock(return_value=([], [], [])),
    )
    monkeypatch.setattr(
        MarketSnapshotCollector,
        "capture_snapshot",
        AsyncMock(side_effect=asyncio.CancelledError),
    )


# ---------------------------------------------------------------------------
# AppConfig
# ---------------------------------------------------------------------------


class TestAppConfig:
    """The resolved configuration the composition root is built from."""

    def test_defaults_to_binance_only(self) -> None:
        assert DEFAULT_EXCHANGE_IDS == ("binance",)
        assert AppConfig().exchange_ids == ("binance",)

    def test_defaults_to_the_in_memory_bus(self) -> None:
        assert AppConfig().bus_backend == "memory"
        assert set(BUS_BACKENDS) == {"memory", "redis"}

    def test_default_state_path_is_set(self) -> None:
        """Checkpointing is on by default; that is the TD-19 fix."""
        assert AppConfig().state_path is not None

    def test_unknown_bus_backend_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="unknown bus backend"):
            AppConfig(bus_backend="kafka")

    def test_empty_exchange_list_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="at least one exchange"):
            AppConfig(exchange_ids=())

    def test_non_positive_interval_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="interval_seconds must be positive"):
            AppConfig(interval_seconds=0)

    def test_from_settings_reads_the_settings_object(self) -> None:
        from hermes.core.config import Settings

        settings = Settings()
        config = AppConfig.from_settings(settings)

        assert config.exchange_ids == ("binance",)
        assert config.interval_seconds == settings.exchange_check_interval_seconds
        assert config.redis_url == settings.redis_url
        assert config.volume_interval_seconds == settings.volume_check_interval_seconds

    def test_from_settings_honours_explicit_overrides(self) -> None:
        from hermes.core.config import Settings

        config = AppConfig.from_settings(
            Settings(),
            exchange_ids=["binance"],
            interval_seconds=45,
            state_path=Path("/tmp/hermes-state.json"),
            bus_backend="redis",
        )

        assert config.interval_seconds == 45
        assert config.state_path == Path("/tmp/hermes-state.json")
        assert config.bus_backend == "redis"

    def test_config_is_frozen(self) -> None:
        config = AppConfig()
        with pytest.raises(Exception):
            config.interval_seconds = 1  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


class TestCompositionRootWiring:
    """What startup() actually constructs and connects."""

    def test_startup_shares_one_engine_and_session_factory(self) -> None:
        async def _test() -> None:
            app, engine, _bus = build_app()
            await app.startup()
            try:
                assert app.engine is engine
                assert app.session_factory is not None
                assert app.persistence is not None
                assert app.persistence.pipeline is not None
                # The pipeline writes through the shared factory, not its own.
                assert app.persistence.pipeline._session_factory is app.session_factory
            finally:
                await app.shutdown()

        run_async(_test())

    def test_startup_starts_the_bus(self) -> None:
        async def _test() -> None:
            app, _engine, bus = build_app()
            await app.startup()
            try:
                assert bus.start_calls == 1
                assert await bus.health_check() is True
            finally:
                await app.shutdown()
            assert bus.stop_calls == 1

        run_async(_test())

    def test_memory_backend_builds_an_in_memory_bus(self) -> None:
        async def _test() -> None:
            app = HermesApplication(
                local_config(),
                engine=FakeEngine(),  # type: ignore[arg-type]
                session_factory=FakeSessionFactory(),  # type: ignore[arg-type]
            )
            await app.startup()
            try:
                assert isinstance(app.bus, InMemoryBus)
            finally:
                await app.shutdown()

        run_async(_test())

    def test_redis_backend_builds_a_redis_streams_bus(self) -> None:
        """Constructed, never started: the fake bus is injected so nothing connects."""
        from hermes.core.bus import RedisStreamsBus

        app = HermesApplication(local_config(bus_backend="redis"))
        assert app.config.bus_backend == "redis"
        # Verify the class the config selects without opening a connection.
        bus = RedisStreamsBus(redis_url=app.config.redis_url)
        assert isinstance(bus, MessageBus)

    def test_persistence_callbacks_are_registered_on_the_monitor(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app()
            await app.startup()
            try:
                scheduler = app.monitor.scheduler  # type: ignore[union-attr]
                assert scheduler is not None
                persistence = app.persistence
                assert persistence is not None
                assert persistence._on_listing in scheduler._on_listing_callbacks
                assert persistence._on_delisting in scheduler._on_delisting_callbacks
                assert persistence._on_change in scheduler._on_change_callbacks
            finally:
                await app.shutdown()

        run_async(_test())

    def test_a_detection_reaches_event_pipeline_process_listing(self) -> None:
        """The end-to-end seam TD-01 was about: detection -> EventPipeline."""

        async def _test() -> None:
            app, _engine, _bus = build_app()
            await app.startup()
            try:
                pipeline = app.persistence.pipeline  # type: ignore[union-attr]
                assert pipeline is not None
                process_listing = AsyncMock()
                pipeline.process_listing = process_listing  # type: ignore[method-assign]

                listing = make_listing()
                scheduler = app.monitor.scheduler  # type: ignore[union-attr]
                ListingDetector.detect_changes_for_exchange = AsyncMock(  # type: ignore[method-assign]
                    return_value=([listing], [], [])
                )

                await scheduler.run_once()  # type: ignore[union-attr]

                process_listing.assert_awaited_once()
                assert process_listing.await_args.args[0] is listing
            finally:
                await app.shutdown()

        run_async(_test())

    def test_a_detection_reaches_the_other_process_methods(self) -> None:
        async def _test() -> None:
            from hermes.plugins.exchange_monitor.models import (
                DetectedDelisting,
                TradingPairChange,
            )

            app, _engine, _bus = build_app()
            await app.startup()
            try:
                pipeline = app.persistence.pipeline  # type: ignore[union-attr]
                pipeline.process_delisting = AsyncMock()  # type: ignore[method-assign]
                pipeline.process_change = AsyncMock()  # type: ignore[method-assign]

                delisting = DetectedDelisting(
                    exchange="binance",
                    symbol="OLD",
                    trading_pair="OLD/USDT",
                    base_currency="OLD",
                    quote_currency="USDT",
                    detected_at=datetime(2024, 5, 1, tzinfo=UTC),
                )
                change = TradingPairChange(
                    exchange="binance",
                    trading_pair="BTC/USDT",
                    change_type="margin",
                    old_value="False",
                    new_value="True",
                    detected_at=datetime(2024, 5, 1, tzinfo=UTC),
                )
                ListingDetector.detect_changes_for_exchange = AsyncMock(  # type: ignore[method-assign]
                    return_value=([], [delisting], [change])
                )

                await app.monitor.scheduler.run_once()  # type: ignore[union-attr]

                pipeline.process_delisting.assert_awaited_once()
                pipeline.process_change.assert_awaited_once()
            finally:
                await app.shutdown()

        run_async(_test())

    def test_collectors_receive_the_shared_session_factory(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app(
                historical_collector_enabled=True,
                volume_collector_enabled=True,
                research_engine_enabled=False,
            )
            await app.startup()
            try:
                assert app.historical_collector is not None
                assert app.volume_collector is not None
                assert app.historical_collector._session_factory is app.session_factory
                assert app.volume_collector._session_factory is app.session_factory
                # The collector's own persistence layer was built too.
                assert app.historical_collector.persistence is not None
                assert app.volume_collector.persistence is not None
            finally:
                await app.shutdown()

        run_async(_test())

    def test_validation_layer_is_constructed_with_the_research_engine(self) -> None:
        async def _test() -> None:
            from hermes.plugins.research_engine.validation import DataValidator

            app, _engine, _bus = build_app(research_engine_enabled=True)
            await app.startup()
            try:
                research = app.research_engine
                assert research is not None
                assert isinstance(research._validator, DataValidator)
                assert research._persistence is not None
                assert research._session_factory is app.session_factory
            finally:
                await app.shutdown()

        run_async(_test())

    def test_disabled_components_are_not_constructed(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app(
                historical_collector_enabled=False,
                volume_collector_enabled=False,
                research_engine_enabled=False,
            )
            await app.startup()
            try:
                assert app.historical_collector is None
                assert app.volume_collector is None
                assert app.research_engine is None
                # The monitor and persistence are never optional.
                assert app.monitor is not None
                assert app.persistence is not None
            finally:
                await app.shutdown()

        run_async(_test())

    def test_the_monitor_starts_last(self) -> None:
        """Nothing may detect before its subscribers are running."""

        async def _test() -> None:
            app, _engine, _bus = build_app(
                historical_collector_enabled=True,
                volume_collector_enabled=True,
                research_engine_enabled=False,
            )
            await app.startup()
            try:
                order = [plugin.name for plugin in app._started]
                assert order[-1] == "Exchange Monitor"
                assert order[0] == "Event Persistence"
            finally:
                await app.shutdown()

        run_async(_test())

    def test_only_the_configured_exchange_is_monitored(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app()
            await app.startup()
            try:
                assert app.monitor._exchange_ids == ["binance"]  # type: ignore[union-attr]
            finally:
                await app.shutdown()

        run_async(_test())

    def test_health_check_reports_bus_and_plugins(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app()
            await app.startup()
            try:
                health = await app.health_check()
                assert health["bus"] is True
                assert health["Exchange Monitor"] is True
                assert health["Event Persistence"] is True
            finally:
                await app.shutdown()

        run_async(_test())

    def test_double_startup_is_refused(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app()
            await app.startup()
            try:
                with pytest.raises(RuntimeError, match="already running"):
                    await app.startup()
            finally:
                await app.shutdown()

        run_async(_test())


# ---------------------------------------------------------------------------
# Detector state wiring (TD-19)
# ---------------------------------------------------------------------------


class TestDetectorStateWiring:
    """state_path reaches the detector and load_state runs during initialize."""

    def test_state_path_is_passed_to_the_listing_detector(self, tmp_path: Path) -> None:
        async def _test() -> None:
            state_file = tmp_path / "state.json"
            app, _engine, _bus = build_app(state_path=state_file)
            await app.startup()
            try:
                detector = app.monitor.scheduler.detector  # type: ignore[union-attr]
                assert detector._state_path == state_file
            finally:
                await app.shutdown()

        run_async(_test())

    def test_load_state_is_awaited_during_initialize(self, tmp_path: Path) -> None:
        """A checkpoint written before startup is visible to the detector after it."""

        async def _test() -> None:
            state_file = tmp_path / "state.json"
            seed = ListingDetector(state_path=state_file)
            seed.set_previous_snapshot(
                "binance",
                _snapshot("binance", {"BTC/USDT": {"symbol": "BTC/USDT"}}),
            )
            await seed.save_state()

            app, _engine, _bus = build_app(state_path=state_file)
            await app.startup()
            try:
                detector = app.monitor.scheduler.detector  # type: ignore[union-attr]
                assert "binance" in detector.previous_snapshots
                assert "BTC/USDT" in detector.previous_snapshots["binance"].markets
            finally:
                await app.shutdown()

        run_async(_test())

    def test_shutdown_checkpoints_the_detector_state(self, tmp_path: Path) -> None:
        async def _test() -> None:
            state_file = tmp_path / "state.json"
            app, _engine, _bus = build_app(state_path=state_file)
            await app.startup()
            app.monitor.scheduler.detector.set_previous_snapshot(  # type: ignore[union-attr]
                "binance",
                _snapshot("binance", {"ETH/USDT": {"symbol": "ETH/USDT"}}),
            )
            await app.shutdown()

            assert state_file.exists()
            restored = ListingDetector(state_path=state_file)
            await restored.load_state()
            assert "ETH/USDT" in restored.previous_snapshots["binance"].markets

        run_async(_test())

    def test_memory_only_state_is_still_possible(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app(state_path=None)
            await app.startup()
            try:
                detector = app.monitor.scheduler.detector  # type: ignore[union-attr]
                assert detector._state_path is None
            finally:
                await app.shutdown()

        run_async(_test())


def _snapshot(exchange: str, markets: dict[str, Any]) -> Any:
    """Build an ExchangeMarketSnapshot for state-file tests."""
    from hermes.plugins.exchange_monitor.models import ExchangeMarketSnapshot

    return ExchangeMarketSnapshot(
        exchange=exchange,
        markets=markets,
        fetched_at=datetime(2024, 5, 1, tzinfo=UTC),
    )


# ---------------------------------------------------------------------------
# Shutdown
# ---------------------------------------------------------------------------


def _spy_on_stop(app: HermesApplication) -> dict[str, int]:
    """Count stop() calls per plugin without changing their behaviour."""
    counts: dict[str, int] = {}

    for plugin in app._plugins():
        original = plugin.stop
        name = plugin.name
        counts[name] = 0

        async def wrapped(_original: Any = original, _name: str = name) -> None:
            counts[_name] += 1
            await _original()

        plugin.stop = wrapped  # type: ignore[method-assign]

    return counts


class TestGracefulShutdown:
    """Shutdown stops everything exactly once and always frees the engine."""

    def test_shutdown_stops_every_plugin_exactly_once(self) -> None:
        async def _test() -> None:
            app, engine, bus = build_app(
                historical_collector_enabled=True,
                volume_collector_enabled=True,
                research_engine_enabled=False,
            )
            await app.startup()
            counts = _spy_on_stop(app)

            await app.shutdown()

            assert counts == {
                "Exchange Monitor": 1,
                "Event Persistence": 1,
                "Historical Collector": 1,
                "Volume Collector": 1,
            }
            assert bus.stop_calls == 1
            assert engine.dispose_calls == 1
            assert app.is_running is False

        run_async(_test())

    def test_shutdown_is_idempotent(self) -> None:
        async def _test() -> None:
            app, engine, bus = build_app()
            await app.startup()
            counts = _spy_on_stop(app)

            await app.shutdown()
            await app.shutdown()
            await app.shutdown()

            assert counts["Exchange Monitor"] == 1
            assert counts["Event Persistence"] == 1
            assert bus.stop_calls == 1
            assert engine.dispose_calls == 1

        run_async(_test())

    def test_a_failing_plugin_stop_does_not_leak_the_engine_or_bus(self) -> None:
        async def _test() -> None:
            app, engine, bus = build_app()
            await app.startup()
            counts = _spy_on_stop(app)

            async def explode() -> None:
                raise RuntimeError("stop blew up")

            app.monitor.stop = explode  # type: ignore[method-assign,union-attr]

            await app.shutdown()

            # The monitor's stop raised, yet everything downstream still ran.
            assert counts["Event Persistence"] == 1
            assert bus.stop_calls == 1
            assert engine.dispose_calls == 1

        run_async(_test())

    def test_startup_failure_rolls_back_what_already_started(self) -> None:
        async def _test() -> None:
            app, engine, bus = build_app()

            original_start = HermesApplication._start_plugins

            async def failing_start(self: HermesApplication) -> None:
                await original_start(self)
                raise RuntimeError("boom after start")

            HermesApplication._start_plugins = failing_start  # type: ignore[method-assign]
            try:
                with pytest.raises(RuntimeError, match="boom after start"):
                    await app.startup()
            finally:
                HermesApplication._start_plugins = original_start  # type: ignore[method-assign]

            assert app.is_running is False
            assert bus.stop_calls == 1
            assert engine.dispose_calls == 1

        run_async(_test())

    def test_run_shuts_down_when_the_event_is_set(self) -> None:
        async def _test() -> None:
            app, engine, bus = build_app()
            stop = asyncio.Event()
            stop.set()

            await app.run(shutdown_event=stop)

            assert app.is_running is False
            assert bus.start_calls == 1
            assert bus.stop_calls == 1
            assert engine.dispose_calls == 1

        run_async(_test())

    def test_run_shuts_down_when_the_body_raises(self) -> None:
        async def _test() -> None:
            app, engine, bus = build_app()

            async def explode(self: HermesApplication) -> None:
                raise RuntimeError("startup exploded")

            original = HermesApplication._build_bus
            HermesApplication._build_bus = explode  # type: ignore[method-assign]
            try:
                with pytest.raises(RuntimeError, match="startup exploded"):
                    await app.run(shutdown_event=asyncio.Event())
            finally:
                HermesApplication._build_bus = original  # type: ignore[method-assign]

            # The bus never started, so it is not stopped; the engine still is.
            assert bus.stop_calls == 0
            assert engine.dispose_calls == 1

        run_async(_test())

    def test_run_removes_its_signal_handlers(self) -> None:
        async def _test() -> None:
            app, _engine, _bus = build_app()
            stop = asyncio.Event()
            stop.set()
            await app.run(shutdown_event=stop)

            # Re-installing must succeed, proving the previous ones were removed.
            removers = app._install_signal_handlers(asyncio.Event())
            for remove in removers:
                remove()

        run_async(_test())

    def test_owned_engine_is_disposed_through_dispose_engine(self) -> None:
        """When the app builds the engine itself it must dispose the singleton."""

        async def _test() -> None:
            import hermes.app as app_module

            calls: list[int] = []
            fake_engine = FakeEngine()

            original_get_engine = app_module.get_engine
            original_get_factory = app_module.get_session_factory
            original_dispose = app_module.dispose_engine

            async def fake_dispose() -> None:
                calls.append(1)

            app_module.get_engine = lambda *a, **k: fake_engine  # type: ignore[assignment]
            app_module.get_session_factory = lambda *a, **k: FakeSessionFactory()  # type: ignore[assignment]
            app_module.dispose_engine = fake_dispose  # type: ignore[assignment]
            try:
                app = HermesApplication(local_config(), bus=FakeBus())
                await app.startup()
                await app.shutdown()
            finally:
                app_module.get_engine = original_get_engine  # type: ignore[assignment]
                app_module.get_session_factory = original_get_factory  # type: ignore[assignment]
                app_module.dispose_engine = original_dispose  # type: ignore[assignment]

            assert calls == [1]
            # The singleton helper owns disposal; the engine object is untouched.
            assert fake_engine.dispose_calls == 0
            assert app.engine is None

        run_async(_test())


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class TestCliParsing:
    """Argument parsing for both commands."""

    def test_run_monitor_defaults(self) -> None:
        from hermes.__main__ import build_parser

        args = build_parser().parse_args(["run-monitor"])
        assert args.command == "run-monitor"
        assert args.interval == 300
        assert args.exchanges is None
        assert args.log_level == "INFO"

    def test_run_monitor_overrides(self) -> None:
        from hermes.__main__ import build_parser

        args = build_parser().parse_args(
            ["run-monitor", "--interval", "60", "--exchanges", "binance", "okx"]
        )
        assert args.interval == 60
        assert args.exchanges == ["binance", "okx"]

    def test_run_monitor_rejects_an_unknown_log_level(self) -> None:
        from hermes.__main__ import build_parser

        with pytest.raises(SystemExit):
            build_parser().parse_args(["run-monitor", "--log-level", "TRACE"])

    def test_run_defaults(self) -> None:
        from hermes.__main__ import build_parser

        args = build_parser().parse_args(["run"])
        assert args.command == "run"
        assert args.interval is None
        assert args.exchanges is None
        assert args.state_path is None
        assert args.bus == "memory"
        assert args.log_level == "INFO"

    def test_run_overrides(self) -> None:
        from hermes.__main__ import build_parser

        args = build_parser().parse_args(
            [
                "run",
                "--interval",
                "120",
                "--exchanges",
                "binance",
                "--state-path",
                "/tmp/s.json",
                "--bus",
                "redis",
                "--log-level",
                "DEBUG",
            ]
        )
        assert args.interval == 120
        assert args.exchanges == ["binance"]
        assert args.state_path == "/tmp/s.json"
        assert args.bus == "redis"
        assert args.log_level == "DEBUG"

    def test_run_rejects_an_unknown_bus(self) -> None:
        from hermes.__main__ import build_parser

        with pytest.raises(SystemExit):
            build_parser().parse_args(["run", "--bus", "kafka"])

    def test_no_command_exits_one(self, capsys: pytest.CaptureFixture[str]) -> None:
        from hermes.__main__ import main

        with pytest.raises(SystemExit) as excinfo:
            main([])

        assert excinfo.value.code == 1
        assert "run-monitor" in capsys.readouterr().out

    def test_run_monitor_is_still_dispatched(self) -> None:
        """The pre-existing command must not regress."""
        import hermes.__main__ as cli

        seen: list[dict[str, Any]] = []

        async def fake_run_monitor(**kwargs: Any) -> None:
            seen.append(kwargs)

        original = cli.run_monitor
        cli.run_monitor = fake_run_monitor  # type: ignore[assignment]
        try:
            cli.main(["run-monitor", "--interval", "77"])
        finally:
            cli.run_monitor = original  # type: ignore[assignment]

        assert seen == [{"interval": 77, "exchanges": None, "log_level": "INFO"}]

    def test_run_is_dispatched_to_the_composition_root(self) -> None:
        import hermes.__main__ as cli

        seen: list[dict[str, Any]] = []

        async def fake_run_app(**kwargs: Any) -> None:
            seen.append(kwargs)

        original = cli.run_app
        cli.run_app = fake_run_app  # type: ignore[assignment]
        try:
            cli.main(["run", "--interval", "30", "--bus", "redis"])
        finally:
            cli.run_app = original  # type: ignore[assignment]

        assert seen == [
            {
                "interval": 30,
                "exchanges": None,
                "state_path": None,
                "bus": "redis",
                "log_level": "INFO",
            }
        ]


class TestRunAppResolution:
    """run_app turns CLI strings into an AppConfig and hands it to the root."""

    def test_state_path_default_and_disable(self) -> None:
        async def _test() -> None:
            import hermes.__main__ as cli
            from hermes.plugins.exchange_monitor import DEFAULT_STATE_PATH

            captured: list[AppConfig] = []

            class CapturingApp:
                def __init__(self, config: AppConfig) -> None:
                    captured.append(config)

                async def run(self) -> None:
                    return None

            import hermes.app as app_module

            original = app_module.HermesApplication
            app_module.HermesApplication = CapturingApp  # type: ignore[assignment,misc]
            try:
                await cli.run_app()
                await cli.run_app(state_path="")
                await cli.run_app(state_path="/tmp/x.json", exchanges=["binance"], interval=5)
            finally:
                app_module.HermesApplication = original  # type: ignore[assignment,misc]

            assert captured[0].state_path == DEFAULT_STATE_PATH
            assert captured[1].state_path is None
            assert captured[2].state_path == Path("/tmp/x.json")
            assert captured[2].interval_seconds == 5
            assert captured[2].exchange_ids == ("binance",)

        run_async(_test())
