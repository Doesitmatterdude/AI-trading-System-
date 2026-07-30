"""Exchange configuration and CCXT helpers.

Provides exchange-specific configuration, rate limits, and
helper functions for creating CCXT exchange instances.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExchangeConfig:
    """Configuration for a single exchange."""

    id: str
    name: str
    ccxt_id: str
    rate_limit_ms: int = 1000
    max_retries: int = 3
    timeout_ms: int = 30000
    has_fetch_markets: bool = True
    extra_options: dict[str, Any] = field(default_factory=dict)


# Supported exchanges with their configurations
SUPPORTED_EXCHANGES: dict[str, ExchangeConfig] = {
    "binance": ExchangeConfig(
        id="binance",
        name="Binance",
        ccxt_id="binance",
        rate_limit_ms=1200,
        max_retries=3,
        timeout_ms=30000,
    ),
    "bitget": ExchangeConfig(
        id="bitget",
        name="Bitget",
        ccxt_id="bitget",
        rate_limit_ms=1000,
        max_retries=3,
        timeout_ms=30000,
    ),
    "kucoin": ExchangeConfig(
        id="kucoin",
        name="KuCoin",
        ccxt_id="kucoin",
        rate_limit_ms=1000,
        max_retries=3,
        timeout_ms=30000,
    ),
    "bybit": ExchangeConfig(
        id="bybit",
        name="Bybit",
        ccxt_id="bybit",
        rate_limit_ms=1000,
        max_retries=3,
        timeout_ms=30000,
    ),
    "okx": ExchangeConfig(
        id="okx",
        name="OKX",
        ccxt_id="okx",
        rate_limit_ms=600,
        max_retries=3,
        timeout_ms=30000,
    ),
    "gateio": ExchangeConfig(
        id="gateio",
        name="Gate.io",
        ccxt_id="gateio",
        rate_limit_ms=1000,
        max_retries=3,
        timeout_ms=30000,
    ),
    "bithumb": ExchangeConfig(
        id="bithumb",
        name="Bithumb",
        ccxt_id="bithumb",
        rate_limit_ms=1500,
        max_retries=3,
        timeout_ms=30000,
    ),
    "mexc": ExchangeConfig(
        id="mexc",
        name="MEXC",
        ccxt_id="mexc",
        rate_limit_ms=1000,
        max_retries=3,
        timeout_ms=30000,
    ),
}


def get_supported_exchange_ids() -> list[str]:
    """Return list of all supported exchange identifiers."""
    return list(SUPPORTED_EXCHANGES.keys())


def get_exchange_config(exchange_id: str) -> ExchangeConfig:
    """Get configuration for a specific exchange.

    Args:
        exchange_id: The exchange identifier (e.g., 'binance').

    Returns:
        ExchangeConfig for the given exchange.

    Raises:
        ValueError: If the exchange_id is not supported.
    """
    if exchange_id not in SUPPORTED_EXCHANGES:
        raise ValueError(
            f"Unsupported exchange: {exchange_id}. "
            f"Supported: {get_supported_exchange_ids()}"
        )
    return SUPPORTED_EXCHANGES[exchange_id]


async def create_exchange_instance(exchange_id: str) -> Any:
    """Create an async CCXT exchange instance.

    Args:
        exchange_id: The exchange identifier (e.g., 'binance').

    Returns:
        An initialized async CCXT exchange instance.

    Raises:
        ValueError: If the exchange_id is not supported.
        ImportError: If ccxt is not installed.
    """
    import ccxt.async_support as ccxt_async

    config = get_exchange_config(exchange_id)

    exchange_class = getattr(ccxt_async, config.ccxt_id, None)
    if exchange_class is None:
        raise ValueError(f"CCXT does not support exchange: {config.ccxt_id}")

    options: dict[str, Any] = {
        "enableRateLimit": True,
        "rateLimit": config.rate_limit_ms,
        "timeout": config.timeout_ms,
        **config.extra_options,
    }

    exchange = exchange_class(options)
    return exchange


async def close_exchange_instance(exchange: Any) -> None:
    """Safely close an async CCXT exchange instance.

    Args:
        exchange: The CCXT exchange instance to close.
    """
    try:
        await exchange.close()
    except Exception as e:
        logger.warning("Error closing exchange instance: %s", e)


async def fetch_markets_with_retry(
    exchange: Any,
    config: ExchangeConfig,
    base_delay: float = 1.0,
) -> list[dict[str, Any]]:
    """Fetch markets from an exchange with exponential backoff retry.

    Args:
        exchange: The CCXT exchange instance.
        config: Exchange configuration with retry settings.
        base_delay: Base delay in seconds for exponential backoff.

    Returns:
        List of market dictionaries from CCXT.

    Raises:
        Exception: If all retries are exhausted.
    """
    last_exception: Exception | None = None

    for attempt in range(config.max_retries):
        try:
            markets: list[dict[str, Any]] = await exchange.fetch_markets()
            return markets
        except Exception as e:
            last_exception = e
            if attempt < config.max_retries - 1:
                delay = base_delay * (2 ** attempt)
                logger.warning(
                    "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                    attempt + 1,
                    config.max_retries,
                    config.id,
                    str(e),
                    delay,
                )
                await asyncio.sleep(delay)
            else:
                logger.error(
                    "All %d attempts failed for %s: %s",
                    config.max_retries,
                    config.id,
                    str(e),
                )

    raise last_exception  # type: ignore[misc]
