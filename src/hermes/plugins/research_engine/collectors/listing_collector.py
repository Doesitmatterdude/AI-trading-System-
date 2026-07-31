"""Listing Collector for the Historical Research Engine.

Collects listing and delisting events from exchange APIs using CCXT.
Identifies current market listings via exchange.fetch_markets().

LIMITATION: CCXT's fetch_markets() returns the current state of exchange
markets but does NOT provide historical listing dates. The `created` or
`info.listTime` fields are only available on some exchanges (e.g., Binance
provides `info.listTime`). When the exchange does not supply a listing date,
we fall back to datetime.now(UTC). This means historical backfill cannot
produce accurate listing dates for most exchanges without a supplementary
data source (e.g., announcement page scraping or a third-party API).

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

                # Attempt to extract the actual listing date from the exchange.
                # Some exchanges (e.g., Binance) provide this in market info.
                # Falls back to now() when the exchange does not supply it, and
                # reports which of the two happened so downstream consumers can
                # tell a real listing date from a placeholder.
                listing_date, listing_date_source = self._extract_listing_date(market)

                # Create a ResearchEvent for each active market
                if active:
                    event = ResearchEvent(
                        event_type=EventCategory.LISTING,
                        token_symbol=base,
                        title=f"{base} listing on {exchange}",
                        description=f"Trading pair {symbol} active on {exchange}",
                        event_date=listing_date,
                        source=f"ccxt:{exchange}",
                        confidence=Decimal("0.7"),
                        raw_data={
                            "exchange": exchange,
                            "symbol": symbol,
                            "base": base,
                            "quote": market.get("quote", ""),
                            "active": active,
                            "type": market.get("type", "spot"),
                            "listing_date_source": listing_date_source,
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
                        event_date=listing_date,
                        source=f"ccxt:{exchange}",
                        confidence=Decimal("0.5"),
                        raw_data={
                            "exchange": exchange,
                            "symbol": symbol,
                            "base": base,
                            "quote": market.get("quote", ""),
                            "active": active,
                            "type": market.get("type", "spot"),
                            "listing_date_source": listing_date_source,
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

    @staticmethod
    def _extract_listing_date(market: dict[str, Any]) -> tuple[datetime, str]:
        """Extract the listing date from exchange market data and its provenance.

        Attempts to read the listing timestamp from exchange-specific
        fields. CCXT standardizes some fields, but listing dates are
        not part of the unified API. We check:
        1. market['created'] - some exchanges provide this (ms timestamp)
        2. market['info']['listTime'] - Binance-specific field (ms timestamp)
        3. market['info']['created_at'] - some exchanges use this (ISO string)

        Falls back to datetime.now(UTC) if no listing date is available.

        The provenance string is returned alongside the date rather than inferred
        from it. Comparing the result against a freshly computed ``now()`` cannot
        work: the two calls differ by microseconds, so a fallback date would be
        misreported as coming from the exchange.

        Args:
            market: CCXT market dictionary.

        Returns:
            Tuple of (listing datetime, provenance) where provenance is
            ``"exchange"`` when the exchange supplied the date and
            ``"fallback_now"`` when it did not.
        """
        # Try CCXT-level 'created' field (millisecond timestamp)
        created = market.get("created")
        if created is not None:
            try:
                return datetime.fromtimestamp(int(created) / 1000, tz=UTC), "exchange"
            except (ValueError, TypeError, OSError):
                pass

        # Try exchange-specific info fields
        info = market.get("info", {})
        if isinstance(info, dict):
            # Binance provides 'listTime' as millisecond timestamp
            list_time = info.get("listTime")
            if list_time is not None:
                try:
                    return datetime.fromtimestamp(int(list_time) / 1000, tz=UTC), "exchange"
                except (ValueError, TypeError, OSError):
                    pass

            # Some exchanges provide 'created_at' as ISO string
            created_at = info.get("created_at")
            if created_at is not None:
                try:
                    return datetime.fromisoformat(str(created_at)), "exchange"
                except (ValueError, TypeError):
                    pass

        # Fallback: no historical date available from this exchange
        return datetime.now(UTC), "fallback_now"
