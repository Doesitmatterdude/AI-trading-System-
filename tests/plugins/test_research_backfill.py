"""Unit tests for the Backfill Engine.

Tests cover:
- Task creation
- Resume from last checkpoint
- Deduplication on re-run
- Batch processing
- Mark complete / mark failed
- Resumed count increment

All tests use run_async() + mock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class TestBackfillEngine:
    """Test the BackfillEngine class."""

    def test_create_task(self) -> None:
        """Test that create_task returns a properly populated BackfillTask."""
        from hermes.plugins.research_engine.backfill import BackfillEngine
        from hermes.plugins.research_engine.models import (
            BackfillTaskStatus,
            EventCategory,
        )

        engine = BackfillEngine(session_factory=None, batch_size=500)

        start = datetime(2024, 1, 1, tzinfo=UTC)
        end = datetime(2024, 6, 30, tzinfo=UTC)

        task = engine.create_task(
            task_name="Binance Listings Backfill",
            exchange="binance",
            event_type="listing",
            start_date=start,
            end_date=end,
        )

        assert task.task_name == "Binance Listings Backfill"
        assert task.exchange == "binance"
        assert task.event_type == EventCategory.LISTING
        assert task.start_date == start
        assert task.end_date == end
        assert task.status == BackfillTaskStatus.PENDING
        assert task.last_processed_date is None
        assert task.total_records == 0
        assert task.processed_records == 0
        assert task.error_message is None
        assert task.resumed_count == 0

    def test_resume_from_checkpoint(self) -> None:
        """Test that resume_task reads last_processed_date from DB and increments resumed_count."""

        async def _test() -> None:
            from hermes.plugins.research_engine.backfill import BackfillEngine

            engine = BackfillEngine(session_factory=None, batch_size=500)

            task_id = str(uuid.uuid4())
            last_date = datetime(2024, 3, 15, tzinfo=UTC)

            mock_record = MagicMock()
            mock_record.task_name = "Test Backfill"
            mock_record.exchange = "binance"
            mock_record.event_type = "listing"
            mock_record.start_date = datetime(2024, 1, 1, tzinfo=UTC)
            mock_record.end_date = datetime(2024, 6, 30, tzinfo=UTC)
            mock_record.last_processed_date = last_date
            mock_record.total_records = 1000
            mock_record.processed_records = 500
            mock_record.status = "paused"
            mock_record.error_message = None
            mock_record.resumed_count = 2
            mock_record.created_at = datetime(2024, 1, 1, tzinfo=UTC)

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_record)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.backfill.get_session",
                return_value=mock_session_ctx,
            ):
                task = await engine.resume_task(task_id)

            assert task is not None
            assert task.last_processed_date == last_date
            assert task.resumed_count == 3  # incremented from 2 to 3
            assert task.exchange == "binance"
            assert task.processed_records == 500

        run_async(_test())

    def test_deduplication_on_rerun(self) -> None:
        """Test that duplicate records are detected via composite key."""
        from hermes.plugins.research_engine.backfill import BackfillEngine

        engine = BackfillEngine(session_factory=None, batch_size=500)

        existing_keys = {
            "binance:BTC:2024-01-15:listing",
            "binance:ETH:2024-01-14:listing",
        }

        # Check duplicate
        key = engine.generate_dedup_key("binance", "BTC", "2024-01-15", "listing")
        assert engine.check_duplicate(key, existing_keys) is True

        # Check non-duplicate
        key2 = engine.generate_dedup_key("binance", "SOL", "2024-01-15", "listing")
        assert engine.check_duplicate(key2, existing_keys) is False

    def test_batch_processing(self) -> None:
        """Test that run_task processes data in batch_size chunks."""

        async def _test() -> None:
            from hermes.plugins.research_engine.backfill import BackfillEngine
            from hermes.plugins.research_engine.models import (
                BackfillTask,
                BackfillTaskStatus,
                EventCategory,
            )

            engine = BackfillEngine(session_factory=None, batch_size=3)

            task = BackfillTask(
                task_name="Test Batch",
                exchange="binance",
                event_type=EventCategory.LISTING,
                start_date=datetime(2024, 1, 1, tzinfo=UTC),
                end_date=datetime(2024, 1, 31, tzinfo=UTC),
                status=BackfillTaskStatus.RUNNING,
            )

            # Collector function that yields one large batch
            async def mock_collector(**kwargs):
                yield [1, 2, 3, 4, 5, 6, 7, 8]

            batches_received = []
            async for batch in engine.run_task(task, mock_collector):
                batches_received.append(batch)

            # With batch_size=3, should get chunks: [1,2,3], [4,5,6], [7,8]
            assert len(batches_received) == 3
            assert batches_received[0] == [1, 2, 3]
            assert batches_received[1] == [4, 5, 6]
            assert batches_received[2] == [7, 8]

        run_async(_test())

    def test_mark_complete(self) -> None:
        """Test that mark_complete sets status to completed."""

        async def _test() -> None:
            from hermes.plugins.research_engine.backfill import BackfillEngine

            engine = BackfillEngine(session_factory=None, batch_size=500)
            task_id = str(uuid.uuid4())

            mock_record = MagicMock()
            mock_record.status = "running"

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_record)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.backfill.get_session",
                return_value=mock_session_ctx,
            ):
                await engine.mark_complete(task_id)

            assert mock_record.status == "completed"

        run_async(_test())

    def test_mark_failed(self) -> None:
        """Test that mark_failed sets status and error_message."""

        async def _test() -> None:
            from hermes.plugins.research_engine.backfill import BackfillEngine

            engine = BackfillEngine(session_factory=None, batch_size=500)
            task_id = str(uuid.uuid4())

            mock_record = MagicMock()
            mock_record.status = "running"
            mock_record.error_message = None

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_record)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.backfill.get_session",
                return_value=mock_session_ctx,
            ):
                await engine.mark_failed(task_id, "Connection timeout")

            assert mock_record.status == "failed"
            assert mock_record.error_message == "Connection timeout"

        run_async(_test())

    def test_resumed_count_increment(self) -> None:
        """Test that resumed_count is incremented on each resume."""

        async def _test() -> None:
            from hermes.plugins.research_engine.backfill import BackfillEngine

            engine = BackfillEngine(session_factory=None, batch_size=500)
            task_id = str(uuid.uuid4())

            mock_record = MagicMock()
            mock_record.task_name = "Test Backfill"
            mock_record.exchange = "okx"
            mock_record.event_type = "listing"
            mock_record.start_date = datetime(2024, 1, 1, tzinfo=UTC)
            mock_record.end_date = datetime(2024, 6, 30, tzinfo=UTC)
            mock_record.last_processed_date = datetime(2024, 2, 1, tzinfo=UTC)
            mock_record.total_records = 100
            mock_record.processed_records = 50
            mock_record.status = "paused"
            mock_record.error_message = None
            mock_record.resumed_count = 0
            mock_record.created_at = datetime(2024, 1, 1, tzinfo=UTC)

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_record)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.backfill.get_session",
                return_value=mock_session_ctx,
            ):
                task = await engine.resume_task(task_id)

            assert task is not None
            # resumed_count goes from 0 to 1
            assert task.resumed_count == 1
            # Verify the record was updated
            assert mock_record.resumed_count == 1

        run_async(_test())
