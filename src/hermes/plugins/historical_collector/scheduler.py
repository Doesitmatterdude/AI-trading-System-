"""Async scheduler for historical price collection tasks.

Manages pending collection tasks using a priority queue sorted
by next_check_time. Includes rate limiting to avoid exchange bans.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import asyncio
import heapq
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .collector import PriceCollector
from .models import CollectionResult, CollectionStatus, CollectionTask

logger = logging.getLogger(__name__)


class CollectionRateLimiter:
    """Token-bucket rate limiter for OHLCV collection API calls.

    Ensures we do not exceed a maximum number of requests per
    time window to avoid exchange API rate limits.
    """

    def __init__(
        self, max_calls: int = 5, period_seconds: float = 60.0
    ) -> None:
        """Initialize the rate limiter.

        Args:
            max_calls: Maximum number of calls allowed per period.
            period_seconds: The time period in seconds.
        """
        self._max_calls = max_calls
        self._period_seconds = period_seconds
        self._calls: list[float] = []

    @property
    def max_calls(self) -> int:
        """Maximum calls allowed per period."""
        return self._max_calls

    @property
    def period_seconds(self) -> float:
        """Rate limit period in seconds."""
        return self._period_seconds

    async def acquire(self) -> None:
        """Wait until a request slot is available."""
        while True:
            now = time.monotonic()
            # Remove expired entries
            self._calls = [
                t for t in self._calls
                if now - t < self._period_seconds
            ]
            if len(self._calls) < self._max_calls:
                self._calls.append(now)
                return
            # Wait for the oldest call to expire
            wait_time = self._period_seconds - (now - self._calls[0])
            if wait_time > 0:
                logger.debug(
                    "Collection rate limit reached, waiting %.1fs", wait_time
                )
                await asyncio.sleep(wait_time)


@dataclass(order=True)
class ScheduledCheck:
    """A scheduled check in the priority queue.

    Ordered by check_time for use with heapq.
    """

    check_time: float
    task: CollectionTask = field(compare=False)
    interval_label: str = field(compare=False)


class CollectionScheduler:
    """Async scheduler for managing timed collection tasks.

    Uses a priority queue (min-heap) sorted by next_check_time.
    Processes tasks as their scheduled time arrives.
    """

    def __init__(
        self,
        collector: PriceCollector | None = None,
        rate_limit_calls: int = 5,
        rate_limit_period: float = 60.0,
        on_complete: Any | None = None,
    ) -> None:
        """Initialize the collection scheduler.

        Args:
            collector: PriceCollector instance. Created if not provided.
            rate_limit_calls: Max API calls per rate limit period.
            rate_limit_period: Rate limit period in seconds.
            on_complete: Optional async callback(CollectionResult) on task completion.
        """
        self._collector = collector or PriceCollector()
        self._rate_limiter = CollectionRateLimiter(
            rate_limit_calls, rate_limit_period
        )
        self._queue: list[ScheduledCheck] = []
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._on_complete_callback = on_complete
        self._pending_tasks: dict[str, CollectionTask] = {}

    @property
    def is_running(self) -> bool:
        """Check if the scheduler is currently running."""
        return self._running

    @property
    def collector(self) -> PriceCollector:
        """Access the underlying PriceCollector."""
        return self._collector

    @property
    def queue_size(self) -> int:
        """Number of items in the priority queue."""
        return len(self._queue)

    @property
    def pending_tasks(self) -> dict[str, CollectionTask]:
        """Access pending tasks by task_id."""
        return self._pending_tasks

    def schedule_collection(self, task: CollectionTask) -> None:
        """Schedule all interval checks for a collection task.

        Adds entries to the priority queue for each remaining interval.

        Args:
            task: The collection task to schedule.
        """
        task.status = CollectionStatus.IN_PROGRESS
        self._pending_tasks[task.task_id] = task
        base_time = task.start_time.timestamp()

        for interval_label in task.intervals_remaining:
            offset_seconds = self._collector.intervals.get(interval_label, 0)
            check_time = base_time + offset_seconds
            scheduled = ScheduledCheck(
                check_time=check_time,
                task=task,
                interval_label=interval_label,
            )
            heapq.heappush(self._queue, scheduled)

        logger.info(
            "Scheduled %d interval checks for task %s",
            len(task.intervals_remaining),
            task.task_id,
        )

    async def start(self) -> None:
        """Start the scheduler processing loop."""
        if self._running:
            logger.warning("Collection scheduler already running")
            return

        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("Collection scheduler started")

    async def stop(self) -> None:
        """Stop the scheduler gracefully."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("Collection scheduler stopped")

    async def process_next(self) -> bool:
        """Process the next scheduled check if its time has arrived.

        Returns:
            True if a check was processed, False if queue is empty or
            the next check is not yet due.
        """
        if not self._queue:
            return False

        now = datetime.now(UTC).timestamp()
        next_check = self._queue[0]

        if next_check.check_time > now:
            return False

        # Pop the check from the queue
        scheduled = heapq.heappop(self._queue)

        # Rate limit before making the API call
        await self._rate_limiter.acquire()

        # Perform the collection
        await self._collector.collect_at_interval(
            scheduled.task, scheduled.interval_label
        )

        # Remove interval from the task
        task = scheduled.task
        if scheduled.interval_label in task.intervals_remaining:
            task.intervals_remaining.remove(scheduled.interval_label)

        # Check if task is complete (no more intervals)
        if not task.intervals_remaining:
            await self._complete_task(task)

        return True

    async def _complete_task(self, task: CollectionTask) -> None:
        """Handle task completion.

        Args:
            task: The completed collection task.
        """
        task.status = CollectionStatus.COMPLETED
        result = self._collector.finalize_collection(task.task_id)
        self._pending_tasks.pop(task.task_id, None)

        if result and self._on_complete_callback:
            try:
                if asyncio.iscoroutinefunction(self._on_complete_callback):
                    await self._on_complete_callback(result)
                else:
                    self._on_complete_callback(result)
            except Exception as e:
                logger.error("on_complete callback error: %s", e)

        logger.info("Task %s completed", task.task_id)

    async def _run_loop(self) -> None:
        """Internal loop that processes scheduled checks."""
        while self._running:
            try:
                processed = await self.process_next()
                if not processed:
                    # Sleep briefly before checking again
                    await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in collection scheduler loop: %s", str(e))
                await asyncio.sleep(1.0)
