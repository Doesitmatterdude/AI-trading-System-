"""Tests for the LLM response cache.

The two assertions that make the cache a cost control rather than decoration: a
semantically identical request hits, and a template version bump misses.
"""

from __future__ import annotations

import pytest

from hermes.llm.cache import CacheStats, InMemoryLLMCache, LLMCache
from hermes.llm.provider import LLMResponse, compute_cache_key
from hermes.llm.router import ModelTier


class FakeClock:
    """Injectable monotonic clock so TTL is testable without sleeping."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the clock forward."""
        self.now += seconds


def response(text: str = "hello", cost_usd: float = 0.01) -> LLMResponse:
    """Build a response to cache."""
    return LLMResponse(
        text=text,
        model_used="claude-3-5-haiku-20241022",
        prompt_tokens=100,
        completion_tokens=50,
        cost_usd=cost_usd,
        cached=False,
        latency_ms=42,
        provider="anthropic",
    )


def key_for(version: str = "1.0.0", slots: dict[str, str] | None = None) -> str:
    """Build a real cache key for a template version and slot set."""
    return compute_cache_key(
        template_id="render_explanation",
        template_version=version,
        tier=ModelTier.SMALL,
        slots=slots if slots is not None else {"conclusion": "up", "confidence": "0.8"},
    )


class TestAbstractContract:
    """LLMCache is an ABC so a Redis backend can be dropped in later."""

    def test_cannot_instantiate_abc(self) -> None:
        """LLMCache itself must not be instantiable."""
        with pytest.raises(TypeError):
            LLMCache()  # type: ignore[abstract]

    def test_in_memory_is_a_subclass(self) -> None:
        """The in-memory implementation satisfies the ABC."""
        assert issubclass(InMemoryLLMCache, LLMCache)

    def test_abstract_surface_is_pinned(self) -> None:
        """The five abstract members are the whole backend contract."""
        assert LLMCache.__abstractmethods__ == frozenset(
            {"get", "set", "stats", "clear", "size"}
        )


class TestHitsAndMisses:
    """Semantic identity decides a hit; the template version decides a miss."""

    def test_miss_on_empty_cache(self) -> None:
        """A lookup against an empty cache misses."""
        cache = InMemoryLLMCache()
        assert cache.get(key_for()) is None
        assert cache.stats().misses == 1
        assert cache.stats().hits == 0

    def test_hit_on_semantically_identical_request(self) -> None:
        """The same template, version, tier and slots hit."""
        cache = InMemoryLLMCache()
        cache.set(key_for(), response())
        hit = cache.get(key_for())
        assert hit is not None
        assert hit.text == "hello"
        assert cache.stats().hits == 1

    def test_hit_is_marked_cached(self) -> None:
        """The served copy reports cached=True so the budget records zero credits."""
        cache = InMemoryLLMCache()
        cache.set(key_for(), response())
        hit = cache.get(key_for())
        assert hit is not None
        assert hit.cached is True

    def test_stored_copy_is_not_mutated(self) -> None:
        """The caller's response object is never modified by the cache."""
        cache = InMemoryLLMCache()
        original = response()
        cache.set(key_for(), original)
        cache.get(key_for())
        assert original.cached is False
        second = cache.get(key_for())
        assert second is not None
        assert second.cached is True

    def test_miss_when_template_version_changes(self) -> None:
        """Bumping a template version invalidates the cached answer."""
        cache = InMemoryLLMCache()
        cache.set(key_for("1.0.0"), response())
        assert cache.get(key_for("1.1.0")) is None

    def test_miss_when_slot_value_changes(self) -> None:
        """A different slot value is a different question."""
        cache = InMemoryLLMCache()
        cache.set(key_for(slots={"conclusion": "up"}), response())
        assert cache.get(key_for(slots={"conclusion": "down"})) is None

    def test_size_reflects_entries(self) -> None:
        """size() and stats().entries agree."""
        cache = InMemoryLLMCache()
        cache.set(key_for("1.0.0"), response())
        cache.set(key_for("2.0.0"), response())
        assert cache.size() == 2
        assert cache.stats().entries == 2


class TestHitRateArithmetic:
    """hit_rate must be exact over a known sequence."""

    def test_hit_rate_over_known_sequence(self) -> None:
        """One miss, then two hits, then one miss gives 2/4."""
        cache = InMemoryLLMCache()
        assert cache.get(key_for()) is None
        cache.set(key_for(), response())
        assert cache.get(key_for()) is not None
        assert cache.get(key_for()) is not None
        assert cache.get(key_for("9.9.9")) is None
        stats = cache.stats()
        assert stats.hits == 2
        assert stats.misses == 2
        assert stats.hit_rate == pytest.approx(0.5)

    def test_hit_rate_is_zero_before_any_lookup(self) -> None:
        """No division by zero on a fresh cache."""
        assert InMemoryLLMCache().stats().hit_rate == 0.0

    def test_stats_is_a_snapshot_dataclass(self) -> None:
        """stats() returns CacheStats, not a live view."""
        cache = InMemoryLLMCache()
        snapshot = cache.stats()
        cache.set(key_for(), response())
        cache.get(key_for())
        assert isinstance(snapshot, CacheStats)
        assert snapshot.hits == 0


