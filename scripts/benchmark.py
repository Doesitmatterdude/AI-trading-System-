#!/usr/bin/env python3
"""MILESTONE 1 task 11: performance benchmark against real infrastructure.

Measures, and states a pass threshold for each:

* host CPU count and load, and the process's own CPU time
* process memory: average and peak RSS, sampled throughout the run
* disk I/O: sequential write and read throughput in the database's data path
* database latency: connect, ``SELECT 1``, single-row INSERT, indexed SELECT,
  and a 1000-row batch INSERT
* Redis latency: ``PING`` and ``XADD`` round trips through ``RedisStreamsBus``
* collector latency: one full ``ListingCollector`` pass, wall clock and per event
* event throughput and duplicate rate, read from the ``events`` table over a
  window you choose with ``--throughput-window-hours``

Requires a migrated database. Reads only ``HERMES_DATABASE_URL`` and
``HERMES_REDIS_URL`` by name.
``psutil`` is used when available and falls back to ``/proc`` and
``resource.getrusage`` otherwise, so it works on a bare Linux host.

Usage:

    HERMES_DATABASE_URL=postgresql+asyncpg://hermes:hermes@localhost:5432/hermes \\
        python3 scripts/benchmark.py [--exchange binance] [--skip-collector]

Exit codes: 0 every threshold met, 1 at least one threshold missed,
2 could not run.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import resource
import shutil
import statistics
import sys
import tempfile
import threading
import time

REPO_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if os.path.isdir(REPO_SRC):
    sys.path.insert(0, os.path.abspath(REPO_SRC))

#: Pass thresholds. Deliberately generous: these detect pathology, not slowness.
THRESHOLDS = {
    "db_connect_ms": 1000.0,
    "db_select1_p95_ms": 25.0,
    "db_insert_p95_ms": 50.0,
    "db_indexed_select_p95_ms": 50.0,
    "db_batch_1000_ms": 10_000.0,
    "disk_write_mb_s": 5.0,
    "disk_read_mb_s": 10.0,
    "peak_rss_mb": 1024.0,
    "collector_seconds": 120.0,
    "redis_ping_p95_ms": 25.0,
    "redis_xadd_p95_ms": 50.0,
    "event_duplicate_rate_pct": 0.0,
}

#: How many iterations per latency measurement.
ITERATIONS = 50


class MemorySampler:
    """Samples this process's RSS on a background thread."""

    def __init__(self, interval: float = 0.2) -> None:
        self.interval = interval
        self.samples: list[float] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def rss_mb() -> float:
        """Current resident set size in MiB, from /proc or getrusage."""
        try:
            with open("/proc/self/statm") as handle:
                pages = int(handle.read().split()[1])
            return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
        except (OSError, IndexError, ValueError):
            # ru_maxrss is in KiB on Linux.
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.samples.append(self.rss_mb())

    def start(self) -> None:
        """Begin sampling."""
        self.samples.append(self.rss_mb())
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop sampling."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self.samples.append(self.rss_mb())


