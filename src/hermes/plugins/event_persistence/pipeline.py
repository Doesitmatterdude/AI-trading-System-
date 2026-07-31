"""Event persistence pipeline.

Converts Stage 1 detector dataclass models (DetectedListing,
DetectedDelisting, TradingPairChange) to their corresponding
PostgreSQL ORM models (Token, ExchangeListing, Event).

Uses async SQLAlchemy sessions via get_session().

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.database.models import Event, ExchangeListing, Token
from hermes.database.session import get_session
from hermes.plugins.exchange_monitor.models import (
    DetectedDelisting,
    DetectedListing,
    TradingPairChange,
)

logger = logging.getLogger(__name__)

#: Default window in which an identical event is treated as a duplicate.
#: See :class:`EventPipeline` for why duplicate suppression is time-windowed.
DEFAULT_DEDUP_WINDOW_SECONDS = 86_400


class EventPipeline:
    """Pipeline that converts detector dataclasses to ORM records.

    Handles the full lifecycle:
    - DetectedListing -> Token + ExchangeListing + Event
    - DetectedDelisting -> Event (marks ExchangeListing inactive)
    - TradingPairChange -> Event

    All operations are transactional per event.

    **Duplicate suppression.** The ``events`` table carries no unique
    constraint and deliberately still does not (see TECH_DEBT.md TD-20 for the
    decision record). An event's identity is
    ``(event_type, source, title, description)``; its ``event_date`` is the
    wall-clock moment of *detection*, so it differs every time the same
    real-world event is re-detected. A database unique constraint would
    therefore have to either include ``event_date``, in which case it never
    matches a duplicate, or exclude it, in which case it permanently forbids
    legitimate recurrence such as delist -> relist -> delist. "Duplicate" is
    inherently time-windowed and is enforced here instead: before inserting,
    the pipeline probes for an identical event already recorded within
    ``dedup_window_seconds``, and skips the insert if it finds one.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        dedup_window_seconds: int = DEFAULT_DEDUP_WINDOW_SECONDS,
    ) -> None:
        """Initialize the pipeline.

        Args:
            session_factory: Optional async session factory. If None,
                uses the default from get_session().
            dedup_window_seconds: How far back to look for an identical event
                before inserting a new one. Set to 0 to disable the probe.
        """
        self._session_factory = session_factory
        self._dedup_window_seconds = dedup_window_seconds

    async def process_listing(self, listing: DetectedListing) -> None:
        """Convert a DetectedListing to ORM records.

        Creates or finds:
        1. Token record for the base currency
        2. ExchangeListing record for the trading pair
        3. Event record logging the listing

        If the ExchangeListing already exists (duplicate listing event),
        logs a warning and skips without raising.

        Args:
            listing: The detected listing event.
        """
        title = f"New listing: {listing.trading_pair} on {listing.exchange}"
        description = (
            f"Token {listing.symbol} listed as {listing.trading_pair} "
            f"on {listing.exchange}. "
            f"Spot: {listing.spot_enabled}, "
            f"Futures: {listing.futures_enabled}."
        )
        source = f"exchange_monitor:{listing.exchange}"

        try:
            async with get_session(self._session_factory) as session:
                if await self._is_duplicate_event(
                    session,
                    event_type="new_listing",
                    source=source,
                    title=title,
                    description=description,
                    event_date=listing.detected_at,
                ):
                    return

                # Find or create the Token
                token = await self._find_or_create_token(
                    session,
                    symbol=listing.base_currency,
                    name=listing.base_currency,
                )

                # Create ExchangeListing
                exchange_listing = ExchangeListing(
                    token_id=token.id,
                    exchange=listing.exchange,
                    trading_pair=listing.trading_pair,
                    listing_type="new",
                    listing_date=listing.detected_at,
                    is_active=True,
                    spot_enabled=listing.spot_enabled,
                    futures_enabled=listing.futures_enabled,
                    raw_data=listing.raw_market_data,
                )
                session.add(exchange_listing)

                # Flush to detect unique constraint violations early
                try:
                    await session.flush()
                except IntegrityError:
                    await session.rollback()
                    logger.warning(
                        "Duplicate listing skipped: %s on %s (token_id=%s)",
                        listing.trading_pair,
                        listing.exchange,
                        token.id,
                    )
                    return

                # Create Event
                event = Event(
                    token_id=token.id,
                    event_type="new_listing",
                    title=title,
                    description=description,
                    source=source,
                    severity="high",
                    confidence_score=Decimal("0.9500"),
                    event_date=listing.detected_at,
                    raw_data={
                        "exchange": listing.exchange,
                        "symbol": listing.symbol,
                        "trading_pair": listing.trading_pair,
                        "base_currency": listing.base_currency,
                        "quote_currency": listing.quote_currency,
                        "spot_enabled": listing.spot_enabled,
                        "futures_enabled": listing.futures_enabled,
                    },
                )
                session.add(event)

            logger.info(
                "Persisted listing event: %s on %s (token_id=%d)",
                listing.trading_pair,
                listing.exchange,
                token.id,
            )
        except Exception as e:
            logger.error(
                "Failed to persist listing %s on %s: %s",
                listing.trading_pair,
                listing.exchange,
                str(e),
            )
            raise

    async def process_delisting(self, delisting: DetectedDelisting) -> None:
        """Convert a DetectedDelisting to ORM records.

        1. Marks the corresponding ExchangeListing as inactive
        2. Creates an Event record logging the delisting

        Args:
            delisting: The detected delisting event.
        """
        title = f"Delisting: {delisting.trading_pair} from {delisting.exchange}"
        description = (
            f"Token {delisting.symbol} delisted "
            f"({delisting.trading_pair}) from {delisting.exchange}. "
            f"Was spot: {delisting.was_spot}, "
            f"Was futures: {delisting.was_futures}."
        )
        source = f"exchange_monitor:{delisting.exchange}"

        try:
            async with get_session(self._session_factory) as session:
                if await self._is_duplicate_event(
                    session,
                    event_type="delisting",
                    source=source,
                    title=title,
                    description=description,
                    event_date=delisting.detected_at,
                ):
                    return

                # Find the token
                token = await self._find_or_create_token(
                    session,
                    symbol=delisting.base_currency,
                    name=delisting.base_currency,
                )

                # Mark ExchangeListing as inactive
                await session.execute(
                    update(ExchangeListing)
                    .where(
                        ExchangeListing.exchange == delisting.exchange,
                        ExchangeListing.trading_pair == delisting.trading_pair,
                        ExchangeListing.is_active.is_(True),
                    )
                    .values(is_active=False)
                )

                # Create Event
                event = Event(
                    token_id=token.id,
                    event_type="delisting",
                    title=title,
                    description=description,
                    source=source,
                    severity="high",
                    confidence_score=Decimal("0.9500"),
                    event_date=delisting.detected_at,
                    raw_data={
                        "exchange": delisting.exchange,
                        "symbol": delisting.symbol,
                        "trading_pair": delisting.trading_pair,
                        "base_currency": delisting.base_currency,
                        "quote_currency": delisting.quote_currency,
                        "was_spot": delisting.was_spot,
                        "was_futures": delisting.was_futures,
                    },
                )
                session.add(event)

            logger.info(
                "Persisted delisting event: %s from %s",
                delisting.trading_pair,
                delisting.exchange,
            )
        except Exception as e:
            logger.error(
                "Failed to persist delisting %s from %s: %s",
                delisting.trading_pair,
                delisting.exchange,
                str(e),
            )
            raise

    async def process_change(self, change: TradingPairChange) -> None:
        """Convert a TradingPairChange to an Event record.

        Creates an Event record documenting the property change.

        Args:
            change: The detected trading pair change.
        """
        title = f"Change: {change.trading_pair} on {change.exchange} " f"- {change.change_type}"
        description = (
            f"Trading pair {change.trading_pair} on {change.exchange} "
            f"changed {change.change_type}: "
            f"'{change.old_value}' -> '{change.new_value}'."
        )
        source = f"exchange_monitor:{change.exchange}"

        try:
            async with get_session(self._session_factory) as session:
                if await self._is_duplicate_event(
                    session,
                    event_type="trading_pair_change",
                    source=source,
                    title=title,
                    description=description,
                    event_date=change.detected_at,
                ):
                    return

                # Extract base symbol from pair
                base_symbol = (
                    change.trading_pair.split("/")[0]
                    if "/" in change.trading_pair
                    else change.trading_pair
                )

                # Find or create token
                token = await self._find_or_create_token(
                    session,
                    symbol=base_symbol,
                    name=base_symbol,
                )

                # Create Event
                event = Event(
                    token_id=token.id,
                    event_type="trading_pair_change",
                    title=title,
                    description=description,
                    source=source,
                    severity="medium",
                    confidence_score=Decimal("0.9000"),
                    event_date=change.detected_at,
                    raw_data={
                        "exchange": change.exchange,
                        "trading_pair": change.trading_pair,
                        "change_type": change.change_type,
                        "old_value": change.old_value,
                        "new_value": change.new_value,
                    },
                )
                session.add(event)

            logger.info(
                "Persisted change event: %s on %s (%s)",
                change.trading_pair,
                change.exchange,
                change.change_type,
            )
        except Exception as e:
            logger.error(
                "Failed to persist change for %s on %s: %s",
                change.trading_pair,
                change.exchange,
                str(e),
            )
            raise

    async def _is_duplicate_event(
        self,
        session: AsyncSession,
        event_type: str,
        source: str,
        title: str,
        description: str,
        event_date: datetime,
    ) -> bool:
        """Report whether an identical event was already recorded recently.

        The identity is ``(event_type, source, title, description)``, all of
        which are derived deterministically from the detected event, restricted
        to events whose ``event_date`` falls within ``dedup_window_seconds``
        before ``event_date``. That window is what makes a re-detection after a
        restart, a rolled-back state file or a second collector process
        idempotent, while still allowing the same event to legitimately recur
        later. See the class docstring for why this is not a unique constraint.

        Args:
            session: Active database session.
            event_type: The event type that would be written.
            source: The event source that would be written.
            title: The event title that would be written.
            description: The event description that would be written.
            event_date: Detection timestamp of the incoming event.

        Returns:
            True if an identical recent event exists and the write should be
            skipped, False otherwise.
        """
        if self._dedup_window_seconds <= 0:
            return False

        window_start = event_date - timedelta(seconds=self._dedup_window_seconds)
        result = await session.execute(
            select(Event.id)
            .where(
                Event.event_type == event_type,
                Event.source == source,
                Event.title == title,
                Event.description == description,
                Event.event_date >= window_start,
            )
            .limit(1)
        )
        existing_id = result.scalar_one_or_none()

        if existing_id is None:
            return False

        logger.info(
            "Duplicate event suppressed (id=%s, type=%s): %s",
            existing_id,
            event_type,
            title,
        )
        return True

    async def _find_or_create_token(
        self,
        session: AsyncSession,
        symbol: str,
        name: str,
    ) -> Token:
        """Find an existing token by symbol or create a new one.

        Handles race conditions where concurrent processes may attempt
        to create the same token simultaneously. On IntegrityError
        during flush, re-queries to find the token created by another
        process.

        Args:
            session: Active database session.
            symbol: Token symbol (e.g., 'BTC').
            name: Token name (defaults to symbol if unknown).

        Returns:
            Token ORM instance (existing or newly created).
        """
        result = await session.execute(select(Token).where(Token.symbol == symbol).limit(1))
        token: Token | None = result.scalar_one_or_none()

        if token is None:
            token = Token(
                symbol=symbol,
                name=name,
                is_active=True,
            )
            session.add(token)
            try:
                await session.flush()
            except IntegrityError:
                # Another concurrent process created the same token;
                # rollback the failed flush and re-query
                await session.rollback()
                result = await session.execute(select(Token).where(Token.symbol == symbol).limit(1))
                token = result.scalar_one_or_none()
                if token is None:
                    raise
                logger.warning(
                    "Token %s created concurrently, using existing (id=%d)",
                    symbol,
                    token.id,
                )
            else:
                logger.info("Created new token: %s (id=%d)", symbol, token.id)

        return token