class TestCreditsSaved:
    """credits_saved is the cache's justification, so it must be exact."""

    def test_credits_saved_sums_hit_costs(self) -> None:
        """Two hits on a 0.01 USD response save 0.02 credits at 1.0 credits/USD."""
        cache = InMemoryLLMCache(credits_per_usd=1.0)
        cache.set(key_for(), response(cost_usd=0.01))
        cache.get(key_for())
        cache.get(key_for())
        assert cache.stats().credits_saved == pytest.approx(0.02)

    def test_credits_saved_honours_conversion_rate(self) -> None:
        """A non-unit credits_per_usd scales the saving."""
        cache = InMemoryLLMCache(credits_per_usd=2.5)
        cache.set(key_for(), response(cost_usd=0.04))
        cache.get(key_for())
        assert cache.stats().credits_saved == pytest.approx(0.1)

    def test_misses_save_nothing(self) -> None:
        """A miss cannot save credits."""
        cache = InMemoryLLMCache()
        cache.get(key_for())
        assert cache.stats().credits_saved == 0.0


class TestTTLExpiry:
    """TTL is checked against an injected clock, never a real sleep."""

    def test_entry_present_before_boundary(self) -> None:
        """Just inside the TTL, the entry is still served."""
        clock = FakeClock()
        cache = InMemoryLLMCache(ttl_seconds=100, time_fn=clock)
        cache.set(key_for(), response())
        clock.advance(99)
        assert cache.get(key_for()) is not None

    def test_entry_gone_after_boundary(self) -> None:
        """At the TTL boundary the entry has expired."""
        clock = FakeClock()
        cache = InMemoryLLMCache(ttl_seconds=100, time_fn=clock)
        cache.set(key_for(), response())
        clock.advance(100)
        assert cache.get(key_for()) is None

    def test_expiry_is_counted_and_entry_removed(self) -> None:
        """An expired lookup increments expirations and drops the entry."""
        clock = FakeClock()
        cache = InMemoryLLMCache(ttl_seconds=10, time_fn=clock)
        cache.set(key_for(), response())
        clock.advance(11)
        cache.get(key_for())
        stats = cache.stats()
        assert stats.expirations == 1
        assert stats.misses == 1
        assert stats.entries == 0

    def test_set_sweeps_expired_entries(self) -> None:
        """Storing a new entry purges stale ones without a background task."""
        clock = FakeClock()
        cache = InMemoryLLMCache(ttl_seconds=10, time_fn=clock)
        cache.set(key_for("1.0.0"), response())
        clock.advance(11)
        cache.set(key_for("2.0.0"), response())
        assert cache.size() == 1
        assert cache.stats().expirations == 1

    def test_non_positive_ttl_never_expires(self) -> None:
        """ttl_seconds <= 0 disables expiry entirely."""
        clock = FakeClock()
        cache = InMemoryLLMCache(ttl_seconds=0, time_fn=clock)
        cache.set(key_for(), response())
        clock.advance(10_000_000)
        assert cache.get(key_for()) is not None


class TestLRUEviction:
    """Least-recently-used, not least-recently-inserted."""

    def test_eviction_at_capacity(self) -> None:
        """Inserting N+1 entries into a capacity-N cache evicts exactly one."""
        cache = InMemoryLLMCache(max_entries=3)
        for index in range(4):
            cache.set(f"key-{index}", response())
        assert cache.size() == 3
        assert cache.stats().evictions == 1
        assert cache.get("key-0") is None

    def test_recently_read_key_survives(self) -> None:
        """A read refreshes recency, so a hot entry outlives a colder newer one."""
        cache = InMemoryLLMCache(max_entries=3)
        cache.set("hot", response())
        cache.set("cold-1", response())
        cache.set("cold-2", response())
        assert cache.get("hot") is not None
        cache.set("cold-3", response())
        assert cache.get("hot") is not None
        assert cache.get("cold-1") is None

    def test_eviction_counter_accumulates(self) -> None:
        """Every eviction is counted."""
        cache = InMemoryLLMCache(max_entries=1)
        for index in range(5):
            cache.set(f"key-{index}", response())
        assert cache.stats().evictions == 4
        assert cache.size() == 1

    def test_capacity_must_be_positive(self) -> None:
        """A zero-capacity cache is a configuration error, not a silent no-op."""
        with pytest.raises(ValueError, match="max_entries"):
            InMemoryLLMCache(max_entries=0)


class TestClear:
    """clear() resets entries and every counter."""

    def test_clear_resets_everything(self) -> None:
        """After clear(), the cache is indistinguishable from a fresh one."""
        cache = InMemoryLLMCache(max_entries=1)
        cache.set("a", response())
        cache.get("a")
        cache.get("missing")
        cache.set("b", response())
        cache.clear()
        stats = cache.stats()
        assert stats == CacheStats(
            hits=0,
            misses=0,
            hit_rate=0.0,
            evictions=0,
            expirations=0,
            credits_saved=0.0,
            entries=0,
        )
        assert cache.size() == 0
