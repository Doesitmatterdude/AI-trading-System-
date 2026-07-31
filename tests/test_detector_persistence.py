"""Tests for ListingDetector state persistence.

Verifies save_state() and load_state() correctly serialize
and deserialize snapshots for restart persistence.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest

try:
    from hermes.plugins.exchange_monitor.detector import ListingDetector
    from hermes.plugins.exchange_monitor.models import ExchangeMarketSnapshot

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")


def run_async(coro):
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


class TestDetectorPersistence:
    """Tests for ListingDetector save_state() and load_state()."""

    def test_save_state_creates_file(self, tmp_path):
        """save_state() should create a JSON file with snapshot data."""
        state_file = tmp_path / "state.json"
        detector = ListingDetector(state_path=state_file)

        snapshot = ExchangeMarketSnapshot(
            exchange="binance",
            markets={"BTC/USDT": {"symbol": "BTC/USDT", "base": "BTC", "quote": "USDT"}},
            fetched_at=datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC),
        )
        detector.set_previous_snapshot("binance", snapshot)

        run_async(detector.save_state())

        assert state_file.exists()
        data = json.loads(state_file.read_text())
        assert "binance" in data
        assert data["binance"]["exchange"] == "binance"
        assert "BTC/USDT" in data["binance"]["markets"]

    def test_load_state_restores_snapshots(self, tmp_path):
        """load_state() should restore previously saved snapshots."""
        state_file = tmp_path / "state.json"

        # Save state with one detector
        detector1 = ListingDetector(state_path=state_file)
        snapshot = ExchangeMarketSnapshot(
            exchange="kucoin",
            markets={
                "ETH/USDT": {"symbol": "ETH/USDT", "base": "ETH", "quote": "USDT"},
                "SOL/USDT": {"symbol": "SOL/USDT", "base": "SOL", "quote": "USDT"},
            },
            fetched_at=datetime(2024, 3, 10, 8, 30, 0, tzinfo=UTC),
        )
        detector1.set_previous_snapshot("kucoin", snapshot)
        run_async(detector1.save_state())

        # Load state with a new detector
        detector2 = ListingDetector(state_path=state_file)
        run_async(detector2.load_state())

        assert "kucoin" in detector2.previous_snapshots
        restored = detector2.previous_snapshots["kucoin"]
        assert restored.exchange == "kucoin"
        assert len(restored.markets) == 2
        assert "ETH/USDT" in restored.markets

    def test_load_state_missing_file(self, tmp_path):
        """load_state() should handle missing state file gracefully."""
        state_file = tmp_path / "nonexistent.json"
        detector = ListingDetector(state_path=state_file)

        # Should not raise
        run_async(detector.load_state())

        assert len(detector.previous_snapshots) == 0

    def test_load_state_corrupted_file(self, tmp_path):
        """load_state() should handle corrupted JSON gracefully."""
        state_file = tmp_path / "corrupted.json"
        state_file.write_text("not valid json {{{")

        detector = ListingDetector(state_path=state_file)
        # Should not raise
        run_async(detector.load_state())

        assert len(detector.previous_snapshots) == 0

    def test_save_state_multiple_exchanges(self, tmp_path):
        """save_state() should persist state for multiple exchanges."""
        state_file = tmp_path / "multi.json"
        detector = ListingDetector(state_path=state_file)

        for exchange in ["binance", "kucoin", "bybit"]:
            snapshot = ExchangeMarketSnapshot(
                exchange=exchange,
                markets={"BTC/USDT": {"symbol": "BTC/USDT", "base": "BTC", "quote": "USDT"}},
                fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
            detector.set_previous_snapshot(exchange, snapshot)

        run_async(detector.save_state())

        data = json.loads(state_file.read_text())
        assert len(data) == 3
        assert all(ex in data for ex in ["binance", "kucoin", "bybit"])

    def test_save_state_no_path_is_noop(self):
        """save_state() with no path configured should be a no-op."""
        detector = ListingDetector(state_path=None)
        snapshot = ExchangeMarketSnapshot(
            exchange="test",
            markets={},
            fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
        )
        detector.set_previous_snapshot("test", snapshot)

        # Should not raise
        run_async(detector.save_state())

    def test_load_state_no_path_is_noop(self):
        """load_state() with no path configured should be a no-op."""
        detector = ListingDetector(state_path=None)
        # Should not raise
        run_async(detector.load_state())
        assert len(detector.previous_snapshots) == 0

    def test_state_path_configurable_via_init(self, tmp_path):
        """state_path should be configurable via __init__."""
        path = tmp_path / "custom_state.json"
        detector = ListingDetector(state_path=path)
        assert detector._state_path == path

    def test_save_state_preserves_fetched_at_iso(self, tmp_path):
        """save_state() should serialize fetched_at as ISO string."""
        state_file = tmp_path / "iso_test.json"
        detector = ListingDetector(state_path=state_file)

        dt = datetime(2024, 6, 15, 14, 30, 45, tzinfo=UTC)
        snapshot = ExchangeMarketSnapshot(
            exchange="okx",
            markets={},
            fetched_at=dt,
        )
        detector.set_previous_snapshot("okx", snapshot)
        run_async(detector.save_state())

        data = json.loads(state_file.read_text())
        assert "2024-06-15" in data["okx"]["fetched_at"]
        assert "14:30:45" in data["okx"]["fetched_at"]


class TestDetectorStateAtomicity:
    """save_state must be atomic and must not block the event loop (TD-12)."""

    def test_save_state_replaces_through_a_temp_file(self, tmp_path, monkeypatch):
        """The write goes to a temp file in the same directory, then os.replace."""
        import os

        state_file = tmp_path / "atomic.json"
        detector = ListingDetector(state_path=state_file)
        detector.set_previous_snapshot("binance", _snapshot("binance"))

        replacements = []
        real_replace = os.replace

        def recording_replace(src, dst, *args, **kwargs):
            replacements.append((str(src), str(dst)))
            return real_replace(src, dst, *args, **kwargs)

        monkeypatch.setattr(os, "replace", recording_replace)
        run_async(detector.save_state())

        assert len(replacements) == 1
        src, dst = replacements[0]
        assert dst == str(state_file)
        # Atomicity requires the temp file to share the target's filesystem,
        # which means its own directory.
        assert os.path.dirname(src) == str(tmp_path)
        assert src != dst

    def test_save_state_leaves_no_temp_files_behind(self, tmp_path):
        state_file = tmp_path / "clean.json"
        detector = ListingDetector(state_path=state_file)
        detector.set_previous_snapshot("binance", _snapshot("binance"))

        run_async(detector.save_state())

        assert sorted(p.name for p in tmp_path.iterdir()) == ["clean.json"]

    def test_a_failed_write_leaves_the_previous_state_intact(self, tmp_path, monkeypatch):
        """A crash mid-write must never truncate the existing checkpoint."""
        import os

        state_file = tmp_path / "durable.json"
        detector = ListingDetector(state_path=state_file)
        detector.set_previous_snapshot("binance", _snapshot("binance"))
        run_async(detector.save_state())
        good_bytes = state_file.read_bytes()

        detector.set_previous_snapshot("kucoin", _snapshot("kucoin"))

        def boom(_fd):
            raise OSError("disk died mid-write")

        monkeypatch.setattr(os, "fsync", boom)
        with pytest.raises(OSError, match="disk died"):
            run_async(detector.save_state())

        # The old checkpoint is byte-for-byte unchanged and still parseable,
        # and the aborted attempt cleaned up after itself.
        assert state_file.read_bytes() == good_bytes
        assert json.loads(state_file.read_text())
        assert sorted(p.name for p in tmp_path.iterdir()) == ["durable.json"]

    def test_serialisation_and_io_run_off_the_event_loop(self, tmp_path):
        """The blocking work happens on a worker thread, via asyncio.to_thread."""
        import threading

        state_file = tmp_path / "thread.json"
        detector = ListingDetector(state_path=state_file)
        detector.set_previous_snapshot("binance", _snapshot("binance"))

        recorded: dict[str, int] = {}
        real_writer = ListingDetector._write_state_file

        def spy(target_path, snapshots):
            recorded["worker"] = threading.get_ident()
            return real_writer(target_path, snapshots)

        async def _run() -> None:
            recorded["loop"] = threading.get_ident()
            ListingDetector._write_state_file = staticmethod(spy)
            try:
                await detector.save_state()
            finally:
                ListingDetector._write_state_file = staticmethod(real_writer)

        run_async(_run())

        assert recorded["worker"] != recorded["loop"]

    def test_load_state_runs_off_the_event_loop(self, tmp_path):
        import threading

        state_file = tmp_path / "read.json"
        seed = ListingDetector(state_path=state_file)
        seed.set_previous_snapshot("binance", _snapshot("binance"))
        run_async(seed.save_state())

        recorded: dict[str, int] = {}
        real_reader = ListingDetector._read_state_file

        def spy(target_path):
            recorded["worker"] = threading.get_ident()
            return real_reader(target_path)

        async def _run() -> None:
            recorded["loop"] = threading.get_ident()
            ListingDetector._read_state_file = staticmethod(spy)
            try:
                await ListingDetector(state_path=state_file).load_state()
            finally:
                ListingDetector._read_state_file = staticmethod(real_reader)

        run_async(_run())

        assert recorded["worker"] != recorded["loop"]

    def test_save_state_creates_missing_parent_directories(self, tmp_path):
        state_file = tmp_path / "nested" / "deeper" / "state.json"
        detector = ListingDetector(state_path=state_file)
        detector.set_previous_snapshot("binance", _snapshot("binance"))

        run_async(detector.save_state())

        assert state_file.exists()


class TestDetectorRestartContinuity:
    """Checkpointed state means a restart resumes instead of re-baselining."""

    def _detector_over(self, state_file, markets):
        """A detector whose exchange fetch returns exactly ``markets``."""
        from unittest.mock import AsyncMock

        detector = ListingDetector(state_path=state_file)
        detector.fetch_exchange_snapshot = AsyncMock(
            return_value=ExchangeMarketSnapshot(
                exchange="binance",
                markets=markets,
                fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
            )
        )
        return detector

    def test_a_listing_that_appears_while_down_is_detected_after_restart(self, tmp_path):
        """The TD-19 fix: continuity across a process boundary."""
        state_file = tmp_path / "continuity.json"
        base = {"BTC/USDT": _market("BTC")}
        grown = {"BTC/USDT": _market("BTC"), "NEW/USDT": _market("NEW")}

        async def _run():
            # Process 1: establish the baseline, then exit.
            first = self._detector_over(state_file, base)
            await first.load_state()
            listings, _, _ = await first.detect_changes_for_exchange("binance")
            assert listings == []

            # Process 2 (restart): a new market appeared while we were down.
            second = self._detector_over(state_file, grown)
            await second.load_state()
            return await second.detect_changes_for_exchange("binance")

        listings, delistings, changes = run_async(_run())

        assert [listing.trading_pair for listing in listings] == ["NEW/USDT"]
        assert delistings == []
        assert changes == []

    def test_without_a_checkpoint_the_same_listing_is_missed(self, tmp_path):
        """Control case: memory-only state silently loses the event (old behaviour)."""
        base = {"BTC/USDT": _market("BTC")}
        grown = {"BTC/USDT": _market("BTC"), "NEW/USDT": _market("NEW")}

        async def _run():
            first = self._detector_over(None, base)
            await first.detect_changes_for_exchange("binance")
            second = self._detector_over(None, grown)
            await second.load_state()
            return await second.detect_changes_for_exchange("binance")

        listings, _, _ = run_async(_run())

        assert listings == []

    def test_a_second_restart_does_not_re_emit_the_same_listing(self, tmp_path):
        """No duplicate detection: once checkpointed, the market is known."""
        state_file = tmp_path / "no_duplicates.json"
        base = {"BTC/USDT": _market("BTC")}
        grown = {"BTC/USDT": _market("BTC"), "NEW/USDT": _market("NEW")}

        async def _run():
            first = self._detector_over(state_file, base)
            await first.load_state()
            await first.detect_changes_for_exchange("binance")

            second = self._detector_over(state_file, grown)
            await second.load_state()
            emitted_once = await second.detect_changes_for_exchange("binance")

            third = self._detector_over(state_file, grown)
            await third.load_state()
            emitted_twice = await third.detect_changes_for_exchange("binance")
            return emitted_once, emitted_twice

        first_cycle, second_cycle = run_async(_run())

        assert len(first_cycle[0]) == 1
        assert second_cycle[0] == []


def _snapshot(exchange: str) -> ExchangeMarketSnapshot:
    """A one-market snapshot for the given exchange."""
    return ExchangeMarketSnapshot(
        exchange=exchange,
        markets={"BTC/USDT": _market("BTC")},
        fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
    )


def _market(base: str) -> dict:
    """Minimal parsed market entry, shaped like ListingDetector produces."""
    return {
        "symbol": f"{base}/USDT",
        "base": base,
        "quote": "USDT",
        "type": "spot",
        "spot": True,
        "futures": False,
        "active": True,
        "margin": False,
    }
