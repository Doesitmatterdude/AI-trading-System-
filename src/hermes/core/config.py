"""Configuration management using pydantic-settings."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    All settings can be overridden by setting the corresponding
    environment variable (case-insensitive, prefix: HERMES_).
    """

    model_config = SettingsConfigDict(
        env_prefix="HERMES_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = "postgresql+asyncpg://hermes:hermes@localhost:5432/hermes"
    database_echo: bool = False
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Logging
    log_level: str = "INFO"
    log_format: str = "json"

    # Exchange Monitor
    exchange_check_interval_seconds: int = 300

    # Historical Collector
    historical_collector_enabled: bool = True
    historical_collector_intervals: str = "15m,30m,1h,4h,24h,7d"

    # Volume Collector
    volume_collector_enabled: bool = True
    volume_check_interval_seconds: int = 3600
    volume_anomaly_threshold: float = 2.0

    # Research Engine
    research_engine_enabled: bool = True
    research_backfill_batch_size: int = 500
    research_validation_min_sources: int = 2
    research_snapshot_interval_seconds: int = 300

    # Application
    app_name: str = "Hermes Crypto Intelligence Platform"
    app_version: str = "0.1.0"
    debug: bool = False


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Get application settings (cached singleton pattern)."""
    return Settings()
