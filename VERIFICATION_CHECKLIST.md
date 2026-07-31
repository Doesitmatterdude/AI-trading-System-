# MILESTONE 1 — Verification Checklist

One tick-box per success criterion. Each carries the **exact command** and the
**exact expected result**, so a pass or a fail is never a judgement call.

## How to use this

1. Work top to bottom. A phase that fails blocks the phases below it.
2. Run the command exactly as written, from the repository root.
3. Compare against "Expected" **literally**. If the output differs, tick `[F]`.
4. Write the observed value in the `Observed` column. An empty `Observed` means
   the check was **not run**, which is not a pass.

Marks: `[P]` pass, `[F]` fail, `[-]` not run.

Environment for every phase from 2 onward:

```bash
cd AI-trading-System-
git checkout milestone1-composition-root
source .venv/bin/activate
export HERMES_DATABASE_URL='postgresql+asyncpg://hermes:hermes@localhost:5432/hermes'
export HERMES_REDIS_URL='redis://localhost:6379/0'
export PGHOST=localhost PGPORT=5432 PGUSER=hermes PGPASSWORD=hermes PGDATABASE=hermes
```

Phase-to-runbook mapping, and the exit code `scripts/reality_check.sh` returns:

| Phase | Name | Runbook task | Script phase | Exit on fail |
|-------|------|--------------|--------------|--------------|
| 1 | Composition root | — (offline) | — | — |
| 2 | Startup | Task 4 | `startup` | `10` |
| 3 | 24-hour run | Task 7 | `run` | `20` |
| 4 | Database verification | Task 8 | `db` | `30` |
| 5 | Recovery, no duplicates | Task 9 | `recovery` | `40` |
| 6 | Chaos | Task 10 | `chaos` | `50` |
| 7 | Performance | Task 11 | `performance` | `60` |

Everything from phase 2 down runs unattended in one command:

```bash
nohup scripts/reality_check.sh > reality-check.out 2>&1 &
```

Ticking the boxes individually still matters: the script gives you one verdict per
phase, this checklist gives you one per criterion.

---

## Phase 1 — Composition root (TD-01)

Runs **offline**. No network, no database, no Docker. These are the only boxes
that were already ticked in the development sandbox.

