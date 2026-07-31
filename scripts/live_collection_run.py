#!/usr/bin/env python3
"""Timed live collection run against real exchanges and a real database.

MILESTONE 1 task 7: run the collector for a fixed duration against live
exchanges, persist what it finds, and report what actually landed in PostgreSQL.

**This is a measurement harness around the real composition root, not a second
wiring of its own.** Since TD-01 was fixed it builds a
:class:`hermes.app.HermesApplication` -- exactly what ``python -m hermes run``
builds -- and only adds row counting and detection counting around it, so what
it measures is the shipped code path.

Usage:

    HERMES_DATABASE_URL=postgresql+asyncpg://hermes:hermes@localhost:5432/hermes \\
        python3 scripts/live_collection_run.py --minutes 60 --interval 300

Exit codes: 0 the run completed and persisted rows, 1 the run completed but
persisted nothing or lost rows, 2 could not run.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import sys
import time
from datetime import UTC, datetime

REPO_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if os.path.isdir(REPO_SRC):
    sys.path.insert(0, os.path.abspath(REPO_SRC))

#: Tables whose growth proves the collector reached the database.
WATCHED_TABLES = ("tokens", "exchange_listings", "events")


def _database_url() -> str:
    """Resolve the database URL from ``HERMES_DATABASE_URL`` or settings."""
    url = os.environ.get("HERMES_DATABASE_URL")
    if url:
        return url
    from hermes.core.config import get_settings

    return get_settings().database_url


async def _counts(session_factory) -> dict[str, int]:
    """Current row count for each watched table."""
    from sqlalchemy import text

    async with session_factory() as session:
        return {
            table: int((await session.execute(text(f'SELECT count(*) FROM "{table}"'))).scalar())
            for table in WATCHED_TABLES
        }


async def _amain(
    minutes: float,
    interval: int,
    exchanges: list[str] | None,
    state_path: str | None,
) -> int:
    """Run the composition root for the requested duration and report."""
    from pathlib import Path

    from sqlalchemy.ext.asyncio import create_async_engine

    from hermes.app import AppConfig, HermesApplication
    from hermes.core.config import get_settings
    from hermes.database.session import create_session_factory

    settings = get_settings()
    url = _database_url()
    print(f"database: {url.rsplit('@', 1)[-1]}")

    engine = create_async_engine(
        url,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
    )
    session_factory = create_session_factory(engine)

    detections = {"listing": 0, "delisting": 0, "change": 0}

    try:
        before = await _counts(session_factory)
        print(f"row counts before: {before}")

        config = AppConfig.from_settings(
            settings,
            exchange_ids=tuple(exchanges) if exchanges else None,
            interval_seconds=interval,
            state_path=Path(state_path) if state_path else None,
        )
        app = HermesApplication(config, engine=engine, session_factory=session_factory)

        # Count detections independently of persistence so a persistence failure
        # is distinguishable from the exchanges simply being quiet.
        def counter(kind: str):  # noqa: ANN202
            def record(_payload: object) -> None:
                detections[kind] += 1

            return record

        await app.startup()
        assert app.monitor is not None
        app.monitor.register_listing_callback(counter("listing"))
        app.monitor.register_delisting_callback(counter("delisting"))
        app.monitor.register_change_callback(counter("change"))
        print(f"state file: {config.state_path or 'memory-only'}")

        deadline = time.monotonic() + minutes * 60
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop.set)

        started = datetime.now(UTC)
        print(
            f"started {started.isoformat()}; running for {minutes:g} minute(s), "
            f"cycle interval {interval}s. Ctrl+C stops early."
        )

        while time.monotonic() < deadline and not stop.is_set():
            remaining = min(30.0, deadline - time.monotonic())
            if remaining <= 0:
                break
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=remaining)
            current = await _counts(session_factory)
            elapsed = (datetime.now(UTC) - started).total_seconds()
            print(
                f"  t+{elapsed:6.0f}s  detections={detections}  "
                f"rows={ {k: current[k] - before[k] for k in current} }",
                flush=True,
            )

        print("stopping...")
        await app.shutdown()

        after = await _counts(session_factory)
        elapsed = (datetime.now(UTC) - started).total_seconds()

        print(f"\nran for {elapsed:.0f}s ({elapsed / 60:.1f} min)")
        print(f"detections: {detections}")
        print("row deltas:")
        for table in WATCHED_TABLES:
            print(
                f"  {table:20} {before[table]:8} -> {after[table]:8} "
                f"(+{after[table] - before[table]})"
            )

        total_detected = sum(detections.values())
        total_written = sum(after[t] - before[t] for t in WATCHED_TABLES)

        if total_detected == 0:
            print(
                "\nRESULT: INCONCLUSIVE - the exchanges reported no new listings, "
                "delistings or changes during this window, so persistence was "
                "never invoked. Re-run for longer, or seed a detection by "
                "deleting the detector state file first.",
                file=sys.stderr,
            )
            return 1
        if total_written == 0:
            print(
                f"\nRESULT: FAIL - {total_detected} detection(s) but 0 rows written. "
                "The persistence path is broken.",
                file=sys.stderr,
            )
            return 1

        print(
            f"\nRESULT: PASS - {total_detected} detection(s) produced "
            f"{total_written} new row(s). Now run "
            "scripts/verify_data_integrity.sh to check what was written."
        )
        return 0
    finally:
        await engine.dispose()


def main() -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--minutes", type=float, default=60.0, help="run duration in minutes (default: 60)"
    )
    parser.add_argument(
        "--interval", type=int, default=300, help="detection cycle interval in seconds"
    )
    parser.add_argument(
        "--exchanges", nargs="+", default=None, help="exchange ids (default: binance only)"
    )
    parser.add_argument(
        "--state-path",
        default="var/hermes/exchange_monitor_state.json",
        help=(
            "detector checkpoint file (default: var/hermes/exchange_monitor_state.json; "
            "pass an empty string for memory-only state)"
        ),
    )
    args = parser.parse_args()

    try:
        return asyncio.run(_amain(args.minutes, args.interval, args.exchanges, args.state_path))
    except Exception as exc:  # noqa: BLE001 - the harness must fail loudly
        print(
            f"FAILED: the collection run could not start or crashed: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
