"""Unit tests for the event persistence plugin.

Tests are designed to pass without ccxt, sqlalchemy, or pytest-asyncio
installed by mocking all external dependencies and using asyncio.run()
for async test cases.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def no_duplicate_result() -> MagicMock:
    """A ``session.execute`` result meaning "no matching event row"."""
    result = MagicMock()
    result.scalar_one_or_none = MagicMock(return_value=None)
    return result


def make_execute_mock(token_result: Any, recorder: list[Any] | None = None) -> AsyncMock:
    """Build a ``session.execute`` mock that answers both pipeline queries.

    Every ``process_*`` method issues the duplicate-event probe
    (``select(Event.id) ... limit(1)``) first and the token lookup afterwards.
    The stub SQLAlchemy used offline makes the two statements indistinguishable
    (both are the same permissive sentinel), so they are routed by call order:
    call 1 is the probe and reports "no duplicate"; every later call is the
    token lookup and returns ``token_result``.

    Args:
        token_result: Result object the token lookup should see.
        recorder: Optional list that every executed statement is appended to.
    """
    probe_result = no_duplicate_result()
    calls: list[int] = []

    def _execute(stmt: Any) -> Any:
        if recorder is not None:
            recorder.append(stmt)
        calls.append(1)
        return probe_result if len(calls) == 1 else token_result

    return AsyncMock(side_effect=_execute)


# ---------------------------------------------------------------------------
# Pipeline tests - listing to ORM conversion
# ---------------------------------------------------------------------------


class TestEventPipelineListing:
    """Test DetectedListing to ORM conversion."""

    def test_listing_creates_token_and_event(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedListing

            listing = DetectedListing(
                exchange="binance",
                symbol="NEW",
                trading_pair="NEW/USDT",
                base_currency="NEW",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
                spot_enabled=True,
                futures_enabled=False,
            )

            # Track what gets added to the session
            added_objects: list[Any] = []
            flushed = []

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock(side_effect=lambda: flushed.append(True))
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            # Mock the select query to return None (token not found)
            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=None)
            mock_session.execute = AsyncMock(return_value=mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_listing(listing)

            # Should have added: Token, ExchangeListing, Event
            assert len(added_objects) == 3
            # First added is Token
            token_obj = added_objects[0]
            assert token_obj.symbol == "NEW"
            assert token_obj.name == "NEW"
            assert token_obj.is_active is True

        run_async(_test())

    def test_listing_uses_existing_token(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedListing

            listing = DetectedListing(
                exchange="binance",
                symbol="BTC",
                trading_pair="BTC/USDT",
                base_currency="BTC",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )

            # Mock existing token
            mock_token = MagicMock()
            mock_token.id = 42
            mock_token.symbol = "BTC"

            added_objects: list[Any] = []

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            # Mock select to return existing token
            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_token)
            mock_session.execute = make_execute_mock(mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_listing(listing)

            # Should have added ExchangeListing + Event (not a new Token)
            assert len(added_objects) == 2

        run_async(_test())

    def test_listing_event_has_correct_fields(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedListing

            listing = DetectedListing(
                exchange="kucoin",
                symbol="SOL",
                trading_pair="SOL/USDT",
                base_currency="SOL",
                quote_currency="USDT",
                detected_at=datetime(2024, 6, 15, tzinfo=UTC),
                spot_enabled=True,
                futures_enabled=True,
            )

            added_objects: list[Any] = []
            mock_token = MagicMock()
            mock_token.id = 10

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_token)
            mock_session.execute = make_execute_mock(mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_listing(listing)

            # Find the Event object
            event_obj = next(
                obj
                for obj in added_objects
                if hasattr(obj, "event_type") and obj.event_type == "new_listing"
            )
            assert "SOL/USDT" in event_obj.title
            assert "kucoin" in event_obj.title
            assert event_obj.severity == "high"
            assert event_obj.token_id == 10

        run_async(_test())


# ---------------------------------------------------------------------------
# Pipeline tests - delisting marks inactive
# ---------------------------------------------------------------------------


class TestEventPipelineDelisting:
    """Test DetectedDelisting to ORM conversion."""

    def test_delisting_marks_listing_inactive(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedDelisting

            delisting = DetectedDelisting(
                exchange="binance",
                symbol="OLD",
                trading_pair="OLD/USDT",
                base_currency="OLD",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
                was_spot=True,
                was_futures=False,
            )

            added_objects: list[Any] = []
            executed_stmts: list[Any] = []

            mock_token = MagicMock()
            mock_token.id = 5

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            token_result = MagicMock()
            token_result.scalar_one_or_none = MagicMock(return_value=mock_token)
            mock_session.execute = make_execute_mock(token_result, recorder=executed_stmts)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_delisting(delisting)

            # Should have executed an update statement (mark inactive)
            # and added an Event record
            assert len(executed_stmts) >= 2  # select + update
            assert len(added_objects) >= 1  # Event

        run_async(_test())

    def test_delisting_creates_event_record(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedDelisting

            delisting = DetectedDelisting(
                exchange="okx",
                symbol="LUNA",
                trading_pair="LUNA/USDT",
                base_currency="LUNA",
                quote_currency="USDT",
                detected_at=datetime(2024, 3, 1, tzinfo=UTC),
            )

            added_objects: list[Any] = []
            mock_token = MagicMock()
            mock_token.id = 7

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_token)
            mock_session.execute = make_execute_mock(mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_delisting(delisting)

            # Find Event in added objects
            event_obj = next(obj for obj in added_objects if hasattr(obj, "event_type"))
            assert event_obj.event_type == "delisting"
            assert "LUNA/USDT" in event_obj.title
            assert "okx" in event_obj.title
            assert event_obj.severity == "high"

        run_async(_test())


# ---------------------------------------------------------------------------
# Pipeline tests - change creates event
# ---------------------------------------------------------------------------


class TestEventPipelineChange:
    """Test TradingPairChange to ORM conversion."""

    def test_change_creates_event_record(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import TradingPairChange

            change = TradingPairChange(
                exchange="bybit",
                trading_pair="BTC/USDT",
                change_type="margin",
                old_value="False",
                new_value="True",
                detected_at=datetime(2024, 2, 15, tzinfo=UTC),
            )

            added_objects: list[Any] = []
            mock_token = MagicMock()
            mock_token.id = 1

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_token)
            mock_session.execute = make_execute_mock(mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_change(change)

            assert len(added_objects) >= 1
            event_obj = next(obj for obj in added_objects if hasattr(obj, "event_type"))
            assert event_obj.event_type == "trading_pair_change"
            assert "BTC/USDT" in event_obj.title
            assert "margin" in event_obj.title
            assert event_obj.severity == "medium"

        run_async(_test())

    def test_change_event_has_raw_data(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import TradingPairChange

            change = TradingPairChange(
                exchange="gateio",
                trading_pair="ETH/USDT",
                change_type="status",
                old_value="active",
                new_value="inactive",
                detected_at=datetime(2024, 4, 1, tzinfo=UTC),
            )

            added_objects: list[Any] = []
            mock_token = MagicMock()
            mock_token.id = 2

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_token)
            mock_session.execute = make_execute_mock(mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_change(change)

            event_obj = next(obj for obj in added_objects if hasattr(obj, "event_type"))
            assert event_obj.raw_data is not None
            assert event_obj.raw_data["change_type"] == "status"
            assert event_obj.raw_data["old_value"] == "active"
            assert event_obj.raw_data["new_value"] == "inactive"

        run_async(_test())


# ---------------------------------------------------------------------------
# Pipeline tests - handles missing token (creates new one)
# ---------------------------------------------------------------------------


class TestEventPipelineMissingToken:
    """Test pipeline handles missing tokens by creating new ones."""

    def test_listing_creates_new_token_if_missing(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedListing

            listing = DetectedListing(
                exchange="mexc",
                symbol="BRAND_NEW",
                trading_pair="BRAND_NEW/USDT",
                base_currency="BRAND_NEW",
                quote_currency="USDT",
                detected_at=datetime(2024, 5, 1, tzinfo=UTC),
            )

            added_objects: list[Any] = []

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            # Token not found
            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=None)
            mock_session.execute = AsyncMock(return_value=mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_listing(listing)

            # First added object should be the new Token
            token_obj = added_objects[0]
            assert token_obj.symbol == "BRAND_NEW"
            assert token_obj.is_active is True

        run_async(_test())

    def test_change_creates_token_from_pair_symbol(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import TradingPairChange

            change = TradingPairChange(
                exchange="binance",
                trading_pair="UNKNOWN/USDT",
                change_type="leverage",
                old_value="10",
                new_value="20",
            )

            added_objects: list[Any] = []

            mock_session = AsyncMock()
            mock_session.add = MagicMock(side_effect=lambda x: added_objects.append(x))
            mock_session.flush = AsyncMock()
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=None)
            mock_session.execute = AsyncMock(return_value=mock_result)

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_change(change)

            # Token should be created with symbol extracted from pair
            token_obj = added_objects[0]
            assert token_obj.symbol == "UNKNOWN"

        run_async(_test())


# ---------------------------------------------------------------------------
# Pipeline tests - error handling on DB failure
# ---------------------------------------------------------------------------


class TestEventPipelineErrorHandling:
    """Test pipeline error handling on database failures."""

    def test_listing_raises_on_db_error(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedListing

            listing = DetectedListing(
                exchange="binance",
                symbol="ERR",
                trading_pair="ERR/USDT",
                base_currency="ERR",
                quote_currency="USDT",
            )

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(
                side_effect=RuntimeError("DB connection failed")
            )
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                with pytest.raises(RuntimeError, match="DB connection failed"):
                    await pipeline.process_listing(listing)

        run_async(_test())

    def test_delisting_raises_on_db_error(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedDelisting

            delisting = DetectedDelisting(
                exchange="binance",
                symbol="ERR",
                trading_pair="ERR/USDT",
                base_currency="ERR",
                quote_currency="USDT",
            )

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(side_effect=RuntimeError("DB timeout"))
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                with pytest.raises(RuntimeError, match="DB timeout"):
                    await pipeline.process_delisting(delisting)

        run_async(_test())

    def test_change_raises_on_db_error(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import TradingPairChange

            change = TradingPairChange(
                exchange="binance",
                trading_pair="BTC/USDT",
                change_type="status",
            )

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(side_effect=RuntimeError("Network error"))
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                return_value=mock_session_ctx,
            ):
                pipeline = EventPipeline(session_factory=None)
                with pytest.raises(RuntimeError, match="Network error"):
                    await pipeline.process_change(change)

        run_async(_test())


# ---------------------------------------------------------------------------
# Plugin class tests
# ---------------------------------------------------------------------------


class TestEventPersistencePlugin:
    """Test the EventPersistencePlugin class."""

    def test_plugin_extends_hermes_plugin(self) -> None:
        from hermes.core.plugin import HermesPlugin
        from hermes.plugins.event_persistence import EventPersistencePlugin

        plugin = EventPersistencePlugin()
        assert isinstance(plugin, HermesPlugin)

    def test_plugin_properties(self) -> None:
        from hermes.plugins.event_persistence import EventPersistencePlugin

        plugin = EventPersistencePlugin()
        assert plugin.name == "Event Persistence"
        assert plugin.version == "0.1.0"

    def test_plugin_initialize(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence import EventPersistencePlugin

            plugin = EventPersistencePlugin()
            await plugin.initialize()
            assert plugin.pipeline is not None

        run_async(_test())

    def test_plugin_registers_callbacks_on_monitor(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence import EventPersistencePlugin

            mock_monitor = MagicMock()
            mock_monitor.register_listing_callback = MagicMock()
            mock_monitor.register_delisting_callback = MagicMock()
            mock_monitor.register_change_callback = MagicMock()

            plugin = EventPersistencePlugin(exchange_monitor=mock_monitor)
            await plugin.initialize()

            mock_monitor.register_listing_callback.assert_called_once()
            mock_monitor.register_delisting_callback.assert_called_once()
            mock_monitor.register_change_callback.assert_called_once()

        run_async(_test())

    def test_plugin_start_without_init_raises(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence import EventPersistencePlugin

            plugin = EventPersistencePlugin()
            with pytest.raises(RuntimeError, match="must be initialized"):
                await plugin.start()

        run_async(_test())

    def test_plugin_health_check(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence import EventPersistencePlugin

            plugin = EventPersistencePlugin()
            assert await plugin.health_check() is False

            await plugin.initialize()
            assert await plugin.health_check() is True

        run_async(_test())

    def test_plugin_lifecycle(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence import EventPersistencePlugin

            plugin = EventPersistencePlugin()
            await plugin.initialize()
            await plugin.start()
            assert await plugin.health_check() is True
            await plugin.stop()

        run_async(_test())

    def test_plugin_repr(self) -> None:
        from hermes.plugins.event_persistence import EventPersistencePlugin

        plugin = EventPersistencePlugin()
        repr_str = repr(plugin)
        assert "EventPersistencePlugin" in repr_str
        assert "Event Persistence" in repr_str


# ---------------------------------------------------------------------------
# Duplicate suppression (TECH_DEBT.md TD-20)
# ---------------------------------------------------------------------------


class _EventStore:
    """In-memory stand-in for the ``events`` table.

    Simplification, stated openly: the offline SQLAlchemy stub renders every
    statement as the same opaque sentinel, so the duplicate probe cannot be
    answered by evaluating its WHERE clause. It is answered from the recorded
    rows instead. Every test using this store replays one *identical* event, so
    "any event already recorded" and "this exact event already recorded"
    coincide, and the assertion under test -- that the pipeline probes before
    it inserts, and skips when the probe matches -- is exercised for real.
    """

    def __init__(self, expect_probe: bool = True) -> None:
        self.events: list[Any] = []
        self.other_rows: list[Any] = []
        self.probe_calls = 0
        #: False when the pipeline under test has duplicate suppression off, so
        #: the first statement of each transaction is the token lookup instead.
        self.expect_probe = expect_probe

    def new_session(self) -> _RecordingSession:
        return _RecordingSession(self)


class _RecordingSession:
    """Async session that records writes and answers the duplicate probe."""

    def __init__(self, store: _EventStore) -> None:
        self._store = store
        self._executes = 0

    def add(self, obj: Any) -> None:
        if hasattr(obj, "event_type") and hasattr(obj, "title"):
            self._store.events.append(obj)
        else:
            self._store.other_rows.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def execute(self, _stmt: Any) -> Any:
        self._executes += 1
        result = MagicMock()
        if self._executes == 1 and self._store.expect_probe:
            # The duplicate probe: select(Event.id) ... limit(1)
            self._store.probe_calls += 1
            existing = 1 if self._store.events else None
            result.scalar_one_or_none = MagicMock(return_value=existing)
            return result
        # The token lookup.
        token = MagicMock()
        token.id = 7
        result.scalar_one_or_none = MagicMock(return_value=token)
        return result


def _patched_get_session(store: _EventStore) -> Any:
    """An asynccontextmanager replacing the pipeline's ``get_session``."""
    import contextlib

    @contextlib.asynccontextmanager
    async def _get_session(_factory: Any = None) -> Any:
        yield store.new_session()

    return _get_session