| # | Criterion | Command | Expected | Mark | Observed |
|---|-----------|---------|----------|------|----------|
| 1.1 | Full unit suite passes | `python3 -m pytest -q` | last line `1157 passed, 5 skipped, 1 warning in ...` | `[ ]` | |
| 1.2 | No lint regression | `ruff check src/ tests/ scripts/` | `All checks passed!`, exit `0` | `[ ]` | |
| 1.3 | No formatting regression | `python3 -m black --check src/ tests/ scripts/` | `124 files would be left unchanged.`, exit `0` | `[ ]` | |
| 1.4 | No typing regression | `python3 -m mypy src/` | `Success: no issues found in 67 source files` | `[ ]` | |
| 1.5 | Every file parses | `python3 scripts/validate_ast.py` | `OK: all 124 Python files parse`, exit `0` | `[ ]` | |
| 1.6 | Migrations match the ORM at full parity | `python3 scripts/check_migration_parity.py` | `OK: migrations create every table, column, index and named unique constraint the ORM declares (26 tables)`, exit `0` | `[ ]` | |
| 1.7 | Parity is enforced by a test, not only a script | `python3 -m pytest tests/test_migration_parity.py -q` | `54 passed` | `[ ]` | |
| 1.8 | `run` command exists and parses | `python3 -m hermes run --help` | usage line `usage: hermes run [-h] [--interval INTERVAL] [--exchanges EXCHANGES [EXCHANGES ...]] [--state-path STATE_PATH] [--bus {memory,redis}] [--log-level {DEBUG,INFO,WARNING,ERROR}]`, exit `0` | `[ ]` | |
| 1.9 | `run-monitor` is not broken | `python3 -m hermes run-monitor --help` | usage line `usage: hermes run-monitor [-h] [--interval INTERVAL] [--exchanges EXCHANGES [EXCHANGES ...]] [--log-level {DEBUG,INFO,WARNING,ERROR}]`, exit `0` | `[ ]` | |
| 1.10 | No subcommand still prints help and fails | `python3 -m hermes; echo "exit=$?"` | the top-level help, then `exit=1` | `[ ]` | |
| 1.11 | A detection reaches `EventPipeline.process_listing` through the registered callback | `python3 -m pytest tests/test_app_composition_root.py -q -k "a_detection_reaches"` | `2 passed` | `[ ]` | |
| 1.12 | One shared engine and one shared session factory | `python3 -m pytest tests/test_app_composition_root.py -q -k "shares_one_engine or collectors_receive_the_shared"` | `2 passed` | `[ ]` | |
| 1.13 | Monitor starts last, so no detection precedes its subscribers | `python3 -m pytest tests/test_app_composition_root.py -q -k "monitor_starts_last"` | `1 passed` | `[ ]` | |
| 1.14 | Shutdown stops each plugin exactly once and is idempotent | `python3 -m pytest tests/test_app_composition_root.py -q -k "stops_every_plugin_exactly_once or shutdown_is_idempotent"` | `2 passed` | `[ ]` | |
| 1.15 | Engine is disposed on exception, and a failing stop leaks nothing | `python3 -m pytest tests/test_app_composition_root.py -q -k "does_not_leak or startup_failure_rolls_back or body_raises or owned_engine_is_disposed"` | `4 passed` | `[ ]` | |
| 1.16 | `state_path` reaches `ListingDetector` and `load_state` is awaited on initialize (TD-19) | `python3 -m pytest tests/test_app_composition_root.py -q -k "state_path_is_passed or load_state_is_awaited"` | `2 passed` | `[ ]` | |
| 1.17 | `save_state` is atomic and non-blocking (TD-12) | `python3 -m pytest tests/test_detector_persistence.py -q -k "temp_file or no_temp_files or previous_state_intact or off_the_event_loop"` | `5 passed` | `[ ]` | |
| 1.18 | Duplicate prevention holds across a simulated restart | `python3 -m pytest tests/plugins/test_event_persistence.py tests/test_detector_persistence.py -q -k "written_once or the_probe_is_what_suppresses or second_restart_does_not_re_emit"` | `5 passed` | `[ ]` | |
| 1.19 | Compose file is valid and needs no `.env` (TD-08) | in a scratch clone, so your own `.env` is untouched: `git clone . /tmp/hermes-fresh && cd /tmp/hermes-fresh && docker compose config >/dev/null; echo "exit=$?"; cd -` | `exit=0`, and **no** `env file ... not found` on stderr | `[ ]` | |
| 1.20 | Obsolete `version:` key is gone (TD-17) | `grep -c '^version:' docker-compose.yml` | `0` | `[ ]` | |
| 1.21 | Compose runs migrations before the app | `docker compose config \| grep -A3 'migrate:'` and `docker compose config \| grep -A2 'service_completed_successfully'` | the `migrate` service exists with `command: [upgrade, head]`, and `app` depends on it with `condition: service_completed_successfully` | `[ ]` | |
| 1.22 | The suite passes with the **real** dependencies, not stubs | on your machine, after `pip install -e '.[dev]'`: `python3 -m pytest -q 2>&1 \| grep -c 'stubbed third-party package'` then `python3 -m pytest -q` | the grep prints `0` (nothing stubbed), and the suite reports `1157 passed, 5 skipped` — the 5 skips become runnable only in the CI `integration` job, which has a real PostgreSQL and Redis | `[ ]` | |
| 1.23 | No test touches the network or a real database | `python3 -m pytest -q` with the host firewalled and no database running | `1157 passed, 5 skipped`. Any error mentioning a connection, a socket or DNS is a FAIL | `[ ]` | |

