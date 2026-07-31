# Hermes Crypto Intelligence Platform - Architecture

## System Overview

Hermes is an AI-powered Crypto Event Intelligence Platform that detects market-moving events,
compares them with historical events, estimates probabilities, and notifies the user via
Telegram alerts. It is **NOT** an automated trading bot. All trading decisions require
human approval.

The platform is built on a modular plugin architecture where Hermes Core provides the
framework and each functional component is implemented as an independent plugin.

## Plugin Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         Hermes Core                                  │
│                   (Framework & Plugin Manager)                        │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
│  │ Exchange Monitor  │  │Event Intelligence│  │Market Intelligence│  │
│  │                  │  │                  │  │                  │  │
│  │ - CCXT           │  │ - RSS Feeds      │  │ - Price Tracker  │  │
│  │ - Listing Detect │  │ - Web Scraping   │  │ - Volume Tracker │  │
│  │ - Rate Limiting  │  │ - feedparser     │  │ - pandas-ta      │  │
│  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘  │
│           │                      │                      │            │
│           ▼                      ▼                      ▼            │
│  ┌───────────────────────────────────────────────────────────────┐  │
│  │                    Historical Database                         │  │
│  │                      (PostgreSQL)                              │  │
│  │  tokens | events | prices | volumes | predictions | alerts    │  │
│  └───────────────────────────────┬───────────────────────────────┘  │
│                                  │                                   │
│                                  ▼                                   │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │                    AI Decision Engine                          │   │
│  │         (Historical Comparison + Probability Scoring)         │   │
│  │              LLM used ONLY for reasoning (<5%)                │   │
│  └──────────────────────────────┬───────────────────────────────┘   │
│                                  │                                   │
│           ┌──────────────────────┼──────────────────────┐           │
│           ▼                                             ▼           │
│  ┌──────────────────┐                        ┌──────────────────┐  │
│  │Telegram Alert    │                        │    Dashboard      │  │
│  │Agent             │                        │   (Web UI)        │  │
│  │                  │                        │                   │  │
│  │ - Notifications  │                        │ - Event Feed      │  │
│  │ - User Commands  │                        │ - Analytics       │  │
│  │ - Human Approval │                        │ - Monitoring      │  │
│  └──────────────────┘                        └──────────────────┘  │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

## Component Descriptions

### Exchange Monitor

Monitors major cryptocurrency exchanges for new token listings, delistings, and trading
pair updates using the CCXT library.

- **Technology**: CCXT (unified exchange API)
- **Exchanges**: Binance, Bitget, KuCoin, Bybit, OKX, Gate.io, Bithumb, MEXC
- **Functions**: Listing detection, delisting detection, trading pair monitoring
- **Schedule**: Polling at configurable intervals with rate limiting
- **NO LLM**: All operations are deterministic

### Event Intelligence

Collects and categorizes crypto events from multiple free data sources.

- **Technology**: feedparser (RSS), BeautifulSoup (HTML), Playwright (dynamic pages)
- **Sources**: Official blogs, GitHub releases, project websites, CoinGecko, RSS feeds
- **Events Detected**:
  - Token unlocks
  - Token burns
  - Mainnet launches
  - Partnerships
  - Governance proposals
  - Major news
- **NO LLM**: Parsing and categorization use deterministic rules

### Market Intelligence

Tracks price movements and volume changes across monitored tokens.

- **Technology**: CCXT (market data), pandas-ta (technical indicators)
- **Functions**: Price tracking, volume analysis, technical indicator calculation
- **Data**: OHLCV candles, order book snapshots, trade history
- **NO LLM**: All calculations are mathematical/statistical

### Historical Database

Stores all events, prices, volumes, and predictions for comparison and backtesting.

- **Technology**: PostgreSQL, SQLAlchemy (async with asyncpg)
- **Schema**: 12 tables covering tokens, events, market data, and predictions
- **Features**: Full audit trail with timestamps, efficient time-series queries
- **NO LLM**: Pure data storage and retrieval

### AI Decision Engine

The only component that uses LLM reasoning. Compares current events with historical
patterns and generates probability scores.

- **Technology**: LLM API (smallest capable model)
- **Functions**:
  - Historical event comparison
  - Probability score estimation
  - Risk explanation generation
  - Report generation
- **LLM ALLOWED**: This is the designated LLM zone
- **Constraint**: LLM calls must be less than 5% of total workflow execution

### Telegram Alert Agent

Delivers notifications to users and receives human approval commands.

- **Technology**: python-telegram-bot
- **Functions**:
  - Event notifications with context
  - Probability scores and risk summaries
  - User command processing
  - Human approval workflow
- **NO LLM**: Message formatting and delivery are deterministic

### Dashboard

Web-based monitoring interface for visualizing events, analytics, and system status.

- **Technology**: FastAPI (backend), React or HTMX (frontend)
- **Functions**:
  - Real-time event feed
  - Historical analytics
  - System health monitoring
  - Configuration management
- **NO LLM**: UI rendering and data presentation are deterministic

## Data Flow