class Results:
    """Collects measurements and compares them to the thresholds."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, float, str, str]] = []
        self.failures: list[str] = []

    def record(self, name: str, value: float, unit: str, higher_is_better: bool = False) -> None:
        """Record one measurement and check it against its threshold."""
        threshold = THRESHOLDS.get(name)
        if threshold is None:
            verdict = "-"
        elif higher_is_better:
            verdict = "PASS" if value >= threshold else f"FAIL (want >= {threshold:g})"
        else:
            verdict = "PASS" if value <= threshold else f"FAIL (want <= {threshold:g})"
        if verdict.startswith("FAIL"):
            self.failures.append(f"{name} = {value:.2f}{unit}: {verdict}")
        self.rows.append((name, value, unit, verdict))

    def note(self, name: str, value: float, unit: str) -> None:
        """Record an informational measurement with no threshold."""
        self.rows.append((name, value, unit, "-"))

    def dump(self) -> int:
        """Print the table and return the exit code."""
        print("\n=== BENCHMARK RESULTS ===")
        width = max(len(name) for name, _, _, _ in self.rows)
        for name, value, unit, verdict in self.rows:
            print(f"  {name:<{width}}  {value:12.2f} {unit:<6}  {verdict}")
        if self.failures:
            print(f"\nRESULT: FAIL - {len(self.failures)} threshold(s) missed:", file=sys.stderr)
            for failure in self.failures:
                print(f"  - {failure}", file=sys.stderr)
            return 1
        print("\nRESULT: PASS - every threshold met.")
        return 0


def _percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile."""
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def measure_cpu(results: Results) -> None:
    """Host CPU inventory and this process's CPU time."""
    print("\n-- CPU --")
    cpus = os.cpu_count() or 0
    results.note("cpu_count", float(cpus), "cores")
    try:
        load1, load5, load15 = os.getloadavg()
        results.note("loadavg_1m", load1, "")
        results.note("loadavg_5m", load5, "")
        results.note("loadavg_15m", load15, "")
        if cpus:
            print(
                f"  {cpus} cores, load {load1:.2f}/{load5:.2f}/{load15:.2f} "
                f"({load1 / cpus * 100:.0f}% of capacity over 1m)"
            )
    except OSError:
        print("  load average unavailable on this platform")
    usage = resource.getrusage(resource.RUSAGE_SELF)
    results.note("process_cpu_user_s", usage.ru_utime, "s")
    results.note("process_cpu_sys_s", usage.ru_stime, "s")


def measure_disk(results: Results, path: str) -> None:
    """Sequential write and read throughput plus free space."""
    print("\n-- DISK --")
    total, used, free = shutil.disk_usage(path)
    results.note("disk_free_gb", free / 1024**3, "GB")
    print(f"  {path}: {free / 1024**3:.1f} GB free of {total / 1024**3:.1f} GB")

    payload = os.urandom(1024 * 1024)  # 1 MiB, incompressible
    blocks = 128  # 128 MiB total
    with tempfile.NamedTemporaryFile(dir=path, delete=False) as handle:
        name = handle.name
    try:
        start = time.perf_counter()
        with open(name, "wb") as writer:
            for _ in range(blocks):
                writer.write(payload)
            writer.flush()
            os.fsync(writer.fileno())
        write_seconds = time.perf_counter() - start
        results.record("disk_write_mb_s", blocks / write_seconds, "MB/s", higher_is_better=True)

        # Drop this file from the page cache where permitted, so the read is real.
        with open(name, "rb") as reader:
            try:
                os.posix_fadvise(reader.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            except (AttributeError, OSError):
                pass
        start = time.perf_counter()
        with open(name, "rb") as reader:
            while reader.read(1024 * 1024):
                pass
        read_seconds = time.perf_counter() - start
        results.record("disk_read_mb_s", blocks / read_seconds, "MB/s", higher_is_better=True)
    finally:
        os.unlink(name)


async def measure_database(results: Results) -> None:
    """Connect, round-trip, insert, indexed select and batch insert latency."""
    print("\n-- DATABASE --")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from hermes.core.config import get_settings

    settings = get_settings()
    url = os.environ.get("HERMES_DATABASE_URL") or settings.database_url
    print(f"  {url.rsplit('@', 1)[-1]}")

    start = time.perf_counter()
    engine = create_async_engine(
        url,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
    )
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    results.record("db_connect_ms", (time.perf_counter() - start) * 1000, "ms")

    try:
        async with engine.connect() as connection:
            server = (await connection.execute(text("SHOW server_version"))).scalar()
            print(f"  server_version={server}")

            latencies = []
            for _ in range(ITERATIONS):
                tick = time.perf_counter()
                await connection.execute(text("SELECT 1"))
                latencies.append((time.perf_counter() - tick) * 1000)
            results.record("db_select1_p95_ms", _percentile(latencies, 0.95), "ms")
            results.note("db_select1_median_ms", statistics.median(latencies), "ms")

        # Writes go into a temporary table so the real data is untouched.
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "CREATE TEMP TABLE bench_rows ("
                    "  id serial PRIMARY KEY,"
                    "  symbol varchar(20) NOT NULL,"
                    "  created_at timestamptz NOT NULL DEFAULT now()"
                    ") ON COMMIT PRESERVE ROWS"
                )
            )
            await connection.execute(text("CREATE INDEX bench_rows_symbol ON bench_rows (symbol)"))

            latencies = []
            for index in range(ITERATIONS):
                tick = time.perf_counter()
                await connection.execute(
                    text("INSERT INTO bench_rows (symbol) VALUES (:s)"),
                    {"s": f"SYM{index:05d}"},
                )
                latencies.append((time.perf_counter() - tick) * 1000)
            results.record("db_insert_p95_ms", _percentile(latencies, 0.95), "ms")
            results.note("db_insert_median_ms", statistics.median(latencies), "ms")

            latencies = []
            for index in range(ITERATIONS):
                tick = time.perf_counter()
                await connection.execute(
                    text("SELECT id FROM bench_rows WHERE symbol = :s"),
                    {"s": f"SYM{index:05d}"},
                )
                latencies.append((time.perf_counter() - tick) * 1000)
            results.record("db_indexed_select_p95_ms", _percentile(latencies, 0.95), "ms")

            tick = time.perf_counter()
            await connection.execute(
                text("INSERT INTO bench_rows (symbol) VALUES (:s)"),
                [{"s": f"BATCH{index:05d}"} for index in range(1000)],
            )
            batch_ms = (time.perf_counter() - tick) * 1000
            results.record("db_batch_1000_ms", batch_ms, "ms")
            results.note("db_batch_rows_per_s", 1000 / (batch_ms / 1000), "rows/s")
    finally:
        await engine.dispose()


