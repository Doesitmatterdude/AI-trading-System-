# MILESTONE 1 — Reality Check

Status of the Hermes platform on branch `milestone1-composition-root` after
Phase 1 (the composition root, TD-01) and the three defects that blocked this
milestone's own success criteria (TD-19, TD-12, TD-08).

## How to read this document

Every item carries exactly one label:

| Label | Meaning |
|-------|---------|
| **VERIFIED HERE** | A command was run in the development sandbox and its output was observed. The command and the observed result are given. |
| **VERIFIED BY CI (pending)** | A CI job exists that checks this against real PostgreSQL 16, Redis 7 and Binance. The branch is **not yet pushed**, so the job has **not run** for this commit. Nothing here is a claimed pass. |
| **BLOCKED — needs user's machine** | Cannot be executed in the sandbox. Not attempted, not simulated, not inferred. `VERIFICATION_CHECKLIST.md` has the exact command and expected result. |

No item below is marked as passing unless it was run and observed. Where a
plausible-sounding claim could have been made but not verified, it is labelled
BLOCKED instead.

### Why so much is blocked

Measured in the sandbox, at the time of writing — **VERIFIED HERE**:

```
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://api.binance.com/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://registry-1.docker.io/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://pypi.org/
000
$ command -v psql postgres redis-server redis-cli
(nothing; all four absent)
$ ss -ltn
(nothing listening)
```

Network mode is INTEGRATIONS_ONLY. No exchange, no Docker registry, no package
index, no database server, no Redis server. Phases 2 through 7 of the reality
check therefore **cannot run here**, and none of them is reported as passing.

---

## 1. Repository status

| Item | Result | Label |
|------|--------|-------|
| Branch | `milestone1-composition-root`, branched from `main` at `4aff63a` | **VERIFIED HERE** |
| Working tree | clean at commit time | **VERIFIED HERE** |
| Full unit suite | `1157 passed, 5 skipped, 1 warning in 3.27s` | **VERIFIED HERE** |
| Baseline not regressed | baseline was `1095 passed, 5 skipped`; now `1157 passed, 5 skipped`. **+62 tests, 0 lost, 0 assertions loosened, 0 tests deleted** | **VERIFIED HERE** |
| Lint | `ruff check src/ tests/ scripts/` → `All checks passed!` | **VERIFIED HERE** |
| Format | `black --check src/ tests/ scripts/` → `124 files would be left unchanged.` | **VERIFIED HERE** |
| Types | `mypy src/` → `Success: no issues found in 67 source files` | **VERIFIED HERE** |
| Parse | `scripts/validate_ast.py` → `OK: all 124 Python files parse` | **VERIFIED HERE** |
| Migration parity | `scripts/check_migration_parity.py` → `ORM tables: 26 / Migration tables: 26`, `OK: migrations create every table, column, index and named unique constraint the ORM declares (26 tables)` | **VERIFIED HERE** |
| Parity enforced by test | `tests/test_migration_parity.py` → `54 passed` | **VERIFIED HERE** |

### Important caveat on what "1157 passed" means

**VERIFIED HERE:** the sandbox run is **partially stubbed**. Six third-party
packages are not installed and `tests/stubs.py` substitutes them:

```
STUBBED: ['structlog', 'pydantic', 'pydantic_settings', 'sqlalchemy', 'ccxt', 'aiosqlite']
```

Per ADR-016 this is deliberate and honestly reported: stubs install only when
`importlib.util.find_spec` proves the real package absent, Hermes's own modules are
never stubbed, and the 5 `integration`-marked tests **skip** rather than pass
against fakes (`5 skipped, 1157 deselected` when run with `-m integration`).

**Consequence, stated plainly.** The 1157 passing tests prove the deterministic
Python logic of the composition root — construction, injection, callback
registration, start and stop ordering, idempotency, disposal, and the duplicate
probe's decision logic. They prove **nothing** about real SQLAlchemy session
behaviour, real pydantic validation or real CCXT responses. That is TD-18, and it
is the reason sections 4 through 8 below are almost entirely BLOCKED.