> **What phase 1 does and does not prove.** 1.1 through 1.18 and 1.20 were run and
> observed to pass in the development sandbox. 1.19 and 1.21 need Docker Compose
> ≥ 2.24 and were **not** runnable there.
>
> The sandbox run is **partially stubbed**: `structlog`, `pydantic`,
> `pydantic_settings`, `sqlalchemy`, `ccxt` and `aiosqlite` are not installed and
> `tests/stubs.py` substitutes them (TD-18, ADR-016). So phase 1 proves the
> **wiring and control flow** of the composition root — callback registration,
> ordering, shutdown, disposal, dedup logic — and proves **nothing** about real
> SQLAlchemy behaviour, real pydantic validation or real CCXT responses. Re-run 1.1
> on your machine, where the real packages are installed; that is what 1.22 is for.
> Expect the run to be silent about stubs there: a faithful run prints no
> `WARNING: stubbed third-party package` line.

---

## Phase 2 — Startup (runbook task 4)

```bash
scripts/reality_check.sh startup
```

**Expected:** `RESULT: PASS`, exit `0`. Exit `10` = this phase failed. The
individual criteria:

| # | Criterion | Command | Expected | Mark | Observed |
|---|-----------|---------|----------|------|----------|
| 2.1 | PostgreSQL and Redis start | `docker compose up -d postgres redis` | `Container hermes-postgres  Started` and `Container hermes-redis  Started`, exit `0` | `[ ]` | |
| 2.2 | Both report healthy | `docker compose ps` | both rows show `Up (healthy)`. `Up` with no health marker, or `Restarting`, is a FAIL | `[ ]` | |
| 2.3 | PostgreSQL accepts connections | `docker compose exec postgres pg_isready -U hermes` | `/var/run/postgresql:5432 - accepting connections`, exit `0` | `[ ]` | |
| 2.4 | Redis answers | `docker compose exec redis redis-cli ping` | `PONG` | `[ ]` | |
| 2.5 | Reachable from the host | `psql -c 'SELECT version();'` | a `PostgreSQL 16.x ...` banner, exit `0` | `[ ]` | |
| 2.6 | Migrations reach head | `docker compose run --rm migrate` | `Running upgrade  -> 001_initial`, `Running upgrade 001_initial -> 002_research`, exit `0` | `[ ]` | |
| 2.7 | Migrations are idempotent | `alembic upgrade head && alembic current` | no upgrade lines the second time; `alembic current` prints `002_research (head)`, exit `0` | `[ ]` | |
| 2.8 | Live schema matches the ORM | `python3 scripts/verify_schema.py` | `OK: live schema matches the ORM`, exit `0` | `[ ]` | |
| 2.9 | All 26 tables exist | `psql -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name <> 'alembic_version';"` | exactly `26` | `[ ]` | |
| 2.10 | Redis Streams bus works against a real server | `python3 scripts/verify_redis.py` | `OK: RedisStreamsBus verified against a real Redis server`, exit `0` | `[ ]` | |
| 2.11 | Binance is reachable | `curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 https://api.binance.com/api/v3/ping` | `200`. `000` = no route, `451` = geo-blocked; either blocks phase 3 | `[ ]` | |
| 2.12 | The collector parses a real Binance response | `python3 scripts/smoke_binance.py --exchange binance --timeout 60` | `PASS: reached binance and parsed a real response`, exit `0`. Exit `75` = network flake, retry. Exit `1` = a real bug | `[ ]` | |
| 2.13 | Listing-date provenance is honest (TD-06 not regressed) | same output as 2.12 | `listing_date_source breakdown` contains `'fallback_now'`. Only `'exchange'` and never `'fallback_now'` is a FAIL | `[ ]` | |
| 2.14 | The composition root starts cleanly | `timeout 90 python3 -m hermes run --exchanges binance --interval 300 2>&1 \| tee /tmp/startup.log` | the log contains, in this order, `database wired`, `bus started`, `plugins wired`, `hermes started`, `hermes running; send SIGINT or SIGTERM to stop` | `[ ]` | |
| 2.15 | It shuts down gracefully on SIGTERM | `python3 -m hermes run --exchanges binance & PID=$!; sleep 60; kill -TERM $PID; wait $PID; echo "exit=$?"` | `hermes stopped` in the output, the process exits within 60 s, and **no** `Traceback (most recent call last)` | `[ ]` | |
| 2.16 | The container runs the composition root, not the help text | `docker compose up -d app && sleep 30 && docker compose logs --tail=20 app` | `hermes started` in the log; `docker compose ps app` shows `Up`, not `Exited` and not `Restarting` | `[ ]` | |
| 2.17 | The container shuts down gracefully | `docker compose stop app && docker compose logs --tail=5 app` | `hermes stopped` appears; no traceback | `[ ]` | |

