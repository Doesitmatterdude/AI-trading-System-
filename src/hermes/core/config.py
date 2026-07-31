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

    # LLM (Stage 4A)
    # Every field here is a scalar on purpose: the offline settings stub used when
    # pydantic-settings is unavailable supports scalar fields only and no validators,
    # so list-shaped settings are comma-separated strings parsed by the consumer
    # (same precedent as historical_collector_intervals above).
    llm_enabled: bool = False
    llm_provider: str = "mock"
    # Empty means "use the selected provider's default model for that tier".
    llm_model_small: str = ""
    llm_model_medium: str = ""
    llm_model_large: str = ""
    llm_total_credit_budget: float = 1900.0
    llm_credits_per_usd: float = 1.0
    llm_budget_warning_thresholds: str = "0.5,0.8,0.95"
    llm_budget_reserve_fraction: float = 0.2
    llm_cache_ttl_seconds: int = 86400
    llm_cache_max_entries: int = 1000
    llm_escalation_input_char_threshold: int = 8000
    llm_anthropic_api_key: str = ""
    llm_openai_api_key: str = ""

    # Application
    app_name: str = "Hermes Crypto Intelligence Platform"
    app_version: str = "0.1.0"
    debug: bool = False


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Get application settings (cached singleton pattern)."""
    return Settings()
