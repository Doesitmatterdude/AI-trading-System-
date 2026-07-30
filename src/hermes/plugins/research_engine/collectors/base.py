"""Base collector ABC for the Historical Research Engine.

All collectors must inherit from BaseCollector and implement
the collect() async generator method.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from datetime import datetime

from hermes.plugins.research_engine.models import ResearchEvent


class BaseCollector(ABC):
    """Abstract base class for all research data collectors.

    Collectors are responsible for gathering historical data from
    exchange APIs, RSS feeds, or web sources and converting it
    into ResearchEvent dataclass instances.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable name of the collector."""
        ...

    @property
    @abstractmethod
    def supported_exchanges(self) -> list[str]:
        """List of exchange identifiers this collector supports."""
        ...

    @abstractmethod
    async def collect(
        self,
        exchange: str,
        start_date: datetime,
        end_date: datetime,
    ) -> AsyncGenerator[ResearchEvent, None]:
        """Collect historical events from an exchange.

        Args:
            exchange: Exchange identifier to collect from.
            start_date: Start of the collection date range.
            end_date: End of the collection date range.

        Yields:
            ResearchEvent dataclass instances.
        """
        ...
        # Make this a valid async generator
        if False:  # pragma: no cover
            yield  # type: ignore[misc]