---

## Phase 3 — 24-hour live run (runbook task 7)

**The window is 24 hours. Do not shorten it.** A shorter run is recorded as
`*** SHORTENED ***` and does not satisfy the milestone.

```bash
nohup scripts/reality_check.sh run > reality-check-run.out 2>&1 &
```

**Expected:** `RESULT: PASS`, exit `0`. Exit `20` = this phase failed.

| # | Criterion | Command | Expected | Mark | Observed |
|---|-----------|---------|----------|------|----------|
| 3.1 | Starting row counts recorded | `psql -c "SELECT (SELECT count(*) FROM tokens) AS tokens, (SELECT count(*) FROM exchange_listings) AS listings, (SELECT count(*) FROM events) AS events;"` | three numbers; write them down. On a fresh database `0 \| 0 \| 0` | `[ ]` | |
| 3.2 | Rows appear within the first two cycles | after 10 minutes: `psql -tAc "SELECT count(*) FROM events;"` | strictly greater than the `events` number from 3.1. Still `0` after two cycles is a FAIL — stop, do not burn the window | `[ ]` | |
| 3.3 | The full 24-hour window ran | the `run` phase banner and summary | `duration: 24h (86400s)` with **no** `*** SHORTENED ***` marker | `[ ]` | |
| 3.4 | The process survived the whole window | `reality-check-*/SUMMARY.txt` | `PASS  survived the full 24h window without dying` | `[ ]` | |
| 3.5 | It shut down gracefully at the end | `reality-check-*/SUMMARY.txt` | `PASS  graceful shutdown after the window` | `[ ]` | |
| 3.6 | No unhandled exception in 24 hours | `grep -c 'Traceback (most recent call last)' reality-check-*/run-hermes.log` | `0` | `[ ]` | |
| 3.7 | Rows were actually written | `psql -tAc "SELECT count(*) FROM events;"` | strictly greater than 3.1. Equal means nothing persisted, which is a P0 | `[ ]` | |
| 3.8 | The event count never went backwards | `reality-check-*/SUMMARY.txt` | `PASS  event count never went backwards (N -> M)` | `[ ]` | |
| 3.9 | Samples were captured for phase 7 | `wc -l reality-check-*/run-samples.csv` | roughly `1440` data lines at the default 60-second sampling. Fewer than 3 makes phase 7's memory check unmeasurable | `[ ]` | |
| 3.10 | The checkpoint file was written | `python3 -c "import json; d=json.load(open('var/hermes/exchange_monitor_state.json')); print('valid JSON', len(d))"` | `valid JSON` and a non-zero count. `JSONDecodeError` is a TD-12 failure | `[ ]` | |

---

## Phase 4 — Database verification (runbook task 8)

```bash
scripts/reality_check.sh db
```

**Expected:** `RESULT: PASS`, exit `0`. Exit `30` = this phase failed.

