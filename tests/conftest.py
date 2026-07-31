"""Pytest configuration and shared fixtures for Hermes tests.

Third-party dependencies that are missing from the environment are replaced by
the stubs in ``tests/stubs.py`` *before* any hermes module is imported. Hermes's
own modules are never stubbed -- tests always assert against production code.

Consequences of a stubbed run (see ``docs/adr/ADR-016-test-execution-strategy.md``):

* Pure-logic tests (research engines, detectors, validation) run for real.
* ``integration``-marked tests are skipped, because they would otherwise execute
  against fakes and report a meaningless pass.
* A warning header lists every stubbed package so the run cannot be mistaken for
  a fully verified one.
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import os
import sys
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

sys.path.insert(0, os.path.dirname(__file__))

from stubs import install_stubs  # noqa: E402

#: Third-party packages replaced by stubs for this session (empty == faithful run).
STUBBED_PACKAGES: list[str] = install_stubs()

#: True when pytest-asyncio is unavailable and coroutine tests need a fallback runner.
_NEEDS_ASYNC_FALLBACK = importlib.util.find_spec("pytest_asyncio") is None

from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from hermes.database.models import (  # noqa: E402
    Alert,
    Base,
    Event,
    ExchangeListing,
    Token,
)

requires_sqlalchemy = pytest.mark.skipif(
    "sqlalchemy" in STUBBED_PACKAGES, reason="real sqlalchemy not installed"
)


def pytest_report_header(config: pytest.Config) -> list[str]:
    """Announce loudly which third-party packages are stubbed."""
    if not STUBBED_PACKAGES:
        return ["dependencies: all real packages present (fully faithful run)"]
    lines = [f"WARNING: stubbed third-party package: {name}" for name in STUBBED_PACKAGES]
    lines.append(
        "WARNING: RUN IS PARTIALLY STUBBED - not a full verification. "
        "See docs/adr/ADR-016-test-execution-strategy.md"
    )
    return lines


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Auto-mark tests ``unit`` and skip ``integration`` tests while stubbed."""
    skip_integration = pytest.mark.skip(
        reason=f"integration test: stubbed in sandbox ({', '.join(STUBBED_PACKAGES)})"
    )
    for item in items:
        if item.get_closest_marker("integration") is None:
            item.add_marker(pytest.mark.unit)
        elif STUBBED_PACKAGES:
            item.add_marker(skip_integration)


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
    """Run coroutine tests via ``asyncio.run`` when pytest-asyncio is absent.

    In CI pytest-asyncio is installed and owns async tests, so this hook does
    nothing there.
    """
    if not _NEEDS_ASYNC_FALLBACK:
        return None
    func = pyfuncitem.obj
    if not inspect.iscoroutinefunction(func):
        return None
    kwargs = {name: pyfuncitem.funcargs[name] for name in pyfuncitem._fixtureinfo.argnames}
    asyncio.run(func(**kwargs))
    return True


@pytest.fixture
async def async_engine() -> AsyncGenerator[Any, None]:
    """Create an async in-memory SQLite engine for testing."""
    if "sqlalchemy" in STUBBED_PACKAGES:
        pytest.skip("real sqlalchemy and aiosqlite required")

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
async def session_factory(async_engine: Any) -> "async_sessionmaker[AsyncSession]":
    """Create a session factory bound to the test engine."""
    return async_sessionmaker(
        async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@pytest.fixture
async def session(session_factory: Any) -> AsyncGenerator["AsyncSession", None]:
    """Provide a transactional test session that rolls back after the test."""
    async with session_factory() as sess:
        yield sess


@pytest.fixture
def sample_token() -> "Token":
    """Create a sample Token instance for testing."""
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
    return Alert(
        alert_type="new_listing",
        channel="telegram",
        title="New Listing Alert",
        message="BTC/USDT has been listed on Binance",
        severity="high",
        confidence_score=Decimal("0.9500"),
        is_sent=False,
    )