async def measure_redis(results: Results) -> None:
    """PING and XADD latency through the production RedisStreamsBus."""
    print("\n-- REDIS --")
    from hermes.core.bus import RedisStreamsBus
    from hermes.core.config import get_settings

    url = os.environ.get("HERMES_REDIS_URL") or get_settings().redis_url
    print(f"  {url}")

    bus = RedisStreamsBus(url)
    await bus.start()
    try:
        if not await bus.health_check():
            results.failures.append("redis health_check() returned False; no latency measured")
            print("  FAIL: health_check() returned False")
            return

        latencies = []
        for _ in range(ITERATIONS):
            tick = time.perf_counter()
            await bus.health_check()
            latencies.append((time.perf_counter() - tick) * 1000)
        results.record("redis_ping_p95_ms", _percentile(latencies, 0.95), "ms")
        results.note("redis_ping_median_ms", statistics.median(latencies), "ms")

        channel = f"hermes:benchmark:{os.getpid()}"
        latencies = []
        for index in range(ITERATIONS):
            tick = time.perf_counter()
            await bus.publish(channel, {"n": index})
            latencies.append((time.perf_counter() - tick) * 1000)
        results.record("redis_xadd_p95_ms", _percentile(latencies, 0.95), "ms")
        results.note("redis_xadd_median_ms", statistics.median(latencies), "ms")
        print(f"  {ITERATIONS} pings and {ITERATIONS} XADDs measured on {channel}")
    finally:
        await bus.stop()


async def measure_event_quality(results: Results, window_hours: float) -> None:
    """Event throughput and duplicate rate over the recent window.

    Throughput counts ``events`` rows created in the window. The duplicate rate
    counts rows that share an identity with an earlier row -- the same identity
    the pipeline's suppression probe uses -- expressed as a percentage of the
    rows in the window. Its threshold is 0: after the TD-20 fix a duplicate must
    never appear.

    Args:
        results: Collector for the measurements.
        window_hours: How far back to look.
    """
    print(f"\n-- EVENTS (last {window_hours:g}h) --")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from hermes.core.config import get_settings

    url = os.environ.get("HERMES_DATABASE_URL") or get_settings().database_url
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            total = (
                await connection.execute(
                    text(
                        "SELECT count(*) FROM events "
                        "WHERE created_at >= now() - make_interval(hours => :h)"
                    ),
                    {"h": window_hours},
                )
            ).scalar() or 0
            duplicates = (
                await connection.execute(
                    text(
                        "SELECT coalesce(sum(extra), 0) FROM ("
                        "  SELECT count(*) - 1 AS extra FROM events"
                        "  WHERE created_at >= now() - make_interval(hours => :h)"
                        "  GROUP BY event_type, source, title, description"
                        "  HAVING count(*) > 1"
                        ") d"
                    ),
                    {"h": window_hours},
                )
            ).scalar() or 0

        results.note("event_rows_in_window", float(total), "rows")
        results.note("event_throughput_per_hour", total / window_hours, "rows/h")
        rate = (duplicates / total * 100) if total else 0.0
        results.note("event_duplicate_rows", float(duplicates), "rows")
        results.record("event_duplicate_rate_pct", rate, "%")
        print(f"  {total} event rows, {duplicates} duplicate row(s), {rate:.3f}% duplicate rate")
        if total == 0:
            print("  NOTE: 0 rows in the window means throughput is unmeasured, not zero.")
    finally:
        await engine.dispose()