| # | Criterion | Command | Expected | Mark | Observed |
|---|-----------|---------|----------|------|----------|
| 4.1 | All hard integrity checks pass | `scripts/verify_data_integrity.sh; echo "exit=$?"` | `OVERALL: PASS` and `exit=0`. Exit `1` = a hard check failed; exit `2` = the queries did not all run, so nothing is verified | `[ ]` | |
| 4.2 | Schema completeness | section 0 of the output | `public_tables = 26`, and the `EXCEPT` query returns **0 rows** | `[ ]` | |
| 4.3 | Foreign-key integrity | section 2 of the output | every `orphans` value is `0`, across all 15 declared foreign keys | `[ ]` | |
| 4.4 | No orphaned event owners | `psql -tAc "SELECT count(*) FROM events e LEFT JOIN tokens t ON t.id = e.token_id WHERE e.token_id IS NOT NULL AND t.id IS NULL;"` | `0` | `[ ]` | |
| 4.5 | No constraint-level duplicates | section 3 of the output | every `duplicate_groups` value is `0`, for all 6 unique constraints | `[ ]` | |
| 4.6 | No NULL or empty required columns | section 4 of the output | every `nulls` and every `empties` value is `0` | `[ ]` | |
| 4.7 | Timestamps are present and plausible | section 5 of the output | `null_created_at` and `null_updated_at` are `0` for all 26 tables; every implausible-timestamp count is `0` | `[ ]` | |
| 4.8 | The events table is non-empty | `psql -tAc "SELECT count(*) FROM events;"` | greater than `0`: proof the collector reached PostgreSQL through the composition root | `[ ]` | |
| 4.9 | No deadlocks occurred over the window | `psql -c "SELECT deadlocks FROM pg_stat_database WHERE datname = current_database();"` | `0` | `[ ]` | |

---

## Phase 5 — Recovery and no duplicate events (runbook task 9)

```bash
scripts/reality_check.sh recovery
```

**Expected:** `RESULT: PASS`, exit `0`. Exit `40` = this phase failed.

| # | Criterion | Command | Expected | Mark | Observed |
|---|-----------|---------|----------|------|----------|
| 5.1 | **Zero duplicate events** | `psql -tAc "SELECT coalesce(sum(extra), 0) FROM (SELECT count(*) - 1 AS extra FROM events GROUP BY event_type, source, title, description HAVING count(*) > 1) d;"` | exactly `0`. Any other value is a **P0 FAIL**: the `EventPipeline` pre-insert probe did not hold | `[ ]` | |
| 5.2 | A SIGKILL loses no committed data | `psql -tAc "SELECT count(*) FROM events;"` before and after `kill -9` | the after value is **greater than or equal to** the before value. Ever less is a FAIL | `[ ]` | |
| 5.3 | No transaction is left hanging | `psql -tAc "SELECT count(*) FROM pg_prepared_xacts;"` | `0` | `[ ]` | |
| 5.4 | Integrity survives the hard kill | `scripts/verify_data_integrity.sh; echo "exit=$?"` | `exit=0` | `[ ]` | |
| 5.5 | The checkpoint survives a kill mid-write (TD-12) | `python3 -c "import json; json.load(open('var/hermes/exchange_monitor_state.json')); print('valid JSON')"` | `valid JSON`. A `JSONDecodeError` means the write was not atomic | `[ ]` | |
| 5.6 | No temp files are left behind | `ls var/hermes/` | only `exchange_monitor_state.json`. Any `.tmp` or `tmp*` leftover is a FAIL | `[ ]` | |
| 5.7 | **Checkpoint recovery verified**: a restart resumes rather than re-baselining | `psql -tAc "SELECT count(*) FROM events;"`, then `python3 scripts/live_collection_run.py --minutes 10 --interval 60 --exchanges binance --state-path var/hermes/exchange_monitor_state.json`, then the same query again | the second count is **equal to, or only slightly greater than**, the first. The run reporting `INCONCLUSIVE` (exit `1`) **is the pass condition** here. A jump of hundreds is a FAIL: the checkpoint was not loaded | `[ ]` | |
| 5.8 | Restart after a hard kill needs no manual step | the same command as 5.7 | it starts and runs. Exit `2` is a FAIL: the process cannot restart | `[ ]` | |
| 5.9 | Deliberate re-detection produces no new event rows | `psql -tAc "SELECT count(*) FROM events;"`, then `rm -f var/hermes/exchange_monitor_state.json`, then the 5.7 run command, then the query again | hundreds of detections reported, but the `events` count is **unchanged**. Here `FAIL - N detection(s) but 0 rows written` from the harness is the **expected** message, because every detection was a suppressed duplicate. Re-run 5.1: still `0` | `[ ]` | |
| 5.10 | A PostgreSQL restart underneath a live process is survived | `python3 -m hermes run --exchanges binance & PID=$!; sleep 30; docker compose restart postgres; sleep 60; kill -TERM $PID; wait $PID` then `scripts/verify_data_integrity.sh; echo "exit=$?"` | connection errors are logged during the outage, **no** `Traceback (most recent call last)`, the process is still alive at `kill -TERM` time, and `exit=0` | `[ ]` | |

