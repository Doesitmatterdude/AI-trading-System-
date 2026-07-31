"""Unit tests for the Listing Collector.

The collector shipped with no test coverage at all, which is how the
``listing_date_source`` provenance bug survived: the flag was derived by
comparing the extracted date against a freshly computed ``datetime.now(UTC)``,
and since the two calls always differ by microseconds every event was labelled
``"exchange"`` even when the date was a ``now()`` placeholder.

Tests cover:
- listing date extraction from each supported provenance field
- provenance reporting for both the exchange and the fallback path
- event construction for active (listing) and inactive (delisting) markets
- the documented start_date / end_date limitation, pinned so the gap stays visible

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

from hermes.plugins.research_engine.collectors.listing_collector import (
    SUPPORTED_EXCHANGES,
    ListingCollector,
)
from hermes.plugins.research_engine.models import EventCategory


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _market(**overrides: object) -> dict:
    """Build a CCXT-shaped market dict with sane defaults."""
    market = {
        "symbol": "FOO/USDT",
        "base": "FOO",
        "quote": "USDT",
        "active": True,
        "type": "spot",
        "info": {},
    }
    market.update(overrides)
    return market


#: Requested window used by every collection test below.
RANGE_START = datetime(2024, 1, 1, tzinfo=UTC)
RANGE_END = datetime(2024, 6, 30, tzinfo=UTC)


def _fake_exchange(markets: list | None = None, error: Exception | None = None) -> MagicMock:
    """Build a CCXT-shaped async exchange instance."""
    instance = MagicMock()
    if error is not None:
        instance.fetch_markets = AsyncMock(side_effect=error)
    else:
        instance.fetch_markets = AsyncMock(return_value=markets or [])
    instance.close = AsyncMock()
    return instance


def _patch_exchange(exchange: str, value: object):  # noqa: ANN201
    """Patch a single exchange class on ``ccxt.async_support``.

    ``collect()`` does ``import ccxt.async_support as ccxt`` then
    ``getattr(ccxt, exchange)``, so the attribute has to be replaced on the
    module object itself; swapping the ``sys.modules`` entry is not enough
    because ``import a.b as c`` resolves ``c`` through the parent package.
    """
    import ccxt.async_support as ccxt_async

    return patch.object(ccxt_async, exchange, value, create=True)


async def _drain(collector: ListingCollector, exchange: str = "binance") -> list:
    """Consume collect() into a list."""
    return [event async for event in collector.collect(exchange, RANGE_START, RANGE_END)]


async def _collect(markets: list, exchange: str = "binance") -> list:
    """Drive ListingCollector.collect() against a faked CCXT exchange."""
    instance = _fake_exchange(markets)
    with _patch_exchange(exchange, MagicMock(return_value=instance)):
        events = await _drain(ListingCollector(), exchange)
    instance.close.assert_awaited_once()
    return events


class TestCollectorIdentity:
    """The collector's declared identity and exchange coverage."""

    def test_name(self) -> None:
        """The collector reports a stable name."""
        assert ListingCollector().name == "listing_collector"

    def test_supports_all_eleven_exchanges(self) -> None:
        """All 11 documented exchanges are declared as supported."""
        assert ListingCollector().supported_exchanges == SUPPORTED_EXCHANGES
        assert len(SUPPORTED_EXCHANGES) == 11
        assert "binance" in SUPPORTED_EXCHANGES