---

## 2. Infrastructure status

| Item | Result | Label |
|------|--------|-------|
| `docker-compose.yml` obsolete `version:` key removed (TD-17) | `grep -c '^version:' docker-compose.yml` → `0` | **VERIFIED HERE** |
| `.env` no longer required (TD-08 part 1) | `env_file: [{path: .env, required: false}]` on `app` and `migrate`; requires Compose ≥ 2.24, documented in the file header | **BLOCKED — needs user's machine** |
| `migrate` service runs `alembic upgrade head` (TD-08 part 2) | one-shot service; `app` declares `depends_on: {migrate: {condition: service_completed_successfully}}` | **BLOCKED — needs user's machine** |
| `app` runs the composition root | `command: ["run", "--exchanges", "binance"]` | **BLOCKED — needs user's machine** |
| Detector checkpoints outlive the container | named volume `hermes_state` mounted at `/app/var` | **BLOCKED — needs user's machine** |
| `docker compose config` exits 0 on a fresh clone | not run: `registry-1.docker.io` returns HTTP 000 and no images can be pulled | **BLOCKED — needs user's machine** |
| PostgreSQL 16 healthy | not run: no image, no server | **BLOCKED — needs user's machine** |
| Redis 7 healthy | not run: no image, no server | **BLOCKED — needs user's machine** |
| Schema at head in a live database | not run | **BLOCKED — needs user's machine** |

The TD-08 and TD-17 changes are structural edits to `docker-compose.yml`. They were
reviewed line by line but **not executed**. Checks 1.19, 1.21 and 2.1 through 2.17
of `VERIFICATION_CHECKLIST.md` are what confirm them.

---

## 3. CI status

`.github/workflows/ci.yml` defines two jobs.

| Job | What it does | Label |
|-----|--------------|-------|
| `quality` | Python 3.12, `pip install -e '.[dev]'`, `validate_ast.py`, `check_migration_parity.py`, `ruff`, `black --check`, `mypy src/`, `pytest tests/ -v` — with the **real** dependencies, so nothing is stubbed | **VERIFIED BY CI (pending)** |
| `integration` | services `postgres:16` and `redis:7`; asserts no dependency is stubbed; `alembic upgrade head`; `alembic current`; `verify_schema.py`; asserts the live table count is 26; `alembic downgrade base` then re-`upgrade head` to prove reversibility; `verify_redis.py`; `pytest -m integration` | **VERIFIED BY CI (pending)** |

**The branch has not been pushed**, so neither job has run for these commits. CI
results are pending, not passing. In particular, `quality` running the suite against
real SQLAlchemy and pydantic is the first place the composition root is exercised
without stubs, and that has **not happened yet**.

CI does **not** cover: the 24-hour run, Docker Compose itself, the chaos scenarios,
the performance benchmark, or the composition root against a real Binance. Those
remain user-machine work.

---

## 4. Database status

| Item | Result | Label |
|------|--------|-------|
| ORM declares 26 tables and migrations create all 26 | `check_migration_parity.py` → `OK ... (26 tables)`; `tests/test_migration_parity.py` → `54 passed` | **VERIFIED HERE** |
| Migration 002 fixed the 14 missing research tables (TD-02) | carried from the previous milestone; parity now proves it statically | **VERIFIED HERE** |
| Parity held at full strength through Phase 1 | no ORM or migration file was changed by Phase 1, by design — see the TD-20 decision | **VERIFIED HERE** |
| Duplicate-event prevention logic | `EventPipeline._is_duplicate_event()` probes on `(event_type, source, title, description)` within `dedup_window_seconds` (default 86 400) before every insert, in all three `process_*` methods | **VERIFIED HERE** |
| Duplicate prevention holds across a simulated restart | `pytest -k "written_once or the_probe_is_what_suppresses or second_restart_does_not_re_emit"` → `5 passed` | **VERIFIED HERE** |
| Migrations apply to a real PostgreSQL | not run: no PostgreSQL | **BLOCKED — needs user's machine** |
| Live schema matches the ORM (`verify_schema.py`) | not run | **BLOCKED — needs user's machine** |
| Migration downgrade/re-upgrade reversibility | not run | **VERIFIED BY CI (pending)** |
| Foreign-key integrity, NULL/empty checks, timestamp sanity | not run: `verify_data_integrity.sh` needs `psql` | **BLOCKED — needs user's machine** |
| **Zero duplicate rows in a real `events` table** | not run | **BLOCKED — needs user's machine** |
| Connection pool behaviour under load | not run | **BLOCKED — needs user's machine** |