class TestEventPipelineDeduplication:
    """An identical event replayed inside the window is written once."""

    def test_identical_listing_is_written_once(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedListing

            listing = DetectedListing(
                exchange="binance",
                symbol="NEW",
                trading_pair="NEW/USDT",
                base_currency="NEW",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            store = _EventStore()

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                _patched_get_session(store),
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_listing(listing)
                # "Restart": the same detection is replayed by a fresh process.
                await pipeline.process_listing(listing)

            assert store.probe_calls == 2
            assert len(store.events) == 1

        run_async(_test())

    def test_identical_delisting_is_written_once(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import DetectedDelisting

            delisting = DetectedDelisting(
                exchange="binance",
                symbol="OLD",
                trading_pair="OLD/USDT",
                base_currency="OLD",
                quote_currency="USDT",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            store = _EventStore()

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                _patched_get_session(store),
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_delisting(delisting)
                await pipeline.process_delisting(delisting)

            assert len(store.events) == 1

        run_async(_test())

    def test_identical_change_is_written_once(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import TradingPairChange

            change = TradingPairChange(
                exchange="binance",
                trading_pair="BTC/USDT",
                change_type="margin",
                old_value="False",
                new_value="True",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            store = _EventStore()

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                _patched_get_session(store),
            ):
                pipeline = EventPipeline(session_factory=None)
                await pipeline.process_change(change)
                await pipeline.process_change(change)

            assert len(store.events) == 1

        run_async(_test())

    def test_the_probe_is_what_suppresses_the_duplicate(self) -> None:
        """With the window disabled the same event is written twice."""

        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline
            from hermes.plugins.exchange_monitor.models import TradingPairChange

            change = TradingPairChange(
                exchange="binance",
                trading_pair="BTC/USDT",
                change_type="margin",
                old_value="False",
                new_value="True",
                detected_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            store = _EventStore(expect_probe=False)

            with patch(
                "hermes.plugins.event_persistence.pipeline.get_session",
                _patched_get_session(store),
            ):
                pipeline = EventPipeline(session_factory=None, dedup_window_seconds=0)
                await pipeline.process_change(change)
                await pipeline.process_change(change)

            assert store.probe_calls == 0
            assert len(store.events) == 2

        run_async(_test())

    def test_probe_returns_false_when_disabled(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline

            pipeline = EventPipeline(dedup_window_seconds=0)
            session = AsyncMock()
            result = await pipeline._is_duplicate_event(
                session,
                event_type="new_listing",
                source="exchange_monitor:binance",
                title="t",
                description="d",
                event_date=datetime(2024, 1, 1, tzinfo=UTC),
            )
            assert result is False
            session.execute.assert_not_called()

        run_async(_test())

    def test_probe_reports_true_only_when_a_row_matches(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence.pipeline import EventPipeline

            pipeline = EventPipeline()

            for stored, expected in ((None, False), (42, True)):
                found = MagicMock()
                found.scalar_one_or_none = MagicMock(return_value=stored)
                session = AsyncMock()
                session.execute = AsyncMock(return_value=found)

                assert (
                    await pipeline._is_duplicate_event(
                        session,
                        event_type="delisting",
                        source="exchange_monitor:binance",
                        title="t",
                        description="d",
                        event_date=datetime(2024, 1, 1, tzinfo=UTC),
                    )
                    is expected
                )

        run_async(_test())

    def test_default_window_is_twenty_four_hours(self) -> None:
        from hermes.plugins.event_persistence.pipeline import (
            DEFAULT_DEDUP_WINDOW_SECONDS,
            EventPipeline,
        )

        assert DEFAULT_DEDUP_WINDOW_SECONDS == 86_400
        assert EventPipeline()._dedup_window_seconds == 86_400

    def test_plugin_passes_the_window_to_the_pipeline(self) -> None:
        async def _test() -> None:
            from hermes.plugins.event_persistence import EventPersistencePlugin

            plugin = EventPersistencePlugin(dedup_window_seconds=120)
            await plugin.initialize()
            assert plugin.pipeline is not None
            assert plugin.pipeline._dedup_window_seconds == 120

        run_async(_test())