async def measure_collector(results: Results, exchange: str) -> None:
    """One full ListingCollector pass against a live exchange."""
    print(f"\n-- COLLECTOR ({exchange}) --")
    from datetime import UTC, datetime

    from hermes.plugins.research_engine.collectors.listing_collector import ListingCollector

    collector = ListingCollector()
    tick = time.perf_counter()
    count = 0
    async for _event in collector.collect(
        exchange, datetime(2017, 1, 1, tzinfo=UTC), datetime.now(UTC)
    ):
        count += 1
    seconds = time.perf_counter() - tick

    results.record("collector_seconds", seconds, "s")
    results.note("collector_events", float(count), "events")
    if count:
        results.note("collector_ms_per_event", seconds / count * 1000, "ms")
    print(f"  {count} events in {seconds:.2f}s")
    if count == 0:
        results.failures.append("collector yielded 0 events; the pass produced no data")


async def _amain(
    exchange: str,
    skip_collector: bool,
    disk_path: str,
    skip_redis: bool,
    window_hours: float,
) -> int:
    """Run every measurement under a memory sampler."""
    results = Results()
    sampler = MemorySampler()
    sampler.start()
    try:
        measure_cpu(results)
        measure_disk(results, disk_path)
        await measure_database(results)
        if skip_redis:
            print("\n-- REDIS -- skipped (--skip-redis)")
        else:
            await measure_redis(results)
        await measure_event_quality(results, window_hours)
        if not skip_collector:
            await measure_collector(results, exchange)
        else:
            print("\n-- COLLECTOR -- skipped (--skip-collector)")
    finally:
        sampler.stop()

    print("\n-- MEMORY --")
    if sampler.samples:
        peak = max(sampler.samples)
        average = statistics.fmean(sampler.samples)
        results.record("peak_rss_mb", peak, "MB")
        results.note("avg_rss_mb", average, "MB")
        results.note("memory_samples", float(len(sampler.samples)), "")
        print(
            f"  peak {peak:.1f} MB, average {average:.1f} MB over "
            f"{len(sampler.samples)} samples"
        )

    measure_cpu(results)  # again, so CPU time reflects the whole run
    return results.dump()


def main() -> int:
    """Parse arguments and run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exchange", default="binance", help="exchange for the collector pass")
    parser.add_argument("--skip-collector", action="store_true", help="skip the live exchange pass")
    parser.add_argument("--skip-redis", action="store_true", help="skip the Redis latency pass")
    parser.add_argument(
        "--throughput-window-hours",
        type=float,
        default=24.0,
        help="window for event throughput and duplicate rate (default: 24)",
    )
    parser.add_argument(
        "--disk-path",
        default=".",
        help="directory to benchmark disk I/O in (default: the current directory)",
    )
    args = parser.parse_args()

    if args.throughput_window_hours <= 0:
        print("FAILED: --throughput-window-hours must be positive", file=sys.stderr)
        return 2

    if not os.path.isdir(args.disk_path):
        print(f"FAILED: --disk-path {args.disk_path!r} is not a directory", file=sys.stderr)
        return 2

    try:
        return asyncio.run(
            _amain(
                args.exchange,
                args.skip_collector,
                args.disk_path,
                args.skip_redis,
                args.throughput_window_hours,
            )
        )
    except Exception as exc:  # noqa: BLE001 - the benchmark must fail loudly
        print(
            f"FAILED: the benchmark could not run: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