The duplicate-prevention **decision** is recorded in `TECH_DEBT.md` TD-20:
idempotency in the `EventPipeline` write path, deliberately **not** a unique
constraint, because an event's `event_date` is its detection time and so a
constraint must either include it (never matching a duplicate) or exclude it
(permanently forbidding legitimate recurrence such as delist → relist → delist).
Its accepted limitations, including the two-writer race, are stated there.

---

## 5. Collector status

| Item | Result | Label |
|------|--------|-------|
| A composition root exists (TD-01) | `src/hermes/app.py`, exposed as `python -m hermes run` | **VERIFIED HERE** |
| `run` command parses | `python3 -m hermes run --help` → the usage line with `--interval`, `--exchanges`, `--state-path`, `--bus {memory,redis}`, `--log-level` | **VERIFIED HERE** |
| `run-monitor` is not broken | `python3 -m hermes run-monitor --help` → its usage line, exit `0` | **VERIFIED HERE** |
| No subcommand still prints help and exits 1 | `python3 -m hermes; echo $?` → help, then `1` | **VERIFIED HERE** |
| One shared engine and one shared session factory reach every plugin | `pytest -k "shares_one_engine or collectors_receive_the_shared"` → `2 passed` | **VERIFIED HERE** |
| A detection reaches `EventPipeline.process_listing` through the registered callback | `pytest -k "a_detection_reaches"` → `2 passed` | **VERIFIED HERE** |
| Monitor starts **last**, so no detection precedes its subscribers | `pytest -k "monitor_starts_last"` → `1 passed` | **VERIFIED HERE** |
| Shutdown stops each plugin exactly once, and is idempotent | `pytest -k "stops_every_plugin_exactly_once or shutdown_is_idempotent"` → `2 passed` | **VERIFIED HERE** |
| Engine disposed on exception, signal, and failing plugin stop | `pytest -k "does_not_leak or startup_failure_rolls_back or body_raises or owned_engine_is_disposed"` → `4 passed` | **VERIFIED HERE** |
| Binance only; no exchange added implicitly | `DEFAULT_EXCHANGE_IDS = ("binance",)`; `pytest -k "only_the_configured_exchange"` passes | **VERIFIED HERE** |
| `state_path` reaches `ListingDetector`, `load_state` awaited on initialize (TD-19) | `pytest -k "state_path_is_passed or load_state_is_awaited"` → `2 passed` | **VERIFIED HERE** |
| `save_state` is atomic and off the event loop (TD-12) | `pytest -k "temp_file or no_temp_files or previous_state_intact or off_the_event_loop"` → `5 passed` | **VERIFIED HERE** |
| Entry point has tests at all (TD-10) | `tests/test_app_composition_root.py` → `45 passed`; `tests/test_detector_persistence.py` → `18 passed`; `tests/plugins/test_event_persistence.py` → `28 passed` | **VERIFIED HERE** |
| No test touches the network or a real database | the whole suite runs with all three probed hosts at HTTP 000 and nothing listening on 5432 or 6379 | **VERIFIED HERE** |
| Binance reachable, `fetchMarkets` parses | not run: `api.binance.com` → HTTP 000 | **BLOCKED — needs user's machine** |
| Listing-date provenance honest (TD-06 not regressed) | not run against a live response | **BLOCKED — needs user's machine** |
| **The composition root writes a row to PostgreSQL** | not run: there is no PostgreSQL here. This is the single most important unverified claim in the milestone | **BLOCKED — needs user's machine** |
| **24-hour continuous run** | not run | **BLOCKED — needs user's machine** |
| Graceful startup and shutdown of a real process | proven by unit test; **not** proven as a real OS process receiving a real SIGTERM | **BLOCKED — needs user's machine** |

