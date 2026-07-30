"""Feature Engineering for the Historical Research Engine.

Generates deterministic features for every research event.
NO LLM calls. Everything is pure Python computation.

Features:
- days_since_launch: days from first listing to event date
- market_cap_category: micro/small/mid/large/mega
- fdv_ratio: FDV / market_cap
- liquidity_score: volume_24h / market_cap
- exchange_tier: tier1/tier2/tier3 based on exchange name
- btc_trend: from market context
- volume_change: percentage change
- volatility: from market context
- event_type: event category value
- sector: from event metadata
- blockchain: from event metadata
- community_score: placeholder 0.0
- developer_activity: placeholder 0.0

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import logging
import uuid as uuid_mod
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from hermes.database.models import HistoricalResearchEventFeature
from hermes.database.session import get_session
from hermes.plugins.research_engine.models import (
    FeatureVector,
    MarketContext,
    ResearchEvent,
)

logger = logging.getLogger(__name__)

# Exchange tier mapping
EXCHANGE_TIERS: dict[str, int] = {
    "binance": 1,
    "coinbase": 1,
    "kraken": 1,
    "okx": 2,
    "bybit": 2,
    "kucoin": 2,
    "upbit": 2,
    "gate.io": 3,
    "mexc": 3,
    "bitget": 3,
    "bithumb": 3,
}

# Market cap category thresholds (USD)
MARKET_CAP_THRESHOLDS: list[tuple[float, str]] = [
    (10_000_000, "micro"),       # < 10M
    (100_000_000, "small"),      # < 100M
    (1_000_000_000, "mid"),      # < 1B
    (10_000_000_000, "large"),   # < 10B
]
# >= 10B is "mega"


class FeatureEngineer:
    """Deterministic feature engineering for research events.

    Computes a fixed set of 13 features from event data and
    market context. No AI/LLM calls are made - all features
    are derived from pure math and lookups.
    """

    def __init__(self) -> None:
        """Initialize the feature engineer."""
        self._exchange_tiers = EXCHANGE_TIERS

    def compute_features(
        self,
        event: ResearchEvent,
        market_context: MarketContext | None = None,
    ) -> FeatureVector:
        """Compute all deterministic features for an event.

        Args:
            event: ResearchEvent to compute features for.
            market_context: Optional market context for market-based features.

        Returns:
            FeatureVector dataclass with all 13 feature fields.
        """
        # Extract metadata safely
        metadata = event.raw_data or {}

        # Compute each feature
        days_since_launch = self._compute_days_since_launch(
            event.event_date,
            metadata.get("first_listing_date"),
        )

        market_cap = metadata.get("market_cap")
        market_cap_category = self._compute_market_cap_category(market_cap)

        fdv = metadata.get("fdv")
        fdv_ratio = self._compute_fdv_ratio(fdv, market_cap)

        volume_24h = metadata.get("volume_24h")
        liquidity_score = self._compute_liquidity_score(volume_24h, market_cap)

        exchange = metadata.get("exchange", "")
        exchange_tier = self._compute_exchange_tier(exchange)

        btc_trend = self._compute_btc_trend(market_context)
        volume_change = self._compute_volume_change(market_context)
        volatility = self._compute_volatility(market_context)

        event_type = event.event_type.value
        sector = metadata.get("sector", "unknown")
        blockchain = metadata.get("blockchain", "unknown")

        # Placeholders for future integration
        community_score = Decimal("0.0")
        developer_activity = Decimal("0.0")

        return FeatureVector(
            event_id="",  # Set by caller
            days_since_launch=days_since_launch,
            market_cap_category=market_cap_category,
            fdv_ratio=Decimal(str(fdv_ratio)),
            liquidity_score=Decimal(str(liquidity_score)),
            exchange_tier=exchange_tier,
            btc_trend=btc_trend,
            volume_change=Decimal(str(volume_change)),
            volatility=Decimal(str(volatility)),
            event_type=event_type,
            sector=sector,
            blockchain=blockchain,
            community_score=community_score,
            developer_activity=developer_activity,
        )

    def _compute_days_since_launch(
        self,
        event_date: datetime | None,
        first_listing_date: Any,
    ) -> int:
        """Compute days since the token first launched.

        Args:
            event_date: Date of the event.
            first_listing_date: First listing date (str or datetime).

        Returns:
            Number of days since launch, or 0 if unknown.
        """
        if event_date is None or first_listing_date is None:
            return 0

        if isinstance(first_listing_date, str):
            try:
                first_listing_date = datetime.fromisoformat(first_listing_date)
            except (ValueError, TypeError):
                return 0

        if isinstance(first_listing_date, datetime):
            delta = event_date - first_listing_date
            return max(0, delta.days)

        return 0

    def _compute_market_cap_category(
        self,
        market_cap: Any,
    ) -> str:
        """Categorize market cap into micro/small/mid/large/mega.

        Thresholds:
        - micro: < 10M
        - small: < 100M
        - mid: < 1B
        - large: < 10B
        - mega: >= 10B

        Args:
            market_cap: Market cap value (numeric or None).

        Returns:
            Category string.
        """
        if market_cap is None:
            return "unknown"

        try:
            cap = float(market_cap)
        except (ValueError, TypeError):
            return "unknown"

        for threshold, category in MARKET_CAP_THRESHOLDS:
            if cap < threshold:
                return category

        return "mega"

    def _compute_fdv_ratio(
        self,
        fdv: Any,
        market_cap: Any,
    ) -> float:
        """Compute FDV / market_cap ratio.

        Args:
            fdv: Fully diluted valuation.
            market_cap: Current market cap.

        Returns:
            FDV ratio, or 0.0 if data unavailable.
        """
        if fdv is None or market_cap is None:
            return 0.0

        try:
            fdv_val = float(fdv)
            cap_val = float(market_cap)
        except (ValueError, TypeError):
            return 0.0

        if cap_val == 0:
            return 0.0

        return fdv_val / cap_val

    def _compute_liquidity_score(
        self,
        volume_24h: Any,
        market_cap: Any,
    ) -> float:
        """Compute liquidity score as volume_24h / market_cap.

        Args:
            volume_24h: 24-hour trading volume.
            market_cap: Current market cap.

        Returns:
            Liquidity score, or 0.0 if data unavailable.
        """
        if volume_24h is None or market_cap is None:
            return 0.0

        try:
            vol = float(volume_24h)
            cap = float(market_cap)
        except (ValueError, TypeError):
            return 0.0

        if cap == 0:
            return 0.0

        return vol / cap

    def _compute_exchange_tier(self, exchange: str) -> int:
        """Map exchange name to tier (1, 2, or 3).

        Tier mapping:
        - tier1: binance, coinbase, kraken
        - tier2: okx, bybit, kucoin, upbit
        - tier3: gate.io, mexc, bitget, bithumb

        Args:
            exchange: Exchange name (lowercase).

        Returns:
            Tier number (1, 2, or 3). Default 3 for unknown.
        """
        normalized = exchange.lower().strip()
        return self._exchange_tiers.get(normalized, 3)

    def _compute_btc_trend(
        self,
        market_context: MarketContext | None,
    ) -> str:
        """Get BTC trend from market context.

        Args:
            market_context: Optional market context.

        Returns:
            BTC trend string or "unknown".
        """
        if market_context is None:
            return "unknown"
        return market_context.btc_trend or "unknown"

    def _compute_volume_change(
        self,
        market_context: MarketContext | None,
    ) -> float:
        """Get volume change percentage from market context.

        Computes the percentage change relative to previous volume.
        If previous_volume is available in the market context's data,
        the formula is: ((current - previous) / previous) * 100.
        Otherwise returns 0.0.

        Args:
            market_context: Optional market context.

        Returns:
            Volume change percentage or 0.0.
        """
        if market_context is None:
            return 0.0

        if market_context.total_volume is None:
            return 0.0

        current_volume = float(market_context.total_volume)

        # Look for previous volume in market context to compute percentage
        # The previous_volume may be stored alongside the snapshot data
        # If not available, we cannot compute a meaningful percentage change
        if hasattr(market_context, "previous_volume") and market_context.previous_volume is not None:
            previous = float(market_context.previous_volume)
            if previous > 0:
                return ((current_volume - previous) / previous) * 100.0

        # Without a reference point, return 0.0 (no change measurable)
        return 0.0

    def _compute_volatility(
        self,
        market_context: MarketContext | None,
    ) -> float:
        """Get volatility from market context.

        Args:
            market_context: Optional market context.

        Returns:
            Volatility value or 0.0.
        """
        if market_context is None:
            return 0.0

        if market_context.volatility is not None:
            return float(market_context.volatility)
        return 0.0

    async def persist_features(
        self,
        event_id: str,
        features: FeatureVector,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        """Persist computed features to the database.

        Writes to HistoricalResearchEventFeature table.

        Args:
            event_id: UUID string of the associated event.
            features: Computed FeatureVector to persist.
            session_factory: Optional session factory override.
        """
        factory = session_factory or self._session_factory if hasattr(self, "_session_factory") else None

        async with get_session(factory) as session:
            record = HistoricalResearchEventFeature(
                id=uuid_mod.uuid4(),
                event_id=uuid_mod.UUID(event_id),
                days_since_launch=features.days_since_launch,
                market_cap_category=features.market_cap_category,
                fdv_ratio=features.fdv_ratio,
                liquidity_score=features.liquidity_score,
                exchange_tier=features.exchange_tier,
                btc_trend=features.btc_trend,
                volume_change=features.volume_change,
                volatility=features.volatility,
                event_type=features.event_type,
                sector=features.sector,
                blockchain=features.blockchain,
                community_score=features.community_score,
                developer_activity=features.developer_activity,
                source="feature_engineer",
                validation_status="validated",
            )
            session.add(record)

        logger.info("Persisted features for event: %s", event_id)