---

## Phase 6 — Chaos (runbook task 10)

```bash
scripts/reality_check.sh chaos     # or: scripts/chaos_test.sh
```

**Expected:** `failed: 0` and `RESULT: PASS`, exit `0`. Exit `50` (or `1` from
`chaos_test.sh`) = at least one scenario failed. All seven are required.

| # | Scenario | Command | Expected | Mark | Observed |
|---|----------|---------|----------|------|----------|
| 6.1 | PostgreSQL restart | `scripts/chaos_test.sh db` | while stopped a connection **fails** rather than hanging or succeeding; after `start` a connection succeeds within 60 s with no manual step; repeated connections then succeed, proving the pool is not poisoned. `RESULT: PASS`, exit `0` | `[ ]` | |
| 6.2 | Redis restart | `scripts/chaos_test.sh redis` | `health_check()` returns `False` while down and `publish()` does **not** silently succeed; after `start`, `scripts/verify_redis.py` passes in full. `RESULT: PASS`, exit `0` | `[ ]` | |
| 6.3 | Binance timeout | `scripts/chaos_test.sh timeout` | `collect()` yields **0 events**, does not raise out, and closes the exchange connection **exactly once**. `RESULT: PASS`, exit `0` | `[ ]` | |
| 6.4 | HTTP 429 rate limit | `scripts/chaos_test.sh http429` | same three conditions as 6.3. `RESULT: PASS`, exit `0` | `[ ]` | |
| 6.5 | HTTP 500 server error | `scripts/chaos_test.sh http500` | same three conditions as 6.3. `RESULT: PASS`, exit `0` | `[ ]` | |
| 6.6 | DNS failure | `scripts/chaos_test.sh dns` | same three conditions as 6.3 | `[ ]` | |
| 6.7 | Network disconnect, in-process | `scripts/chaos_test.sh netdisconnect` | same three conditions as 6.3 | `[ ]` | |
| 6.8 | Network disconnect, at the network level | the `docker network disconnect` block in runbook task 10, "Manual variants" | during the outage: connection errors, **no** traceback, and `docker compose ps app` still shows `Up` rather than restart-looping. After reconnection: cycles resume with no manual step, and `scripts/verify_data_integrity.sh` exits `0` | `[ ]` | |
| 6.9 | Abrupt PostgreSQL kill | `docker compose kill -s SIGKILL postgres; sleep 5; docker compose start postgres; sleep 20; scripts/verify_data_integrity.sh; echo "exit=$?"` | `exit=0`. Nothing committed before the kill may be lost | `[ ]` | |
| 6.10 | Connection pool limit is enforced | the pool-exhaustion snippet in runbook task 10 | `results: [0, 1, 2, 3, 4, 5]` after roughly 6 s. A `TimeoutError`, or more than two backends in `pg_stat_activity`, is a FAIL | `[ ]` | |
| 6.11 | No duplicates were introduced by any fault | re-run the 5.1 query | still exactly `0` | `[ ]` | |

---

## Phase 7 — Performance (runbook task 11)

```bash
scripts/reality_check.sh performance
```

