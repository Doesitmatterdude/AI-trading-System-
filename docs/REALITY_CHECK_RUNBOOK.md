# Reality Check Runbook

Copy-pasteable commands for the MILESTONE 1 tasks that **cannot** be executed in
the development sandbox. Run these on your own machine, where Docker and the
internet work.

Every step states the **exact command** and the **expected result**, so a pass or
fail is unambiguous. Where a check needs more than one command, there is a script
under `scripts/` that fails loudly with a non-zero exit code.

> **What is being run.** Since TD-01 was fixed, the thing under test is the
> shipped entry point **`python -m hermes run`** — the composition root in
> `src/hermes/app.py`. It builds the shared engine and session factory, starts a
> `MessageBus`, constructs the `EventPipeline` and registers its
> `process_listing` / `process_delisting` / `process_change` on the monitor, and
> starts the collectors, all with ordered startup and shutdown. `run-monitor`
> still exists and still writes nothing; do not use it for these tasks.
>
> **Unattended alternative.** `scripts/reality_check.sh` performs tasks 4 and 7
> through 11 in one go with a distinct exit code per phase. See
> [Unattended full run](#unattended-full-run). The per-task sections below are
> the manual equivalent, and `VERIFICATION_CHECKLIST.md` is the tick-box form.

## Why these are here

Measured in the sandbox at the time of writing:

| Resource | Result |
|----------|--------|
| `https://api.binance.com/api/v3/ping` | HTTP 000, unreachable |
| `https://registry-1.docker.io/v2/` | HTTP 000, cannot pull `postgres:16` or `redis:7` |
| `https://pypi.org/simple/` | HTTP 000, `pip install` fails |
| `psql`, `postgres`, `redis-server`, `redis-cli` | not installed; nothing listening on 5432 or 6379 |
| `structlog`, `pydantic`, `pydantic_settings`, `sqlalchemy`, `ccxt`, `aiosqlite` | not installed; `tests/stubs.py` substitutes them, so the unit suite runs but is **partially stubbed** (TD-18) |

So tasks 4, 7, 8, 9, 10 and 11 are environmentally blocked there. They are not
blocked here.

## Contents

- [Prerequisites](#prerequisites)
- [Unattended full run](#unattended-full-run)
- [Task 4 — bring up the Docker stack](#task-4--bring-up-the-docker-stack)
- [Task 7 — 24-hour live Binance collection](#task-7--24-hour-live-binance-collection)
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
git checkout milestone1-composition-root

python3 --version        # expect 3.12 or newer
docker --version
docker compose version
psql --version           # PostgreSQL client, needed for task 8
```

**Expected:** all five commands print a version. If `psql` is missing, install
your platform's `postgresql-client` package; task 8 needs it.

Creating the environment file is now **optional** — `docker-compose.yml` declares
`env_file: [{path: .env, required: false}]`, so a fresh clone comes up on the
defaults in `Settings` (TD-08 fixed). Create it anyway if you want to override
anything:

```bash
cp .env.example .env        # optional
```

**Expected:** either way, `docker compose config` exits 0. `docker compose config`
returning `env file ... not found` means your Compose is older than 2.24; upgrade
it or create `.env`.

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

## Unattended full run

Everything below, in one command, with a distinct exit code per phase:

```bash
scripts/reality_check.sh
```

**Expected:** `RESULT: PASS - every check in phases 'startup run db recovery chaos
performance' passed.` and exit `0`. It takes just over 24 hours, because the run
phase *is* the specified 24-hour window.

Phases and their exit codes:

| Phase | What it does | Exit code on failure |
|-------|--------------|----------------------|
| `startup` | Docker stack up, `alembic upgrade head`, `verify_schema.py`, `verify_redis.py`, `smoke_binance.py`, one clean start/stop of `python -m hermes run` | `10` |
| `run` | the 24-hour live Binance collection, sampling RSS and row counts throughout | `20` |
| `db` | `verify_data_integrity.sh` plus explicit duplicate, orphan and non-empty assertions | `30` |
| `recovery` | SIGKILL mid-flight then restart, PostgreSQL restarted underneath a live process, checkpoint continuity | `40` |
| `chaos` | `chaos_test.sh`: all seven scenarios | `50` |
| `performance` | `benchmark.py` plus 24-hour memory-growth analysis of the run phase samples | `60` |

Exit `2` means a precondition was missing and **nothing ran**. Exit `0` means
every selected phase passed.

Useful invocations:

```bash
scripts/reality_check.sh --dry-run          # print the plan and preconditions, run nothing
scripts/reality_check.sh startup db         # only those phases
scripts/reality_check.sh --hours 0.25       # 15-minute rehearsal, see the warning below
```

> `--hours` accepts a shorter value so you can rehearse the harness, but the
> specification requires **24 hours**. Any shorter run is marked
> `*** SHORTENED ***` in the banner, recorded as a `FAIL` line in the summary and
> **does not satisfy the milestone**. Rehearse with a short run if you like, then
> run the real 24-hour one.

Artefacts land in `reality-check-<timestamp>/`: one log per phase,
`run-samples.csv` with the sampled RSS and row counts, and `SUMMARY.txt`.

Run it under `nohup` or `tmux` so a dropped connection does not kill the window:

```bash
nohup scripts/reality_check.sh > reality-check.out 2>&1 &
tail -f reality-check.out
```

The per-task sections below are the manual equivalent of the same checks, and
`VERIFICATION_CHECKLIST.md` is the tick-box form to record results in.

---

## Task 4 — bring up the Docker stack

### 4.1 Start PostgreSQL and Redis

```bash
docker compose up -d postgres redis
```

**Expected:** two containers created. `docker compose up` prints
`Container hermes-postgres  Started` and `Container hermes-redis  Started`.

> **No** `the attribute 'version' is obsolete` warning any more — the obsolete
> top-level `version:` key is gone (TD-17 fixed). If you still see that warning,
> you are on an older checkout.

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

`docker-compose.yml` now has a one-shot `migrate` service that runs
`alembic upgrade head`, and `app` waits for it with
`condition: service_completed_successfully` (TD-08 fixed), so bringing up `app`
migrates first. To do it explicitly, or when running on the host:

```bash
docker compose run --rm migrate      # in-container, the shipped path
alembic upgrade head                 # or on the host
alembic current
```

**Expected:** `Running upgrade -> 001_initial`, then
`Running upgrade 001_initial -> 002_research`, and `alembic current` prints
`002_research (head)`. Running it a second time prints no upgrade lines and still
exits `0` — migrations are idempotent, which is why `app` can depend on it every
boot.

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

**Expected:** `hermes-migrate` runs and exits `0` first, then `hermes-app` stays
up and the log shows the composition root coming up in order:

```
database wired         owns_engine=True
bus started            backend=memory
plugins wired          plugins=[...]
hermes started         exchanges=['binance'] interval_seconds=300 ...
hermes running; send SIGINT or SIGTERM to stop
```

The service command is `["run", "--exchanges", "binance"]` (TD-01 fixed), so the
container now runs the real collector and writes to PostgreSQL.

```bash
docker compose ps app
```

**Expected:** `hermes-app` is `Up`, not `Restarting` and not `Exited`. `Exited (1)`
with CLI help in the log means the `command:` was lost from `docker-compose.yml`.

Confirm the shutdown path too:

```bash
docker compose stop app
docker compose logs --tail=5 app
```

**Expected:** `hermes stopped` appears in the log and the container exits within
the Compose stop timeout, without a traceback. That is the composition root's
ordered shutdown running from its `finally` block.

**FAIL if:** the container restart-loops, the log shows a traceback, or `hermes
stopped` never appears on `docker compose stop`.

---

## Task 7 — 24-hour live Binance collection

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

### 7.4 Run the collection for 24 hours

The specification requires a **24-hour** window. Do not shorten it. Run it under
`nohup` or `tmux` so a dropped SSH connection does not end the window:

```bash
nohup python3 scripts/live_collection_run.py \
    --minutes 1440 --interval 300 --exchanges binance \
    --state-path var/hermes/exchange_monitor_state.json \
    > /tmp/live-24h.log 2>&1 &
echo $! > /tmp/live-24h.pid
tail -f /tmp/live-24h.log
```

`--minutes 1440` is 24 hours. This harness builds the same
`hermes.app.HermesApplication` that `python -m hermes run` builds, so what it
measures is the shipped composition root; it only adds row and detection counting
around it.

> `scripts/reality_check.sh run` does this for you and additionally samples RSS
> and row counts to CSV, which is what the performance phase needs for the
> memory-growth check. Prefer it unless you are debugging.

**Expected:** a progress line roughly every 30 seconds for the whole window, then
a summary:

```
ran for 86400s (1440.0 min)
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
| 1, "INCONCLUSIVE" | Binance reported nothing new in 24 hours **and** the state file already existed, so persistence was never exercised. Delete the state file and re-run; see 7.5. |
| 1, "FAIL" | detections occurred but **0 rows were written**. The persistence path is broken. This is a P0. |
| 2 | the run could not start. Read the message; usually the database is unreachable. |

> Do not wait 24 hours to find out that nothing works. On a **virgin** state file
> every currently listed market counts as new, so rows must appear within the
> first detection cycle. Check after 10 minutes:
>
> ```bash
> psql -tAc "SELECT count(*) FROM events;"
> ```
>
> **Expected:** already greater than the number you recorded in 7.3. If it is
> still `0` after two cycles, stop and investigate rather than burning the window.

### 7.5 Verify checkpoint recovery and the absence of duplicates

The 24-hour window is also what makes this check meaningful, so run it after 7.4
against the same state file and database.

Since TD-19 was fixed, `ExchangeMonitorPlugin` passes a `state_path` to
`ListingDetector` and `load_state()` is awaited during `initialize()`, so the
snapshot survives a restart. Confirm the file exists and is valid JSON:

```bash
ls -l var/hermes/exchange_monitor_state.json
python3 -c "import json,sys; d=json.load(open('var/hermes/exchange_monitor_state.json')); print(sorted(d)[:3], sum(len(v) for v in d.values() if isinstance(v, list)))"
```

**Expected:** the file exists, is non-empty, parses as JSON, and reports a
non-zero market count. A `json.JSONDecodeError` here would mean an interrupted
write was not atomic; `save_state` writes to a temporary file in the same
directory and `os.replace()`s it into place inside `asyncio.to_thread`, so a
truncated file is a real defect — capture it (TD-12).

Now prove that a restart does **not** re-emit every market as new:

```bash
psql -tAc "SELECT count(*) FROM events;" | tee /tmp/events_before_restart.txt
python3 scripts/live_collection_run.py --minutes 10 --interval 60 --exchanges binance \
    --state-path var/hermes/exchange_monitor_state.json
psql -tAc "SELECT count(*) FROM events;"
```

**Expected:** the second count is **equal to, or only slightly greater than**, the
first, and the run reports `INCONCLUSIVE` (exit `1`) precisely because the
detector remembered what it had already seen. `INCONCLUSIVE` **is the pass
condition for this step** — it is what "checkpoint recovery verified" means. A
count that jumps by hundreds again is a **FAIL**: the checkpoint was not loaded.

Finally, the duplicate check that Phase 5 requires. Duplicate suppression lives in
`EventPipeline`, not in a unique constraint (see `TECH_DEBT.md` TD-20 for the
decision), and its identity is `(event_type, source, title, description)` within
the dedup window:

```bash
psql -c "SELECT coalesce(sum(extra), 0) AS duplicate_rows FROM (
           SELECT count(*) - 1 AS extra FROM events
           GROUP BY event_type, source, title, description
           HAVING count(*) > 1) d;"
```

**Expected:** `duplicate_rows = 0`, exactly. Any non-zero value is a **FAIL** and
a P0: it means the pipeline's pre-insert probe did not hold.

To exercise suppression deliberately rather than hoping for a restart, delete the
state file so every market is re-detected, and confirm the count still does not
grow:

```bash
psql -tAc "SELECT count(*) FROM events;" | tee /tmp/events_before_wipe.txt
rm -f var/hermes/exchange_monitor_state.json
python3 scripts/live_collection_run.py --minutes 10 --interval 60 --exchanges binance \
    --state-path var/hermes/exchange_monitor_state.json
psql -tAc "SELECT count(*) FROM events;"
```

**Expected:** hundreds of detections reported in the summary, `tokens` and
`exchange_listings` unchanged, and the `events` count **unchanged** from
`/tmp/events_before_wipe.txt`. The run may exit `1` with `FAIL - N detection(s)
but 0 rows written`; in *this* deliberately-duplicated scenario that message is
the **expected and correct** outcome, because every detection was a suppressed
duplicate. Cross-check with the duplicate query above, which must still print `0`.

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
  forbids two tokens with the same symbol or two identical research events. For
  `events` specifically, use the exact duplicate query in 7.5, which must be `0`;
  a large number here after the 24-hour run means the detector is re-emitting
  known markets past the dedup window, so investigate, but it is not a hard
  failure of this script.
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

**Expected:** the run starts normally. It may exit `0` or exit `1` with
`INCONCLUSIVE`; both are acceptable here, and `INCONCLUSIVE` is the better sign.
Exit `2` is a **FAIL**: the process cannot restart after a hard kill.

**Also expected, and this is the point of the check:** the second event count is
**equal to, or only slightly greater than**, the first. Since TD-19 was fixed the
detector loads its checkpoint on `initialize()`, so the restarted process
remembers what it already saw and does **not** re-emit every market. A jump of
hundreds of events is a **FAIL** — checkpoint recovery did not work.

**What "recovery" means here:** the process restarts cleanly, loses no committed
data, and **resumes** from its checkpoint rather than starting over. All three
must hold to report task 9 as a pass.

Confirm the checkpoint survived the SIGKILL specifically:

```bash
python3 -c "import json; json.load(open('var/hermes/exchange_monitor_state.json')); print('valid JSON')"
```

**Expected:** `valid JSON`. A `json.JSONDecodeError` after a kill mid-write is
TECH_DEBT.md TD-12 regressed: `save_state` must write a temporary file in the same
directory and `os.replace()` it into place, so the reader either sees the old
complete file or the new complete file, never a truncated one.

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

One command runs all seven scenarios, each with a stated expectation and a
verdict:

```bash
scripts/chaos_test.sh
```

Or a subset:

```bash
scripts/chaos_test.sh db redis
scripts/chaos_test.sh http429 http500 timeout dns netdisconnect
```

**Expected:**

```
======================================================================
CHAOS TEST SUMMARY
======================================================================
passed: N
failed: 0

RESULT: PASS - all N checks passed.
```

`N` is however many individual assertions the seven scenarios make. The only
number that matters is **`failed: 0`**.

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
| `netdisconnect` | `OSError(101, "Network is unreachable")` | same as 429: the interface going away mid-request degrades cleanly, yields 0 events and closes the connection exactly once |

Scenarios 3-7 inject the fault in-process, so no traffic reaches a real exchange
and no proxy is needed. The connection-close assertion is the important one: it
catches a leaked CCXT session, which is how a collector silently exhausts file
descriptors over days.

The real network-level variant of scenario 7, which needs Docker rather than
in-process injection, is in "Manual variants" below.

### Manual variants worth running once

**Network disconnect at the network level** — the real form of scenario 7, which
needs Docker rather than in-process injection. Detach the running application from
its network so both PostgreSQL and Binance vanish at once:

```bash
docker compose up -d app
sleep 60
NET="$(docker inspect hermes-app --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}')"
docker network disconnect "${NET}" hermes-app
sleep 60
docker compose logs --tail=30 app
docker network connect "${NET}" hermes-app
sleep 90
docker compose logs --tail=30 app
scripts/verify_data_integrity.sh; echo "exit=$?"
```

**Expected:** during the outage the log shows connection errors and **no
traceback**; the container stays `Up` (`docker compose ps app`) rather than
restart-looping; after reconnection the log shows detection cycles resuming with
no manual step; and `verify_data_integrity.sh` exits `0`.

**FAIL if:** the container exits or restart-loops, the log ends in an unhandled
traceback, cycles never resume after reconnection, or integrity verification finds
orphans or duplicates caused by the outage.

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
| `redis_ping_p95_ms` | ≤ 25 | bus round-trip through the production `RedisStreamsBus` |
| `redis_xadd_p95_ms` | ≤ 50 | stream append, the actual publish path |
| `event_duplicate_rate_pct` | **= 0** | Phase 5 requires no duplicates; anything above zero is a P0, not a slow number |

Informational, no threshold: `cpu_count`, `loadavg_1m/5m/15m`,
`process_cpu_user_s`, `process_cpu_sys_s`, `disk_free_gb`, `avg_rss_mb`,
`memory_samples`, `db_select1_median_ms`, `db_insert_median_ms`,
`db_batch_rows_per_s`, `collector_events`, `collector_ms_per_event`,
`event_throughput_per_hour`.

Measure throughput and the duplicate rate over the same window you ran:

```bash
python3 scripts/benchmark.py --exchange binance --throughput-window-hours 24
```

**Expected:** `event_duplicate_rate_pct 0.00 % PASS`, and a non-zero
`event_throughput_per_hour`. A duplicate rate above `0` fails the run.

### Memory growth across the 24-hour window

A single benchmark invocation cannot see a slow leak; it needs the samples taken
*during* the 24-hour run. `scripts/reality_check.sh` writes them to
`reality-check-<timestamp>/run-samples.csv` and the `performance` phase analyses
them into `memory-growth.txt`:

```bash
scripts/reality_check.sh performance
cat reality-check-*/memory-growth.txt
```

**Expected:**

```
samples:              1440
window:               24.00 h
rss first:            118.4 MB
rss last:             121.9 MB
rss peak:             143.2 MB
rss growth:           +0.15 MB/h
event throughput:     12.4 rows/h
duplicate rows (max): 0
OK: memory growth, peak RSS and duplicate rate all within threshold
```

Pass conditions, all three enforced by the script:

| Metric | Threshold | Why |
|--------|-----------|-----|
| `rss growth` | ≤ 5.00 MB/h | 5 MB/h sustained over 24 h is 120 MB: a leak, not sampling noise |
| `rss peak` | ≤ 1024 MB | same ceiling as `peak_rss_mb` |
| `duplicate rows (max)` | `0` | no duplicate ever appeared at any sample during the window |

**FAIL if** any line is printed as `FAIL:`, or if the phase reports `no samples
from the run phase` — that means memory growth is **unmeasured**, which is not a
pass.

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

The supported way to run everything is the unattended script, which covers tasks
4 and 7 through 11 with a per-phase exit code:

```bash
cd AI-trading-System-
git checkout milestone1-composition-root
nohup scripts/reality_check.sh > reality-check.out 2>&1 &
tail -f reality-check.out
```

**Expected:** exit `0` and `RESULT: PASS`. A non-zero exit names the phase; map it
with the table in [Unattended full run](#unattended-full-run).

The manual equivalent, if you want to drive each step yourself:

```bash
set -e
cd AI-trading-System-
git checkout milestone1-composition-root
cp .env.example .env          # optional since TD-08
source .venv/bin/activate
export HERMES_DATABASE_URL='postgresql+asyncpg://hermes:hermes@localhost:5432/hermes'
export HERMES_REDIS_URL='redis://localhost:6379/0'
export PGHOST=localhost PGPORT=5432 PGUSER=hermes PGPASSWORD=hermes PGDATABASE=hermes

# Task 4
docker compose up -d postgres redis
sleep 20
docker compose ps
docker compose run --rm migrate          # or: alembic upgrade head
python3 scripts/verify_schema.py
python3 scripts/verify_redis.py
docker compose up -d app                 # the composition root, TD-01
docker compose logs --tail=20 app
docker compose stop app

# Task 7 - the specified 24-hour window. Do not shorten it.
python3 scripts/smoke_binance.py --timeout 60
python3 scripts/live_collection_run.py --minutes 1440 --interval 300 --exchanges binance

# Task 8
scripts/verify_data_integrity.sh

# Task 10
scripts/chaos_test.sh

# Task 11
python3 scripts/benchmark.py --exchange binance --throughput-window-hours 24

# Task 9 is interactive by nature; follow its section above.
```

Record the exit code of each step in `VERIFICATION_CHECKLIST.md`. `set -e` stops at
the first failure, which is the point: every script in this runbook fails loudly.