---

## 6. Performance metrics

Nothing was measured. There is no database, no Redis and no exchange to measure
against, and inventing numbers would be worse than reporting none.

| Metric | Threshold enforced by `scripts/benchmark.py` | Label |
|--------|---------------------------------------------|-------|
| CPU: `cpu_count`, `loadavg_1m/5m/15m`, `process_cpu_user_s`, `process_cpu_sys_s` | informational, no threshold | **BLOCKED — needs user's machine** |
| RAM: `peak_rss_mb` | ≤ 1024 MB | **BLOCKED — needs user's machine** |
| Database latency: `db_connect_ms` / `db_select1_p95_ms` / `db_insert_p95_ms` / `db_indexed_select_p95_ms` / `db_batch_1000_ms` | ≤ 1000 / 25 / 50 / 50 / 10 000 ms | **BLOCKED — needs user's machine** |
| Collector latency: `collector_seconds` | ≤ 120 s | **BLOCKED — needs user's machine** |
| Redis latency: `redis_ping_p95_ms` / `redis_xadd_p95_ms` | ≤ 25 / 50 ms | **BLOCKED — needs user's machine** |
| Memory growth across the 24-hour window | ≤ 5.00 MB/h, peak ≤ 1024 MB | **BLOCKED — needs user's machine** |
| Event throughput: `event_throughput_per_hour` | informational, no threshold | **BLOCKED — needs user's machine** |
| Duplicate rate: `event_duplicate_rate_pct` | **exactly 0** | **BLOCKED — needs user's machine** |
| Disk: `disk_write_mb_s` / `disk_read_mb_s` | ≥ 5 / ≥ 10 MB/s | **BLOCKED — needs user's machine** |

What **is** verified here is that the measurement exists and has a threshold:
`scripts/benchmark.py` covers all nine metric groups above, and the 24-hour memory
growth, throughput and duplicate analysis is in the `performance` phase of
`scripts/reality_check.sh`, reading `run-samples.csv` produced during the run
phase. Phase 7 of `VERIFICATION_CHECKLIST.md` has one box per metric.

---

## 7. Recovery results

| Item | Result | Label |
|------|--------|-------|
| A listing that appears while the process is down is detected after restart | `tests/test_detector_persistence.py::test_a_listing_that_appears_while_down_is_detected_after_restart` passes | **VERIFIED HERE** |
| Control: without a checkpoint that same listing is **missed** | `test_without_a_checkpoint_the_same_listing_is_missed` passes — so the test above is proving the checkpoint, not an artefact | **VERIFIED HERE** |
| A second restart does not re-emit a known listing | `test_a_second_restart_does_not_re_emit_the_same_listing` passes | **VERIFIED HERE** |
| A failed state write leaves the previous state intact | `test_a_failed_write_leaves_the_previous_state_intact` passes | **VERIFIED HERE** |
| No temp files left behind | `test_save_state_leaves_no_temp_files_behind` passes | **VERIFIED HERE** |
| Shutdown checkpoints the detector state | `test_shutdown_checkpoints_the_detector_state` passes | **VERIFIED HERE** |
| **SIGKILL of a real process loses no committed row** | not run: no database | **BLOCKED — needs user's machine** |
| No prepared transaction left hanging after a kill | not run | **BLOCKED — needs user's machine** |
| **"Checkpoint recovery verified" on real hardware** | not run. Proven in simulation only | **BLOCKED — needs user's machine** |
| PostgreSQL restarted underneath a live process | not run | **BLOCKED — needs user's machine** |

TD-19 is what made "checkpoint recovery verified" *possible* to state at all:
before the fix, `load_state()` was never called anywhere in `src/`, so there was no
continuity to test. It is now verified in simulation and blocked on real hardware,
which are two different things and are labelled as such.

---

## 8. Chaos results

