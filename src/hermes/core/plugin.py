"""Plugin base class for Hermes platform.

All plugins must inherit from HermesPlugin and implement
the required abstract methods.
"""

from abc import ABC, abstractmethod


class HermesPlugin(ABC):
    """Abstract base class for all Hermes plugins.

    Plugins are the modular building blocks of the Hermes platform.
    Each plugin encapsulates a specific piece of functionality
    (e.g., exchange monitoring, news scraping, alert dispatch).
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable name of the plugin."""
        ...

    @property
    @abstractmethod
    def version(self) -> str:
        """Semantic version of the plugin."""
        ...

    @abstractmethod
    async def initialize(self) -> None:
        """Initialize plugin resources (DB connections, API clients, etc.).

        Called once during application startup before start().
        """
        ...

    @abstractmethod
    async def start(self) -> None:
        """Start the plugin's main processing loop or scheduled tasks.

        Called after initialize(). The plugin should begin its work here.
        """
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully stop the plugin and release resources.

        Called during application shutdown. Must clean up all resources.
        """
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if the plugin is healthy and operational.

        Returns:
            True if the plugin is functioning correctly, False otherwise.
        """
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(name={self.name!r}, version={self.version!r})>"
