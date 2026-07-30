"""Persistence layer bridging collection dataclasses to ORM models.

Maps CollectionResult dataclass instances to the HistoricalPrice and
HistoricalVolume SQLAlchemy ORM models for database persistence.

This addresses the known issue #4 from Stage 1 review: bridge from
dataclasses to ORM models.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from hermes.database.models import HistoricalPrice, HistoricalVolume

from .models import CollectionResult, PriceSnapshot

logger = logging.getLogger(__name__)


class CollectionPersistence:
    """Bridges collection result dataclasses to ORM models.

    Converts in-memory PriceSnapshot dataclasses into HistoricalPrice
    and HistoricalVolume ORM instances ready for database insertion.
    """

    def __init__(self, session_factory: Any = None) -> None:
        """Initialize the persistence layer.

        Args:
            session_factory: An async_sessionmaker for database access.
                             If None, persist() will raise.
        """
        self._session_factory = session_factory

    def snapshot_to_historical_price(
        self,
        snapshot: PriceSnapshot,
        exchange: str,
        pair: str,
        token_id: int | None = None,
        timeframe: str = "1m",
    ) -> HistoricalPrice:
        """Convert a PriceSnapshot to a HistoricalPrice ORM model.

        Args:
            snapshot: The PriceSnapshot dataclass instance.
            exchange: Exchange identifier.
            pair: Trading pair string.
            token_id: Optional foreign key to tokens table.
            timeframe: OHLCV timeframe (default '1m').

        Returns:
            HistoricalPrice ORM instance (not yet persisted).
        """
        return HistoricalPrice(
            token_id=token_id,
            exchange=exchange,
            trading_pair=pair,
            timeframe=timeframe,
            open_price=Decimal(str(snapshot.open)),
            high_price=Decimal(str(snapshot.high)),
            low_price=Decimal(str(snapshot.low)),
            close_price=Decimal(str(snapshot.close)),
            volume=Decimal(str(snapshot.volume)),
            candle_timestamp=snapshot.timestamp,
        )

    def snapshot_to_historical_volume(
        self,
        snapshot: PriceSnapshot,
        exchange: str,
        pair: str,
        token_id: int | None = None,
        timeframe: str = "1m",
    ) -> HistoricalVolume:
        """Convert a PriceSnapshot to a HistoricalVolume ORM model.

        Args:
            snapshot: The PriceSnapshot dataclass instance.
            exchange: Exchange identifier.
            pair: Trading pair string.
            token_id: Optional foreign key to tokens table.
            timeframe: OHLCV timeframe (default '1m').

        Returns:
            HistoricalVolume ORM instance (not yet persisted).
        """
        return HistoricalVolume(
            token_id=token_id,
            exchange=exchange,
            trading_pair=pair,
            timeframe=timeframe,
            volume=Decimal(str(snapshot.volume)),
            volume_timestamp=snapshot.timestamp,
        )

    def result_to_orm_models(
        self,
        result: CollectionResult,
        token_id: int | None = None,
    ) -> tuple[list[HistoricalPrice], list[HistoricalVolume]]:
        """Convert a complete CollectionResult to ORM model lists.

        Args:
            result: The CollectionResult dataclass.
            token_id: Optional foreign key to tokens table.

        Returns:
            Tuple of (historical_prices, historical_volumes) ORM instances.
        """
        prices: list[HistoricalPrice] = []
        volumes: list[HistoricalVolume] = []

        for snapshot in result.snapshots:
            timeframe = snapshot.interval_label or "1m"
            price_model = self.snapshot_to_historical_price(
                snapshot=snapshot,
                exchange=result.exchange,
                pair=result.pair,
                token_id=token_id,
                timeframe=timeframe,
            )
            prices.append(price_model)

            volume_model = self.snapshot_to_historical_volume(
                snapshot=snapshot,
                exchange=result.exchange,
                pair=result.pair,
                token_id=token_id,
                timeframe=timeframe,
            )
            volumes.append(volume_model)

        logger.info(
            "Converted result for %s/%s: %d prices, %d volumes",
            result.exchange,
            result.pair,
            len(prices),
            len(volumes),
        )
        return prices, volumes

    async def persist(
        self,
        result: CollectionResult,
        token_id: int | None = None,
    ) -> tuple[int, int]:
        """Persist a CollectionResult to the database.

        Args:
            result: The CollectionResult to persist.
            token_id: Optional foreign key to tokens table.

        Returns:
            Tuple of (price_count, volume_count) records persisted.

        Raises:
            RuntimeError: If no session_factory is configured.
        """
        if self._session_factory is None:
            raise RuntimeError(
                "Cannot persist without a session_factory. "
                "Initialize CollectionPersistence with a session_factory."
            )

        prices, volumes = self.result_to_orm_models(result, token_id)

        async with self._session_factory() as session:
            try:
                for price in prices:
                    session.add(price)
                for volume in volumes:
                    session.add(volume)
                await session.commit()
                logger.info(
                    "Persisted %d prices and %d volumes for %s/%s",
                    len(prices),
                    len(volumes),
                    result.exchange,
                    result.pair,
                )
                return len(prices), len(volumes)
            except Exception as e:
                await session.rollback()
                logger.error(
                    "Failed to persist collection result for %s/%s: %s",
                    result.exchange,
                    result.pair,
                    str(e),
                )
                raise
