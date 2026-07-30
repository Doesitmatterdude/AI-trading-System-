"""Research Persistence Layer for the Historical Research Engine.

Converts research engine dataclass models to their corresponding
PostgreSQL ORM models. Uses async SQLAlchemy sessions via get_session().

Follows the same pattern as src/hermes/plugins/event_persistence/pipeline.py.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import logging
import uuid as uuid_mod
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.database.models import (
    HistoricalResearchEvent,
    HistoricalResearchListing,
    HistoricalResearchMarketSnapshot,
)
from hermes.database.session import get_session
from hermes.plugins.research_engine.models import (
    MarketContext,
    ResearchEvent,
    ValidationResult,
)

logger = logging.getLogger(__name__)


class ResearchPersistence:
    """Persistence layer for research engine data.

    Handles the full lifecycle of persisting research events,
    listings, and market snapshots to the database. Supports
    idempotent writes via deduplication keys and handles
    IntegrityError for concurrent inserts gracefully.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        """Initialize the persistence layer.

        Args:
            session_factory: Optional async session factory. If None,
                uses the default from get_session().
        """
        self._session_factory = session_factory

    async def persist_event(
        self,
        event: ResearchEvent,
        market_context: MarketContext | None = None,
    ) -> str:
        """Persist a research event to the database.

        Creates an HistoricalResearchEvent ORM record. If a market
        context is provided, persists it as well.

        Idempotent: handles IntegrityError by querying for the existing
        record and returning its actual ID.

        Args:
            event: ResearchEvent dataclass to persist.
            market_context: Optional market context snapshot.

        Returns:
            UUID string of the persisted (or existing) record.
        """
        record_id = str(uuid_mod.uuid4())

        try:
            async with get_session(self._session_factory) as session:
                record = HistoricalResearchEvent(
                    id=uuid_mod.UUID(record_id),
                    event_type=str(event.event_type),
                    token_symbol=event.token_symbol,
                    title=event.title,
                    description=event.description,
                    event_date=event.event_date,
                    raw_data=event.raw_data,
                    source=event.source,
                    confidence=event.confidence,
                    validation_status="pending",
                    version=1,
                )
                session.add(record)

                try:
                    await session.flush()
                except IntegrityError:
                    await session.rollback()
                    # Query for the existing record to return its actual ID
                    existing = await session.execute(
                        select(HistoricalResearchEvent).where(
                            HistoricalResearchEvent.token_symbol
                            == event.token_symbol,
                            HistoricalResearchEvent.event_type
                            == str(event.event_type),
                            HistoricalResearchEvent.title == event.title,
                        ).limit(1)
                    )
                    existing_record = existing.scalar_one_or_none()
                    if existing_record is not None:
                        logger.warning(
                            "Duplicate event skipped: %s %s (existing ID: %s)",
                            event.event_type,
                            event.token_symbol,
                            str(existing_record.id),
                        )
                        return str(existing_record.id)

                    logger.warning(
                        "Duplicate event skipped: %s %s",
                        event.event_type,
                        event.token_symbol,
                    )
                    return record_id

                if market_context is not None:
                    await self._persist_market_context(
                        session, market_context
                    )

            logger.info(
                "Persisted research event: %s (%s)",
                event.title,
                record_id,
            )
        except IntegrityError:
            logger.warning(
                "Duplicate event skipped (outer): %s %s",
                event.event_type,
                event.token_symbol,
            )
        except Exception as e:
            logger.error(
                "Failed to persist event %s: %s",
                event.title,
                str(e),
            )
            raise

        return record_id

    async def persist_listing(
        self, listing_data: dict[str, Any]
    ) -> str:
        """Persist a listing record to the database.

        Args:
            listing_data: Dictionary with listing fields.

        Returns:
            UUID string of the persisted record.
        """
        record_id = str(uuid_mod.uuid4())

        try:
            async with get_session(self._session_factory) as session:
                record = HistoricalResearchListing(
                    id=uuid_mod.UUID(record_id),
                    exchange=listing_data.get("exchange", ""),
                    trading_pair=listing_data.get("trading_pair", ""),
                    token_symbol=listing_data.get("token_symbol", ""),
                    announcement_time=listing_data.get("announcement_time"),
                    trading_start=listing_data.get("trading_start"),
                    market_cap=listing_data.get("market_cap"),
                    source=listing_data.get("source"),
                    confidence=listing_data.get(
                        "confidence", Decimal("0.5")
                    ),
                    validation_status="pending",
                )
                session.add(record)

                try:
                    await session.flush()
                except IntegrityError:
                    await session.rollback()
                    logger.warning(
                        "Duplicate listing skipped: %s on %s",
                        listing_data.get("trading_pair"),
                        listing_data.get("exchange"),
                    )
                    return record_id

            logger.info("Persisted research listing: %s", record_id)
        except Exception as e:
            logger.error(
                "Failed to persist listing: %s", str(e)
            )
            raise

        return record_id

    async def persist_market_snapshot(
        self, snapshot: MarketContext
    ) -> str:
        """Persist a market snapshot to the database.

        Args:
            snapshot: MarketContext dataclass to persist.

        Returns:
            UUID string of the persisted record.
        """
        record_id = str(uuid_mod.uuid4())

        try:
            async with get_session(self._session_factory) as session:
                record = HistoricalResearchMarketSnapshot(
                    id=uuid_mod.UUID(record_id),
                    snapshot_time=snapshot.snapshot_time,
                    btc_price=snapshot.btc_price,
                    eth_price=snapshot.eth_price,
                    total_market_cap=snapshot.total_market_cap,
                    btc_dominance=snapshot.btc_dominance,
                    fear_greed_index=snapshot.fear_greed_index,
                    funding_rates=snapshot.funding_rates,
                    open_interest=snapshot.open_interest,
                    stablecoin_market_cap=snapshot.stablecoin_market_cap,
                    average_funding=snapshot.average_funding,
                    volatility=snapshot.volatility,
                    total_volume=snapshot.total_volume,
                    btc_trend=snapshot.btc_trend,
                    eth_trend=snapshot.eth_trend,
                    altcoin_trend=snapshot.altcoin_trend,
                    source="market_snapshot_collector",
                    confidence=Decimal("0.9500"),
                    validation_status="validated",
                )
                session.add(record)

            logger.info("Persisted market snapshot: %s", record_id)
        except Exception as e:
            logger.error(
                "Failed to persist market snapshot: %s", str(e)
            )
            raise

        return record_id

    async def update_validation_status(
        self,
        event_id: str,
        validation_result: ValidationResult,
    ) -> None:
        """Update the validation status of an event.

        Args:
            event_id: UUID string of the event to update.
            validation_result: ValidationResult with new status.
        """
        try:
            async with get_session(self._session_factory) as session:
                result = await session.execute(
                    select(HistoricalResearchEvent).where(
                        HistoricalResearchEvent.id
                        == uuid_mod.UUID(event_id)
                    )
                )
                record = result.scalar_one_or_none()

                if record is not None:
                    status = (
                        "validated"
                        if validation_result.is_valid
                        else "rejected"
                    )
                    record.validation_status = status
                    record.confidence = validation_result.confidence
                else:
                    logger.warning(
                        "Event not found for validation update: %s",
                        event_id,
                    )
        except Exception as e:
            logger.error(
                "Failed to update validation for %s: %s",
                event_id,
                str(e),
            )
            raise

    async def get_or_create_event(
        self, dedup_key: str
    ) -> tuple[str, bool]:
        """Get an existing event by dedup key or create a placeholder.

        Uses the title field as the dedup key for lookup.

        Args:
            dedup_key: Deduplication key (used as title for lookup).

        Returns:
            Tuple of (UUID string, was_created bool).
        """
        try:
            async with get_session(self._session_factory) as session:
                result = await session.execute(
                    select(HistoricalResearchEvent).where(
                        HistoricalResearchEvent.title == dedup_key
                    ).limit(1)
                )
                existing = result.scalar_one_or_none()

                if existing is not None:
                    return str(existing.id), False

                # Create new placeholder event
                new_id = uuid_mod.uuid4()
                record = HistoricalResearchEvent(
                    id=new_id,
                    event_type="listing",
                    token_symbol="UNKNOWN",
                    title=dedup_key,
                    source="dedup_placeholder",
                    validation_status="pending",
                    version=1,
                )
                session.add(record)

                try:
                    await session.flush()
                except IntegrityError:
                    await session.rollback()
                    # Re-query in case of race condition
                    result = await session.execute(
                        select(HistoricalResearchEvent).where(
                            HistoricalResearchEvent.title == dedup_key
                        ).limit(1)
                    )
                    existing = result.scalar_one_or_none()
                    if existing is not None:
                        return str(existing.id), False
                    raise

                return str(new_id), True
        except Exception as e:
            logger.error(
                "Failed get_or_create_event for key '%s': %s",
                dedup_key,
                str(e),
            )
            raise

    async def _persist_market_context(
        self,
        session: AsyncSession,
        snapshot: MarketContext,
    ) -> None:
        """Persist market context within an existing session.

        Args:
            session: Active async session.
            snapshot: MarketContext dataclass.
        """
        record = HistoricalResearchMarketSnapshot(
            snapshot_time=snapshot.snapshot_time,
            btc_price=snapshot.btc_price,
            eth_price=snapshot.eth_price,
            total_market_cap=snapshot.total_market_cap,
            btc_dominance=snapshot.btc_dominance,
            fear_greed_index=snapshot.fear_greed_index,
            funding_rates=snapshot.funding_rates,
            open_interest=snapshot.open_interest,
            stablecoin_market_cap=snapshot.stablecoin_market_cap,
            average_funding=snapshot.average_funding,
            volatility=snapshot.volatility,
            total_volume=snapshot.total_volume,
            btc_trend=snapshot.btc_trend,
            eth_trend=snapshot.eth_trend,
            altcoin_trend=snapshot.altcoin_trend,
            source="market_snapshot_collector",
            confidence=Decimal("0.9500"),
            validation_status="validated",
        )
        session.add(record)
