"""Tests for Hermes core module: config, plugin, and models.

These tests require sqlalchemy, pydantic-settings, and aiosqlite to be installed.
"""

from decimal import Decimal

import pytest

try:
    from sqlalchemy import select

    from hermes.core.config import Settings, get_settings
    from hermes.core.plugin import HermesPlugin
    from hermes.database.models import (
        Alert,
        Base,
        Event,
        ExchangeListing,
        Governance,
        HistoricalPrediction,
        HistoricalPrice,
        HistoricalVolume,
        MainnetEvent,
        Partnership,
        Token,
        TokenBurn,
        TokenUnlock,
    )

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")

# Ensure all model classes are importable (used in test_all_tables_defined)
if HAS_DEPS:
    _ALL_MODELS = [
        Alert,
        Event,
        ExchangeListing,
        Governance,
        HistoricalPrediction,
        HistoricalPrice,
        HistoricalVolume,
        MainnetEvent,
        Partnership,
        Token,
        TokenBurn,
        TokenUnlock,
    ]


class TestSettings:
    """Tests for the Settings configuration class."""

    def test_settings_default_values(self):
        """Settings should load with sensible defaults."""
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
        )
        assert settings.app_name == "Hermes Crypto Intelligence Platform"
        assert settings.log_level == "INFO"
        assert settings.exchange_check_interval_seconds == 300
        assert settings.debug is False

    def test_settings_custom_values(self, monkeypatch):
        """Settings should respect environment variable overrides."""
        monkeypatch.setenv("HERMES_LOG_LEVEL", "DEBUG")
        monkeypatch.setenv("HERMES_DEBUG", "true")
        monkeypatch.setenv("HERMES_EXCHANGE_CHECK_INTERVAL_SECONDS", "60")

        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        assert settings.log_level == "DEBUG"
        assert settings.debug is True
        assert settings.exchange_check_interval_seconds == 60

    def test_get_settings_returns_instance(self):
        """get_settings() should return a Settings instance."""
        settings = get_settings()
        assert isinstance(settings, Settings)


class TestPlugin:
    """Tests for the HermesPlugin abstract base class."""

    def test_plugin_is_abstract(self):
        """HermesPlugin should not be instantiable directly."""
        with pytest.raises(TypeError):
            HermesPlugin()  # type: ignore[abstract]

    def test_plugin_concrete_implementation(self):
        """A concrete plugin should work when all methods are implemented."""

        class TestPlugin(HermesPlugin):
            @property
            def name(self) -> str:
                return "test-plugin"

            @property
            def version(self) -> str:
                return "1.0.0"

            async def initialize(self) -> None:
                pass

            async def start(self) -> None:
                pass

            async def stop(self) -> None:
                pass

            async def health_check(self) -> bool:
                return True

        plugin = TestPlugin()
        assert plugin.name == "test-plugin"
        assert plugin.version == "1.0.0"
        assert repr(plugin) == "<TestPlugin(name='test-plugin', version='1.0.0')>"

    @pytest.mark.asyncio
    async def test_plugin_lifecycle(self):
        """Plugin lifecycle methods should be callable."""

        class LifecyclePlugin(HermesPlugin):
            def __init__(self):
                self.initialized = False
                self.started = False
                self.stopped = False

            @property
            def name(self) -> str:
                return "lifecycle"

            @property
            def version(self) -> str:
                return "0.1.0"

            async def initialize(self) -> None:
                self.initialized = True

            async def start(self) -> None:
                self.started = True

            async def stop(self) -> None:
                self.stopped = True

            async def health_check(self) -> bool:
                return self.initialized and self.started and not self.stopped

        plugin = LifecyclePlugin()
        await plugin.initialize()
        assert plugin.initialized

        await plugin.start()
        assert plugin.started
        assert await plugin.health_check() is True

        await plugin.stop()
        assert plugin.stopped


@pytest.mark.integration
class TestModels:
    """Tests for SQLAlchemy database models.

    Marked ``integration``: these exercise the real SQLAlchemy declarative
    mapping and an actual ``sqlite+aiosqlite`` engine, so they are skipped
    whenever sqlalchemy is stubbed (see ``tests/stubs.py``).
    """

    def test_all_tables_defined(self):
        """All 12 required tables should be defined in the Base metadata."""
        table_names = set(Base.metadata.tables.keys())
        expected_tables = {
            "tokens",
            "events",
            "exchange_listings",
            "token_unlocks",
            "token_burns",
            "mainnet_events",
            "partnerships",
            "governance",
            "historical_prices",
            "historical_volumes",
            "historical_predictions",
            "alerts",
        }
        assert expected_tables.issubset(table_names)

    @pytest.mark.asyncio
    async def test_create_token(self, session):
        """Should be able to create and retrieve a Token."""
        token = Token(
            symbol="ETH",
            name="Ethereum",
            slug="ethereum",
            is_active=True,
            market_cap_rank=2,
        )
        session.add(token)
        await session.commit()

        result = await session.execute(select(Token).where(Token.symbol == "ETH"))
        fetched = result.scalar_one()
        assert fetched.name == "Ethereum"
        assert fetched.is_active is True

    @pytest.mark.asyncio
    async def test_create_event_with_token(self, session):
        """Should be able to create an Event linked to a Token."""
        token = Token(symbol="SOL", name="Solana", slug="solana")
        session.add(token)
        await session.flush()

        event = Event(
            token_id=token.id,
            event_type="listing",
            title="SOL listed on Kraken",
            severity="high",
            confidence_score=Decimal("0.8500"),
        )
        session.add(event)
        await session.commit()

        result = await session.execute(select(Event).where(Event.token_id == token.id))
        fetched = result.scalar_one()
        assert fetched.title == "SOL listed on Kraken"
        assert fetched.confidence_score == Decimal("0.8500")

    @pytest.mark.asyncio
    async def test_create_exchange_listing(self, session):
        """Should be able to create an ExchangeListing."""
        token = Token(symbol="AVAX", name="Avalanche", slug="avalanche")
        session.add(token)
        await session.flush()

        listing = ExchangeListing(
            token_id=token.id,
            exchange="binance",
            trading_pair="AVAX/USDT",
            listing_type="new",
            spot_enabled=True,
            futures_enabled=True,
            leverage_max=50,
        )
        session.add(listing)
        await session.commit()

        result = await session.execute(
            select(ExchangeListing).where(ExchangeListing.exchange == "binance")
        )
        fetched = result.scalar_one()
        assert fetched.trading_pair == "AVAX/USDT"
        assert fetched.leverage_max == 50

    @pytest.mark.asyncio
    async def test_create_alert(self, session):
        """Should be able to create an Alert."""
        alert = Alert(
            alert_type="price_movement",
            channel="telegram",
            title="Large price movement detected",
            message="BTC moved 5% in the last hour",
            severity="high",
            is_sent=False,
        )
        session.add(alert)
        await session.commit()

        result = await session.execute(select(Alert).where(Alert.alert_type == "price_movement"))
        fetched = result.scalar_one()
        assert fetched.title == "Large price movement detected"
        assert fetched.is_sent is False
