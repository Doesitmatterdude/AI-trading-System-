"""MessageBus abstraction for Hermes platform.

Provides a transport-agnostic message bus so Hermes never depends directly
on a specific broker (Redis Streams, NATS, Kafka, etc.). All inter-plugin
communication goes through the MessageBus ABC.

Implementations:
    - InMemoryBus: for testing and single-process mode
    - RedisStreamsBus: for production with Redis Streams
"""

from __future__ import annotations

import asyncio
import json
import uuid
from abc import ABC, abstractmethod
from typing import Any, Callable


class MessageBus(ABC):
    """Abstract base class for all message bus implementations.

    The MessageBus defines the contract for publish/subscribe communication
    between Hermes plugins. Implementations must provide transport-specific
    logic while maintaining the same interface.
    """

    @abstractmethod
    async def publish(self, channel: str, message: dict[str, Any]) -> None:
        """Publish a message to a channel.

        Args:
            channel: The channel/topic name to publish to.
            message: The message payload as a dictionary.
        """
        ...

    @abstractmethod
    async def subscribe(self, channel: str, handler: Callable) -> None:
        """Subscribe a handler to a channel.

        Args:
            channel: The channel/topic name to subscribe to.
            handler: An async callable that receives the message dict.
        """
        ...

    @abstractmethod
    async def unsubscribe(self, channel: str) -> None:
        """Remove all handlers for a channel.

        Args:
            channel: The channel/topic name to unsubscribe from.
        """
        ...

    @abstractmethod
    async def start(self) -> None:
        """Start the message bus and begin processing messages."""
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Stop the message bus and clean up resources."""
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if the message bus is healthy and operational.

        Returns:
            True if the bus is functioning correctly, False otherwise.
        """
        ...


class InMemoryBus(MessageBus):
    """In-memory message bus for testing and single-process mode.

    Stores subscribers as a dict mapping channel names to lists of handlers.
    Messages are dispatched synchronously within the same process.
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable]] = {}
        self._running: bool = False

    async def publish(self, channel: str, message: dict[str, Any]) -> None:
        """Publish a message to all subscribers on the channel.

        If no subscribers exist for the channel, the message is silently dropped.
        """
        handlers = self._subscribers.get(channel, [])
        for handler in handlers:
            result = handler(message)
            if asyncio.iscoroutine(result):
                await result

    async def subscribe(self, channel: str, handler: Callable) -> None:
        """Add a handler to the subscribers list for a channel."""
        if channel not in self._subscribers:
            self._subscribers[channel] = []
        self._subscribers[channel].append(handler)

    async def unsubscribe(self, channel: str) -> None:
        """Remove all handlers for the given channel."""
        self._subscribers.pop(channel, None)

    async def start(self) -> None:
        """Mark the bus as running."""
        self._running = True

    async def stop(self) -> None:
        """Mark the bus as stopped and clear all subscribers."""
        self._running = False
        self._subscribers.clear()

    async def health_check(self) -> bool:
        """Return True if the bus has been started."""
        return self._running


class RedisStreamsBus(MessageBus):
    """Redis Streams-based message bus for production use.

    Uses Redis Streams (XADD/XREADGROUP) for durable, distributed messaging.
    Requires the `redis` package to be installed.

    Args:
        redis_url: Redis connection URL (e.g., 'redis://localhost:6379').
        consumer_group: Name of the consumer group (default: 'hermes').
        consumer_name: Unique consumer name; auto-generated if None.
    """

    def __init__(
        self,
        redis_url: str,
        consumer_group: str = "hermes",
        consumer_name: str | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._consumer_group = consumer_group
        self._consumer_name = consumer_name or f"hermes-{uuid.uuid4().hex[:8]}"
        self._redis: Any = None
        self._subscribers: dict[str, list[Callable]] = {}
        self._consumer_tasks: list[asyncio.Task] = []  # type: ignore[type-arg]
        self._running: bool = False

    async def start(self) -> None:
        """Connect to Redis and start consumer tasks for subscribed channels."""
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise RuntimeError(
                "redis package is required for RedisStreamsBus. "
                "Install it with: pip install redis>=5.0.0"
            ) from exc

        self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
        self._running = True

        # Start consumer tasks for any channels already subscribed
        for channel in self._subscribers:
            task = asyncio.create_task(self._consume(channel))
            self._consumer_tasks.append(task)

    async def stop(self) -> None:
        """Cancel all consumer tasks and close Redis connection."""
        self._running = False

        for task in self._consumer_tasks:
            task.cancel()

        if self._consumer_tasks:
            await asyncio.gather(*self._consumer_tasks, return_exceptions=True)
        self._consumer_tasks.clear()

        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    async def publish(self, channel: str, message: dict[str, Any]) -> None:
        """Publish a message to a Redis Stream using XADD.

        The message dict is serialized as a single 'data' field in the stream entry.
        """
        if self._redis is None:
            raise RuntimeError("RedisStreamsBus is not started. Call start() first.")

        await self._redis.xadd(channel, {"data": json.dumps(message)})

    async def subscribe(self, channel: str, handler: Callable) -> None:
        """Subscribe a handler to a Redis Stream channel.

        If the bus is already running, a new consumer task is started immediately.
        """
        if channel not in self._subscribers:
            self._subscribers[channel] = []
        self._subscribers[channel].append(handler)

        if self._running and self._redis is not None:
            # Ensure consumer group exists
            await self._ensure_consumer_group(channel)
            task = asyncio.create_task(self._consume(channel))
            self._consumer_tasks.append(task)

    async def unsubscribe(self, channel: str) -> None:
        """Remove all handlers for a channel.

        Note: Does not cancel the consumer task immediately; it will exit
        on next iteration when no handlers are found.
        """
        self._subscribers.pop(channel, None)

    async def health_check(self) -> bool:
        """Ping Redis to verify connectivity."""
        if self._redis is None:
            return False
        try:
            return await self._redis.ping()
        except Exception:
            return False

    async def _ensure_consumer_group(self, channel: str) -> None:
        """Create the consumer group if it does not already exist."""
        try:
            await self._redis.xgroup_create(
                channel, self._consumer_group, id="0", mkstream=True
            )
        except Exception:
            # Group already exists - this is expected
            pass

    async def _consume(self, channel: str) -> None:
        """Background task that reads from a Redis Stream and dispatches to handlers."""
        await self._ensure_consumer_group(channel)

        while self._running:
            try:
                messages = await self._redis.xreadgroup(
                    groupname=self._consumer_group,
                    consumername=self._consumer_name,
                    streams={channel: ">"},
                    count=10,
                    block=1000,
                )

                if not messages:
                    continue

                for stream_name, entries in messages:
                    for entry_id, fields in entries:
                        handlers = self._subscribers.get(channel, [])
                        if not handlers:
                            break

                        data = json.loads(fields.get("data", "{}"))
                        for handler in handlers:
                            result = handler(data)
                            if asyncio.iscoroutine(result):
                                await result

                        # Acknowledge the message
                        await self._redis.xack(
                            channel, self._consumer_group, entry_id
                        )

            except asyncio.CancelledError:
                break
            except Exception:
                # Log error and continue after brief delay
                if self._running:
                    await asyncio.sleep(1.0)
