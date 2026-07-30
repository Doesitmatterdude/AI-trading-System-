"""Unit tests for the Search Engine.

Tests cover:
- Filter by exchange
- Filter by event type
- Combined filters
- Pagination (offset/limit)
- Market condition filter
- Min gain filter

All tests use run_async() + mock pattern.
This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from hermes.plugins.research_engine.models import (
    EventCategory,
    SearchQuery,
    SearchResult,
)
from hermes.plugins.research_engine.search import SearchEngine


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _make_mock_event_record(
    event_type: str = "listing",
    token_symbol: str = "BTC",
    title: str = "Test Event",
    exchange: str = "binance",
) -> MagicMock:
    """Create a mock ORM event record."""
    record = MagicMock()
    record.id = uuid.uuid4()
    record.event_type = event_type
    record.token_symbol = token_symbol
    record.title = title
    record.description = None
    record.event_date = datetime(2024, 1, 15, tzinfo=UTC)
    record.source = "test"
    record.confidence = Decimal("0.9")
    record.raw_data = {"exchange": exchange}
    return record


class TestSearchEngine:
    """Test the SearchEngine class."""

    def test_search_by_exchange(self) -> None:
        """Test that search filters by exchange via event_type."""

        async def _test() -> None:
            engine = SearchEngine(session_factory=None)

            mock_records = [
                _make_mock_event_record(
                    event_type="listing",
                    token_symbol="BTC",
                    title="BTC on Binance",
                    exchange="binance",
                ),
            ]

            mock_scalars = MagicMock()
            mock_scalars.all = MagicMock(return_value=mock_records)

            mock_result = MagicMock()
            mock_result.scalars = MagicMock(return_value=mock_scalars)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.search.get_session",
                return_value=mock_session_ctx,
            ):
                query = SearchQuery(
                    exchanges=["binance"],
                    event_types=[EventCategory.LISTING],
                )
                result = await engine.search(query)

            assert isinstance(result, SearchResult)
            assert len(result.events) == 1
            assert result.events[0].token_symbol == "BTC"

        run_async(_test())

    def test_search_by_event_type(self) -> None:
        """Test that search filters by event type."""

        async def _test() -> None:
            engine = SearchEngine(session_factory=None)

            mock_records = [
                _make_mock_event_record(
                    event_type="token_burn",
                    token_symbol="BNB",
                    title="BNB token burn",
                ),
            ]

            mock_scalars = MagicMock()
            mock_scalars.all = MagicMock(return_value=mock_records)

            mock_result = MagicMock()
            mock_result.scalars = MagicMock(return_value=mock_scalars)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.search.get_session",
                return_value=mock_session_ctx,
            ):
                query = SearchQuery(
                    event_types=[EventCategory.TOKEN_BURN],
                )
                result = await engine.search(query)

            assert isinstance(result, SearchResult)
            assert len(result.events) == 1
            assert result.events[0].event_type == EventCategory.TOKEN_BURN

        run_async(_test())

    def test_combined_filters(self) -> None:
        """Test search with multiple filter types combined."""

        async def _test() -> None:
            engine = SearchEngine(session_factory=None)

            mock_records = [
                _make_mock_event_record(
                    event_type="listing",
                    token_symbol="ETH",
                    title="ETH on Coinbase",
                ),
            ]

            mock_scalars = MagicMock()
            mock_scalars.all = MagicMock(return_value=mock_records)

            mock_result = MagicMock()
            mock_result.scalars = MagicMock(return_value=mock_scalars)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.search.get_session",
                return_value=mock_session_ctx,
            ):
                query = SearchQuery(
                    event_types=[EventCategory.LISTING],
                    token_symbols=["ETH"],
                    start_date=datetime(2024, 1, 1, tzinfo=UTC),
                    end_date=datetime(2024, 12, 31, tzinfo=UTC),
                )
                result = await engine.search(query)

            assert isinstance(result, SearchResult)
            assert len(result.events) == 1
            assert result.events[0].token_symbol == "ETH"

            # Verify execute was called (queries built with multiple filters)
            assert mock_session.execute.called

        run_async(_test())

    def test_pagination_offset_limit(self) -> None:
        """Test that pagination via offset and limit works."""

        async def _test() -> None:
            engine = SearchEngine(session_factory=None)

            # Return 2 records to simulate page of results
            mock_records = [
                _make_mock_event_record(token_symbol="SOL"),
                _make_mock_event_record(token_symbol="DOT"),
            ]

            mock_scalars = MagicMock()
            mock_scalars.all = MagicMock(return_value=mock_records)

            mock_result = MagicMock()
            mock_result.scalars = MagicMock(return_value=mock_scalars)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.search.get_session",
                return_value=mock_session_ctx,
            ):
                query = SearchQuery(
                    limit=2,
                    offset=10,
                )
                result = await engine.search(query)

            assert isinstance(result, SearchResult)
            assert len(result.events) == 2
            # Verify pagination was applied
            assert result.query is not None
            assert result.query.offset == 10
            assert result.query.limit == 2

        run_async(_test())

    def test_market_condition_filter(self) -> None:
        """Test search by market condition (btc_trend)."""

        async def _test() -> None:
            engine = SearchEngine(session_factory=None)

            mock_records = [
                _make_mock_event_record(
                    event_type="listing",
                    token_symbol="AVAX",
                    title="AVAX listing during bull",
                ),
            ]

            mock_scalars = MagicMock()
            mock_scalars.all = MagicMock(return_value=mock_records)

            mock_result = MagicMock()
            mock_result.scalars = MagicMock(return_value=mock_scalars)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.search.get_session",
                return_value=mock_session_ctx,
            ):
                result = await engine.search_by_market_condition(
                    btc_trend="bullish", limit=50, offset=0
                )

            assert isinstance(result, SearchResult)
            assert len(result.events) == 1
            assert result.events[0].token_symbol == "AVAX"

        run_async(_test())

    def test_min_gain_filter(self) -> None:
        """Test search for listings with minimum gain percentage."""

        async def _test() -> None:
            engine = SearchEngine(session_factory=None)

            mock_record = MagicMock()
            mock_record.token_symbol = "PEPE"
            mock_record.exchange = "binance"
            mock_record.source = "test"
            mock_record.confidence = Decimal("0.8")
            mock_record.trading_start = datetime(2024, 1, 15, tzinfo=UTC)
            mock_record.price_24h = Decimal("45.5")

            mock_scalars = MagicMock()
            mock_scalars.all = MagicMock(return_value=[mock_record])

            mock_result = MagicMock()
            mock_result.scalars = MagicMock(return_value=mock_scalars)

            mock_session = AsyncMock()
            mock_session.execute = AsyncMock(return_value=mock_result)
            mock_session.commit = AsyncMock()
            mock_session.rollback = AsyncMock()

            mock_session_ctx = AsyncMock()
            mock_session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_ctx.__aexit__ = AsyncMock(return_value=False)

            with patch(
                "hermes.plugins.research_engine.search.get_session",
                return_value=mock_session_ctx,
            ):
                result = await engine.search_listings_by_min_gain(
                    min_gain_pct=30.0, limit=50, offset=0
                )

            assert isinstance(result, SearchResult)
            assert len(result.events) == 1
            assert result.events[0].token_symbol == "PEPE"

        run_async(_test())

    def test_search_result_has_more(self) -> None:
        """Test that SearchResult.has_more works correctly."""
        query = SearchQuery(limit=10, offset=0)
        result = SearchResult(events=[], total_count=25, query=query)
        assert result.has_more is True

        query2 = SearchQuery(limit=10, offset=20)
        result2 = SearchResult(events=[], total_count=25, query=query2)
        assert result2.has_more is False
