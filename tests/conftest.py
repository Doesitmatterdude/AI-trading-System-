"""Pytest configuration and shared fixtures for Hermes tests.

Fixtures require sqlalchemy and aiosqlite to be installed.
Structure tests in test_structure.py can run without these dependencies.
"""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal

import pytest

try:
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    from hermes.database.models import (
        Alert,
        Base,
        Event,
        ExchangeListing,
        Token,
    )

    HAS_SQLALCHEMY = True
except ImportError:
    HAS_SQLALCHEMY = False

requires_sqlalchemy = pytest.mark.skipif(
    not HAS_SQLALCHEMY, reason="sqlalchemy not installed"
)


@pytest.fixture
async def async_engine():
    """Create an async in-memory SQLite engine for testing."""
    if not HAS_SQLALCHEMY:
        pytest.skip("sqlalchemy and aiosqlite required")

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()


@pytest.fixture
async def session_factory(async_engine) -> "async_sessionmaker[AsyncSession]":
    """Create a session factory bound to the test engine."""
    return async_sessionmaker(
        async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@pytest.fixture
async def session(session_factory) -> AsyncGenerator["AsyncSession", None]:
    """Provide a transactional test session that rolls back after the test."""
    async with session_factory() as sess:
        yield sess


@pytest.fixture
def sample_token() -> "Token":
    """Create a sample Token instance for testing."""
    if not HAS_SQLALCHEMY:
        pytest.skip("sqlalchemy required")
    return Token(
        symbol="BTC",
        name="Bitcoin",
        slug="bitcoin",
        coingecko_id="bitcoin",
        is_active=True,
        market_cap_rank=1,
        category="cryptocurrency",
    )


@pytest.fixture
def sample_event() -> "Event":
    """Create a sample Event instance for testing."""
    if not HAS_SQLALCHEMY:
        pytest.skip("sqlalchemy required")
    return Event(
        event_type="listing",
        title="BTC listed on new exchange",
        description="Bitcoin has been listed on a new exchange.",
        source="exchange_monitor",
        severity="high",
        confidence_score=Decimal("0.9500"),
        is_processed=False,
        event_date=datetime.now(UTC),
    )


@pytest.fixture
def sample_exchange_listing() -> "ExchangeListing":
    """Create a sample ExchangeListing instance for testing."""
    if not HAS_SQLALCHEMY:
        pytest.skip("sqlalchemy required")
    return ExchangeListing(
        exchange="binance",
        trading_pair="BTC/USDT",
        listing_type="new",
        listing_date=datetime.now(UTC),
        is_active=True,
        spot_enabled=True,
        futures_enabled=True,
        leverage_max=125,
    )


@pytest.fixture
def sample_alert() -> "Alert":
    """Create a sample Alert instance for testing."""
    if not HAS_SQLALCHEMY:
        pytest.skip("sqlalchemy required")
    return Alert(
        alert_type="new_listing",
        channel="telegram",
        title="New Listing Alert",
        message="BTC/USDT has been listed on Binance",
        severity="high",
        confidence_score=Decimal("0.9500"),
        is_sent=False,
    )
