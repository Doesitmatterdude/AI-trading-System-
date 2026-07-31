"""Tests for Hermes MessageBus abstraction.

Tests the InMemoryBus implementation thoroughly and validates
RedisStreamsBus initialization/health_check with mocked redis.

All tests use run_async() + mock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from hermes.core.bus import InMemoryBus, MessageBus, RedisStreamsBus


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class _AwaitableTask:
    """Stand-in for an asyncio Task: awaitable, with a spyable cancel()."""

    def __init__(self) -> None:
        self.cancel = MagicMock()

    def __await__(self) -> Any:
        async def _noop() -> None:
            return None

        return _noop().__await__()


class TestMessageBusABC:
    """Tests for the MessageBus abstract base class."""

    def test_message_bus_is_abstract(self) -> None:
        """MessageBus should not be instantiable directly."""
        try:
            MessageBus()  # type: ignore[abstract]
            assert False, "Should have raised TypeError"
        except TypeError:
            pass

    def test_message_bus_requires_all_methods(self) -> None:
        """A subclass missing methods should not be instantiable."""

        class PartialBus(MessageBus):
            async def publish(self, channel: str, message: dict[str, Any]) -> None:
                pass

        try:
            PartialBus()  # type: ignore[abstract]
            assert False, "Should have raised TypeError"
        except TypeError:
            pass


class TestInMemoryBus:
    """Tests for the InMemoryBus implementation."""

    def test_publish_subscribe_flow(self) -> None:
        """Messages published to a channel should reach subscribers."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            received: list[dict[str, Any]] = []

            async def handler(msg: dict[str, Any]) -> None:
                received.append(msg)

            await bus.subscribe("events.listing", handler)
            await bus.publish("events.listing", {"token": "BTC", "exchange": "binance"})

            assert len(received) == 1
            assert received[0]["token"] == "BTC"
            assert received[0]["exchange"] == "binance"

        run_async(_test())

    def test_multiple_subscribers_same_channel(self) -> None:
        """Multiple handlers on the same channel should all receive messages."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            received_a: list[dict[str, Any]] = []
            received_b: list[dict[str, Any]] = []

            async def handler_a(msg: dict[str, Any]) -> None:
                received_a.append(msg)

            async def handler_b(msg: dict[str, Any]) -> None:
                received_b.append(msg)

            await bus.subscribe("alerts", handler_a)
            await bus.subscribe("alerts", handler_b)
            await bus.publish("alerts", {"level": "high"})

            assert len(received_a) == 1
            assert len(received_b) == 1
            assert received_a[0]["level"] == "high"
            assert received_b[0]["level"] == "high"

        run_async(_test())

    def test_unsubscribe_removes_handlers(self) -> None:
        """After unsubscribe, handlers should no longer receive messages."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            received: list[dict[str, Any]] = []

            async def handler(msg: dict[str, Any]) -> None:
                received.append(msg)

            await bus.subscribe("prices", handler)
            await bus.publish("prices", {"price": 100})
            assert len(received) == 1

            await bus.unsubscribe("prices")
            await bus.publish("prices", {"price": 200})
            assert len(received) == 1  # No new messages after unsubscribe

        run_async(_test())

    def test_publish_to_empty_channel_no_error(self) -> None:
        """Publishing to a channel with no subscribers should not raise."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            # Should not raise any exception
            await bus.publish("nonexistent.channel", {"data": "test"})

        run_async(_test())

    def test_health_check_before_start(self) -> None:
        """Health check should return False before start() is called."""

        async def _test() -> None:
            bus = InMemoryBus()
            assert await bus.health_check() is False

        run_async(_test())

    def test_health_check_after_start(self) -> None:
        """Health check should return True after start() is called."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()
            assert await bus.health_check() is True

        run_async(_test())

    def test_health_check_after_stop(self) -> None:
        """Health check should return False after stop() is called."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()
            assert await bus.health_check() is True
            await bus.stop()
            assert await bus.health_check() is False

        run_async(_test())

    def test_stop_clears_subscribers(self) -> None:
        """Stopping the bus should clear all subscribers."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            received: list[dict[str, Any]] = []

            async def handler(msg: dict[str, Any]) -> None:
                received.append(msg)

            await bus.subscribe("channel", handler)
            await bus.stop()
            await bus.start()  # Restart

            await bus.publish("channel", {"data": "after-restart"})
            assert len(received) == 0  # Handlers cleared on stop

        run_async(_test())

    def test_sync_handler_supported(self) -> None:
        """Non-async handlers should also work with InMemoryBus."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            received: list[dict[str, Any]] = []

            def sync_handler(msg: dict[str, Any]) -> None:
                received.append(msg)

            await bus.subscribe("sync-channel", sync_handler)
            await bus.publish("sync-channel", {"value": 42})

            assert len(received) == 1
            assert received[0]["value"] == 42

        run_async(_test())

    def test_multiple_channels_isolated(self) -> None:
        """Subscribers on different channels should not interfere."""

        async def _test() -> None:
            bus = InMemoryBus()
            await bus.start()

            received_a: list[dict[str, Any]] = []
            received_b: list[dict[str, Any]] = []

            async def handler_a(msg: dict[str, Any]) -> None:
                received_a.append(msg)

            async def handler_b(msg: dict[str, Any]) -> None:
                received_b.append(msg)

            await bus.subscribe("channel_a", handler_a)
            await bus.subscribe("channel_b", handler_b)

            await bus.publish("channel_a", {"source": "a"})
            await bus.publish("channel_b", {"source": "b"})

            assert len(received_a) == 1
            assert received_a[0]["source"] == "a"
            assert len(received_b) == 1
            assert received_b[0]["source"] == "b"

        run_async(_test())


class TestRedisStreamsBus:
    """Tests for RedisStreamsBus with mocked Redis."""

    def test_init_sets_attributes(self) -> None:
        """RedisStreamsBus should store configuration on init."""
        bus = RedisStreamsBus(
            redis_url="redis://localhost:6379",
            consumer_group="test-group",
            consumer_name="test-consumer",
        )
        assert bus._redis_url == "redis://localhost:6379"
        assert bus._consumer_group == "test-group"
        assert bus._consumer_name == "test-consumer"
        assert bus._running is False

    def test_init_default_consumer_name(self) -> None:
        """RedisStreamsBus should generate a consumer name if not provided."""
        bus = RedisStreamsBus(redis_url="redis://localhost:6379")
        assert bus._consumer_name.startswith("hermes-")
        assert len(bus._consumer_name) == len("hermes-") + 8

    def test_health_check_not_started(self) -> None:
        """Health check should return False when not started."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")
            assert await bus.health_check() is False

        run_async(_test())

    def test_health_check_with_mock_redis(self) -> None:
        """Health check should ping Redis and return result."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")

            # Mock the redis client
            mock_redis = AsyncMock()
            mock_redis.ping = AsyncMock(return_value=True)
            bus._redis = mock_redis

            result = await bus.health_check()
            assert result is True
            mock_redis.ping.assert_awaited_once()

        run_async(_test())

    def test_health_check_redis_failure(self) -> None:
        """Health check should return False when Redis ping fails."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")

            mock_redis = AsyncMock()
            mock_redis.ping = AsyncMock(side_effect=ConnectionError("Connection refused"))
            bus._redis = mock_redis

            result = await bus.health_check()
            assert result is False

        run_async(_test())

    def test_publish_raises_if_not_started(self) -> None:
        """Publishing before start() should raise RuntimeError."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")
            try:
                await bus.publish("channel", {"data": "test"})
                assert False, "Should have raised RuntimeError"
            except RuntimeError as e:
                assert "not started" in str(e)

        run_async(_test())

    def test_publish_calls_xadd(self) -> None:
        """publish() should call Redis XADD with serialized message."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")
            bus._running = True

            mock_redis = AsyncMock()
            mock_redis.xadd = AsyncMock()
            bus._redis = mock_redis

            await bus.publish("events", {"token": "ETH", "action": "listed"})

            mock_redis.xadd.assert_awaited_once()
            call_args = mock_redis.xadd.call_args
            assert call_args[0][0] == "events"
            import json
            payload = json.loads(call_args[0][1]["data"])
            assert payload["token"] == "ETH"
            assert payload["action"] == "listed"

        run_async(_test())

    def test_subscribe_adds_handler(self) -> None:
        """subscribe() should store the handler for the channel."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")

            async def handler(msg: dict[str, Any]) -> None:
                pass

            await bus.subscribe("channel", handler)
            assert "channel" in bus._subscribers
            assert handler in bus._subscribers["channel"]

        run_async(_test())

    def test_unsubscribe_removes_channel(self) -> None:
        """unsubscribe() should remove all handlers for the channel."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")

            async def handler(msg: dict[str, Any]) -> None:
                pass

            await bus.subscribe("channel", handler)
            assert "channel" in bus._subscribers

            await bus.unsubscribe("channel")
            assert "channel" not in bus._subscribers

        run_async(_test())

    def test_stop_cancels_tasks_and_closes_redis(self) -> None:
        """stop() should cancel consumer tasks and close the Redis connection."""

        async def _test() -> None:
            bus = RedisStreamsBus(redis_url="redis://localhost:6379")
            bus._running = True

            mock_redis = AsyncMock()
            mock_redis.aclose = AsyncMock()
            bus._redis = mock_redis

            # stop() passes the consumer tasks to asyncio.gather(), which
            # requires genuinely awaitable objects; a bare AsyncMock is not
            # awaitable in that position.
            mock_task = _AwaitableTask()
            bus._consumer_tasks = [mock_task]

            await bus.stop()

            assert bus._running is False
            mock_task.cancel.assert_called_once()
            mock_redis.aclose.assert_awaited_once()
            assert bus._redis is None

        run_async(_test())