```
1. Data Collection (Deterministic)
   ├── Exchange Monitor → New listings, delistings
   ├── Event Intelligence → Token events, partnerships, governance
   └── Market Intelligence → Prices, volumes, indicators

2. Storage (Deterministic)
   └── All data → PostgreSQL Historical Database

3. Analysis (Hybrid)
   ├── Statistical comparison → Python (deterministic)
   ├── Pattern matching → Python (deterministic)
   └── Reasoning & explanation → LLM (<5% of operations)

4. Output (Deterministic)
   ├── Telegram alerts → User notification
   └── Dashboard → Visual representation
```

## LLM Usage Policy

### Budget Constraint

LLM usage must account for **less than 5%** of total workflow execution. The system
currently operates with approximately 1900 AI credits remaining. Every LLM call must
be justified and logged.

### Design Principle

Use the **smallest model capable** of the task. Never use expensive models for tasks
that deterministic programming can handle.

### NO LLM Zones

The following components must NEVER use LLM calls:

| Component | Reason |
|-----------|--------|
| Exchange Monitor | CCXT handles all exchange API interactions |
| Price Monitor | Mathematical calculations only |
| Volume Monitor | Statistical computations only |
| RSS Parser | feedparser handles parsing deterministically |
| Database | SQL queries are deterministic |
| Technical Indicators | pandas-ta computes all indicators |
| Backtesting | Freqtrade + VectorBT handle backtesting |
| Scheduler | Cron-style scheduling is deterministic |
| Telegram | Message formatting and delivery are deterministic |

### LLM Zones (Allowed)

The following components may use LLM calls within the 5% budget:

| Component | Use Case |
|-----------|----------|
| AI Decision Engine | Historical event comparison and reasoning |
| Historical Comparison | Pattern matching explanation when statistical methods are insufficient |
| Risk Explanation | Generating human-readable risk assessments |
| Report Generation | Summarizing complex multi-event scenarios |

### LLM Call Requirements

Every LLM call must:

1. Be logged with timestamp, model used, token count, and cost
2. Have a deterministic fallback if the LLM is unavailable
3. Cache results to avoid duplicate calls for identical inputs
4. Use structured prompts to minimize token usage
5. Be justified in code comments explaining why deterministic logic is insufficient

### LLM Foundation (Stage 4A)

`src/hermes/llm/` is the cost-control layer, built before anything that spends credits.
It is **the only place a vendor SDK may appear**: `anthropic` may be named only in
`hermes/llm/anthropic_provider.py` and `openai` only in
`hermes/llm/openai_provider.py`, in both cases imported lazily inside the method that
needs it. The SDKs are an optional `llm` extra in `pyproject.toml`, so neither CI nor
the development sandbox installs them.

| Module | Responsibility |
|--------|----------------|
| `router.py` | `ModelTier` / `TaskType` / `CallContext`, the task-to-tier map, escalation, and the loop/polling/scheduled prohibition |
| `provider.py` | `LLMProvider` ABC, `MockProvider`, `LLMRequest` / `LLMResponse`, `compute_cache_key()` |
| `anthropic_provider.py`, `openai_provider.py` | Real backends, lazy SDK import, price tables |
| `prompts.py` | Versioned slot-filled templates, grounding instruction, Stage 3C `Explanation` seam |
| `cache.py` | `LLMCache` ABC plus in-memory TTL + LRU implementation |
| `budget.py` | Latching credit breaker, warning thresholds, protected reserve, `MetricsRegistry` metrics |
| `fallback.py` | Deterministic LLM-free renderer (requirement #2 above) |

Enforced in code, not by convention: the smallest capable tier per task (LARGE is
unreachable without a logged escalation), refusal of LLM calls from loops, polling jobs,
scheduled tasks and background tasks at both the router and the provider, and a hard
credit cap that raises rather than warns.

Configuration is the `HERMES_LLM_*` block in `src/hermes/core/config.py`;
`HERMES_LLM_ENABLED` defaults to `false` and `HERMES_LLM_PROVIDER` to `mock`, so a
fresh deployment spends nothing until switched on. See
`docs/adr/ADR-017-llm-provider-abstraction.md` and
`docs/adr/ADR-018-model-routing-and-cost-control.md`.

Stage 4A adds the *ability* to call an LLM under strict cost control. It moves no
existing deterministic logic into an LLM path: everything under
`src/hermes/plugins/research_engine/` remains a NO LLM zone.

## Technology Stack

| Category | Technology |
|----------|-----------|
| Language | Python 3.12 |
| Async | asyncio + aiohttp |
| Exchange API | CCXT |
| Web Scraping | Playwright, BeautifulSoup |
| RSS Parsing | feedparser |
| Database | PostgreSQL + SQLAlchemy (async) |
| Technical Analysis | pandas-ta |
| Backtesting | Freqtrade, VectorBT |
| Messaging | python-telegram-bot |
| API Framework | FastAPI |
| Testing | pytest, pytest-asyncio |
| Linting | ruff, black, mypy |
| Configuration | pydantic-settings, .env files |
| Containerization | Docker, Docker Compose |