Nothing was executed. `scripts/chaos_test.sh` needs Docker for scenarios 1 and 2
and installed CCXT for 3 through 7; neither is available.

| Scenario | Script target | Label |
|----------|---------------|-------|
| PostgreSQL restart | `chaos_test.sh db` | **BLOCKED — needs user's machine** |
| Redis restart | `chaos_test.sh redis` | **BLOCKED — needs user's machine** |
| Binance timeout | `chaos_test.sh timeout` | **BLOCKED — needs user's machine** |
| HTTP 429 | `chaos_test.sh http429` | **BLOCKED — needs user's machine** |
| HTTP 500 | `chaos_test.sh http500` | **BLOCKED — needs user's machine** |
| DNS failure | `chaos_test.sh dns` | **BLOCKED — needs user's machine** |
| Network disconnect, in-process | `chaos_test.sh netdisconnect` | **BLOCKED — needs user's machine** |
| Network disconnect, at the network level | runbook task 10, "Manual variants" | **BLOCKED — needs user's machine** |
| Abrupt PostgreSQL SIGKILL | runbook task 10, "Manual variants" | **BLOCKED — needs user's machine** |
| Connection pool limit enforced | runbook task 10, "Manual variants" | **BLOCKED — needs user's machine** |

**VERIFIED HERE:** all seven required scenarios are *implemented* in
`scripts/chaos_test.sh` with a stated expectation and an explicit verdict per
scenario, the script exits non-zero if any fails, and each of scenarios 3 through 7
asserts three things — zero events yielded, no exception raised out of `collect()`,
and the exchange connection closed **exactly once**. That last assertion is what
catches a leaked CCXT session. Implemented is not passed; every row above is
blocked.

---

## 9. Remaining blockers

### Code blockers

**None for this milestone.** All four defects named as blocking the milestone's own
success criteria are fixed: TD-01, TD-19, TD-12, TD-08 (and TD-10, TD-17 in the
same pass).

### Verification blockers — must be executed, not fixed

These are the whole of the remaining risk. Each is a thing that *cannot be known*
from the sandbox.

1. **The composition root has never written a row to a real PostgreSQL.** Proven by
   unit tests against a stubbed SQLAlchemy only. Phase 2 and 3 of
   `VERIFICATION_CHECKLIST.md`.
2. **The 24-hour run has not happened.** No throughput, no memory-growth curve, no
   duplicate rate, no evidence of 24-hour stability. Phase 3.
3. **Docker Compose has never been run**, so the TD-08 and TD-17 fixes are reviewed
   but unexecuted, including whether the installed Compose supports
   `required: false`. Checks 1.19, 1.21, phase 2.
4. **The duplicate-prevention decision (TD-20) has never met a real database.** Its
   logic is unit-tested; its behaviour under real transactions, real timestamps and
   a real restart is unmeasured. Checks 5.1, 5.7, 5.9, 7.9.
5. **Checkpoint recovery has never survived a real SIGKILL.** Atomicity of the
   `os.replace()` write is proven by unit test, not by an interrupted real write.
   Checks 5.2 through 5.6.
6. **No chaos scenario has been executed.** Phase 6.
7. **No performance metric has been measured.** Phase 7.
8. **CI has not run for these commits**, because the branch is not pushed. Until
   `quality` passes, the suite has never run against real SQLAlchemy, pydantic or
   CCXT.

Run `scripts/reality_check.sh` and tick `VERIFICATION_CHECKLIST.md` to clear items
1 through 7. Push the branch to clear item 8.

---

## 10. Known bugs

| ID | Severity | Status | Summary |
|----|----------|--------|---------|
| TD-01 | P0 | **FIXED** | No composition root: nothing wired collectors to the database |
| TD-02 | P0 | **FIXED** (previous milestone) | Alembic created 12 of the 26 tables the ORM declares |
| TD-06 | P1 | **FIXED** (previous milestone) | `listing_date_source` always claimed `"exchange"` |
| TD-08 | P1 | **FIXED** | `docker compose up` failed on a fresh clone; no migration step |
| TD-10 | P1 | **FIXED** | `python -m hermes`, the only entry point, had no tests |
| TD-12 | P2→P1 | **FIXED** | Detector state persistence did blocking, non-atomic file I/O inside `async def` |
| TD-17 | P2 | **FIXED** | `docker-compose.yml` used the obsolete `version:` key |
| TD-19 | P1 | **FIXED** | Detector state persistence was dead code in the shipped path |

