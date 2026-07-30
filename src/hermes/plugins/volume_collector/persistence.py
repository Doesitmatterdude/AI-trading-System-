"""Persistence layer for volume data.

Persists VolumeDataPoint entries to the HistoricalVolume ORM model
using async SQLAlchemy sessions.

This is a NO LLM zone - purely deterministic logic.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.database.models import HistoricalVolume, Token
from hermes.database.session import get_session

from .models import VolumeDataPoint

logger = logging.getLogger(__name__)


class VolumePersistence:
    """Persists volume data points to the database.

    Maps VolumeDataPoint dataclass instances to HistoricalVolume
    ORM model records for long-term storage and analysis.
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

    async def persist(
        self,
        data_point: VolumeDataPoint,
        token_id: int | None = None,
        timeframe: str = "24h",
    ) -> None:
        """Persist a single volume data point to the database.

        Args:
            data_point: The volume data point to persist.
            token_id: Optional token ID to associate with.
            timeframe: The timeframe label (default '24h').
        """
        try:
            async with get_session(self._session_factory) as session:
                record = HistoricalVolume(
                    token_id=token_id,
                    exchange=data_point.exchange,
                    trading_pair=data_point.pair,
                    timeframe=timeframe,
                    volume=Decimal(str(data_point.volume)),
                    volume_usd=Decimal(str(data_point.volume_usd)),
                    trade_count=data_point.trade_count,
                    volume_timestamp=data_point.timestamp,
                )
                session.add(record)
                logger.debug(
                    "Persisted volume for %s on %s: %.4f",
                    data_point.pair,
                    data_point.exchange,
                    data_point.volume,
                )
        except Exception as e:
            logger.error(
                "Failed to persist volume for %s on %s: %s",
                data_point.pair,
                data_point.exchange,
                str(e),
            )
            raise

    async def persist_batch(
        self,
        data_points: list[VolumeDataPoint],
        token_id: int | None = None,
        timeframe: str = "24h",
    ) -> int:
        """Persist multiple volume data points in a single transaction.

        Args:
            data_points: List of volume data points to persist.
            token_id: Optional token ID to associate with.
            timeframe: The timeframe label (default '24h').

        Returns:
            Number of records successfully persisted.
        """
        if not data_points:
            return 0

        count = 0
        try:
            async with get_session(self._session_factory) as session:
                for dp in data_points:
                    record = HistoricalVolume(
                        token_id=token_id,
                        exchange=dp.exchange,
                        trading_pair=dp.pair,
                        timeframe=timeframe,
                        volume=Decimal(str(dp.volume)),
                        volume_usd=Decimal(str(dp.volume_usd)),
                        trade_count=dp.trade_count,
                        volume_timestamp=dp.timestamp,
                    )
                    session.add(record)
                    count += 1

            logger.info("Persisted batch of %d volume records", count)
        except Exception as e:
            logger.error("Failed to persist volume batch: %s", str(e))
            raise

        return count

    async def find_token_id_by_pair(
        self, pair: str, exchange: str
    ) -> int | None:
        """Look up a token ID by trading pair and exchange.

        Extracts the base symbol from the pair (e.g., 'BTC' from 'BTC/USDT')
        and looks it up in the tokens table.

        Args:
            pair: Trading pair symbol (e.g., 'BTC/USDT').
            exchange: Exchange identifier.

        Returns:
            Token ID if found, None otherwise.
        """
        base_symbol = pair.split("/")[0] if "/" in pair else pair

        try:
            async with get_session(self._session_factory) as session:
                result = await session.execute(
                    select(Token.id).where(Token.symbol == base_symbol).limit(1)
                )
                row = result.scalar_one_or_none()
                return row
        except Exception as e:
            logger.error(
                "Failed to look up token for %s: %s", pair, str(e)
            )
            return None
