"""Tests for ListingDetector state persistence.

Verifies save_state() and load_state() correctly serialize
and deserialize snapshots for restart persistence.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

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
    return asyncio.get_event_loop().run_until_complete(coro)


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
                markets={f"BTC/USDT": {"symbol": "BTC/USDT", "base": "BTC", "quote": "USDT"}},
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