class TestExtractListingDate:
    """Date extraction and its provenance flag."""

    def test_ccxt_created_field(self) -> None:
        """A CCXT-level 'created' millisecond timestamp is used directly."""
        date, source = ListingCollector._extract_listing_date(_market(created=1600000000000))
        assert date == datetime.fromtimestamp(1600000000, tz=UTC)
        assert source == "exchange"

    def test_binance_list_time_field(self) -> None:
        """Binance's info.listTime millisecond timestamp is used."""
        date, source = ListingCollector._extract_listing_date(
            _market(info={"listTime": "1600000000000"})
        )
        assert date == datetime.fromtimestamp(1600000000, tz=UTC)
        assert source == "exchange"

    def test_iso_created_at_field(self) -> None:
        """An ISO-8601 info.created_at string is parsed."""
        date, source = ListingCollector._extract_listing_date(
            _market(info={"created_at": "2021-05-04T00:00:00+00:00"})
        )
        assert date == datetime(2021, 5, 4, tzinfo=UTC)
        assert source == "exchange"

    def test_created_takes_precedence_over_info(self) -> None:
        """The CCXT-level field wins over exchange-specific info fields."""
        date, source = ListingCollector._extract_listing_date(
            _market(created=1600000000000, info={"listTime": "1700000000000"})
        )
        assert date == datetime.fromtimestamp(1600000000, tz=UTC)
        assert source == "exchange"

    def test_missing_date_falls_back_to_now(self) -> None:
        """With no usable field the fallback is now(UTC), flagged as such."""
        before = datetime.now(UTC)
        date, source = ListingCollector._extract_listing_date(_market())
        after = datetime.now(UTC)
        assert before <= date <= after
        assert source == "fallback_now"

    def test_unparseable_values_fall_back(self) -> None:
        """Garbage in every candidate field still yields a flagged fallback."""
        _, source = ListingCollector._extract_listing_date(
            _market(created="not-a-number", info={"listTime": "nope", "created_at": "nope"})
        )
        assert source == "fallback_now"

    def test_non_dict_info_falls_back(self) -> None:
        """A non-dict info payload does not raise; it falls back."""
        _, source = ListingCollector._extract_listing_date(_market(info="unexpected"))
        assert source == "fallback_now"


class TestProvenanceReachesTheEvent:
    """Regression tests: the provenance recorded on the event must be truthful."""

    def test_fallback_date_is_reported_as_fallback(self) -> None:
        """A placeholder date must NOT be advertised as coming from the exchange.

        This is the regression guard for the original bug, where the flag was
        computed as ``"exchange" if listing_date != datetime.now(UTC) else
        "fallback_now"`` and therefore always evaluated to ``"exchange"``.
        """
        events = run_async(_collect([_market()]))
        assert len(events) == 1
        assert events[0].raw_data["listing_date_source"] == "fallback_now"

    def test_exchange_date_is_reported_as_exchange(self) -> None:
        """A genuine exchange-supplied date is advertised as such."""
        events = run_async(_collect([_market(info={"listTime": "1600000000000"})]))
        assert len(events) == 1
        assert events[0].raw_data["listing_date_source"] == "exchange"
        assert events[0].event_date == datetime.fromtimestamp(1600000000, tz=UTC)

    def test_inactive_market_also_reports_truthful_provenance(self) -> None:
        """The delisting branch carries the same honest provenance flag."""
        events = run_async(_collect([_market(active=False)]))
        assert len(events) == 1
        assert events[0].event_type == EventCategory.DELISTING
        assert events[0].raw_data["listing_date_source"] == "fallback_now"

    def test_mixed_markets_get_individual_provenance(self) -> None:
        """Provenance is per-market, not per-batch."""
        events = run_async(
            _collect(
                [
                    _market(symbol="AAA/USDT", base="AAA", created=1600000000000),
                    _market(symbol="BBB/USDT", base="BBB"),
                ]
            )
        )
        by_symbol = {event.token_symbol: event for event in events}
        assert by_symbol["AAA"].raw_data["listing_date_source"] == "exchange"
        assert by_symbol["BBB"].raw_data["listing_date_source"] == "fallback_now"


