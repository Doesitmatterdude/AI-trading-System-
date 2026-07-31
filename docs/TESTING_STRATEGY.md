# Hermes Crypto Intelligence Platform - Testing Strategy

## Overview

Testing is a first-class concern for Hermes. The platform interacts with external APIs,
databases, and LLM services, making robust testing essential for reliability and
cost control.

## Test Framework

- **Framework**: pytest
- **Async Support**: pytest-asyncio
- **Coverage**: pytest-cov
- **Mocking**: unittest.mock + pytest-mock
- **Fixtures**: Shared via conftest.py at each test level

## Test Structure

```
tests/
├── conftest.py                 # Global fixtures (DB sessions, mock clients)
├── unit/
│   ├── conftest.py             # Unit-specific fixtures
│   ├── test_exchange_monitor.py
│   ├── test_event_intelligence.py
│   ├── test_market_intelligence.py
│   ├── test_database_models.py
│   ├── test_decision_engine.py
│   └── test_telegram_agent.py
├── llm/                        # Stage 4A: network blocked by autouse fixture,
│   ├── conftest.py             #   MockProvider only, zero credit cost
│   ├── test_no_network.py
│   ├── test_router.py
│   ├── test_provider.py
│   ├── test_real_providers.py
│   ├── test_prompts.py
│   ├── test_cache.py
│   ├── test_budget.py
│   ├── test_fallback.py
│   ├── test_llm_end_to_end.py
│   └── test_secret_hygiene.py
├── integration/
│   ├── conftest.py             # Integration-specific fixtures (real DB)
│   ├── test_exchange_api.py
│   ├── test_database_operations.py
│   ├── test_event_pipeline.py
│   └── test_alert_delivery.py
└── fixtures/
    ├── exchange_responses/     # Saved API responses
    ├── rss_feeds/              # Sample RSS data
    └── events/                 # Sample event data
```

## Unit Tests

### Principles

- Test one function or method per test
- No external dependencies (no network, no database)
- Fast execution (under 5 seconds for entire unit suite)
- Use mocks for all external interactions

### Example: Testing Exchange Monitor

```python
import pytest
from unittest.mock import AsyncMock, patch
from hermes.plugins.exchange_monitor import ExchangeMonitor


@pytest.fixture
def mock_ccxt_exchange():
    """Mock CCXT exchange with predefined market data."""
    exchange = AsyncMock()
    exchange.fetch_markets.return_value = [
        {"symbol": "BTC/USDT", "active": True},
        {"symbol": "NEW_TOKEN/USDT", "active": True},
    ]
    return exchange


@pytest.mark.asyncio
async def test_detect_new_listing(mock_ccxt_exchange):
    """Verify new listing detection against known market state."""
    monitor = ExchangeMonitor(exchange=mock_ccxt_exchange)
    monitor.known_markets = {"BTC/USDT"}

    new_listings = await monitor.check_for_new_listings()

    assert len(new_listings) == 1
    assert new_listings[0]["symbol"] == "NEW_TOKEN/USDT"
```

### Example: Testing Event Intelligence

```python
import pytest
from hermes.plugins.event_intelligence import EventParser


@pytest.fixture
def sample_rss_entry():
    """Sample RSS feed entry for testing."""
    return {
        "title": "Token XYZ Mainnet Launch",
        "link": "https://example.com/xyz-mainnet",
        "published": "2024-01-15T10:00:00Z",
        "summary": "XYZ announces mainnet launch on January 20th.",
    }


def test_parse_mainnet_event(sample_rss_entry):
    """Verify mainnet event parsing from RSS entry."""
    parser = EventParser()
    event = parser.parse_entry(sample_rss_entry)

    assert event.event_type == "mainnet_launch"
    assert event.token_symbol == "XYZ"
    assert event.source_url == "https://example.com/xyz-mainnet"
```

## Integration Tests

### Principles

- Test component interactions (DB writes, API calls)
- Use real PostgreSQL (via Docker) for database tests
- Use recorded HTTP responses for exchange API tests
- Slower execution allowed (under 60 seconds for suite)
- Isolated per test (database transactions rolled back)

### Database Integration

```python
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from hermes.database.models import Token, Event


@pytest.fixture
async def db_session(async_engine):
    """Provide a transactional database session for testing."""
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(async_engine) as session:
        yield session
        await session.rollback()


@pytest.mark.asyncio
async def test_create_event_with_token(db_session):
    """Verify event creation with foreign key to token."""
    token = Token(symbol="BTC", name="Bitcoin")
    db_session.add(token)
    await db_session.flush()

    event = Event(
        token_id=token.id,
        event_type="exchange_listing",
        title="BTC listed on NewExchange",
    )
    db_session.add(event)
    await db_session.flush()

    assert event.id is not None
    assert event.token_id == token.id
```

## Mocking Strategy

### External API Mocking

All external API calls are mocked in unit tests. Integration tests may use
recorded responses.

| External Service | Mock Method |
|-----------------|-------------|
| CCXT Exchanges | `unittest.mock.AsyncMock` |
| RSS Feeds | Fixture files in `tests/fixtures/rss_feeds/` |
| Web Pages | Fixture files in `tests/fixtures/` |
| Telegram API | `unittest.mock.AsyncMock` |
| LLM API | `unittest.mock.AsyncMock` with predefined responses |
| PostgreSQL | SQLite in-memory (unit), Docker PostgreSQL (integration) |

### Response Recording

For regression testing, record real API responses:

```python
# Record responses during development (not in CI)
# Store in tests/fixtures/exchange_responses/

# Example fixture file: tests/fixtures/exchange_responses/binance_markets.json
# Contains the full response from ccxt.binance.fetch_markets()
```

### LLM Mock Strategy

Since LLM calls are expensive and non-deterministic, all tests use mocked responses:

```python
@pytest.fixture
def mock_llm_response():
    """Predefined LLM response for decision engine tests."""
    return {
        "prediction": "bullish",
        "confidence": 0.72,
        "reasoning": "Historical pattern matches 3 similar events...",
        "similar_events": [
            {"event_id": 123, "similarity": 0.85},
            {"event_id": 456, "similarity": 0.71},
        ],
    }
```

#### tests/llm/ - enforced offline, MockProvider only (Stage 4A)

Every test under `tests/llm/` uses `hermes.llm.provider.MockProvider`, whose
`cost_usd` is hard-coded to `0.0`. That is not left to convention:

- `tests/llm/conftest.py` installs an **autouse, function-scoped** fixture that patches
  `socket.socket.connect`, `socket.socket.connect_ex` and `socket.create_connection` to
  raise `AssertionError("network access is forbidden in LLM tests")`. A real provider
  accidentally wired into a test fails loudly instead of spending credits.
  `tests/llm/test_no_network.py` proves the guard bites.
- The same conftest clears the `get_settings` `lru_cache` around every test, so a
  `HERMES_LLM_*` environment override cannot leak into another test.
- The vendor SDKs are an optional `llm` extra and are not installed in CI, so
  `AnthropicProvider` / `OpenAIProvider` raise `RuntimeError` before any network use.
  Their behaviour is asserted structurally (AST scan for lazy imports, signature scan
  for credential parameters, exact price-table arithmetic), never by a live call.
- Log assertions use a `RecordingLogger` that replaces a module's `logger`, rather than
  `caplog`. Under the offline `structlog` stub, records reach stdlib logging; an
  unconfigured real `structlog` in CI writes to stdout instead. Patching the module
  logger asserts the production call site in both environments. `caplog` is still used
  for negative assertions, which hold either way.

What still requires a real provider, an installed SDK, a live key or CI is listed in
`docs/adr/ADR-017-llm-provider-abstraction.md` under Consequences.

## Test Fixtures

### Global Fixtures (tests/conftest.py)

```python
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession


@pytest.fixture(scope="session")
def event_loop():
    """Create an event loop for the test session."""
    import asyncio
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
async def async_engine():
    """Create async database engine for testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )
    yield engine
    await engine.dispose()


@pytest.fixture
def sample_token_data():
    """Standard token data for testing."""
    return {
        "symbol": "TEST",
        "name": "Test Token",
        "coingecko_id": "test-token",
        "is_active": True,
    }
```

### Exchange Response Fixtures

Store real API responses as JSON files for consistent test data:

```
tests/fixtures/exchange_responses/
├── binance_markets.json
├── bybit_markets.json
├── kucoin_markets.json
├── okx_markets.json
└── gate_markets.json
```

## CI Pipeline

### Recommended Pipeline Stages

```yaml
# .github/workflows/ci.yml
name: CI Pipeline

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e '.[dev]'
      - run: ruff check src/ tests/
      - run: black --check src/ tests/

  typecheck:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e '.[dev]'
      - run: mypy src/

  unit-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e '.[dev]'
      - run: pytest tests/unit/ -v --cov=hermes --cov-report=xml
      - uses: codecov/codecov-action@v4

  integration-tests:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:15
        env:
          POSTGRES_USER: hermes
          POSTGRES_PASSWORD: hermes_password
          POSTGRES_DB: hermes_db
        ports:
          - 5432:5432
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e '.[dev]'
      - run: pytest tests/integration/ -v
        env:
          DATABASE_URL: postgresql+asyncpg://hermes:hermes_password@localhost:5432/hermes_db
```

### Test Commands Summary

| Command | Purpose |
|---------|---------|
| `pytest tests/` | Run all tests |
| `pytest tests/unit/` | Run only unit tests |
| `pytest tests/integration/` | Run only integration tests |
| `pytest -v` | Verbose output |
| `pytest --cov=hermes` | With coverage measurement |
| `pytest --cov-report=html` | Generate HTML coverage report |
| `pytest -x` | Stop on first failure |
| `pytest -k "test_exchange"` | Run tests matching pattern |
| `pytest --timeout=30` | Set test timeout |

## Coverage Targets

| Module | Minimum Coverage |
|--------|-----------------|
| hermes.core | 90% |
| hermes.plugins.exchange_monitor | 85% |
| hermes.plugins.event_intelligence | 80% |
| hermes.plugins.market_intelligence | 80% |
| hermes.database | 90% |
| hermes.api | 75% |
| Overall | 80% |

## Best Practices

1. **Write tests first** for new features (TDD encouraged)
2. **Never mock what you own** - mock external boundaries only
3. **One assertion per test** where practical for clear failure messages
4. **Use descriptive test names** that explain the expected behavior
5. **Keep fixtures minimal** - only set up what the test needs
6. **No sleep() in tests** - use async event waiting or mocked time
7. **Isolate tests** - no test should depend on another test's outcome
8. **Test edge cases** - empty results, rate limits, network errors, timeouts
9. **Pin fixture data** - use known data, not random/generated data
10. **Track flaky tests** - investigate and fix non-deterministic failures immediately
