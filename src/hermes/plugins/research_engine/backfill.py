"""Backfill Engine for the Historical Research Engine.

Provides a resumable historical backfill system that:
- Resumes automatically if interrupted
- Never duplicates records (composite key deduplication)
- Tracks progress with processed_records count and resumed_count

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import logging
import uuid as uuid_mod
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.database.models import HistoricalResearchBackfillStatus
from hermes.database.session import get_session
from hermes.plugins.research_engine.models import (
    BackfillTask,
    BackfillTaskStatus,
    EventCategory,
)

logger = logging.getLogger(__name__)


class BackfillEngine:
    """Resumable historical backfill engine.

    Manages backfill tasks that collect historical data from exchanges.
    Tasks can be paused, resumed, and track progress persistently.
    Uses composite key deduplication to prevent duplicate records.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        batch_size: int = 500,
    ) -> None:
        """Initialize the backfill engine.

        Args:
            session_factory: Optional async session factory.
            batch_size: Number of records to process per batch.
        """
        self._session_factory = session_factory
        self._batch_size = batch_size

    def create_task(
        self,
        task_name: str,
        exchange: str,
        event_type: str,
        start_date: datetime,
        end_date: datetime,
    ) -> BackfillTask:
        """Create a new backfill task.

        Args:
            task_name: Human-readable name for the task.
            exchange: Exchange to backfill from.
            event_type: Type of event to collect.
            start_date: Start of the backfill date range.
            end_date: End of the backfill date range.

        Returns:
            BackfillTask dataclass instance.
        """
        task = BackfillTask(
            task_name=task_name,
            exchange=exchange,
            event_type=EventCategory(event_type),
            start_date=start_date,
            end_date=end_date,
            status=BackfillTaskStatus.PENDING,
            last_processed_date=None,
            total_records=0,
            processed_records=0,
            error_message=None,
            resumed_count=0,
            created_at=datetime.now(UTC),
        )
        return task

    async def persist_task(self, task: BackfillTask) -> str:
        """Persist a backfill task to the database.

        Args:
            task: BackfillTask to persist.

        Returns:
            UUID string of the persisted task.
        """
        task_id = str(uuid_mod.uuid4())

        async with get_session(self._session_factory) as session:
            record = HistoricalResearchBackfillStatus(
                id=uuid_mod.UUID(task_id),
                task_name=task.task_name,
                exchange=task.exchange,
                event_type=str(task.event_type),
                start_date=task.start_date,
                end_date=task.end_date,
                last_processed_date=task.last_processed_date,
                total_records=task.total_records,
                processed_records=task.processed_records,
                status=str(task.status),
                error_message=task.error_message,
                resumed_count=task.resumed_count,
                source="backfill_engine",
                validation_status="validated",
            )
            session.add(record)

        logger.info("Persisted backfill task: %s (%s)", task.task_name, task_id)
        return task_id

    async def resume_task(self, task_id: str) -> BackfillTask | None:
        """Resume a backfill task from its last checkpoint.

        Reads the HistoricalResearchBackfillStatus table to find
        the last_processed_date and continues from there.
        Increments resumed_count.

        Args:
            task_id: UUID string of the task to resume.

        Returns:
            BackfillTask if found, None otherwise.
        """
        async with get_session(self._session_factory) as session:
            result = await session.execute(
                select(HistoricalResearchBackfillStatus).where(
                    HistoricalResearchBackfillStatus.id == uuid_mod.UUID(task_id)
                )
            )
            record = result.scalar_one_or_none()

            if record is None:
                logger.warning("Backfill task not found: %s", task_id)
                return None

            # Increment resumed count
            record.resumed_count = record.resumed_count + 1
            record.status = "running"

            task = BackfillTask(
                task_name=record.task_name,
                exchange=record.exchange or "",
                event_type=(
                    EventCategory(record.event_type) if record.event_type else EventCategory.LISTING
                ),
                start_date=record.start_date or datetime.now(UTC),
                end_date=record.end_date or datetime.now(UTC),
                status=BackfillTaskStatus.RUNNING,
                last_processed_date=record.last_processed_date,
                total_records=record.total_records,
                processed_records=record.processed_records,
                error_message=record.error_message,
                resumed_count=record.resumed_count,
                created_at=record.created_at,
            )

        logger.info(
            "Resumed backfill task: %s (resumed_count=%d, last_processed=%s)",
            task_id,
            task.resumed_count,
            task.last_processed_date,
        )
        return task

    async def run_task(
        self,
        task: BackfillTask,
        collector_fn: Callable[..., AsyncGenerator[list[Any], None]],
    ) -> AsyncGenerator[list[Any], None]:
        """Run a backfill task, yielding batches of records.

        Processes data in batch_size chunks starting from
        last_processed_date (for resumed tasks) or start_date.

        Args:
            task: BackfillTask to run.
            collector_fn: Async generator function that yields batches.

        Yields:
            Lists of records (batch_size at a time).
        """
        start_from = task.last_processed_date or task.start_date

        async for batch in collector_fn(
            exchange=task.exchange,
            start_date=start_from,
            end_date=task.end_date,
        ):
            # Process in batch_size chunks
            for i in range(0, len(batch), self._batch_size):
                chunk = batch[i : i + self._batch_size]
                yield chunk

    def generate_dedup_key(
        self,
        exchange: str,
        token_symbol: str,
        event_date: str,
        event_type: str,
    ) -> str:
        """Generate a composite deduplication key.

        Args:
            exchange: Exchange name.
            token_symbol: Token symbol.
            event_date: ISO date string.
            event_type: Event type string.

        Returns:
            Composite dedup key string.
        """
        return f"{exchange}:{token_symbol}:{event_date}:{event_type}"

    def check_duplicate(
        self,
        dedup_key: str,
        existing_keys: set[str],
    ) -> bool:
        """Check if a record is a duplicate using composite key.

        Args:
            dedup_key: Dedup key to check.
            existing_keys: Set of existing dedup keys.

        Returns:
            True if duplicate, False otherwise.
        """
        return dedup_key in existing_keys

    async def update_progress(
        self,
        task_id: str,
        last_processed: datetime,
        processed_count: int,
    ) -> None:
        """Update progress of a backfill task.

        Args:
            task_id: UUID string of the task.
            last_processed: Last processed date.
            processed_count: Total number of records processed so far.
        """
        async with get_session(self._session_factory) as session:
            result = await session.execute(
                select(HistoricalResearchBackfillStatus).where(
                    HistoricalResearchBackfillStatus.id == uuid_mod.UUID(task_id)
                )
            )
            record = result.scalar_one_or_none()

            if record is not None:
                record.last_processed_date = last_processed
                record.processed_records = processed_count

        logger.debug(
            "Updated backfill progress: %s (processed=%d, last=%s)",
            task_id,
            processed_count,
            last_processed,
        )

    async def mark_complete(self, task_id: str) -> None:
        """Mark a backfill task as completed.

        Args:
            task_id: UUID string of the task.
        """
        async with get_session(self._session_factory) as session:
            result = await session.execute(
                select(HistoricalResearchBackfillStatus).where(
                    HistoricalResearchBackfillStatus.id == uuid_mod.UUID(task_id)
                )
            )
            record = result.scalar_one_or_none()

            if record is not None:
                record.status = "completed"

        logger.info("Backfill task completed: %s", task_id)

    async def mark_failed(self, task_id: str, error: str) -> None:
        """Mark a backfill task as failed.

        Args:
            task_id: UUID string of the task.
            error: Error message describing the failure.
        """
        async with get_session(self._session_factory) as session:
            result = await session.execute(
                select(HistoricalResearchBackfillStatus).where(
                    HistoricalResearchBackfillStatus.id == uuid_mod.UUID(task_id)
                )
            )
            record = result.scalar_one_or_none()

            if record is not None:
                record.status = "failed"
                record.error_message = error

        logger.error("Backfill task failed: %s - %s", task_id, error)
