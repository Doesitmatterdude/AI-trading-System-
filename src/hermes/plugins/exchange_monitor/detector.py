"""Listing detection logic for the exchange monitor.

The ListingDetector compares current exchange markets with previously
known markets to identify new listings, delistings, and trading pair changes.
This is a NO LLM zone - purely deterministic logic.
"""

import asyncio
import contextlib
import json
import logging
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .exchanges import (
    close_exchange_instance,
    create_exchange_instance,
    fetch_markets_with_retry,
    get_exchange_config,
    get_supported_exchange_ids,
)
from .models import (
    DetectedDelisting,
    DetectedListing,
    ExchangeMarketSnapshot,
    TradingPairChange,
)

logger = logging.getLogger(__name__)


class ListingDetector:
    """Detects new listings, delistings, and trading pair changes.

    Compares current exchange market data (fetched via CCXT) against
    a previously stored snapshot to identify changes.
    """

    def __init__(self, state_path: Path | None = None) -> None:
        """Initialize the listing detector.

        Args:
            state_path: Optional path to a JSON file for persisting
                snapshot state across restarts. If None, state is
                only kept in memory.
        """
        self._previous_snapshots: dict[str, ExchangeMarketSnapshot] = {}
        self._state_path = state_path

    @property
    def previous_snapshots(self) -> dict[str, ExchangeMarketSnapshot]:
        """Access the stored previous snapshots."""
        return self._previous_snapshots

    def set_previous_snapshot(self, exchange_id: str, snapshot: ExchangeMarketSnapshot) -> None:
        """Store a snapshot for future comparison.

        Args:
            exchange_id: The exchange identifier.
            snapshot: The market snapshot to store.
        """
        self._previous_snapshots[exchange_id] = snapshot

    async def save_state(self, path: Path | None = None) -> None:
        """Atomically serialize current snapshots to a JSON file.

        Writes the _previous_snapshots dict as JSON with markets data
        and fetched_at ISO timestamps.

        The write is atomic and does not block the event loop: the payload is
        serialized and written to a temporary file in the target's own
        directory, fsynced, and then moved over the target with
        ``os.replace()`` -- all inside ``asyncio.to_thread``. A crash therefore
        leaves either the previous complete state file or the new one, never a
        truncated one that ``load_state`` cannot parse.

        Args:
            path: Path to write state to. Falls back to self._state_path.
        """
        target_path = path or self._state_path
        if target_path is None:
            return

        # Snapshot the dict before handing work to the thread so a concurrent
        # detection cycle cannot mutate it mid-serialization.
        snapshots = dict(self._previous_snapshots)

        await asyncio.to_thread(self._write_state_file, target_path, snapshots)
        logger.debug("Saved detector state to %s", target_path)

    @staticmethod
    def _write_state_file(
        target_path: Path,
        snapshots: dict[str, ExchangeMarketSnapshot],
    ) -> None:
        """Serialize snapshots and replace ``target_path`` atomically.

        Runs on a worker thread (see :meth:`save_state`); every call here is
        deliberately blocking.

        Args:
            target_path: Final destination of the state file.
            snapshots: Snapshots to serialize, keyed by exchange id.
        """
        state: dict[str, Any] = {}
        for exchange_id, snapshot in snapshots.items():
            state[exchange_id] = {
                "exchange": snapshot.exchange,
                "markets": snapshot.markets,
                "fetched_at": snapshot.fetched_at.isoformat(),
                "market_count": snapshot.market_count,
            }

        target_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state, indent=2)

        # The temporary file must live in the target's directory: os.replace()
        # is only atomic within a single filesystem.
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target_path.parent),
            prefix=f".{target_path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target_path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise

    async def load_state(self, path: Path | None = None) -> None:
        """Deserialize snapshots from a JSON file to restore state.

        Reads a previously saved state file and restores
        _previous_snapshots for continuity across restarts.

        Args:
            path: Path to read state from. Falls back to self._state_path.
        """
        target_path = path or self._state_path
        if target_path is None:
            return

        if not target_path.exists():
            logger.debug("No state file found at %s", target_path)
            return

        try:
            raw = await asyncio.to_thread(self._read_state_file, target_path)
            for exchange_id, data in raw.items():
                fetched_at = datetime.fromisoformat(data["fetched_at"])
                snapshot = ExchangeMarketSnapshot(
                    exchange=data["exchange"],
                    markets=data["markets"],
                    fetched_at=fetched_at,
                    market_count=data.get("market_count", len(data["markets"])),
                )
                self._previous_snapshots[exchange_id] = snapshot
            logger.info(
                "Loaded detector state: %d exchanges from %s",
                len(self._previous_snapshots),
                target_path,
            )
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            logger.error("Failed to load state from %s: %s", target_path, e)

    @staticmethod
    def _read_state_file(target_path: Path) -> dict[str, Any]:
        """Read and parse the state file.

        Runs on a worker thread (see :meth:`load_state`); the read is
        deliberately blocking.

        Args:
            target_path: State file to read.

        Returns:
            The parsed state mapping.
        """
        parsed: dict[str, Any] = json.loads(target_path.read_text(encoding="utf-8"))
        return parsed

    def compare_markets(
        self,
        exchange_id: str,
        previous_markets: dict[str, dict[str, Any]],
        current_markets: dict[str, dict[str, Any]],
    ) -> tuple[list[DetectedListing], list[DetectedDelisting], list[TradingPairChange]]:
        """Compare two sets of markets and identify changes.

        Args:
            exchange_id: The exchange identifier.
            previous_markets: Previously known markets (symbol -> market data).
            current_markets: Currently fetched markets (symbol -> market data).

        Returns:
            Tuple of (new_listings, delistings, trading_pair_changes).
        """
        now = datetime.now(UTC)
        previous_symbols = set(previous_markets.keys())
        current_symbols = set(current_markets.keys())

        # Detect new listings (in current but not in previous)
        new_symbols = current_symbols - previous_symbols
        new_listings: list[DetectedListing] = []
        for symbol in sorted(new_symbols):
            market_data = current_markets[symbol]
            listing = self._create_listing_from_market(exchange_id, symbol, market_data, now)
            if listing is not None:
                new_listings.append(listing)

        # Detect delistings (in previous but not in current)
        removed_symbols = previous_symbols - current_symbols
        delistings: list[DetectedDelisting] = []
        for symbol in sorted(removed_symbols):
            market_data = previous_markets[symbol]
            delisting = self._create_delisting_from_market(exchange_id, symbol, market_data, now)
            if delisting is not None:
                delistings.append(delisting)

        # Detect trading pair changes (present in both, but properties differ)
        common_symbols = previous_symbols & current_symbols
        changes: list[TradingPairChange] = []
        for symbol in sorted(common_symbols):
            pair_changes = self._detect_pair_changes(
                exchange_id, symbol, previous_markets[symbol], current_markets[symbol], now
            )
            changes.extend(pair_changes)

        if new_listings:
            logger.info("Detected %d new listing(s) on %s", len(new_listings), exchange_id)
        if delistings:
            logger.info("Detected %d delisting(s) on %s", len(delistings), exchange_id)
        if changes:
            logger.info("Detected %d trading pair change(s) on %s", len(changes), exchange_id)

        return new_listings, delistings, changes

    async def fetch_exchange_snapshot(self, exchange_id: str) -> ExchangeMarketSnapshot:
        """Fetch current markets from an exchange via CCXT.

        Args:
            exchange_id: The exchange identifier.

        Returns:
            ExchangeMarketSnapshot containing all current markets.

        Raises:
            Exception: If fetching fails after retries.
        """
        config = get_exchange_config(exchange_id)
        exchange = await create_exchange_instance(exchange_id)

        try:
            raw_markets = await fetch_markets_with_retry(exchange, config)
            markets = self._parse_raw_markets(raw_markets)
            snapshot = ExchangeMarketSnapshot(
                exchange=exchange_id,
                markets=markets,
                fetched_at=datetime.now(UTC),
            )
            logger.debug("Fetched %d markets from %s", snapshot.market_count, exchange_id)
            return snapshot
        finally:
            await close_exchange_instance(exchange)

    async def detect_changes_for_exchange(
        self, exchange_id: str
    ) -> tuple[list[DetectedListing], list[DetectedDelisting], list[TradingPairChange]]:
        """Fetch current markets and detect changes for an exchange.

        If no previous snapshot exists, stores the current snapshot
        and returns empty results (first run baseline).

        Args:
            exchange_id: The exchange identifier.

        Returns:
            Tuple of (new_listings, delistings, trading_pair_changes).
        """
        current_snapshot = await self.fetch_exchange_snapshot(exchange_id)

        previous_snapshot = self._previous_snapshots.get(exchange_id)

        if previous_snapshot is None:
            # First run: store baseline, no changes to report
            logger.info(
                "First run for %s: storing baseline of %d markets",
                exchange_id,
                current_snapshot.market_count,
            )
            self._previous_snapshots[exchange_id] = current_snapshot
            await self.save_state()
            return [], [], []

        # Compare and detect changes
        new_listings, delistings, changes = self.compare_markets(
            exchange_id,
            previous_snapshot.markets,
            current_snapshot.markets,
        )

        # Update stored snapshot
        self._previous_snapshots[exchange_id] = current_snapshot
        await self.save_state()

        return new_listings, delistings, changes

    async def detect_all_exchanges(
        self,
        exchange_ids: list[str] | None = None,
    ) -> dict[
        str,
        tuple[list[DetectedListing], list[DetectedDelisting], list[TradingPairChange]],
    ]:
        """Run detection across all (or specified) exchanges.

        Args:
            exchange_ids: Optional list of exchange IDs to check.
                          If None, checks all supported exchanges.

        Returns:
            Dict mapping exchange_id to (listings, delistings, changes) tuple.
        """
        if exchange_ids is None:
            exchange_ids = get_supported_exchange_ids()

        results: dict[
            str,
            tuple[
                list[DetectedListing],
                list[DetectedDelisting],
                list[TradingPairChange],
            ],
        ] = {}

        for exchange_id in exchange_ids:
            try:
                result = await self.detect_changes_for_exchange(exchange_id)
                results[exchange_id] = result
            except Exception as e:
                logger.error("Failed to detect changes for %s: %s", exchange_id, str(e))
                results[exchange_id] = ([], [], [])

        return results

    def _parse_raw_markets(self, raw_markets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Parse CCXT raw market list into a symbol-keyed dict.

        Args:
            raw_markets: List of market dicts from CCXT fetch_markets().

        Returns:
            Dict mapping symbol to market info.
        """
        markets: dict[str, dict[str, Any]] = {}
        for market in raw_markets:
            symbol = market.get("symbol")
            if symbol and market.get("active", True):
                markets[symbol] = {
                    "symbol": symbol,
                    "base": market.get("base", ""),
                    "quote": market.get("quote", ""),
                    "type": market.get("type", "spot"),
                    "spot": market.get("spot", False),
                    "futures": market.get("future", False) or market.get("swap", False),
                    "active": market.get("active", True),
                    "margin": market.get("margin", False),
                }
        return markets

    def _create_listing_from_market(
        self,
        exchange_id: str,
        symbol: str,
        market_data: dict[str, Any],
        timestamp: datetime,
    ) -> DetectedListing | None:
        """Create a DetectedListing from market data.

        Args:
            exchange_id: The exchange identifier.
            symbol: The trading pair symbol.
            market_data: Market data dict.
            timestamp: Detection timestamp.

        Returns:
            DetectedListing instance or None if data is invalid.
        """
        base = market_data.get("base", "")
        quote = market_data.get("quote", "")
        if not base or not quote:
            return None

        return DetectedListing(
            exchange=exchange_id,
            symbol=base,
            trading_pair=symbol,
            base_currency=base,
            quote_currency=quote,
            detected_at=timestamp,
            spot_enabled=bool(market_data.get("spot", True)),
            futures_enabled=bool(market_data.get("futures", False)),
            raw_market_data=market_data,
        )

    def _create_delisting_from_market(
        self,
        exchange_id: str,
        symbol: str,
        market_data: dict[str, Any],
        timestamp: datetime,
    ) -> DetectedDelisting | None:
        """Create a DetectedDelisting from market data.

        Args:
            exchange_id: The exchange identifier.
            symbol: The trading pair symbol.
            market_data: Market data dict.
            timestamp: Detection timestamp.

        Returns:
            DetectedDelisting instance or None if data is invalid.
        """
        base = market_data.get("base", "")
        quote = market_data.get("quote", "")
        if not base or not quote:
            return None

        return DetectedDelisting(
            exchange=exchange_id,
            symbol=base,
            trading_pair=symbol,
            base_currency=base,
            quote_currency=quote,
            detected_at=timestamp,
            was_spot=bool(market_data.get("spot", True)),
            was_futures=bool(market_data.get("futures", False)),
        )

    def _detect_pair_changes(
        self,
        exchange_id: str,
        symbol: str,
        previous: dict[str, Any],
        current: dict[str, Any],
        timestamp: datetime,
    ) -> list[TradingPairChange]:
        """Detect property changes for a specific trading pair.

        Compares tracked properties (margin, spot, futures, active status)
        between previous and current market data.

        Args:
            exchange_id: The exchange identifier.
            symbol: The trading pair symbol.
            previous: Previous market data for this pair.
            current: Current market data for this pair.
            timestamp: Detection timestamp.

        Returns:
            List of TradingPairChange instances for detected changes.
        """
        changes: list[TradingPairChange] = []
        tracked_fields = ["margin", "spot", "futures", "active", "type"]

        for field_name in tracked_fields:
            old_val = previous.get(field_name)
            new_val = current.get(field_name)
            if old_val != new_val:
                changes.append(
                    TradingPairChange(
                        exchange=exchange_id,
                        trading_pair=symbol,
                        change_type=field_name,
                        old_value=str(old_val) if old_val is not None else None,
                        new_value=str(new_val) if new_val is not None else None,
                        detected_at=timestamp,
                    )
                )

        return changes
