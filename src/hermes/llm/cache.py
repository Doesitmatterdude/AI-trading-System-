"""Response cache for the Hermes LLM layer.

The cache is a cost control, not a latency optimisation: with roughly 1900 credits
for the whole project, a repeated question must not be paid for twice.

Shaped after :class:`hermes.plugins.research_engine.audit.StorageBackend` -- an ABC
plus an in-memory implementation -- so a Redis or Postgres backend can be added
later without touching a single caller.

Keys come from :func:`hermes.llm.provider.compute_cache_key`, never from the
rendered prompt text, so:

* two semantically identical requests hit, regardless of incidental formatting; and
* bumping a template version misses, without an explicit purge.

See ``docs/adr/ADR-018-model-routing-and-cost-control.md``.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace

from hermes.core.logging import get_logger
from hermes.llm.provider import LLMResponse

logger = get_logger(module="llm_cache")


@dataclass(frozen=True)
class CacheStats:
    """Snapshot of cache effectiveness.

    Attributes:
        hits: Responses served from cache.
        misses: Lookups that found nothing usable.
        hit_rate: ``hits / (hits + misses)``, or 0.0 when neither has happened.
        evictions: Entries dropped to respect ``max_entries``.
        expirations: Entries dropped because their TTL had passed.
        credits_saved: Credits not spent because a hit was served.
        entries: Entries currently held.
    """

    hits: int
    misses: int
    hit_rate: float
    evictions: int
    expirations: int
    credits_saved: float
    entries: int


class LLMCache(ABC):
    """Abstract cache of LLM responses keyed by request cache key."""

    @abstractmethod
    def get(self, key: str) -> LLMResponse | None:
        """Return the cached response for ``key``, or None on a miss.

        Args:
            key: The request's cache key.

        Returns:
            A response with ``cached=True``, or None.
        """
        ...

    @abstractmethod
    def set(self, key: str, response: LLMResponse) -> None:
        """Store a response.

        Args:
            key: The request's cache key.
            response: The response to store.
        """
        ...

    @abstractmethod
    def stats(self) -> CacheStats:
        """Return a snapshot of cache effectiveness."""
        ...

    @abstractmethod
    def clear(self) -> None:
        """Drop every entry and reset all counters."""
        ...

    @abstractmethod
    def size(self) -> int:
        """Return the number of entries currently held."""
        ...


class InMemoryLLMCache(LLMCache):
    """In-process cache with TTL expiry and least-recently-*used* eviction.

    Eviction policy: LRU, not FIFO. A hot rendering template must survive a burst
    of one-off report requests, so reading an entry refreshes its position. Both
    :meth:`get` (on a hit) and :meth:`set` move the key to the most-recent end.

    TTL is checked lazily on :meth:`get` and swept on :meth:`set`, which keeps the
    cache free of background tasks -- fitting, since a background task may not call
    an LLM in the first place.

    Args:
        ttl_seconds: Entry lifetime. Non-positive means "never expire".
        max_entries: Capacity; the least recently used entry is evicted beyond it.
        credits_per_usd: Conversion used to accumulate ``credits_saved``.
        time_fn: Monotonic clock, injectable so TTL is testable without sleeping.
    """

    def __init__(
        self,
        ttl_seconds: int = 86400,
        max_entries: int = 1000,
        credits_per_usd: float = 1.0,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise ValueError(f"max_entries must be at least 1, got {max_entries}")
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._credits_per_usd = credits_per_usd
        self._time_fn = time_fn
        self._entries: OrderedDict[str, tuple[LLMResponse, float]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0
        self._credits_saved = 0.0

    def get(self, key: str) -> LLMResponse | None:
        """Return the cached response for ``key``, or None on a miss.

        A hit refreshes the entry's recency, marks the returned copy
        ``cached=True`` without mutating the stored copy, and accumulates the
        credits that were not spent.

        Args:
            key: The request's cache key.

        Returns:
            A clone of the stored response with ``cached=True``, or None.
        """
        entry = self._entries.get(key)
        if entry is None:
            self._misses += 1
            logger.debug("llm_cache_miss", cache_key=key, reason="absent")
            return None

        response, stored_at = entry
        if self._is_expired(stored_at):
            del self._entries[key]
            self._expirations += 1
            self._misses += 1
            logger.debug("llm_cache_miss", cache_key=key, reason="expired")
            return None

        self._entries.move_to_end(key)
        self._hits += 1
        self._credits_saved += response.cost_usd * self._credits_per_usd
        logger.debug("llm_cache_hit", cache_key=key, model_used=response.model_used)
        return replace(response, cached=True)

    def set(self, key: str, response: LLMResponse) -> None:
        """Store a response, sweeping expired entries and evicting if needed.

        Args:
            key: The request's cache key.
            response: The response to store. The object is stored as given and is
                never mutated.
        """
        self._purge_expired()
        self._entries[key] = (response, self._time_fn())
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            evicted_key, _ = self._entries.popitem(last=False)
            self._evictions += 1
            logger.debug("llm_cache_evicted", cache_key=evicted_key, reason="lru")

    def stats(self) -> CacheStats:
        """Return a snapshot of cache effectiveness."""
        lookups = self._hits + self._misses
        return CacheStats(
            hits=self._hits,
            misses=self._misses,
            hit_rate=(self._hits / lookups) if lookups else 0.0,
            evictions=self._evictions,
            expirations=self._expirations,
            credits_saved=self._credits_saved,
            entries=len(self._entries),
        )

    def clear(self) -> None:
        """Drop every entry and reset all counters."""
        self._entries.clear()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0
        self._credits_saved = 0.0

    def size(self) -> int:
        """Return the number of entries currently held."""
        return len(self._entries)

    def _is_expired(self, stored_at: float) -> bool:
        """Return True when an entry stored at ``stored_at`` has aged out."""
        if self._ttl_seconds <= 0:
            return False
        return (self._time_fn() - stored_at) >= self._ttl_seconds

    def _purge_expired(self) -> None:
        """Drop every expired entry, counting each as an expiration."""
        if self._ttl_seconds <= 0:
            return
        expired = [
            key for key, (_, stored_at) in self._entries.items() if self._is_expired(stored_at)
        ]
        for key in expired:
            del self._entries[key]
            self._expirations += 1
        if expired:
            logger.debug("llm_cache_purged", expired_count=len(expired))
