"""Historical Research Engine plugin for Hermes.

This plugin provides the core research engine capabilities for collecting,
validating, indexing, and enriching historical crypto market events. The
resulting dataset powers AI reasoning, backtesting, probability scoring,
risk analysis, and event similarity search.

No LLM calls are used in this engine. Everything is deterministic Python.

Pipeline: event -> validate -> quality check -> persist -> snapshot -> features

Supported exchanges: Binance, Bitget, KuCoin, Bybit, OKX, Gate.io,
MEXC, Bithumb, Upbit, Coinbase, Kraken
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.core.plugin import HermesPlugin
from hermes.plugins.research_engine.backfill import BackfillEngine
from hermes.plugins.research_engine.features import FeatureEngineer
from hermes.plugins.research_engine.market_snapshot import MarketSnapshotCollector
from hermes.plugins.research_engine.models import (
    BackfillTask,
    ResearchEvent,
    SearchQuery,
    SearchResult,
)
from hermes.plugins.research_engine.persistence import ResearchPersistence
from hermes.plugins.research_engine.quality import QualityChecker
from hermes.plugins.research_engine.search import SearchEngine
from hermes.plugins.research_engine.validation import DataValidator

__all__ = [
    "ResearchEnginePlugin",
]

logger = logging.getLogger(__name__)


class ResearchEnginePlugin(HermesPlugin):
    """Historical Research Engine plugin.

    Orchestrates all research engine components:
    - MarketSnapshotCollector: captures market context
    - DataValidator: multi-source validation
    - QualityChecker: data quality checks
    - BackfillEngine: resumable historical backfill
    - FeatureEngineer: deterministic feature computation
    - SearchEngine: fast indexed queries
    - ResearchPersistence: database persistence layer

    Public API:
    - submit_event(event) -> str (UUID)
    - search(query) -> SearchResult
    - start_backfill(params) -> str (task_id)
    - get_backfill_status(task_id) -> BackfillTask | None
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        snapshot_interval: int = 300,
        backfill_batch_size: int = 500,
    ) -> None:
        """Initialize the Research Engine plugin.

        Args:
            session_factory: Optional async session factory.
            snapshot_interval: Seconds between market snapshots.
            backfill_batch_size: Records per batch in backfill.
        """
        self._session_factory = session_factory
        self._snapshot_interval = snapshot_interval
        self._backfill_batch_size = backfill_batch_size

        # Components (initialized in initialize())
        self._snapshot_collector: MarketSnapshotCollector | None = None
        self._validator: DataValidator | None = None
        self._quality_checker: QualityChecker | None = None
        self._backfill_engine: BackfillEngine | None = None
        self._feature_engineer: FeatureEngineer | None = None
        self._search_engine: SearchEngine | None = None
        self._persistence: ResearchPersistence | None = None

        # State
        self._initialized = False
        self._running = False
        self._snapshot_task: asyncio.Task[Any] | None = None

    @property
    def name(self) -> str:
        """Human-readable name of the plugin."""
        return "Research Engine"

    @property
    def version(self) -> str:
        """Semantic version of the plugin."""
        return "0.1.0"

    async def initialize(self) -> None:
        """Initialize all research engine components.

        Creates instances of all sub-components. Called once
        during application startup before start().
        """
        self._snapshot_collector = MarketSnapshotCollector()
        self._validator = DataValidator()
        self._quality_checker = QualityChecker()
        self._backfill_engine = BackfillEngine(
            session_factory=self._session_factory,
            batch_size=self._backfill_batch_size,
        )
        self._feature_engineer = FeatureEngineer()
        self._search_engine = SearchEngine(
            session_factory=self._session_factory,
        )
        self._persistence = ResearchPersistence(
            session_factory=self._session_factory,
        )

        self._initialized = True
        logger.info("Research Engine initialized")

    async def start(self) -> None:
        """Start the plugin's scheduled tasks.

        Begins scheduled market snapshot collection via
        asyncio.create_task with a periodic loop.
        """
        if not self._initialized:
            await self.initialize()

        self._running = True
        self._snapshot_task = asyncio.create_task(
            self._snapshot_loop()
        )
        logger.info("Research Engine started")

    async def stop(self) -> None:
        """Stop the plugin and cancel scheduled tasks.

        Cancels the snapshot collection task and cleans up.
        """
        self._running = False

        if self._snapshot_task is not None:
            self._snapshot_task.cancel()
            try:
                await self._snapshot_task
            except asyncio.CancelledError:
                pass
            self._snapshot_task = None

        logger.info("Research Engine stopped")

    async def health_check(self) -> bool:
        """Check if the plugin is healthy.

        Returns:
            True if initialized and running, False otherwise.
        """
        return self._initialized and self._running

    async def submit_event(self, event: ResearchEvent) -> str:
        """Submit an event through the full research pipeline.

        Pipeline: validate -> quality check -> persist -> snapshot -> features

        Args:
            event: ResearchEvent to process.

        Returns:
            UUID string of the persisted event.
        """
        if not self._initialized:
            await self.initialize()

        if self._validator is None:
            raise RuntimeError("Validator not initialized. Call initialize() first.")
        if self._quality_checker is None:
            raise RuntimeError("QualityChecker not initialized. Call initialize() first.")
        if self._persistence is None:
            raise RuntimeError("Persistence not initialized. Call initialize() first.")
        if self._snapshot_collector is None:
            raise RuntimeError("SnapshotCollector not initialized. Call initialize() first.")
        if self._feature_engineer is None:
            raise RuntimeError("FeatureEngineer not initialized. Call initialize() first.")

        # Step 1: Validate
        validation_result = self._validator.validate_event(
            event, existing_sources=[]
        )

        # Step 2: Quality checks
        dedup_key = f"{event.token_symbol}:{event.event_type}:{event.event_date}"

        # Check for invalid symbol
        if self._quality_checker.check_invalid_symbol(event.token_symbol):
            logger.warning(
                "Event rejected by quality check (invalid symbol): %s",
                event.token_symbol,
            )
            # Still persist but with lower confidence
            event = ResearchEvent(
                event_type=event.event_type,
                token_symbol=event.token_symbol,
                title=event.title,
                description=event.description,
                event_date=event.event_date,
                source=event.source,
                confidence=Decimal("0.1"),
                raw_data=event.raw_data,
            )

        # Check for corrupted record
        record_dict = {
            "title": event.title,
            "token_symbol": event.token_symbol,
            "event_date": event.event_date,
        }
        corrupted_fields = self._quality_checker.check_corrupted_record(
            record_dict
        )
        if corrupted_fields:
            logger.warning(
                "Event has corrupted fields %s: %s",
                corrupted_fields,
                event.title,
            )

        # Step 3: Persist
        event_id = await self._persistence.persist_event(event)

        # Step 4: Update validation status
        await self._persistence.update_validation_status(
            event_id, validation_result
        )

        # Step 5: Compute and persist features
        features = self._feature_engineer.compute_features(event)
        features = FeatureVector_with_id(features, event_id)
        await self._feature_engineer.persist_features(
            event_id, features, self._session_factory
        )

        logger.info("Event submitted and processed: %s", event_id)
        return event_id

    async def search(self, query: SearchQuery) -> SearchResult:
        """Search historical events.

        Args:
            query: SearchQuery with filter parameters.

        Returns:
            SearchResult with matching events.
        """
        if not self._initialized:
            await self.initialize()

        if self._search_engine is None:
            raise RuntimeError("SearchEngine not initialized. Call initialize() first.")
        return await self._search_engine.search(query)

    async def start_backfill(
        self,
        task_name: str,
        exchange: str,
        event_type: str,
        start_date: datetime,
        end_date: datetime,
    ) -> str:
        """Start a new backfill task.

        Args:
            task_name: Human-readable name for the task.
            exchange: Exchange to backfill from.
            event_type: Type of event to collect.
            start_date: Start of the backfill range.
            end_date: End of the backfill range.

        Returns:
            UUID string of the created task.
        """
        if not self._initialized:
            await self.initialize()

        if self._backfill_engine is None:
            raise RuntimeError("BackfillEngine not initialized. Call initialize() first.")

        task = self._backfill_engine.create_task(
            task_name=task_name,
            exchange=exchange,
            event_type=event_type,
            start_date=start_date,
            end_date=end_date,
        )

        task_id = await self._backfill_engine.persist_task(task)
        logger.info("Backfill task started: %s (%s)", task_name, task_id)
        return task_id

    async def get_backfill_status(
        self, task_id: str
    ) -> BackfillTask | None:
        """Get the status of a backfill task.

        Args:
            task_id: UUID string of the task.

        Returns:
            BackfillTask if found, None otherwise.
        """
        if not self._initialized:
            await self.initialize()

        if self._backfill_engine is None:
            raise RuntimeError("BackfillEngine not initialized. Call initialize() first.")
        return await self._backfill_engine.resume_task(task_id)

    async def _snapshot_loop(self) -> None:
        """Periodic loop for capturing market snapshots.

        Runs every snapshot_interval seconds while the plugin is running.
        """
        if self._snapshot_collector is None:
            raise RuntimeError("SnapshotCollector not initialized. Call initialize() first.")

        while self._running:
            try:
                snapshot = await self._snapshot_collector.capture_snapshot()
                await self._snapshot_collector.persist_snapshot(
                    snapshot, self._session_factory
                )
                logger.debug("Market snapshot captured")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error("Snapshot capture failed: %s", str(e))

            await asyncio.sleep(self._snapshot_interval)


def FeatureVector_with_id(features: Any, event_id: str) -> Any:
    """Set event_id on a FeatureVector instance.

    Args:
        features: FeatureVector dataclass instance.
        event_id: UUID string to set.

    Returns:
        The same FeatureVector with event_id set.
    """
    from dataclasses import replace

    return replace(features, event_id=event_id)