**Expected:** `RESULT: PASS`, exit `0`. Exit `60` = this phase failed. The
thresholds below are enforced by the scripts, not eyeballed.

| # | Metric | Command | Expected | Mark | Observed |
|---|--------|---------|----------|------|----------|
| 7.1 | Every benchmark threshold met | `python3 scripts/benchmark.py --exchange binance --throughput-window-hours 24` | `RESULT: PASS - every threshold met.`, exit `0`. Exit `1` lists each miss with its value and threshold; exit `2` means it could not run | `[ ]` | |
| 7.2 | **CPU** | the 7.1 output, `-- CPU --` | `cpu_count` and `loadavg_1m/5m/15m` are reported, and `process_cpu_user_s` plus `process_cpu_sys_s` are present. Informational, no threshold; record them | `[ ]` | |
| 7.3 | **RAM** | the 7.1 output, `peak_rss_mb` | `≤ 1024` MB and `PASS` | `[ ]` | |
| 7.4 | **Database latency** | the 7.1 output | `db_connect_ms ≤ 1000`, `db_select1_p95_ms ≤ 25`, `db_insert_p95_ms ≤ 50`, `db_indexed_select_p95_ms ≤ 50`, `db_batch_1000_ms ≤ 10000` — each marked `PASS` | `[ ]` | |
| 7.5 | **Collector latency** | the 7.1 output, `collector_seconds` | `≤ 120` s and `PASS`. Record `collector_events` and `collector_ms_per_event` alongside | `[ ]` | |
| 7.6 | **Redis latency** | the 7.1 output | `redis_ping_p95_ms ≤ 25` and `redis_xadd_p95_ms ≤ 50`, both `PASS` | `[ ]` | |
| 7.7 | **Memory growth across the 24-hour window** | `cat reality-check-*/memory-growth.txt` | `OK: memory growth, peak RSS and duplicate rate all within threshold`, with `rss growth ≤ +5.00 MB/h` and `rss peak ≤ 1024 MB`. `no samples from the run phase` means growth is **unmeasured**, which is not a pass | `[ ]` | |
| 7.8 | **Event throughput** | the 7.1 output, `event_throughput_per_hour`; cross-check `event throughput` in `memory-growth.txt` | a non-zero rows/h figure. Informational, no threshold; record it | `[ ]` | |
| 7.9 | **Duplicate rate** | the 7.1 output, `event_duplicate_rate_pct` | exactly `0.00 %` and `PASS`. Anything above zero fails phase 7 and phase 5 | `[ ]` | |
| 7.10 | Disk throughput at PostgreSQL's data path | `docker volume inspect ai-trading-system-_postgres_data --format '{{ .Mountpoint }}'` then `sudo python3 scripts/benchmark.py --disk-path <that path>` | `disk_write_mb_s ≥ 5` and `disk_read_mb_s ≥ 10`, both `PASS` | `[ ]` | |
| 7.11 | Database cache hit ratio | `psql -c "SELECT blks_hit, blks_read, deadlocks FROM pg_stat_database WHERE datname = current_database();"` | `deadlocks = 0`, and `blks_hit / (blks_hit + blks_read) > 0.95` once warm. Below `0.90` means `shared_buffers` is too small | `[ ]` | |

---

## Sign-off

| Phase | Verdict | Exit code observed | Date | Notes |
|-------|---------|--------------------|------|-------|
| 1 — Composition root | | | | |
| 2 — Startup | | | | |
| 3 — 24-hour run | | | | |
| 4 — Database verification | | | | |
| 5 — Recovery, no duplicates | | | | |
| 6 — Chaos | | | | |
| 7 — Performance | | | | |

Milestone 1 passes only when **every** box above is `[P]`. Record the artefact
directory (`reality-check-<timestamp>/`) alongside this file so the numbers can be
re-read later, and copy the observed values into `REALITY_CHECK.md`, replacing the
`BLOCKED — needs user's machine` labels with what you measured.