Every "FIXED" above means: the code change is in the branch and its unit tests pass
here. For TD-08 and TD-17 it additionally means **not executed** — see section 2.

### No new bugs were found in source during Phase 1

No test written for this phase revealed a defect in `src/` that had to be fixed
beyond the four already scoped. The one correction made during this phase was to a
**document**, not to source: an earlier draft of `docs/REALITY_CHECK_RUNBOOK.md`
claimed the third-party packages were importable in the sandbox. Probing the
running suite showed
`STUBBED: ['structlog', 'pydantic', 'pydantic_settings', 'sqlalchemy', 'ccxt', 'aiosqlite']`,
so the claim was false and was corrected. It is recorded here because it is exactly
the class of unverified statement this document exists to prevent.

---

## 11. Technical debt

Full register in `TECH_DEBT.md`: 20 items — 2 P0 (both fixed), 9 P1 (5 fixed, 4
deferred), 8 P2 (2 fixed, 6 deferred), plus the TD-20 decision record.

Still open, and none of it blocks Milestone 1:

| ID | Severity | Summary | Why still open |
|----|----------|---------|----------------|
| TD-03 | P1 | Dual schema: 12 original and 14 research tables overlap | Architecture change; needs its own milestone |
| TD-04 | P1 | `MarketSnapshotCollector` populates 6 of 14 context fields | Feature completion, frozen |
| TD-05 | P1 | `ListingCollector` ignores its `start_date` / `end_date` | Feature completion, frozen |
| TD-07 | P1 | BULL and BEAR regimes unreachable in `ScenarioEngine` | Research-engine logic, out of Phase 1 scope |
| TD-09 | P1 | 5 of 1162 tests are integration-marked; the pool is fully mocked | Mitigated by the CI `integration` job; still pending |
| TD-11 | P2 | Migration 002 declares server defaults the ORM does not | Cosmetic divergence, parity checker tolerates it |
| TD-13 | P2 | `pandas-ta>=0.3.14b1` never built or imported anywhere | Unused dependency; removing it needs a dependency review |
| TD-14 | P2 | `ValidationStatus` and `InvestorType` unused; raw strings used | Cleanup |
| TD-15 | P2 | `feature_vector_with_id` is a module-level patch helper | Cleanup |
| TD-16 | P2 | Weak default credentials `hermes:hermes` in three files | Development defaults; must not reach production |
| TD-18 | P2 | 6 packages stubbed in the sandbox; local green is partial | Environmental, not a code defect; mitigated by CI |

New debt introduced by Phase 1, recorded honestly:

| ID | Severity | Summary |
|----|----------|---------|
| TD-20 | — (decision record) | Duplicate `events` prevention lives in the `EventPipeline` write path, not in a unique constraint. Justified in `TECH_DEBT.md`. Its accepted limitation is that two concurrent writer processes can still race, since the probe is a read-then-write rather than an atomic upsert. Not reachable with one collector process; revisit before deploying a second replica. |

`TD-16` is worth repeating as an operational note: the Compose defaults are
`hermes:hermes`. That is fine for a local reality check and must not survive into
any deployment.

---

## 12. Verdict

Phase 1 is complete and verified to the limit of what this environment permits:
the composition root exists, is wired correctly, starts and stops cleanly, closes
its resources on exception and on signal, and is covered by 45 new tests, with the
1095-test baseline intact at 1157 passing.

Phases 2 through 7 are **not** verified. They are not partially verified and they
are not likely-fine. They have not been run. `docs/REALITY_CHECK_RUNBOOK.md`,
`scripts/reality_check.sh` and `VERIFICATION_CHECKLIST.md` exist so that running
them is mechanical and a pass or fail is never a judgement call.
