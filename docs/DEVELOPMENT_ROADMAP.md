# Hermes Crypto Intelligence Platform - Development Roadmap

## Overview

Development follows a 5-stage approach, building from infrastructure to intelligence.
Each stage produces working, testable functionality before moving to the next.

---

## Stage 1: Foundation

**Goal**: Establish the repository, infrastructure, and first data collector.

### Deliverables

- [x] Repository setup with proper structure
- [x] Documentation (Architecture, Schema, Roadmap, Installation, Testing)
- [ ] `pyproject.toml` with all dependencies
- [ ] Docker Compose configuration (PostgreSQL, Redis)
- [ ] PostgreSQL database initialization scripts
- [ ] Hermes Core plugin framework
- [ ] CCXT integration with exchange abstraction
- [ ] Exchange Monitor plugin (listing detection)
- [ ] Rate limiting and retry logic
- [ ] Basic configuration management (.env, pydantic-settings)
- [ ] Initial test suite with pytest

### Key Technologies

- Python 3.12, asyncio
- Docker, Docker Compose
- PostgreSQL
- CCXT
- pydantic-settings

### Acceptance Criteria

- Docker Compose starts PostgreSQL successfully
- Exchange Monitor detects new listings from at least 3 exchanges
- All unit tests pass
- Type checking passes with mypy
- Code passes ruff and black checks

---

## Stage 2: Data Collection

**Goal**: Build comprehensive market data collection for historical analysis.

### Deliverables

- [ ] Historical Price Collector (OHLCV data via CCXT)
- [ ] Historical Volume Collector (aggregated volume tracking)
- [ ] Event Intelligence plugin (RSS feeds, web scraping)
- [ ] Token unlock tracking
- [ ] Token burn detection
- [ ] Mainnet event monitoring
- [ ] Partnership announcement detection
- [ ] Governance event tracking
- [ ] Data normalization pipeline
- [ ] Scheduling system for periodic collection
- [ ] CoinGecko integration for token metadata

### Key Technologies

- CCXT (market data)
- feedparser (RSS)
- BeautifulSoup (HTML parsing)
- Playwright (dynamic pages)
- APScheduler or custom scheduler

### Acceptance Criteria

- Price data collected for top 100 tokens across multiple timeframes
- Volume data aggregated hourly and daily
- At least 5 event types detected from free sources
- Data stored correctly in PostgreSQL with proper timestamps
- Collection runs reliably on schedule without errors

---

## Stage 3: Backtesting Engine

**Goal**: Validate event-price correlations using historical data.

### Deliverables

- [ ] Freqtrade integration for strategy backtesting
- [ ] VectorBT integration for vectorized backtesting
- [ ] Event correlation analysis (event type vs price movement)
- [ ] Statistical significance testing
- [ ] Historical pattern library
- [ ] Backtest result storage and visualization
- [ ] Performance metrics (win rate, avg return, max drawdown)
- [ ] Event similarity scoring algorithm

### Key Technologies

- Freqtrade (strategy framework)
- VectorBT (vectorized backtesting)
- pandas, numpy
- scipy (statistical tests)
- pandas-ta (technical indicators)

### Acceptance Criteria

- Backtest runs on 6+ months of historical data
- Event-price correlations quantified for each event type
- Statistical confidence intervals calculated
- Results reproducible and stored in database
- No LLM calls in backtesting pipeline

---

## Stage 4: AI Decision Engine

**Goal**: Build the intelligent layer that compares events and generates predictions.

### Deliverables

- [ ] Historical event comparison system
- [ ] Probability scoring model
- [ ] Confidence calibration based on backtest results
- [x] LLM integration for reasoning (minimal, under 5% budget) — Stage 4A: vendor-neutral
      `hermes.llm` layer (ADR-017), smallest-capable-tier routing, versioned prompts,
      response cache, latching credit breaker (ADR-018). The Decision Engine that
      consumes it is Stage 4B and is **not** done.
- [x] Deterministic fallback for all LLM operations — `hermes.llm.fallback.render_explanation_deterministically`
- [ ] Prediction storage and tracking
- [ ] Model accuracy evaluation pipeline
- [ ] Telegram Alert Agent integration
- [ ] Alert formatting and delivery
- [ ] Human approval workflow

### Key Technologies

- LLM API (smallest capable model)
- Statistical modeling (Python)
- python-telegram-bot
- Caching (Redis)

### Acceptance Criteria

- Predictions generated for detected events within 60 seconds
- Confidence scores correlate with actual accuracy (calibration)
- LLM usage tracked and under 5% of total operations
- Telegram alerts delivered with context and confidence scores
- Human can approve/reject via Telegram commands
- All LLM calls logged with cost tracking

---

## Stage 5: Dashboard and Monitoring

**Goal**: Build the web interface for monitoring and analytics.

### Deliverables

- [ ] FastAPI backend with REST endpoints
- [ ] Real-time event feed (WebSocket or SSE)
- [ ] Historical analytics views
- [ ] Prediction accuracy dashboard
- [ ] System health monitoring
- [ ] Configuration management UI
- [ ] Alert history and user actions
- [ ] Performance metrics visualization
- [ ] Cost tracking dashboard (LLM usage)

### Key Technologies

- FastAPI
- HTMX or React (frontend)
- WebSocket/SSE for real-time updates
- Chart.js or Plotly for visualization

### Acceptance Criteria

- Dashboard loads and displays real-time events
- Historical analytics correctly aggregate data
- Prediction accuracy visible over time
- System health metrics (uptime, error rates) displayed
- LLM cost tracking visible

---

## Timeline Estimates

| Stage | Estimated Duration | Dependencies |
|-------|-------------------|--------------|
| Stage 1 | 1-2 weeks | None |
| Stage 2 | 2-3 weeks | Stage 1 |
| Stage 3 | 2-3 weeks | Stage 2 |
| Stage 4 | 2-3 weeks | Stage 3 |
| Stage 5 | 2-3 weeks | Stage 4 |

**Total estimated timeline**: 9-14 weeks for full MVP.

## Principles

1. **MVP First** - Each stage delivers working functionality
2. **No Over-Engineering** - Build what is needed now, not what might be needed later
3. **Deterministic by Default** - Use LLM only when deterministic logic cannot solve the problem
4. **Test Everything** - Each stage includes comprehensive tests
5. **Cost Awareness** - Track and minimize AI credit usage throughout
