# Reality Check Report

**Milestone:** 1 — Reality Check
**Branch:** `milestone1-reality-check` (from `feature/stage4a-llm-foundation`)
**Objective:** prove the existing software works. Build no new software.
**Verdict:** **NOT READY** — see [section 20](#20-recommendation).

## How to read this report

Every section is labelled with one of three states. Nothing is left blank and
nothing implies success it did not observe.

| State | Meaning |
|-------|---------|
| **VERIFIED HERE** | executed in this sandbox and observed to pass |
| **VERIFIED BY CI** | a check now exists and will run on GitHub Actions; **pending its first run**, so unproven today |
| **BLOCKED** | could not be executed here; needs the user's machine. `docs/REALITY_CHECK_RUNBOOK.md` has the commands |

The sandbox constraints that produce the BLOCKED states, measured directly:

| Resource | Result |
|----------|--------|
| `https://api.binance.com/api/v3/ping` | HTTP 000, unreachable |
| `https://registry-1.docker.io/v2/` | HTTP 000, cannot pull `postgres:16` or `redis:7` |
| `https://pypi.org/simple/` | HTTP 000, `pip install` fails |
| `psql`, `postgres`, `redis-server`, `redis-cli` | not installed; nothing listening on any port |
| `sqlalchemy`, `pydantic`, `pydantic_settings`, `structlog`, `ccxt`, `aiosqlite`, `asyncpg`, `alembic`, `redis`, `pandas` | not installed |

Consequently the whole 1100-test suite runs against `tests/stubs.py`, which the
suite header states on every run:

```
WARNING: stubbed third-party package: structlog
WARNING: stubbed third-party package: pydantic
WARNING: stubbed third-party package: pydantic_settings
WARNING: stubbed third-party package: sqlalchemy
WARNING: stubbed third-party package: ccxt
WARNING: stubbed third-party package: aiosqlite
WARNING: RUN IS PARTIALLY STUBBED - not a full verification.
```

---

## 1. Repository Health

**VERIFIED HERE.**

### Branch integration

The nine feature branches are a linear chain and
`feature/stage4a-llm-foundation` contains all of them as ancestors, so
integration required no conflict resolution. Verified with
`git merge-base --is-ancestor` for each:

```
feature/stage1-hermes-platform      : ancestor
feature/stage2-historical-collector : ancestor
feature/stage2.5-research-engine    : ancestor
feature/p0-p1-infrastructure-fixes  : ancestor
feature/stage3a-research-core       : ancestor
feature/stage3b-intelligence-layer  : ancestor
feature/stage3c-explainability      : ancestor
feature/stage3d-replay-engine       : ancestor
feature/stage3e-scenario-engine     : ancestor
main                                : ancestor
```

`git merge main` into this branch reports `Already up to date`. The branch is
**71 commits ahead of `main`** and `main` has **0** commits this branch lacks, so
bringing `main` up to date is a fast-forward for whoever merges the PR. `main` was
not pushed to directly.

### Cleanup

| Item | Result |
|------|--------|
| Tracked build artefacts / caches | **none found.** `git ls-files` matched 0 files against `__pycache__`, `*.pyc`, `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `*.egg-info`, `.coverage`, `htmlcov` |
| Untracked caches on disk | removed: `.mypy_cache` (4.9 MB), `.pytest_cache` (152 KB), `.ruff_cache` (44 KB), 14 `__pycache__` directories, 123 `.pyc` files |
| `.gitignore` coverage | verified with `git check-ignore` for all ten artefact patterns. One gap found and closed: **`coverage.xml`** was not ignored although CI emits it via `--cov-report=xml` |
| Untracked `.agents` task files | 8 files committed (Stage 3B review, Stage 3D task state, Stage 4B plan). Stage 4B remains a plan with no code, as specified |
| `git status` | **clean**, including `-uall` |

### Dead code

Searched systematically: every module-level function and class in `src/` was
checked for references across all `.py`, `.md`, `.yml`, `.toml` and `.json` files.
**Nothing was deleted, because nothing met the "provably unused *and* safe to
remove" bar.** Candidates and their disposition:

| Candidate | Finding |
|-----------|---------|
| `ValidationStatus`, `InvestorType` (`research_engine/models.py`) | genuinely unreferenced anywhere. **Not deleted:** they are the only declaration of the allowed values of the `validation_status` and `investor_type` columns. Removing them deletes a domain constraint rather than dead weight. TECH_DEBT.md TD-14 |
| `ScheduledCheck` (`historical_collector/scheduler.py`) | referenced twice inside its module. **Live code** |
| 9 `HistoricalResearch*` model classes | referenced once each (their own definition). **Live schema** — each maps a real table. Removal would be a schema change |
| `env.py` migration hooks, `_compute_*`, `_render_*`, `_format_*`, `_system_prompt`, `ExchangeConfig` | all called within their own module or by Alembic. **Live code** |
| `feature_vector_with_id` | called by `ResearchEnginePlugin.submit_event`. **Live code**, but a structural smell. TECH_DEBT.md TD-15 |
| Duplicate implementations | the 12-table / 14-table dual schema is the only duplication found. Consolidating is a redesign, frozen. TECH_DEBT.md TD-03 |
| `ruff --select ERA001` (8 hits) | all false positives: real explanatory comments, not commented-out code |

### Build and suite

```
$ ruff check src/ tests/ scripts/     -> All checks passed!
$ black --check src/ tests/ scripts/  -> 122 files would be left unchanged.
$ mypy src/                           -> Success: no issues found in 66 source files
$ python3 scripts/validate_ast.py     -> OK: all 122 Python files parse
$ pytest -q                           -> 1095 passed, 5 skipped in 3.10s
```

Baseline was 1017 passed / 5 skipped. This milestone added 78 tests (24 for
`ListingCollector`, 54 for migration parity) and changed no existing test.
**No regression:** the 1017 baseline tests all still pass.

**Assessment: healthy.** Clean tree, clean lint, clean types, no tracked
artefacts, no regressions. The caveat is what "clean suite" means here — see
section 2.

---

## 2. CI Status

**VERIFIED BY CI (pending first run).** The workflow YAML was validated as
parseable and both jobs plus all 24 steps resolve, but no run has executed.

`.github/workflows/ci.yml` now has two jobs.

### Job A — `quality`

| Step | Command |
|------|---------|
| AST validation | `python3 scripts/validate_ast.py` |
| Migration parity (static) | `python3 scripts/check_migration_parity.py` |
| Lint | `ruff check src/ tests/ scripts/` |
| Format | `black --check src/ tests/ scripts/` |
| Types | `mypy src/` |
| Tests with coverage | `pytest tests/ -v --cov=hermes --cov-report=term-missing --cov-report=xml -m "unit or integration"` |

Two cheap gates were added at the front so a syntax error or a model added
without a migration fails in seconds rather than after the test run. `scripts/`
is now covered by lint and format.

### Job B — `integration` (new, and the point of this milestone)

Real infrastructure: `postgres:16` and `redis:7` as service containers, each with
a health check (`pg_isready -U hermes -d hermes` and `redis-cli ping`, 5s
interval, 20 retries).

| Step | What it proves |
|------|----------------|
| `pip install -e '.[dev]'` | real dependencies, nothing stubbed |
| Dependency assertion | **fails the job** if any of `sqlalchemy`, `alembic`, `asyncpg`, `redis`, `ccxt`, `pydantic`, `pydantic_settings`, `structlog`, `aiosqlite` is missing. This job can never silently degrade to `tests/stubs.py` |
| `alembic upgrade head` then `alembic current` | migrations run against real PostgreSQL 16 |
| `scripts/verify_schema.py` | reflects the live database and asserts every ORM table, column, nullability, index, unique constraint, foreign-key `ON DELETE` action; that UUID primary keys generate server-side; that the pool is sized from settings; and that the async session lifecycle works (commit, rollback, `pool_size` concurrent checkouts) |
| `psql` table count | independent assertion that exactly 26 public tables exist |
| `downgrade base` → 0 tables → `upgrade head` | the revision chain is reversible |
| `scripts/verify_redis.py` | `RedisStreamsBus` against real Redis: start, `health_check`, `XADD` publish, consumer-group creation, byte-for-byte payload round-trip to two handlers, `XLEN`, clean stop, and that `publish()` refuses after `stop()` |
| `pytest -m integration` | the 5 integration-marked tests, which can only skip in the sandbox |
| `pytest -m "unit or integration"` | the full suite against real dependencies |
| `scripts/smoke_binance.py` | bounded exchange connectivity — see section 4 |

### Security constraints

Audited and clean. No `env`, `printenv`, bare `set`, `export -p`, `os.environ`
dump, `dict(os.environ)`, `process.env` or `/proc/self/environ` anywhere in the
workflow. The two inline Python snippets read `HERMES_REDIS_URL` by name only.
`scripts/verify_schema.py` and `scripts/verify_redis.py` print only the host
portion of a connection URL (`url.rsplit('@', 1)[-1]`), never credentials. CI
changes reach the default branch only via pull request.

### What CI still does not cover

Tasks 7, 9, 10 and 11 — the 60-minute live collection, kill-and-restart recovery,
chaos and the performance benchmark — are not in CI, deliberately. They need a
long-lived process, service restarts and stable timing, none of which belong in a
per-PR job.

---

## 3. Infrastructure Status

**BLOCKED — needs the user's machine.**

**Evidence:** `https://registry-1.docker.io/v2/` returns HTTP 000. `docker` and
`podman` binaries exist but the registry is unreachable, so `postgres:16-alpine`
and `redis:7-alpine` cannot be pulled and `docker compose up` cannot start.
`psql`, `postgres`, `redis-server` and `redis-cli` are not installed and nothing
is listening on any port.

**Verified by static review instead:**

| Finding | Severity |
|---------|----------|
| `docker-compose.yml` `app` service declares `env_file: - .env`; `.env` is gitignored and absent, so `docker compose up` **fails on a fresh clone** | P1, TD-08 |
| No service or entrypoint runs `alembic upgrade head`, so `app` starts against an empty schema | P1, TD-08 |
| `version: "3.9"` is obsolete under Compose v2 and warns on every invocation | P2, TD-17 |
| `postgres` and `redis` services do declare health checks and named volumes; `app` declares `depends_on: condition: service_healthy` for both — that part is correct | — |

**To verify:** `docs/REALITY_CHECK_RUNBOOK.md` task 4, steps 4.1–4.7. The
critical step is 4.5, `python3 scripts/verify_schema.py`, which must print
`OK: live schema matches the ORM`.

---

## 4. Exchange Connectivity

**BLOCKED for live traffic. Code path VERIFIED HERE. Live check VERIFIED BY CI (pending first run).**

**Evidence for blocked:** `curl https://api.binance.com/api/v3/ping` returns HTTP
000. `ccxt` is not installed.

**Verified here:** a real bug in the exchange collector, found and fixed.
`ListingCollector` had **zero test coverage**; it now has 24 tests covering date
extraction from all three provenance fields, precedence, the unparseable and
non-dict payload paths, both the listing and delisting branches, event shape, the
skip and error paths, and batching boundaries. All 24 pass. See sections 14 and 15.

**Added for CI:** `scripts/smoke_binance.py` — two unauthenticated public requests
(`fetchTime`, then the collector's own `fetchMarkets` path), CCXT rate limiting
enabled, a 60-second hard wall-clock timeout, and only the first 25 yielded events
inspected. It asserts event type, non-empty symbol, `source == "ccxt:binance"`,
timezone-aware dates, and a valid `listing_date_source`. No credential is read and
no authenticated endpoint is called.

It distinguishes the two failure modes explicitly:

| Exit | Meaning | CI behaviour |
|------|---------|--------------|
| 0 | reached Binance and parsed a real response | pass |
| 1 | reached the network but our parsing or expectations are wrong | **fails the build** |
| 75 | transient network or exchange problem (DNS, timeout, 429, 5xx, maintenance, geo-block) | `::warning`, build stays green |
| 2 | could not run at all | fails the build |

Verified here that it fails loudly rather than silently when it cannot run:
`python3 scripts/smoke_binance.py --timeout 5` prints
`FAILED: cannot run the smoke check: No module named 'ccxt'` and exits 2.

**Not verified:** that Binance is reachable, that its response parses, and what
fraction of markets carry a real listing date. Expect `fallback_now` for most
Binance spot pairs; that is correct behaviour after the TD-06 fix, not a failure.

---

## 5. Database Health

**Schema correctness VERIFIED HERE (statically). Live behaviour VERIFIED BY CI (pending first run). Data health BLOCKED.**

### The headline finding — P0, now fixed

`alembic upgrade head` created **12** tables. `hermes/database/models.py` declares
**26**. The 14 `historical_research_*` tables added in Stage 2.5 never received a
migration.

Reproduced with the checker added by this milestone:

```
$ git stash push src/hermes/database/migrations/versions/002_research_tables.py
$ python3 scripts/check_migration_parity.py
ORM tables:       26
Migration tables: 12
FAILED: 14 ORM/migration parity problem(s):
  - table historical_research_backfill_status: declared by the ORM but never created by a migration
  - table historical_research_burns: ...
  ... 12 more
exit 1
```

**Impact:** against a freshly migrated database every research-engine write —
`ResearchPersistence`, `MarketSnapshotCollector`, `BackfillEngine`,
`SearchEngine`, `FeatureEngineer` — fails with `UndefinedTableError`. Nothing
caught it because the test suite builds its schema with
`Base.metadata.create_all`, which never consults a migration.

**Fixed:** `002_research_tables.py` creates all 14 tables with their columns, 59
indexes, 5 named unique constraints and the 2 `CASCADE` foreign keys onto
`historical_research_events`, and drops them children-first on downgrade.

```
$ python3 scripts/check_migration_parity.py
ORM tables:       26
Migration tables: 26
OK: migrations create every table, column, index and named unique constraint the ORM declares (26 tables)
exit 0
```

### Verification now in place

| Check | Where | State |
|-------|-------|-------|
| ORM/migration parity: tables, columns, index names, named unique constraints | `scripts/check_migration_parity.py`, `ast` only, no dependencies | **VERIFIED HERE**, 26/26 |
| 54 tests around that parity, plus revision-chain linearity, single head, single base, 63-byte identifier limit | `tests/test_migration_parity.py` | **VERIFIED HERE**, all pass |
| Live schema vs ORM: tables, columns, nullability, indexes, unique constraints, FK `ON DELETE`, UUID server-side generation, pool sizing, async session lifecycle | `scripts/verify_schema.py` in CI job B | VERIFIED BY CI (pending) |
| Independent `psql` count of 26 public tables | CI job B | VERIFIED BY CI (pending) |
| `downgrade base` → 0 tables → `upgrade head` | CI job B | VERIFIED BY CI (pending) |
| Row counts, FK orphans, duplicates, NULL/empty in required columns, timestamp coverage and plausibility | `scripts/verify_data_integrity.sql` + `.sh` | BLOCKED |

### Remaining database concerns

| Finding | Severity |
|---------|----------|
| Dual schema: 12 original tables (`Integer` PK, `token_id` FK) and 14 research tables (`UUID` PK, denormalised `token_symbol`, no FK) model the same nine concepts with no authority rule and no consistency constraint | P1, TD-03 |
| UUID primary keys have only a Python-side `default=uuid.uuid4` in the ORM, so any non-SQLAlchemy writer must generate ids by hand. Migration 002 adds `server_default=gen_random_uuid()`; the ORM does not, so `--autogenerate` will propose dropping it | P2, TD-11 |
| `events` has **no** unique constraint, so a lost detector snapshot inserts a duplicate `Event` row per market on every restart | P1, TD-19 |

---

## 6. Redis Health

**BLOCKED for live. Verification VERIFIED BY CI (pending first run).**

**Evidence:** `redis-server` and `redis-cli` are not installed, the `redis`
Python package is not installed, and nothing is listening on 6379.

**Verified here by static review:** `RedisStreamsBus` never logs its connection
URL — `_redis_url` is stored and passed to `aioredis.from_url` and appears in no
log statement. `MessageBus` is a proper ABC with `InMemoryBus` and
`RedisStreamsBus` implementations, per ADR-002.

**Added for CI:** `scripts/verify_redis.py` verifies eight behaviours against a
real Redis 7:

1. Redis answers `PING`, and reports its version
2. `start()` connects and `health_check()` returns `True`
3. `publish()` writes a real stream entry, confirmed with `XLEN == 1`
4. `subscribe()` creates the consumer group, confirmed with `XINFO GROUPS`
5. a subscriber receives the payload byte-for-byte, including nested dicts and
   non-ASCII text, within a 15-second bound
6. two handlers on one channel both receive the message
7. `stop()` cancels consumers and closes the connection; `health_check()` then
   returns `False`
8. `publish()` after `stop()` raises `RuntimeError` rather than silently dropping

Verified here that it fails loudly when it cannot run: exit 2 with
`FAILED: Redis verification could not run: ModuleNotFoundError`.

**Not verified:** anything about a running Redis. Existing tests cover
`InMemoryBus` and a mocked `RedisStreamsBus` only, so the Streams transport has
never executed against a real server.

---

## 7. Collector Performance

**BLOCKED — needs the user's machine.**

**Evidence:** no exchange is reachable (HTTP 000 to `api.binance.com`) and `ccxt`
is not installed, so no collector pass can be timed. No throughput, latency or
events-per-second figure can be produced here, and none is offered.

**What is prepared:** `scripts/benchmark.py` times one full `ListingCollector`
pass and reports `collector_seconds` (threshold ≤ 120 s), `collector_events` and
`collector_ms_per_event`. `scripts/live_collection_run.py` reports detections and
row deltas every 30 seconds during a timed run.

**A structural problem that will affect any measurement**, found here:
`ListingCollector.collect()` accepts `start_date` and `end_date` and reads
neither, so it always returns the exchange's entire current market list regardless
of the requested window (P1, TD-05). Any "events per window" figure is therefore
"events per full market snapshot", not a rate. Pinned by
`tests/plugins/test_listing_collector.py::TestDocumentedDateRangeLimitation`.

**To measure:** runbook task 11.

---

## 8. Recovery Test Results

**BLOCKED for execution. A blocking defect found statically.**

**Evidence for blocked:** no database, no Redis, no exchange, so no process can be
started, killed and restarted with anything to recover.

**Found statically — P1, TD-19: there is nothing to recover.**
`ListingDetector.__init__(state_path: Path | None = None)` persists state only
when `state_path` is set; both `save_state` and `load_state` return immediately
when it is `None`:

```python
target_path = path or self._state_path
if target_path is None:
    return
```

`ExchangeMonitorPlugin` constructs `ListingDetector()` with no argument
(`exchange_monitor/__init__.py:105`), `CollectionScheduler` does the same
(`scheduler.py:84`), and `load_state` is **never called anywhere in `src/`**.

**Consequences:**

1. State is memory-only. Every process start begins with an empty snapshot, so the
   first detection cycle reports **every** currently listed market as a new
   listing. The process restarts; it does not resume.
2. `events` has no unique constraint, so each restart inserts one duplicate
   `Event` row per market. `exchange_listings` is protected by
   `uq_exchange_listing`; `events` is not.
3. It also makes TD-12 (blocking, non-atomic `write_text` inside `async
   save_state`) currently unreachable, which is the only reason that is P2. Fixing
   TD-19 without TD-12 activates it.

**To verify:** runbook task 9. It expects "restarts cleanly, loses no committed
data, does **not** resume" and includes commands to measure the duplicate-event
growth so the cost is a number rather than an opinion.

---

## 9. Chaos Test Results

**BLOCKED for execution. Harness prepared; injected-fault handling reviewed statically.**

**Evidence:** stopping and starting PostgreSQL and Redis requires containers that
cannot be pulled (Docker registry HTTP 000).

**Prepared:** `scripts/chaos_test.sh`, six scenarios, each stating its expectation
before acting and ending in `PASS` or `FAIL`, with a non-zero exit if any fails.

| Scenario | Fault | Pass condition |
|----------|-------|----------------|
| `db` | `docker compose stop postgres` | while stopped, connections **fail** rather than hang or succeed; after `start`, a connection succeeds within 60 s with no manual step; repeated connections then succeed, proving the pool is not poisoned |
| `redis` | `docker compose stop redis` | `health_check()` is `False` and `publish()` does not silently succeed; after `start`, `verify_redis.py` passes in full |
| `http429` | `ccxt.RateLimitExceeded` | 0 events, no exception out of `collect()`, exchange connection closed **exactly once** |
| `http500` | `ccxt.ExchangeNotAvailable` | as above |
| `timeout` | `ccxt.RequestTimeout` | as above |
| `dns` | `OSError(-2, "Name or service not known")` | as above |

Scenarios 3–6 inject in-process, so no traffic reaches a real exchange. The
connection-close assertion is the important one: it catches a leaked CCXT session,
which is how a long-running collector silently exhausts file descriptors.

**Reviewed statically:** `ListingCollector.collect()` wraps its `fetch_markets`
call in `try/except Exception` with `finally: await exchange_instance.close()`, and
the new test `test_fetch_failure_is_swallowed_and_connection_closed`
**VERIFIED HERE** that a raising `fetch_markets` yields no events and awaits
`close()` exactly once. So the shape of the fault handling is proven; that it
behaves the same against the real CCXT exception hierarchy is not.

**To execute:** runbook task 10, plus two manual variants (SIGKILL PostgreSQL and
a pool-exhaustion probe).

---

## 10. Performance Metrics

**BLOCKED — needs the user's machine.**

**Evidence:** no PostgreSQL, no Redis, no exchange. No latency, throughput or
disk figure can be measured, and none is offered.

**Prepared:** `scripts/benchmark.py`, with an explicit pass threshold per metric
so the result is not a judgement call.

| Metric | Threshold | What a miss indicates |
|--------|-----------|-----------------------|
| `db_connect_ms` | ≤ 1000 | DNS or TLS trouble |
| `db_select1_p95_ms` | ≤ 25 | round-trip overhead; a local container should be under 2 ms |
| `db_insert_p95_ms` | ≤ 50 | single-row write including WAL flush |
| `db_indexed_select_p95_ms` | ≤ 50 | sequential scans instead of index use |
| `db_batch_1000_ms` | ≤ 10000 | the batch path the backfill engine depends on |
| `disk_write_mb_s` | ≥ 5 | 128 MiB incompressible, `fsync`ed |
| `disk_read_mb_s` | ≥ 10 | same file, page cache dropped where permitted |
| `peak_rss_mb` | ≤ 1024 | a collector buffering every market in memory |
| `collector_seconds` | ≤ 120 | one full `fetchMarkets` pass and parse |

Latencies are reported as p95 over 50 iterations plus a median. Writes go to a
temporary table, so real data is untouched.

**To measure:** runbook task 11, which also captures `pg_stat_database`
(`deadlocks` must be 0, cache hit ratio above 0.95 once warm).

---

## 11. Memory Usage

**BLOCKED — needs the user's machine.**

**Evidence:** no meaningful workload can be run, so any RSS figure measured here
would describe an idle interpreter, not the platform. No number is offered.

**Prepared:** `scripts/benchmark.py` samples `/proc/self/statm` every 200 ms on a
background thread for the whole run and reports `peak_rss_mb` (threshold ≤ 1024)
and `avg_rss_mb` alongside the sample count, so the peak is a genuine high-water
mark rather than a single reading at the end. It falls back to
`resource.getrusage(...).ru_maxrss` where `/proc` is unavailable.

**A known memory risk to watch**, from static review: `ListingCollector.collect()`
holds the full `fetch_markets()` result — several thousand market dicts for
Binance — and `collect_batch` accumulates up to 500 `ResearchEvent` objects on top
of that. Across 11 exchanges run concurrently, peak RSS is the number to watch.

---

## 12. CPU Usage

**BLOCKED — needs the user's machine.**

**Evidence:** as section 11. The sandbox has no workload to profile. No figure is
offered.

**Prepared:** `scripts/benchmark.py` reports `cpu_count`, one-, five- and
fifteen-minute load averages with load expressed as a percentage of capacity, and
the process's own `ru_utime` and `ru_stime`, sampled before and after the run so
the delta is attributable.

**Observation from static review:** the research engines are pure deterministic
Python with no vectorisation, and `pandas` is a declared dependency that only
`pandas-ta` (itself unused, TD-13) would need. If CPU becomes a problem, the
similarity and correlation engines are the places to look; nothing here suggests
it is a problem today.

---

## 13. Database Statistics

**BLOCKED for live statistics. Schema statistics VERIFIED HERE.**

**Evidence:** no PostgreSQL, so `pg_stat_database`, `pg_stat_user_tables`,
`pg_stat_user_indexes` and `pg_database_size` cannot be queried. No row counts,
no cache hit ratio, no index-scan counts are offered.

**Verified here, statically, from the ORM and the migrations:**

| Statistic | Value |
|-----------|-------|
| Tables declared by the ORM | 26 |
| Tables created by migrations | 26 (was 12) |
| Original-schema tables | 12, `Integer` primary keys |
| Research-schema tables | 14, `UUID` primary keys |
| Indexes | 100 total: 41 from migration 001, 59 from migration 002 |
| Named unique constraints | 8: `uq_exchange_listing`, `uq_historical_price`, `uq_historical_volume` (001) and `uq_research_listing`, `uq_research_delisting`, `uq_research_price_snapshot`, `uq_research_volume_snapshot`, `uq_research_backfill_task` (002), plus 1 unnamed on `tokens.slug` |
| Foreign keys | 16: 14 from migration 001, 2 from migration 002. 13 `ON DELETE CASCADE`, 3 `ON DELETE SET NULL` (`historical_predictions.event_id`, `alerts.event_id`, `alerts.prediction_id`) |
| Longest index identifier | `ix_historical_research_market_snapshots_validation_status`, 57 bytes, within PostgreSQL's 63-byte limit — asserted by `test_index_names_fit_postgres_identifier_limit` |
| Alembic revisions | 2, linear, single head (`002_research`), single base (`001_initial`) |

**To collect live:** runbook task 8, which includes exact per-table row counts,
`pg_stat_user_tables`, `pg_stat_user_indexes` and `pg_database_size`.

---

## 14. Discovered Bugs

**VERIFIED HERE.** Four new defects found, two of them fixed.

### BUG-1 — Alembic created 12 of 26 tables (P0, **FIXED**)

See section 5. Reproduced by removing migration 002 and running the parity
checker: 12 of 26. Every research-engine write would fail with
`UndefinedTableError` against a freshly migrated database.

### BUG-2 — `listing_date_source` always claimed "exchange" (P1, **FIXED**)

`ListingCollector.collect()` computed date provenance as:

```python
"listing_date_source": (
    "exchange" if listing_date != datetime.now(UTC) else "fallback_now"
),
```

The right-hand `datetime.now(UTC)` runs microseconds after the fallback's own
`now()`, so the two are never equal and the expression **always** yielded
`"exchange"`. Reproduced before the fix:

```
fallback path  -> listing_date_source = exchange   (EXPECTED: fallback_now)
exchange path  -> listing_date_source = exchange   (EXPECTED: exchange)
```

**Why it matters:** the module docstring names the CCXT listing-date limitation
and offers this flag as the mitigation. The flag lied, so a `now()` placeholder
was indistinguishable from a genuine historical date, and any consumer filtering
on provenance for trustworthy dates got the whole set. The collector had **zero
tests**, which is how it survived.

### BUG-3 — No composition root: nothing wires collectors to the database (P0, DEFERRED)

No code in `src/` ever constructs `EventPersistencePlugin`,
`ResearchEnginePlugin`, `HistoricalCollectorPlugin`, `VolumeCollectorPlugin` or
`RedisStreamsBus`, and nothing calls `get_session_factory()` from a running
process. `python -m hermes run-monitor` starts `ExchangeMonitorPlugin` with no
callbacks registered, so detections are logged and discarded.

```
$ grep -rn 'EventPersistencePipeline(\|ResearchEnginePlugin(\|RedisStreamsBus(' src/
src/hermes/core/bus.py:125:class RedisStreamsBus(MessageBus):            <- definition only
src/hermes/plugins/research_engine/__init__.py:48:class ResearchEnginePlugin  <- definition only
(no construction sites)
```

**Why it matters:** the shipped entry point cannot write a single row. This is why
tasks 7, 8 and 9 cannot be run against the shipped binary at all, only against a
harness. **Not fixed** because a composition root is new architecture, which the
freeze forbids. TD-01.

### BUG-4 — Detector state persistence is dead code (P1, DEFERRED)

See section 8. `save_state` and `load_state` are no-ops in every shipped
configuration, `load_state` is never called, and because `events` has no unique
constraint each restart inserts one duplicate `Event` row per market. **Not
fixed** because it needs plugin-lifecycle wiring plus a schema constraint, both
frozen. TD-19.

### Also confirmed from the briefing, verified against the code

| Item | Measurement |
|------|-------------|
| `MarketSnapshotCollector` populates few context fields | 8 of the 15 columns are hardcoded `None` at `market_snapshot.py:77-84`. Populated: `snapshot_time`, `btc_price`, `eth_price`, `total_volume`, `btc_trend`, `eth_trend`, `altcoin_trend`. This also makes `HIGH_VOLATILITY`, `LOW_VOLATILITY`, `PANIC` and `EUPHORIA` unreachable in production, since they need `volatility` and `fear_greed_index`. TD-04 |
| BULL/BEAR unreachable in `ScenarioEngine` | confirmed: `scenario.py:506` calls `classify(market_context=...)` and never passes `btc_price_7d_ago`, so `btc_7d_change` is always `None` and priorities 3 and 4 cannot fire. Already in ADR-015 and pinned by an existing test. TD-07 |
| Sync file I/O in async detector methods | confirmed at `detector.py:86` (`write_text`) and `:107` (`read_text`), also non-atomic. Currently unreachable because of TD-19. TD-12 |
| `FeatureVector_with_id` non-PEP8 | already renamed to `feature_vector_with_id` on this branch; only the structural smell remains. TD-15 |
| `pandas-ta>=0.3.14b1` | confirmed unused: no module under `src/` imports it, yet it is a hard runtime dependency pinned to a beta with known NumPy 2 build failures. Never installed here (PyPI unreachable). TD-13 |

---

## 15. Resolved Bugs

**VERIFIED HERE.** Two, both with proof that the fix works and that the old code
failed.

### BUG-1 — migration coverage (P0)

**Fix:** `src/hermes/database/migrations/versions/002_research_tables.py` creates
all 14 `historical_research_*` tables: columns, 59 indexes, 5 named unique
constraints, 2 `CASCADE` foreign keys, children-first downgrade.

**Proof it works:** `scripts/check_migration_parity.py` reports 26/26, exit 0.

**Proof the defect was real:** the same checker reports 12/26 and exit 1 when
migration 002 is removed.

**Regression guards:** 54 tests in `tests/test_migration_parity.py` (table parity,
column parity both directions, index parity, unique-constraint parity, the
research mixin columns on all 14 tables, all 15 market-context columns, revision
chain linearity, single head, single base, downgrade completeness, 63-byte
identifier limit), plus three independent CI steps against real PostgreSQL.

### BUG-2 — listing-date provenance (P1)

**Fix:** `_extract_listing_date` now returns `tuple[datetime, str]`, so provenance
comes from the code path actually taken rather than being inferred from the value.

**Proof it works:** 24 new tests pass, including
`test_fallback_date_is_reported_as_fallback` and
`test_mixed_markets_get_individual_provenance`.

**Proof the defect was real:** reverting only the source file and re-running the
same tests fails 11 of 24, including all three provenance regression tests:

```
FAILED TestProvenanceReachesTheEvent::test_fallback_date_is_reported_as_fallback
FAILED TestProvenanceReachesTheEvent::test_inactive_market_also_reports_truthful_provenance
FAILED TestProvenanceReachesTheEvent::test_mixed_markets_get_individual_provenance
11 failed, 13 passed
```

### Also resolved

| Item | Fix |
|------|-----|
| `coverage.xml` not gitignored although CI emits it | added to `.gitignore` |
| Untracked caches and 8 stray `.agents` files left `git status` dirty | caches removed, files committed; `git status` clean including `-uall` |
| `scripts/` outside lint and format coverage | `ruff` and `black` now cover it in CI |

**Suite after both fixes: 1095 passed, 5 skipped** (baseline 1017 + 78 new, zero
regressions). `ruff`, `black` and `mypy` clean.

---

## 16. Remaining P0

**One.**

### P0-1 — No composition root (TD-01)

Nothing in `src/` wires a collector to the database. `python -m hermes
run-monitor` cannot write a row. **This is the single blocker that makes the
platform unproven end to end**, and it is why tasks 7, 8 and 9 can only be run
against a harness rather than the shipped binary.

**Fix:** add an entry point that builds the session factory and the message bus,
constructs the plugins, wires
`EventPersistencePlugin(session_factory=..., exchange_monitor=...)` — whose
constructor already exists for exactly this — and manages ordered startup and
shutdown. Expose it as `python -m hermes run`.

**Why not fixed here:** a composition root is new architecture, explicitly
frozen. It is the first thing the next milestone should build.

**Resolved this milestone:** P0-2, the 12-of-26 migration gap. See section 15.

---

## 17. Remaining P1

**Eight.** One P1 was fixed (BUG-2, listing-date provenance).

| ID | Summary | Fix |
|----|---------|-----|
| TD-03 | Dual schema: 12 original and 14 research tables model the same nine concepts with no authority rule and no consistency constraint | choose one authority per concept; either make the research tables the warehouse and the originals a projection, or unify on `token_id` |
| TD-04 | `MarketSnapshotCollector` hardcodes 8 of 15 context columns to `None`, which also makes 4 market regimes unreachable | add the missing sources; `volatility` is cheapest and unblocks two regimes on its own |
| TD-05 | `ListingCollector` ignores `start_date` / `end_date`, so bounded backfill requests silently return unbounded current state | first make the limitation explicit (raise, or filter to `"exchange"`-provenance dates in range — now possible after BUG-2); then add a real historical source |
| TD-07 | BULL and BEAR regimes unreachable in `ScenarioEngine`; the impossible filter returns empty rather than erroring | carry 7-day-prior BTC price with each event and pass it to `classify()`; until then make the filter raise |
| TD-08 | `docker compose up` fails on a fresh clone (`env_file: .env`, gitignored); no service runs `alembic upgrade head` | make the env file optional and rely on `Settings` defaults; add a one-shot `migrate` service that `app` depends on |
| TD-09 | 5 of 1100 tests are integration-marked; `test_database_session.py` patches `create_async_engine`, so the pool is unverified against any engine | point the `async_engine` fixture at PostgreSQL when `HERMES_DATABASE_URL` names one; add integration tests for pool sizing, overflow, transaction boundaries and `dispose_engine()`. Partially mitigated by `scripts/verify_schema.py` in CI |
| TD-10 | `python -m hermes`, the only entry point, has no tests at all — including its signal handling and shutdown sequence | test the parser and an async shutdown path. **Cheapest P1 on the list; do it first** |
| TD-19 | Detector state persistence is dead code; every restart re-detects every market, and `events` has no unique constraint so each restart duplicates a row per market | pass a `state_path` from `ExchangeMonitorPlugin`, call `load_state()` in `initialize()`, fix TD-12 at the same time, and add a unique constraint or upsert to the `events` write path |

---

## 18. Remaining P2

**Eight. None was fixed, deliberately** — the milestone instruction was not to fix
P2 items.

| ID | Summary |
|----|---------|
| TD-11 | Migration 002 declares server defaults (`gen_random_uuid()` and the Python-side defaults) that the ORM does not, so `--autogenerate` will propose dropping them. The safe fix needs a dialect-conditional default in the frozen `models.py` |
| TD-12 | `detector.save_state` / `load_state` do blocking, non-atomic `write_text` / `read_text` inside `async def`. Currently unreachable because of TD-19; must be fixed together with it |
| TD-13 | `pandas-ta>=0.3.14b1` is a hard runtime dependency that nothing imports, pinned to a beta with known NumPy 2 build failures |
| TD-14 | `ValidationStatus` and `InvestorType` are unreferenced; the code writes bare strings instead, so a typo in a status value is undetectable. Not deleted: they are the only declaration of those domain constraints |
| TD-15 | `feature_vector_with_id` is a module-level helper in `__init__.py`, defined below its use site, doing only `dataclasses.replace`; belongs on `FeatureEngineer` or `FeatureVector` |
| TD-16 | `hermes:hermes` appears as a usable default in `config.py`, `alembic.ini` and `.env.example`. Not a leak, but a missing `HERMES_DATABASE_URL` silently falls back instead of failing loudly |
| TD-17 | `docker-compose.yml` uses the obsolete `version: "3.9"` key and warns on every invocation |
| TD-18 | 6 third-party packages are stubbed in the sandbox, so a green local run proves deterministic logic only. Well engineered and honestly reported per ADR-016; the mitigation is CI, which now fails if any of 9 packages is missing |

---

## 19. Technical Debt

**VERIFIED HERE.** Full register in `TECH_DEBT.md` — 19 items, each with
description, why it matters, severity, fixed/deferred status and a proposed fix.

**19 items: 2 P0 (1 fixed, 1 deferred), 9 P1 (1 fixed, 8 deferred), 8 P2 (all
deferred).**

Four of the 19 are new discoveries from this milestone: TD-01 (no composition
root, P0), TD-08 (`docker compose up` broken on a fresh clone, P1), TD-10 (entry
point untested, P1) and TD-19 (dead state persistence causing duplicate events,
P1). TD-02 and TD-06 are the two that were fixed. The rest were carried from the
briefing and confirmed against the code with file and line references.

### Security review — VERIFIED HERE, clean

Scanned the **full git history**, not just the working tree: all 82 commits across
every ref, 400 unique blobs.

| Check | Result |
|-------|--------|
| High-confidence secret patterns (`sk-ant-api*`, `sk-*` 32+, `AKIA*`, `ASIA*`, `ghp_*`, `gho_*`, `github_pat_*`, `xox[baprs]-*`, `AIza*`, PEM private keys, Telegram bot tokens, JWTs) across every blob | **0 matches** |
| Connection strings carrying credentials, across every blob | 4 distinct, **all placeholders**: `hermes:hermes@localhost`, `test:test@localhost/test`, `hermes:pass@db:5432`, `hermes:hermes_password@localhost`. No real credentials |
| Was `.env` ever committed? | **never.** `git log --all --diff-filter=A -- .env` returns nothing |
| Is `.env` gitignored? | yes — `git check-ignore -v .env` → `.gitignore:2:.env`. Not present on disk |
| Does `.env.example` hold placeholders only? | yes — `your-bot-token-here`, `your-chat-id-here`, `your-key-here`, and the local dev `hermes:hermes` |
| Generic secret-shaped assignments in `src/`, `tests/`, `docker/`, `*.yml`, `*.toml`, `*.ini` | 2 hits, both fake test values: `sk-leak-me` and `sk-configured` in `tests/llm/test_real_providers.py` |
| Can a credential reach a log line? | **no.** Across 213 log call sites, none references an api key, token, password, `database_url` or `redis_url`. `RedisStreamsBus` stores `_redis_url` and never logs it. `AnthropicProvider` / `OpenAIProvider` read the key into a local only. `tests/llm/test_secret_hygiene.py` has 14 tests asserting redaction in `repr`, `to_dict`, rendered prompts, full-cycle logs and exception messages, and that no LLM module logs a settings object. All pass |
| Safe defaults | **confirmed.** `llm_enabled: bool = False`, `llm_provider: str = "mock"`, `llm_anthropic_api_key: str = ""`, `llm_openai_api_key: str = ""`, `telegram_bot_token: str = ""`, `debug: bool = False`, `database_echo: bool = False`. `.env.example` matches: `HERMES_LLM_ENABLED=false`, `HERMES_LLM_PROVIDER=mock`. CI job B also pins `HERMES_LLM_ENABLED=false` so it can never spend credits |
| Hardcoded hosts or passwords | only `localhost` and the `hermes:hermes` development placeholder (TD-16, P2). No production host, no real password |

**No committed secret was found. Nothing needs rotation.**

### Freeze compliance

| Constraint | Compliance |
|------------|-----------|
| No new engines, abstractions, plugins, frameworks | none added. The only `src/` changes are one migration file and one method signature |
| No new ADRs | none added |
| No redesign | none. TD-03 (dual schema) was documented, not consolidated |
| Fix only P0/P1 actually discovered | 2 fixed, both with a reproduction and a failing-before test. 0 P2 fixed |
| Stage 4B stays a plan | unchanged; its 3 plan files were committed as plan only, no code |
| No direct push to `main` | all work on `milestone1-reality-check`; `main` untouched |
| CI reaches default branch only via PR | not pushed; the orchestrator opens the PR |
| Never dump the environment in CI | audited clean; only named variables referenced |

---

## 20. Recommendation

# NOT READY

The milestone did what it was for: it found real defects and it refused to
manufacture green where nothing was measured. Two genuine bugs were found and
fixed, one of them a P0 that would have broken every research-engine write on any
real deployment. But the platform cannot be declared ready, for reasons in two
distinct categories.

### Code blockers — must be fixed

1. **P0-1 / TD-01 — no composition root.** Nothing in `src/` wires a collector to
   the database. `python -m hermes run-monitor` cannot write a row. Until this
   exists, no end-to-end claim about the platform can be true, and tasks 7, 8 and
   9 can only ever be run against a harness rather than the shipped software. This
   is the blocker that matters most.
2. **TD-19 — detector state persistence is dead code.** Every restart re-detects
   every market as new, and because `events` has no unique constraint each restart
   inserts a duplicate row per market. Recovery, as specified, cannot work.
3. **TD-08 — `docker compose up` fails on a fresh clone** and no service runs
   `alembic upgrade head`. The documented way to start the stack does not work.
4. **TD-05 — `ListingCollector` silently ignores its date range**, so backfill
   returns unbounded current state for any window requested. Any date-based
   analysis on backfilled listings is unsound.
5. **TD-04 and TD-07 — 8 of 15 market-context fields are `None`**, which makes six
   of the eight market regimes unreachable in production. The scenario engine's
   headline use case cannot be answered.

### Verification blockers — must be executed, not fixed

6. **Nothing has run against real infrastructure yet.** CI job `integration` now
   exists and does the right work, but it **has not run once**. Until the first
   run is green, "the schema matches the ORM against real PostgreSQL 16" is a
   prediction, not a result.
7. **Six of the milestone's tasks could not be executed here**: task 4 (Docker
   stack), task 7 (60-minute live collection), task 8 (verification SQL), task 9
   (recovery), task 10 (chaos), task 11 (benchmark). Docker Hub, PyPI and Binance
   all return HTTP 000 and no database, Redis or exchange is reachable. Scripts
   and a step-by-step runbook are ready; nobody has run them.
8. **The local suite proves deterministic logic only.** All six runtime packages
   are stubbed here and only 5 of 1100 tests are integration-marked, so no test in
   the sandbox proves anything about SQLAlchemy, pydantic validation or CCXT.

### Recommended order

1. Run CI on the pull request. Confirm job `integration` is green — especially
   `scripts/verify_schema.py` and the 26-table assertion. If it is red, that is
   the most valuable output of this milestone.
2. Work through `docs/REALITY_CHECK_RUNBOOK.md` on a machine with Docker and
   internet: tasks 4, 7, 8, 9, 10, 11 in order. Record every exit code.
3. Fix TD-10 first (the entry point has no tests — cheapest P1 on the list), then
   TD-01, then TD-19 together with TD-12.
4. Re-run this reality check. It should then be able to reach READY.

**An honest NOT READY was the successful outcome of this milestone.**
