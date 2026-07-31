# Reality Check Runbook

Copy-pasteable commands for the MILESTONE 1 tasks that **cannot** be executed in
the development sandbox. Run these on your own machine, where Docker and the
internet work.

Every step states the **exact command** and the **expected result**, so a pass or
fail is unambiguous. Where a check needs more than one command, there is a script
under `scripts/` that fails loudly with a non-zero exit code.

## Why these are here

Measured in the sandbox at the time of writing:

| Resource | Result |
|----------|--------|
| `https://api.binance.com/api/v3/ping` | HTTP 000, unreachable |
| `https://registry-1.docker.io/v2/` | HTTP 000, cannot pull `postgres:16` or `redis:7` |
| `https://pypi.org/simple/` | HTTP 000, `pip install` fails |
| `psql`, `postgres`, `redis-server`, `redis-cli` | not installed |
| `sqlalchemy`, `pydantic`, `structlog`, `ccxt`, `redis`, `asyncpg`, `alembic` | not installed |

So tasks 4, 7, 8, 9, 10 and 11 are environmentally blocked there. They are not
blocked here.

## Contents

- [Prerequisites](#prerequisites)
- [Task 4 — bring up the Docker stack](#task-4--bring-up-the-docker-stack)
- [Task 7 — 60-minute live Binance collection](#task-7--60-minute-live-binance-collection)
- [Task 8 — database verification queries](#task-8--database-verification-queries)
- [Task 9 — kill-and-restart recovery test](#task-9--kill-and-restart-recovery-test)
- [Task 10 — chaos tests](#task-10--chaos-tests)
- [Task 11 — performance benchmark](#task-11--performance-benchmark)
- [Full sequence](#full-sequence)

---

## Prerequisites

```bash
git clone https://github.com/Doesitmatterdude/AI-trading-System-.git
cd AI-trading-System-
git checkout milestone1-reality-check

python3 --version        # expect 3.12 or newer
docker --version
docker compose version
psql --version           # PostgreSQL client, needed for task 8
```

**Expected:** all five commands print a version. If `psql` is missing, install
your platform's `postgresql-client` package; task 8 needs it.

Create the environment file. **This is required** — `docker-compose.yml` declares
`env_file: - .env` for the `app` service and `.env` is gitignored, so
`docker compose up` fails without it (TECH_DEBT.md TD-08):

```bash
cp .env.example .env
```

**Expected:** `.env` exists. Do not commit it; it is gitignored.

Install the project locally as well, since tasks 7, 8, 10 and 11 run scripts on
the host rather than in the container:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
```

**Expected:** `Successfully installed hermes-0.1.0 ...`.

> If `pip install` fails on `pandas-ta`, that is TECH_DEBT.md TD-13: an unused
> dependency pinned to a beta that does not build against NumPy 2. Work around it
> with `pip install -e '.[dev]' --no-deps` followed by installing the packages you
> need, and record the failure.

Set the connection variables used by every step below:

```bash
export HERMES_DATABASE_URL='postgresql+asyncpg://hermes:hermes@localhost:5432/hermes'
export HERMES_REDIS_URL='redis://localhost:6379/0'
export PGHOST=localhost PGPORT=5432 PGUSER=hermes PGPASSWORD=hermes PGDATABASE=hermes
```

---

## Task 4 — bring up the Docker stack

### 4.1 Start PostgreSQL and Redis

```bash
docker compose up -d postgres redis
```

**Expected:** two containers created. `docker compose up` prints
`Container hermes-postgres  Started` and `Container hermes-redis  Started`.

> You will also see `the attribute 'version' is obsolete`. That is TECH_DEBT.md
> TD-17, cosmetic.

### 4.2 Confirm both are healthy

```bash
docker compose ps
```

**Expected:** both `hermes-postgres` and `hermes-redis` show status
`Up (healthy)`. `Up (health: starting)` means wait; `Up` with no health marker or
`Restarting` is a **FAIL**.

```bash
docker compose exec postgres pg_isready -U hermes
docker compose exec redis redis-cli ping
```

**Expected:** `/var/run/postgresql:5432 - accepting connections` and `PONG`.

### 4.3 Confirm the ports are reachable from the host

```bash
psql -c 'SELECT version();'
python3 -c "import os, redis; print(redis.Redis.from_url(os.environ['HERMES_REDIS_URL']).ping())"
```

**Expected:** a `PostgreSQL 16.x ...` banner, and `True`.

### 4.4 Migrate the schema

`docker-compose.yml` runs no migration (TECH_DEBT.md TD-08), so do it explicitly:

```bash
alembic upgrade head
alembic current
```

**Expected:** `Running upgrade -> 001_initial`, then
`Running upgrade 001_initial -> 002_research`, and `alembic current` prints
`002_research (head)`.

### 4.5 Verify the schema against the ORM — **the key check**

```bash
python3 scripts/verify_schema.py
```

**Expected:**

```
ORM declares 26 tables; database has 27      (26 + alembic_version)
pool: size=10 max_overflow=20
async sessions: 10 concurrent checkouts succeeded

checks run: NNN
OK: live schema matches the ORM
```

Exit code **0**. Any `FAILED:` block lists exactly which table, column,
nullability, index, unique constraint, foreign-key action or UUID default is
missing. Exit **1** is a schema mismatch and a P0; exit **2** means the script
could not connect.

```bash
psql -tAc "SELECT count(*) FROM information_schema.tables
           WHERE table_schema='public' AND table_name <> 'alembic_version';"
```

**Expected:** exactly `26`. Before this milestone this printed `12`.

### 4.6 Verify Redis Streams

```bash
python3 scripts/verify_redis.py
```

**Expected:** every line prefixed `ok`, then
`OK: RedisStreamsBus verified against a real Redis server`, exit code 0. A `FAIL`
line names the specific behaviour that broke.

### 4.7 The `app` service

```bash
docker compose up -d app
docker compose logs --tail=50 app
```

**Expected:** the container starts and prints the `hermes` CLI help, then exits,
because `docker/Dockerfile` sets `ENTRYPOINT ["python", "-m", "hermes"]` with no
command and the parser exits 1 without a subcommand.

**This is expected behaviour, not a pass.** The `app` service as shipped runs no
collector. Task 7 below does not use it, for the reason in TECH_DEBT.md TD-01.

---

## Task 7 — 60-minute live Binance collection

### 7.1 Confirm the exchange is reachable

```bash
curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 https://api.binance.com/api/v3/ping
```

**Expected:** `200`. Anything else (`000` = no route, `451` = geo-blocked) means
stop here; the rest of task 7 cannot run. Use a different `--exchange` from
`kucoin`, `kraken`, `okx`, `bybit`, `gate`, `mexc`, `bitget`, `coinbase`,
`bithumb`, `upbit` if Binance is blocked in your region.

### 7.2 Bounded connectivity smoke check first

```bash
python3 scripts/smoke_binance.py --exchange binance --timeout 60
```

**Expected:**

```
  binance server time: 2025-...  (clock skew 0.3s)
  inspected 25 of the events ListingCollector produced
  sample tokens: AAVE, ADA, ...
  listing_date_source breakdown: {'fallback_now': 25}

PASS: reached binance and parsed a real response
```

Exit **0** = pass. Exit **75** = the network flaked, retry; not a code defect.
Exit **1** = our collector or its expectations are wrong; that is a real bug,
capture the message.

> A breakdown of `{'fallback_now': N}` with no `'exchange'` entry is **correct
> behaviour, not a failure**: Binance's `fetchMarkets` supplies no listing date
> for spot pairs, so the collector stamps `now()` and now honestly says so. Before
> the TD-06 fix these were mislabelled `'exchange'`. If you see only `'exchange'`
> and never `'fallback_now'`, the provenance bug has regressed.

### 7.3 Record the starting row counts

```bash
psql -c "SELECT
           (SELECT count(*) FROM tokens) AS tokens,
           (SELECT count(*) FROM exchange_listings) AS listings,
           (SELECT count(*) FROM events) AS events;"
```

**Expected:** three numbers. On a fresh database, `0 | 0 | 0`. Write them down.

### 7.4 Run the collection for 60 minutes

```bash
python3 scripts/live_collection_run.py --minutes 60 --interval 300 --exchanges binance
```

**Expected:** a progress line roughly every 30 seconds, then a summary:

```
ran for 3600s (60.0 min)
detections: {'listing': N, 'delisting': M, 'change': K}
row deltas:
  tokens                      0 ->       12 (+12)
  exchange_listings           0 ->       12 (+12)
  events                      0 ->       12 (+12)

RESULT: PASS - N detection(s) produced X new row(s).
```

Interpret the exit code:

| Exit | Meaning |
|------|---------|
| 0 | detections occurred **and** rows were written. Task 7 passes. |
| 1, "INCONCLUSIVE" | Binance reported nothing new in 60 minutes, so persistence was never exercised. Not a defect. See 7.5. |
| 1, "FAIL" | detections occurred but **0 rows were written**. The persistence path is broken. This is a P0. |
| 2 | the run could not start. Read the message; usually the database is unreachable. |

> `--minutes 60` is the specified duration but the first detection cycle is the
> informative one: on a virgin state file every currently listed market counts as
> new, so rows should appear within the first cycle. If nothing appears in the
> first 10 minutes, stop and investigate rather than waiting an hour.

### 7.5 Why a short run already exercises persistence

`ExchangeMonitorPlugin` constructs `ListingDetector()` with **no** `state_path`, so
detector state is memory-only and `load_state()` is never called (TECH_DEBT.md
TD-19). Every process start therefore begins with an empty snapshot and the first
detection cycle reports **every** currently listed market as new.

**Consequence for this task:** you do not need to wait for a genuine new listing.
A short run is enough to prove the persistence path:

```bash
python3 scripts/live_collection_run.py --minutes 10 --interval 60 --exchanges binance
```

**Expected:** hundreds of listing detections in the first cycle and a matching row
increase, exit `0`.

**Consequence to record:** run the same command a second time.

```bash
psql -tAc "SELECT count(*) FROM events;"
python3 scripts/live_collection_run.py --minutes 10 --interval 60 --exchanges binance
psql -tAc "SELECT count(*) FROM events;"
psql -c "SELECT count(*) AS duplicate_groups FROM (
           SELECT 1 FROM events GROUP BY event_type, title, event_date
           HAVING count(*) > 1) d;"
```

**Expected, and this is the defect:** `events` roughly doubles and
`duplicate_groups` is large, because `exchange_listings` is protected by
`uq_exchange_listing` but `events` has no unique constraint. Write the numbers
down; they are the measured cost of TD-19. This is not a failure of task 7 —
persistence demonstrably works — it is a data-quality finding to report.

---

## Task 8 — database verification queries

One command runs all of it and fails loudly:

```bash
scripts/verify_data_integrity.sh
```

**Expected, on a healthy database:**

```
=== 6. HARD CHECK SUMMARY ===
 26 tables exist                                | 0 | PASS
 no orphaned events.token_id                    | 0 | PASS
 ...
OVERALL: PASS
RESULT: PASS - 26 tables present, no orphaned foreign keys, ...
```

Exit **0**. Exit **1** means at least one hard check failed and the failing rows
are printed. Exit **2** means the queries did not all run, so nothing is verified.

The script is a wrapper around `scripts/verify_data_integrity.sql`, which you can
also run directly to read the full detail:

```bash
psql -v ON_ERROR_STOP=1 -f scripts/verify_data_integrity.sql
```

### What it checks, and what "pass" means for each

| # | Check | Pass condition |
|---|-------|----------------|
| 0 | Schema completeness | `public_tables = 26`; the `EXCEPT` query returns **0 rows** |
| 1 | Row counts, all 26 tables | `events > 0` after task 7; otherwise nothing was collected |
| 2 | Foreign-key integrity | every `orphans` value is **0**, across all 15 declared foreign keys |
| 3 | Duplicate detection | every `duplicate_groups` value is **0** for all 6 unique constraints |
| 4 | NULL / empty in required columns | every `nulls` value is **0**; every `empties` value is **0** |
| 5 | Timestamps | `null_created_at` and `null_updated_at` are **0** for all 26 tables; every implausible-timestamp count is **0** |
| 6 | Hard check summary | `OVERALL: PASS` |

Two result sets are **informational, not pass/fail**:

- *semantic duplicates not covered by any constraint* — no unique constraint
  forbids two tokens with the same symbol or two identical research events. A
  large number after one 60-minute run means the detector is re-emitting known
  markets; investigate, but it is not a hard failure.
- *missing event dates* — most date columns are nullable by design. This
  quantifies how much collected data has no usable timestamp, which is the
  operational cost of TECH_DEBT.md TD-05.

### Ad-hoc queries

Exact row counts for every table, without the XML trick:

```bash
psql -c "SELECT relname AS table_name, n_live_tup AS approx_rows
         FROM pg_stat_user_tables ORDER BY n_live_tup DESC;"
```

**Expected:** 26 rows. Note `n_live_tup` is an estimate; section 1 of the SQL
file gives exact counts.

Database size and index usage:

```bash
psql -c "SELECT pg_size_pretty(pg_database_size(current_database())) AS db_size;"
psql -c "SELECT relname, indexrelname, idx_scan
         FROM pg_stat_user_indexes ORDER BY idx_scan DESC LIMIT 20;"
```

**Expected:** a size, and 20 index rows. `idx_scan = 0` everywhere just means
nothing has queried yet; it is not a failure.

---

## Task 9 — kill-and-restart recovery test

Tests that a hard kill loses nothing and that restart resumes cleanly.

### 9.1 Baseline

```bash
scripts/verify_data_integrity.sh > /tmp/before.txt 2>&1; echo "exit=$?"
psql -tAc "SELECT count(*) FROM events;" | tee /tmp/events_before.txt
```

**Expected:** exit `0`, and a row count written to `/tmp/events_before.txt`.

### 9.2 Start a collection run and kill it mid-flight

```bash
python3 scripts/live_collection_run.py --minutes 30 --interval 60 --exchanges binance &
COLLECTOR_PID=$!
sleep 120                       # let at least two cycles start
kill -9 "${COLLECTOR_PID}"      # SIGKILL: no graceful shutdown, no cleanup
wait "${COLLECTOR_PID}" 2>/dev/null
echo "killed"
```

**Expected:** `killed`. The process is gone; `ps -p "${COLLECTOR_PID}"` finds
nothing.

### 9.3 Confirm the database survived the kill

```bash
scripts/verify_data_integrity.sh > /tmp/after_kill.txt 2>&1; echo "exit=$?"
psql -tAc "SELECT count(*) FROM events;"
psql -tAc "SELECT count(*) FROM pg_prepared_xacts;"
```

**Expected:**
- exit `0` — no orphaned rows, no duplicates, no NULLs. A SIGKILL mid-transaction
  must roll back, never half-commit.
- the event count is **greater than or equal to** `/tmp/events_before.txt`. It
  must never be **less**.
- `pg_prepared_xacts` count is `0` — no transaction left hanging.

**FAIL if:** the verification exits non-zero, the count went down, or there is a
prepared transaction.

### 9.4 Restart and confirm it resumes without manual intervention

```bash
psql -tAc "SELECT count(*) FROM events;"
python3 scripts/live_collection_run.py --minutes 5 --interval 60 --exchanges binance
echo "exit=$?"
psql -tAc "SELECT count(*) FROM events;"
```

**Expected:** the run starts normally and exits `0`. Exit `2` is a **FAIL**: the
process cannot restart after a hard kill.

**Also expected, and this is the finding:** the second event count is much larger
than the first. Because detector state is memory-only (TECH_DEBT.md TD-19), the
restarted process has no memory of what it already saw and re-emits every market
as a new listing. Record the delta.

**What "recovery" therefore means here:** the process restarts cleanly and loses
no committed data, but it does **not** resume — it starts over. Report task 9 as
"restarts cleanly, does not resume", not as a clean pass.

> There is no state file to corrupt, because `ExchangeMonitorPlugin` never passes a
> `state_path`. If a future version does, a `json.JSONDecodeError` at this step is
> TECH_DEBT.md TD-12 confirmed in practice: `save_state` uses a plain
> non-atomic `write_text`, so a kill mid-write leaves truncated JSON.

### 9.5 Restart the database underneath a live process

```bash
python3 scripts/live_collection_run.py --minutes 10 --interval 60 --exchanges binance &
COLLECTOR_PID=$!
sleep 30
docker compose restart postgres
sleep 30
kill -TERM "${COLLECTOR_PID}"; wait "${COLLECTOR_PID}" 2>/dev/null
scripts/verify_data_integrity.sh; echo "exit=$?"
```

**Expected:** the collector logs connection errors during the restart window,
does not crash with an unhandled traceback, and the final verification exits `0`.

**FAIL if:** the process dies with an unhandled exception, or verification finds
orphans or duplicates caused by the interruption.

---

## Task 10 — chaos tests

One command runs all six scenarios, each with a stated expectation and a verdict:

```bash
scripts/chaos_test.sh
```

Or a subset:

```bash
scripts/chaos_test.sh db redis
scripts/chaos_test.sh http429 http500 timeout dns
```

**Expected:**

```
======================================================================
CHAOS TEST SUMMARY
======================================================================
passed: 13
failed: 0

RESULT: PASS - all 13 checks passed.
```

Exit **0** = every scenario passed. Exit **1** = at least one failed, and the
failing lines are printed to stderr. Exit **2** = preconditions not met.

### The scenarios and their pass conditions

| Scenario | Fault | Pass condition |
|----------|-------|----------------|
| `db` | `docker compose stop postgres` | while stopped, a connection **fails** (does not hang, does not succeed); after `start`, a connection succeeds within 60s with no manual step; repeated connections then succeed, proving the pool is not poisoned |
| `redis` | `docker compose stop redis` | `health_check()` returns `False` and `publish()` does **not** silently succeed; after `start`, `scripts/verify_redis.py` passes in full |
| `http429` | `ccxt.RateLimitExceeded` | `collect()` yields **0 events**, does not raise out, and closes the exchange connection **exactly once** |
| `http500` | `ccxt.ExchangeNotAvailable` | same as 429 |
| `timeout` | `ccxt.RequestTimeout` | same as 429 |
| `dns` | `OSError(-2, "Name or service not known")` | same as 429 |

Scenarios 3-6 inject the fault in-process, so no traffic reaches a real exchange
and no proxy is needed. The connection-close assertion is the important one: it
catches a leaked CCXT session, which is how a collector silently exhausts file
descriptors over days.

### Manual variants worth running once

Kill PostgreSQL abruptly rather than stopping it politely:

```bash
docker compose kill -s SIGKILL postgres
sleep 5
docker compose start postgres
sleep 20
scripts/verify_data_integrity.sh; echo "exit=$?"
```

**Expected:** exit `0`. PostgreSQL performs crash recovery on start; no data
committed before the kill may be lost.

Fill the connection pool and confirm the limit is enforced rather than silently
exceeded:

```bash
python3 - <<'PY'
import asyncio, os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def main():
    engine = create_async_engine(os.environ["HERMES_DATABASE_URL"], pool_size=2, max_overflow=0)
    async def hold(i):
        async with engine.connect() as c:
            await c.execute(text("SELECT pg_sleep(2)"))
            return i
    try:
        print("results:", await asyncio.wait_for(asyncio.gather(*(hold(i) for i in range(6))), 60))
    finally:
        await engine.dispose()

asyncio.run(main())
PY
```

**Expected:** `results: [0, 1, 2, 3, 4, 5]` after roughly 6 seconds — the six
requests queue through two connections. **FAIL** if it raises `TimeoutError` or
opens more than two backends (check with
`psql -tAc "SELECT count(*) FROM pg_stat_activity WHERE datname='hermes';"` while
it runs).

---

## Task 11 — performance benchmark

```bash
python3 scripts/benchmark.py --exchange binance
```

To measure disk I/O where PostgreSQL actually stores data, point `--disk-path` at
the Docker volume mount rather than the repository:

```bash
docker volume inspect ai-trading-system-_postgres_data --format '{{ .Mountpoint }}'
sudo python3 scripts/benchmark.py --disk-path /var/lib/docker/volumes/.../_data
```

**Expected output shape:**

```
-- CPU --
  8 cores, load 0.42/0.51/0.60 (5% of capacity over 1m)
-- DISK --
  .: 210.4 GB free of 460.0 GB
-- DATABASE --
  localhost:5432/hermes
  server_version=16.x
-- COLLECTOR (binance) --
  3187 events in 4.12s
-- MEMORY --
  peak 148.3 MB, average 121.7 MB over 63 samples

=== BENCHMARK RESULTS ===
  cpu_count                      8.00 cores   -
  db_connect_ms                 42.11 ms      PASS
  db_select1_p95_ms              0.61 ms      PASS
  ...
RESULT: PASS - every threshold met.
```

Exit **0** = every threshold met. Exit **1** = at least one missed, and each is
listed with the value and the threshold. Exit **2** = the benchmark could not run.

### What is measured, and the pass threshold

| Metric | Threshold | Why |
|--------|-----------|-----|
| `db_connect_ms` | ≤ 1000 | a slower first connect points at DNS or TLS trouble |
| `db_select1_p95_ms` | ≤ 25 | round-trip overhead; a local container should be well under 2 ms |
| `db_insert_p95_ms` | ≤ 50 | single-row write including WAL flush |
| `db_indexed_select_p95_ms` | ≤ 50 | proves indexes are used, not sequential scans |
| `db_batch_1000_ms` | ≤ 10000 | batch write path used by the backfill engine |
| `disk_write_mb_s` | ≥ 5 | 128 MiB of incompressible data with `fsync` |
| `disk_read_mb_s` | ≥ 10 | same file, page cache dropped where permitted |
| `peak_rss_mb` | ≤ 1024 | catches a collector that buffers every market in memory |
| `collector_seconds` | ≤ 120 | one full `fetchMarkets` pass and parse |

Informational, no threshold: `cpu_count`, `loadavg_1m/5m/15m`,
`process_cpu_user_s`, `process_cpu_sys_s`, `disk_free_gb`, `avg_rss_mb`,
`memory_samples`, `db_select1_median_ms`, `db_insert_median_ms`,
`db_batch_rows_per_s`, `collector_events`, `collector_ms_per_event`.

Peak and average memory come from sampling `/proc/self/statm` every 200 ms on a
background thread for the whole run, so the peak is a real high-water mark rather
than a single reading at the end.

### Database-side statistics to capture alongside

```bash
psql -c "SELECT numbackends, xact_commit, xact_rollback, blks_read, blks_hit,
                tup_inserted, tup_fetched, deadlocks
         FROM pg_stat_database WHERE datname = current_database();"
```

**Expected:** `deadlocks = 0`, and a cache hit ratio
`blks_hit / (blks_hit + blks_read)` above 0.95 once the run has warmed up. A hit
ratio below 0.90 means `shared_buffers` is too small for this workload.

---

## Full sequence

```bash
set -e
cd AI-trading-System-
git checkout milestone1-reality-check
cp .env.example .env
source .venv/bin/activate
export HERMES_DATABASE_URL='postgresql+asyncpg://hermes:hermes@localhost:5432/hermes'
export HERMES_REDIS_URL='redis://localhost:6379/0'
export PGHOST=localhost PGPORT=5432 PGUSER=hermes PGPASSWORD=hermes PGDATABASE=hermes

# Task 4
docker compose up -d postgres redis
sleep 20
docker compose ps
alembic upgrade head
python3 scripts/verify_schema.py
python3 scripts/verify_redis.py

# Task 7
python3 scripts/smoke_binance.py --timeout 60
python3 scripts/live_collection_run.py --minutes 60 --interval 300 --exchanges binance

# Task 8
scripts/verify_data_integrity.sh

# Task 10
scripts/chaos_test.sh

# Task 11
python3 scripts/benchmark.py --exchange binance

# Task 9 is interactive by nature; follow its section above.
```

Record the exit code of each step. `set -e` stops at the first failure, which is
the point: every script in this runbook fails loudly.
