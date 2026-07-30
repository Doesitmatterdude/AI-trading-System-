"""Search Engine for the Historical Research Engine.

Provides fast indexed queries across all historical research data.
Builds SQLAlchemy queries dynamically based on SearchQuery fields.

Supports filters:
- by_exchange: WHERE exchange == value
- by_event_type: WHERE event_type == value
- by_token: WHERE token_symbol == value
- by_date_range: WHERE event_date BETWEEN start AND end
- by_sector: join to features table WHERE sector == value
- by_market_condition: join to market snapshot WHERE btc_trend == value
- by_min_gain: for listings WHERE price_24h > threshold
- by_exchange_tier: join to features WHERE exchange_tier == value

Implements pagination with offset/limit.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.database.models import (
    HistoricalResearchEvent,
    HistoricalResearchEventFeature,
    HistoricalResearchListing,
    HistoricalResearchMarketSnapshot,
)
from hermes.database.session import get_session
from hermes.plugins.research_engine.models import (
    EventCategory,
    MarketContext,
    ResearchEvent,
    SearchQuery,
    SearchResult,
)

logger = logging.getLogger(__name__)


class SearchEngine:
    """Fast search engine for historical research events.

    Dynamically builds SQLAlchemy select() queries with .where()
    chaining based on SearchQuery dataclass fields. Supports
    pagination via offset/limit.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        """Initialize the search engine.

        Args:
            session_factory: Optional async session factory.
        """
        self._session_factory = session_factory

    async def search(self, query: SearchQuery) -> SearchResult:
        """Search historical events based on query parameters.

        Dynamically builds a query with WHERE clauses based on
        which fields are populated in the SearchQuery.

        Args:
            query: SearchQuery dataclass with filter parameters.

        Returns:
            SearchResult with matching events and total count.
        """
        async with get_session(self._session_factory) as session:
            # Build the base query
            stmt = select(HistoricalResearchEvent)

            # Apply exchange filter via EXISTS subquery to avoid
            # duplicate rows when a token has multiple trading pairs
            if query.exchanges:
                stmt = stmt.where(
                    exists().where(
                        HistoricalResearchListing.token_symbol
                        == HistoricalResearchEvent.token_symbol,
                        HistoricalResearchListing.exchange.in_(query.exchanges),
                    )
                )

            # Apply event_type filter
            if query.event_types:
                type_values = [str(t) for t in query.event_types]
                stmt = stmt.where(
                    HistoricalResearchEvent.event_type.in_(type_values)
                )

            # Apply token_symbol filter
            if query.token_symbols:
                stmt = stmt.where(
                    HistoricalResearchEvent.token_symbol.in_(query.token_symbols)
                )

            # Apply date range filter
            if query.start_date is not None:
                stmt = stmt.where(
                    HistoricalResearchEvent.event_date >= query.start_date
                )
            if query.end_date is not None:
                stmt = stmt.where(
                    HistoricalResearchEvent.event_date <= query.end_date
                )

            # Apply minimum confidence filter
            if query.min_confidence > Decimal("0.0"):
                stmt = stmt.where(
                    HistoricalResearchEvent.confidence >= query.min_confidence
                )

            # Apply pagination
            stmt = stmt.offset(query.offset).limit(query.limit)

            # Order by event_date descending (newest first)
            stmt = stmt.order_by(
                HistoricalResearchEvent.event_date.desc().nullslast()
            )

            result = await session.execute(stmt)
            records = result.scalars().all()

            # Convert ORM records to ResearchEvent dataclass instances
            events: list[ResearchEvent] = []
            for record in records:
                event = ResearchEvent(
                    event_type=EventCategory(record.event_type),
                    token_symbol=record.token_symbol,
                    title=record.title,
                    description=record.description,
                    event_date=record.event_date,
                    source=record.source or "",
                    confidence=record.confidence or Decimal("0.0"),
                    raw_data=record.raw_data,
                )
                events.append(event)

            # Get total count for pagination using func.count()
            count_stmt = select(func.count()).select_from(
                HistoricalResearchEvent
            )
            if query.exchanges:
                count_stmt = count_stmt.where(
                    exists().where(
                        HistoricalResearchListing.token_symbol
                        == HistoricalResearchEvent.token_symbol,
                        HistoricalResearchListing.exchange.in_(query.exchanges),
                    )
                )
            if query.event_types:
                type_values = [str(t) for t in query.event_types]
                count_stmt = count_stmt.where(
                    HistoricalResearchEvent.event_type.in_(type_values)
                )
            if query.token_symbols:
                count_stmt = count_stmt.where(
                    HistoricalResearchEvent.token_symbol.in_(query.token_symbols)
                )
            if query.start_date is not None:
                count_stmt = count_stmt.where(
                    HistoricalResearchEvent.event_date >= query.start_date
                )
            if query.end_date is not None:
                count_stmt = count_stmt.where(
                    HistoricalResearchEvent.event_date <= query.end_date
                )
            if query.min_confidence > Decimal("0.0"):
                count_stmt = count_stmt.where(
                    HistoricalResearchEvent.confidence >= query.min_confidence
                )

            count_result = await session.execute(count_stmt)
            total_count = count_result.scalar_one()

        return SearchResult(
            events=events,
            total_count=total_count,
            query=query,
        )

    async def search_listings_by_exchange(
        self,
        exchange: str,
        limit: int = 50,
        offset: int = 0,
    ) -> SearchResult:
        """Search listings filtered by exchange.

        Args:
            exchange: Exchange name to filter by.
            limit: Maximum results to return.
            offset: Offset for pagination.

        Returns:
            SearchResult with matching listings.
        """
        async with get_session(self._session_factory) as session:
            stmt = (
                select(HistoricalResearchListing)
                .where(HistoricalResearchListing.exchange == exchange)
                .offset(offset)
                .limit(limit)
            )
            result = await session.execute(stmt)
            records = result.scalars().all()

            events: list[ResearchEvent] = []
            for record in records:
                event = ResearchEvent(
                    event_type=EventCategory.LISTING,
                    token_symbol=record.token_symbol,
                    title=f"{record.token_symbol} listed on {record.exchange}",
                    source=record.source or "",
                    confidence=record.confidence or Decimal("0.0"),
                    event_date=record.trading_start,
                )
                events.append(event)

            count_stmt = select(func.count()).select_from(
                HistoricalResearchListing
            ).where(
                HistoricalResearchListing.exchange == exchange
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar_one()

        return SearchResult(events=events, total_count=total)

    async def search_by_market_condition(
        self,
        btc_trend: str,
        limit: int = 50,
        offset: int = 0,
    ) -> SearchResult:
        """Search events during specific market conditions.

        Uses BTC trend from market snapshot data (bull/bear/neutral).

        Args:
            btc_trend: Market condition ("bullish", "bearish", "neutral").
            limit: Maximum results to return.
            offset: Offset for pagination.

        Returns:
            SearchResult with matching events.
        """
        async with get_session(self._session_factory) as session:
            # Join events to features to get btc_trend
            stmt = (
                select(HistoricalResearchEvent)
                .join(
                    HistoricalResearchEventFeature,
                    HistoricalResearchEventFeature.event_id
                    == HistoricalResearchEvent.id,
                )
                .where(HistoricalResearchEventFeature.btc_trend == btc_trend)
                .offset(offset)
                .limit(limit)
            )
            result = await session.execute(stmt)
            records = result.scalars().all()

            events: list[ResearchEvent] = []
            for record in records:
                event = ResearchEvent(
                    event_type=EventCategory(record.event_type),
                    token_symbol=record.token_symbol,
                    title=record.title,
                    description=record.description,
                    event_date=record.event_date,
                    source=record.source or "",
                    confidence=record.confidence or Decimal("0.0"),
                    raw_data=record.raw_data,
                )
                events.append(event)

            # Get total count
            count_stmt = (
                select(func.count()).select_from(HistoricalResearchEvent)
                .join(
                    HistoricalResearchEventFeature,
                    HistoricalResearchEventFeature.event_id
                    == HistoricalResearchEvent.id,
                )
                .where(HistoricalResearchEventFeature.btc_trend == btc_trend)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar_one()

        return SearchResult(events=events, total_count=total)

    async def search_listings_by_min_gain(
        self,
        min_gain_pct: float,
        limit: int = 50,
        offset: int = 0,
    ) -> SearchResult:
        """Search listings with minimum first-day gain percentage.

        Filters listings where price_24h change > threshold.

        Args:
            min_gain_pct: Minimum gain percentage (e.g., 30.0 for 30%).
            limit: Maximum results to return.
            offset: Offset for pagination.

        Returns:
            SearchResult with matching listings.
        """
        threshold = Decimal(str(min_gain_pct))

        async with get_session(self._session_factory) as session:
            stmt = (
                select(HistoricalResearchListing)
                .where(HistoricalResearchListing.price_24h >= threshold)
                .offset(offset)
                .limit(limit)
            )
            result = await session.execute(stmt)
            records = result.scalars().all()

            events: list[ResearchEvent] = []
            for record in records:
                event = ResearchEvent(
                    event_type=EventCategory.LISTING,
                    token_symbol=record.token_symbol,
                    title=f"{record.token_symbol} listed on {record.exchange}",
                    source=record.source or "",
                    confidence=record.confidence or Decimal("0.0"),
                    event_date=record.trading_start,
                    raw_data={"price_24h": str(record.price_24h)},
                )
                events.append(event)

            count_stmt = select(func.count()).select_from(
                HistoricalResearchListing
            ).where(
                HistoricalResearchListing.price_24h >= threshold
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar_one()

        return SearchResult(events=events, total_count=total)

    async def search_by_exchange_tier(
        self,
        tier: int,
        limit: int = 50,
        offset: int = 0,
    ) -> SearchResult:
        """Search events by exchange tier.

        Joins to features table to filter by exchange_tier.

        Args:
            tier: Exchange tier (1, 2, or 3).
            limit: Maximum results to return.
            offset: Offset for pagination.

        Returns:
            SearchResult with matching events.
        """
        async with get_session(self._session_factory) as session:
            stmt = (
                select(HistoricalResearchEvent)
                .join(
                    HistoricalResearchEventFeature,
                    HistoricalResearchEventFeature.event_id
                    == HistoricalResearchEvent.id,
                )
                .where(HistoricalResearchEventFeature.exchange_tier == tier)
                .offset(offset)
                .limit(limit)
            )
            result = await session.execute(stmt)
            records = result.scalars().all()

            events: list[ResearchEvent] = []
            for record in records:
                event = ResearchEvent(
                    event_type=EventCategory(record.event_type),
                    token_symbol=record.token_symbol,
                    title=record.title,
                    description=record.description,
                    event_date=record.event_date,
                    source=record.source or "",
                    confidence=record.confidence or Decimal("0.0"),
                    raw_data=record.raw_data,
                )
                events.append(event)

            count_stmt = (
                select(func.count()).select_from(HistoricalResearchEvent)
                .join(
                    HistoricalResearchEventFeature,
                    HistoricalResearchEventFeature.event_id
                    == HistoricalResearchEvent.id,
                )
                .where(HistoricalResearchEventFeature.exchange_tier == tier)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar_one()

        return SearchResult(events=events, total_count=total)
