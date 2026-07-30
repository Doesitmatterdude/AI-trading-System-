# Hermes Crypto Intelligence Platform

AI-powered Crypto Event Intelligence Platform that detects market-moving events,
compares them with historical events, estimates probabilities, and notifies users.

**This is NOT an automated trading bot.** It is an intelligence and alerting system.

## Quick Start

### Prerequisites

- Python 3.12+
- PostgreSQL 16+
- Redis 7+
- Docker (optional, for running services)

### Setup

```bash
# Clone the repository
git clone <repo-url>
cd AI-trading-System-

# Install in development mode
pip install -e '.[dev]'

# Copy environment configuration
cp .env.example .env
# Edit .env with your actual values

# Start services with Docker
docker compose up -d postgres redis

# Run tests
pytest tests/ -v
```

### Project Structure

```
src/hermes/
  core/          - Framework base classes and configuration
  database/      - SQLAlchemy models, migrations, session management
  plugins/       - Modular plugin implementations
tests/           - Test suite
docs/            - Architecture documentation
docker/          - Docker configuration
```

## Architecture

Hermes uses a plugin-based architecture. Each feature is implemented as a plugin
that inherits from `HermesPlugin` and implements the standard lifecycle:

1. `initialize()` - Set up resources
2. `start()` - Begin processing
3. `stop()` - Graceful shutdown
4. `health_check()` - Report status

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Plugin System](docs/PLUGIN_SYSTEM.md)
- [Database Schema](docs/DATABASE_SCHEMA.md)
- [Development Guide](docs/DEVELOPMENT_GUIDE.md)
- [Deployment Guide](docs/DEPLOYMENT.md)

## Development

```bash
# Run linting
ruff check src/ tests/

# Run type checking
mypy src/

# Run tests with coverage
pytest tests/ -v --cov=hermes

# Format code
black src/ tests/
```

## License

MIT
