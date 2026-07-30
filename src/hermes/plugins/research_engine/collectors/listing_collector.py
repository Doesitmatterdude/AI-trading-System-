"""Listing Collector for the Historical Research Engine.

Collects listing and delisting events from exchange APIs using CCXT.
Identifies current market listings via exchange.fetch_markets().

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from hermes.plugins.research_engine.collectors.base import BaseCollector
from hermes.plugins.research_engine.models import EventCategory, ResearchEvent

logger = logging.getLogger(__name__)

# All 11 supported exchanges
SUPPORTED_EXCHANGES = [
    "binance",
    "bitget",
    "kucoin",
    "bybit",
    "okx",
    "gate",
    "mexc",
    "bithumb",
    "upbit",
    "coinbase",
    "kraken",
]


class ListingCollector(BaseCollector):
    """Collector for listing/delisting events from exchanges.

    Uses CCXT to fetch current market data from exchanges and
    identifies listing events by comparing with known markets.
    """

    @property
    def name(self) -> str:
        """Human-readable name of this collector."""
        return "listing_collector"

    @property
    def supported_exchanges(self) -> list[str]:
        """List of supported exchange identifiers."""
        return SUPPORTED_EXCHANGES

    async def collect(
        self,
        exchange: str,
        start_date: datetime,
        end_date: datetime,
    ) -> AsyncGenerator[ResearchEvent, None]:
        """Collect listing events from an exchange.

        Uses CCXT fetch_markets() to identify current listings.
        Each market entry is converted to a ResearchEvent.

        Args:
            exchange: Exchange identifier (e.g., "binance").
            start_date: Start of collection date range.
            end_date: End of collection date range.

        Yields:
            ResearchEvent instances for each detected listing.
        """
        import ccxt.async_support as ccxt

        exchange_class = getattr(ccxt, exchange, None)
        if exchange_class is None:
            logger.error("Exchange not supported by CCXT: %s", exchange)
            return

        exchange_instance = exchange_class()
        try:
            markets = await exchange_instance.fetch_markets()

            for market in markets:
                if not isinstance(market, dict):
                    continue

                symbol = market.get("symbol", "")
                base = market.get("base", "")
                active = market.get("active", True)

                if not base or not symbol:
                    continue

                # Create a ResearchEvent for each active market
                if active:
                    event = ResearchEvent(
                        event_type=EventCategory.LISTING,
                        token_symbol=base,
                        title=f"{base} listing on {exchange}",
                        description=f"Trading pair {symbol} active on {exchange}",
                        event_date=datetime.now(UTC),
                        source=f"ccxt:{exchange}",
                        confidence=Decimal("0.7"),
                        raw_data={
                            "exchange": exchange,
                            "symbol": symbol,
                            "base": base,
                            "quote": market.get("quote", ""),
                            "active": active,
                            "type": market.get("type", "spot"),
                        },
                    )
                    yield event
                else:
                    # Inactive markets may represent delistings
                    event = ResearchEvent(
                        event_type=EventCategory.DELISTING,
                        token_symbol=base,
                        title=f"{base} delisted from {exchange}",
                        description=f"Trading pair {symbol} inactive on {exchange}",
                        event_date=datetime.now(UTC),
                        source=f"ccxt:{exchange}",
                        confidence=Decimal("0.5"),
                        raw_data={
                            "exchange": exchange,
                            "symbol": symbol,
                            "base": base,
                            "quote": market.get("quote", ""),
                            "active": active,
                            "type": market.get("type", "spot"),
                        },
                    )
                    yield event

        except Exception as e:
            logger.error(
                "Failed to collect listings from %s: %s",
                exchange,
                str(e),
            )
        finally:
            await exchange_instance.close()

    async def collect_batch(
        self,
        exchange: str,
        start_date: datetime,
        end_date: datetime,
    ) -> AsyncGenerator[list[ResearchEvent], None]:
        """Collect listing events in batches.

        Yields lists of ResearchEvent instances for batch processing
        by the backfill engine.

        Args:
            exchange: Exchange identifier.
            start_date: Start of collection date range.
            end_date: End of collection date range.

        Yields:
            Lists of ResearchEvent instances.
        """
        batch: list[ResearchEvent] = []
        batch_size = 500

        async for event in self.collect(exchange, start_date, end_date):
            batch.append(event)
            if len(batch) >= batch_size:
                yield batch
                batch = []

        if batch:
            yield batch
