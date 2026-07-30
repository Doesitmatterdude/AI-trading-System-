# Hermes Crypto Intelligence Platform - Installation Guide

## Prerequisites

Ensure the following are installed on your system:

| Tool | Version | Purpose |
|------|---------|---------|
| Python | 3.12+ | Core runtime |
| Docker | 24.0+ | Container services |
| Docker Compose | 2.20+ | Multi-container orchestration |
| Git | 2.40+ | Version control |
| PostgreSQL client | 15+ | Database CLI (optional, for debugging) |

### System Requirements

- **OS**: Linux (Ubuntu 22.04+), macOS 13+, or Windows 11 with WSL2
- **RAM**: 4GB minimum, 8GB recommended
- **Disk**: 10GB free space for data storage
- **Network**: Internet access for exchange APIs and data sources

---

## Step 1: Clone the Repository

```bash
git clone https://github.com/Doesitmatterdude/AI-trading-System-.git
cd AI-trading-System-
```

---

## Step 2: Create Virtual Environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate  # Linux/macOS
# or
.venv\Scripts\activate     # Windows
```

Verify Python version:

```bash
python --version
# Expected: Python 3.12.x
```

---

## Step 3: Install Dependencies

Install the package in development mode with all dev dependencies:

```bash
pip install -e '.[dev]'
```

This installs:
- Core dependencies (CCXT, SQLAlchemy, FastAPI, etc.)
- Development tools (pytest, ruff, black, mypy)
- Testing utilities (pytest-asyncio, pytest-cov)

---

## Step 4: Configure Environment Variables

Copy the example environment file:

```bash
cp .env.example .env
```

Edit `.env` with your configuration:

```dotenv
# Database
DATABASE_URL=postgresql+asyncpg://hermes:hermes_password@localhost:5432/hermes_db
DATABASE_ECHO=false

# Redis (for caching)
REDIS_URL=redis://localhost:6379/0

# Telegram Bot
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
TELEGRAM_CHAT_ID=your_chat_id

# LLM Configuration
LLM_PROVIDER=openai
LLM_API_KEY=your_api_key
LLM_MODEL=gpt-4o-mini
LLM_MAX_TOKENS=500

# Exchange Configuration (optional API keys for higher rate limits)
# Most features work without API keys using public endpoints
BINANCE_API_KEY=
BINANCE_SECRET=
BYBIT_API_KEY=
BYBIT_SECRET=

# Application
LOG_LEVEL=INFO
ENVIRONMENT=development
```

**Important**: Never commit the `.env` file. It is already in `.gitignore`.

---

## Step 5: Start Docker Services

Start PostgreSQL and Redis using Docker Compose:

```bash
docker compose up -d
```

This starts:
- **PostgreSQL** on port 5432
- **Redis** on port 6379

Verify services are running:

```bash
docker compose ps
```

Expected output:
```
NAME                STATUS
hermes-postgres     running (healthy)
hermes-redis        running (healthy)
```

---

## Step 6: Initialize the Database

Run the database initialization script to create all tables:

```bash
python -m hermes.database.init
```

Or apply migrations manually:

```bash
# Using alembic (when migrations are set up)
alembic upgrade head
```

Verify tables were created:

```bash
docker compose exec postgres psql -U hermes -d hermes_db -c "\dt"
```

---

## Step 7: Run the Application

Start the Hermes platform:

```bash
python -m hermes
```

Or start individual components:

```bash
# Start only the Exchange Monitor
python -m hermes.plugins.exchange_monitor

# Start only the Event Intelligence collector
python -m hermes.plugins.event_intelligence

# Start the API server
uvicorn hermes.api:app --reload --port 8000
```

---

## Step 8: Run Tests

Run the full test suite:

```bash
pytest tests/ -v
```

Run with coverage:

```bash
pytest tests/ -v --cov=hermes --cov-report=html
```

Run only unit tests:

```bash
pytest tests/unit/ -v
```

Run only integration tests (requires Docker services):

```bash
pytest tests/integration/ -v
```

---

## Code Quality Checks

Run all quality checks:

```bash
# Linting
ruff check src/ tests/

# Formatting check
black --check src/ tests/

# Type checking
mypy src/

# All together
ruff check src/ tests/ && black --check src/ tests/ && mypy src/
```

Auto-fix formatting:

```bash
black src/ tests/
ruff check --fix src/ tests/
```

---

## Troubleshooting

### Docker services won't start

```bash
# Check logs
docker compose logs postgres
docker compose logs redis

# Reset volumes (WARNING: deletes all data)
docker compose down -v
docker compose up -d
```

### Database connection refused

Ensure PostgreSQL is running and the URL in `.env` matches your Docker configuration:

```bash
docker compose exec postgres pg_isready -U hermes
```

### Import errors after install

Ensure you installed in development mode:

```bash
pip install -e '.[dev]'
```

### Python version mismatch

Verify you are using the virtual environment:

```bash
which python
# Should point to .venv/bin/python
```

---

## Project Structure

```
AI-trading-System-/
├── docs/                       # Documentation
├── docker/                     # Dockerfiles
├── docker-compose.yml          # Service orchestration
├── pyproject.toml              # Package configuration
├── .env.example                # Environment template
├── src/
│   └── hermes/
│       ├── __init__.py
│       ├── core/               # Core framework
│       ├── plugins/            # Plugin modules
│       │   ├── exchange_monitor/
│       │   ├── event_intelligence/
│       │   └── market_intelligence/
│       ├── database/           # Models and migrations
│       └── api/                # FastAPI endpoints
└── tests/
    ├── unit/                   # Unit tests
    ├── integration/            # Integration tests
    └── conftest.py             # Shared fixtures
```