class TestEventConstruction:
    """Shape of the emitted ResearchEvent instances."""

    def test_active_market_yields_listing(self) -> None:
        """An active market becomes a LISTING event with 0.7 confidence."""
        events = run_async(_collect([_market(created=1600000000000)]))
        event = events[0]
        assert event.event_type == EventCategory.LISTING
        assert event.token_symbol == "FOO"
        assert event.source == "ccxt:binance"
        assert float(event.confidence) == 0.7
        assert event.raw_data["exchange"] == "binance"
        assert event.raw_data["symbol"] == "FOO/USDT"

    def test_inactive_market_yields_delisting(self) -> None:
        """An inactive market becomes a DELISTING event with 0.5 confidence."""
        events = run_async(_collect([_market(active=False, created=1600000000000)]))
        event = events[0]
        assert event.event_type == EventCategory.DELISTING
        assert float(event.confidence) == 0.5

    def test_markets_without_base_or_symbol_are_skipped(self) -> None:
        """Incomplete market entries are ignored rather than yielding junk."""
        events = run_async(
            _collect(
                [
                    _market(base=""),
                    _market(symbol=""),
                    _market(symbol="OK/USDT", base="OK"),
                ]
            )
        )
        assert [event.token_symbol for event in events] == ["OK"]

    def test_non_dict_market_entries_are_skipped(self) -> None:
        """A non-dict entry in the markets list does not break collection."""
        events = run_async(_collect(["garbage", _market(symbol="OK/USDT", base="OK")]))
        assert [event.token_symbol for event in events] == ["OK"]

    def test_unknown_exchange_yields_nothing(self) -> None:
        """An exchange CCXT does not implement yields no events and no exception."""

        async def drain() -> list:
            with _patch_exchange("nosuchexchange", None):
                return await _drain(ListingCollector(), "nosuchexchange")

        assert run_async(drain()) == []

    def test_fetch_failure_is_swallowed_and_connection_closed(self) -> None:
        """A CCXT failure yields no events but still closes the connection."""
        instance = _fake_exchange(error=RuntimeError("exchange down"))

        async def drain() -> list:
            with _patch_exchange("binance", MagicMock(return_value=instance)):
                return await _drain(ListingCollector())

        assert run_async(drain()) == []
        instance.close.assert_awaited_once()


class TestCollectBatch:
    """Batching behaviour used by the backfill engine."""

    @staticmethod
    def _batch_sizes(market_count: int) -> list[int]:
        """Collect ``market_count`` markets in batches and return batch sizes."""
        instance = _fake_exchange(
            [_market(symbol=f"T{i}/USDT", base=f"T{i}") for i in range(market_count)]
        )
        collector = ListingCollector()

        async def drain() -> list[int]:
            with _patch_exchange("binance", MagicMock(return_value=instance)):
                return [
                    len(batch)
                    async for batch in collector.collect_batch("binance", RANGE_START, RANGE_END)
                ]

        return run_async(drain())

    def test_single_partial_batch(self) -> None:
        """Fewer than batch_size events produce one trailing batch."""
        assert self._batch_sizes(3) == [3]

    def test_no_markets_yields_no_batches(self) -> None:
        """An empty market list yields no batches at all."""
        assert self._batch_sizes(0) == []

    def test_full_batches_are_flushed_at_the_boundary(self) -> None:
        """601 events split into a 500-event batch and a 101-event remainder."""
        assert self._batch_sizes(601) == [500, 101]


class TestDocumentedDateRangeLimitation:
    """Pin the known, deferred limitation so it cannot regress silently.

    ``collect()`` accepts start_date / end_date but cannot honour them:
    CCXT's ``fetch_markets()`` returns only the exchange's current state and
    exposes no historical window. See TECH_DEBT.md (TD-05). These assertions
    document the behaviour rather than endorse it; when a supplementary
    historical source is added, they are expected to be replaced by real
    range-filtering assertions.
    """

    def test_events_outside_the_requested_range_are_still_emitted(self) -> None:
        """A 2020 listing is returned for a 2024 request: the range is ignored."""
        events = run_async(_collect([_market(created=1600000000000)]))
        assert len(events) == 1
        # 2020-09-13, far outside the requested 2024-01-01 .. 2024-06-30 window.
        assert events[0].event_date < datetime(2024, 1, 1, tzinfo=UTC)

    def test_fallback_dates_ignore_the_requested_range_too(self) -> None:
        """The fallback stamps now(), also outside the requested window."""
        events = run_async(_collect([_market()]))
        assert events[0].event_date > datetime(2024, 6, 30, tzinfo=UTC)
        assert events[0].raw_data["listing_date_source"] == "fallback_now"
