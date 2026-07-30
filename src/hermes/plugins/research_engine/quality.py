"""Quality Checks for the Historical Research Engine.

Detects duplicate events, missing data, outliers, corrupted records,
and invalid symbols. All checks are deterministic with no external
AI/LLM calls.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

# Valid symbol pattern: 1-10 uppercase alphanumeric characters
_VALID_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{1,10}$")


class QualityChecker:
    """Quality checker for research data records.

    Implements checks for:
    - Duplicate events (composite key matching)
    - Missing timestamps and required fields
    - Price and volume outliers (>5 std devs from mean)
    - Corrupted records (negative prices, future dates, empty strings)
    - Invalid symbols (must match uppercase alphanumeric pattern)
    """

    def check_duplicate(
        self, record_key: str, existing_keys: set[str]
    ) -> bool:
        """Check if a record is a duplicate based on its composite key.

        Args:
            record_key: Unique composite key for the record.
            existing_keys: Set of existing record keys.

        Returns:
            True if the record is a duplicate, False otherwise.
        """
        return record_key in existing_keys

    def check_missing_timestamps(
        self, record: dict[str, Any], required_fields: list[str]
    ) -> list[str]:
        """Check for missing timestamp fields in a record.

        Args:
            record: Dictionary of record field values.
            required_fields: List of field names that must be present
                and non-None.

        Returns:
            List of field names that are missing or None.
        """
        missing: list[str] = []
        for field_name in required_fields:
            if field_name not in record or record[field_name] is None:
                missing.append(field_name)
        return missing

    def check_price_outlier(
        self, price: float, historical_prices: list[float]
    ) -> bool:
        """Check if a price is an outlier (>5 std devs from mean).

        Args:
            price: The price value to check.
            historical_prices: List of recent historical prices.

        Returns:
            True if the price is an outlier, False otherwise.
        """
        if len(historical_prices) < 2:
            return False

        mean = sum(historical_prices) / len(historical_prices)
        variance = sum(
            (p - mean) ** 2 for p in historical_prices
        ) / len(historical_prices)
        std_dev = math.sqrt(variance)

        if std_dev == 0:
            return False

        z_score = abs(price - mean) / std_dev
        return z_score > 5.0

    def check_volume_outlier(
        self, volume: float, historical_volumes: list[float]
    ) -> bool:
        """Check if a volume is an outlier (>5 std devs from mean).

        Args:
            volume: The volume value to check.
            historical_volumes: List of recent historical volumes.

        Returns:
            True if the volume is an outlier, False otherwise.
        """
        if len(historical_volumes) < 2:
            return False

        mean = sum(historical_volumes) / len(historical_volumes)
        variance = sum(
            (v - mean) ** 2 for v in historical_volumes
        ) / len(historical_volumes)
        std_dev = math.sqrt(variance)

        if std_dev == 0:
            return False

        z_score = abs(volume - mean) / std_dev
        return z_score > 5.0

    def check_corrupted_record(
        self, record: dict[str, Any]
    ) -> list[str]:
        """Check for corrupted values in a record.

        Detects:
        - Negative prices (fields ending in '_price' or 'price')
        - Future dates (fields containing 'date' or 'time')
        - Empty required string fields ('title', 'token_symbol')

        Args:
            record: Dictionary of record field values.

        Returns:
            List of field names with corrupted values.
        """
        corrupted: list[str] = []
        now = datetime.now(UTC)

        for field_name, value in record.items():
            # Check for negative prices
            if "price" in field_name.lower() and value is not None:
                try:
                    if float(value) < 0:
                        corrupted.append(field_name)
                except (TypeError, ValueError):
                    pass

            # Check for future dates
            if ("date" in field_name.lower() or "time" in field_name.lower()) and value is not None:
                if isinstance(value, datetime) and value > now:
                    corrupted.append(field_name)

            # Check for empty required strings
            if field_name in ("title", "token_symbol") and value is not None:
                if isinstance(value, str) and value.strip() == "":
                    corrupted.append(field_name)

        return corrupted

    def check_invalid_symbol(self, symbol: str) -> bool:
        """Check if a symbol is invalid.

        Valid symbols must match: 1-10 uppercase alphanumeric characters.

        Args:
            symbol: Token symbol string to validate.

        Returns:
            True if the symbol is INVALID, False if valid.
        """
        return not bool(_VALID_SYMBOL_PATTERN.match(symbol))
