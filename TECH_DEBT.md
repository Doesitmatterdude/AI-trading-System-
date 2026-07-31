# Technical Debt Register

Produced by MILESTONE 1: REALITY CHECK on branch `milestone1-reality-check`
(branched from `feature/stage4a-llm-foundation`), updated by MILESTONE 1 PHASE 1 on
branch `milestone1-composition-root`, which fixed TD-01, TD-08, TD-10, TD-12,
TD-17 and TD-19 and added the TD-20 decision record, and updated again by
MILESTONE 1 PRODUCTION VALIDATION on branch `milestone1-production-validation`,
which added TD-21 through TD-28.

Every item below was either verified directly in the sandbox or is carried over
from the milestone briefing and confirmed against the code. Severity is
`P0` (blocks real deployment), `P1` (real defect, deployable only with a known
gap), `P2` (smell, cost of ownership).

Per the milestone's freeze, **only P0 and P1 items discovered with a concrete
reproduction were fixed.** Everything else is documented, not touched. P2 items
were deliberately not fixed.

28 items: 2 P0 (both fixed), 11 P1 (5 fixed, 6 deferred), 14 P2 (2 fixed, 12
deferred), plus 1 decision record.

MILESTONE 1 PHASE 1 (production validation) added TD-21 through TD-28 on branch
`milestone1-production-validation`. It found **no new P0**. Its two P1 items,
TD-24 and TD-27, are both unfixable in the sandbox and both are named as blockers
in `REALITY_CHECK_REPORT.md`.

Phase 1 lifted the architecture freeze for TD-01 specifically, because the
milestone's own success criteria are unverifiable without it: with no code path
from a collector to PostgreSQL, "24-hour live collection", "database verification"
and "checkpoint recovery verified" cannot be evaluated at all. TD-19, TD-12 and
TD-08 were fixed in the same pass because each of them independently blocks one of
those criteria.

| ID | Severity | Status | Summary |
|----|----------|--------|---------|
| [TD-01](#td-01) | P0 | **FIXED** | No composition root: nothing wires collectors to the database |
| [TD-02](#td-02) | P0 | **FIXED** | Alembic created 12 of the 26 tables the ORM declares |
| [TD-03](#td-03) | P1 | DEFERRED | Dual schema: 12 original and 14 research tables overlap |
| [TD-04](#td-04) | P1 | DEFERRED | `MarketSnapshotCollector` populates 6 of 14 context fields |
| [TD-05](#td-05) | P1 | DEFERRED | `ListingCollector` ignores its `start_date` / `end_date` |
| [TD-06](#td-06) | P1 | **FIXED** | `listing_date_source` always claimed "exchange" |
| [TD-07](#td-07) | P1 | DEFERRED | BULL and BEAR regimes unreachable in `ScenarioEngine` |
| [TD-08](#td-08) | P1 | **FIXED** | `docker compose up` fails on a fresh clone; no migration step |
| [TD-09](#td-09) | P1 | DEFERRED | 5 of 1100 tests are integration-marked; the pool is fully mocked |
| [TD-10](#td-10) | P1 | **FIXED** | `python -m hermes`, the only entry point, has no tests |
| [TD-19](#td-19) | P1 | **FIXED** | Detector state persistence is dead code in the shipped path |
| [TD-11](#td-11) | P2 | DEFERRED | Migration 002 declares server defaults the ORM does not |
| [TD-12](#td-12) | P2→P1 | **FIXED** | Detector state persistence does sync file I/O inside `async def` |
| [TD-13](#td-13) | P2 | DEFERRED | `pandas-ta>=0.3.14b1` never built or imported anywhere |
| [TD-14](#td-14) | P2 | DEFERRED | `ValidationStatus` and `InvestorType` unused; raw strings used instead |
| [TD-15](#td-15) | P2 | DEFERRED | `feature_vector_with_id` is a module-level patch helper |
| [TD-16](#td-16) | P2 | DEFERRED | Weak default credentials `hermes:hermes` in three files |
| [TD-17](#td-17) | P2 | **FIXED** | `docker-compose.yml` uses the obsolete `version:` key |
| [TD-18](#td-18) | P2 | DEFERRED | 6 third-party packages stubbed in the sandbox; local green is partial |
| [TD-20](#td-20) | — | **DECIDED** | Decision record: how duplicate `events` rows are prevented, and why not with a unique constraint |
| [TD-21](#td-21) | P2 | DEFERRED | `database.session.create_engine()` is dead and duplicates `get_engine()` |
| [TD-22](#td-22) | P2 | DEFERRED | Three token-bucket rate limiters; one method duplicated in-file; one formula in four modules |
| [TD-23](#td-23) | P2 | DEFERRED | `community_score` / `developer_activity` hardcoded to `0.0`, inconsistent with `scenario.py` writing `None` |
| [TD-24](#td-24) | P1 | DEFERRED | Deployment hardening: container runs as root, Redis unauthenticated, infrastructure ports published |
| [TD-25](#td-25) | P2 | DEFERRED | Speculative abstractions: 3 single-implementation ABCs, 3 unimported exports, 2 unread settings |
| [TD-26](#td-26) | P2 | DEFERRED | 9 moot open PRs, 11 orphaned merged branches, local `main` 72 commits stale |
| [TD-27](#td-27) | P1 | DEFERRED | 2,706 lines of unpushed, unreviewed Stage 4B source on a local-only branch |
| [TD-28](#td-28) | P2 | DEFERRED | Coverage declared in CI, never measurable locally, never gated |

TD-21 through TD-28 were raised by MILESTONE 1 PHASE 1 (production validation) on
branch `milestone1-production-validation`. Evidence for each is in
`REPOSITORY_HEALTH_REPORT.md`. **No P0 was found.** The two P1 items are TD-24 and
TD-27; neither is fixable in the sandbox, and the reason is recorded in each entry.

---

## TD-01

**No composition root: nothing wires collectors to the database.** — P0, **FIXED**
in `milestone1-composition-root`

**Description.** `src/hermes/__main__.py` exposes one command,
`run-monitor`, which constructs `ExchangeMonitorPlugin` and nothing else. A
repository-wide search for construction sites shows that **no code in `src/`
ever instantiates** `EventPersistencePlugin`, `ResearchEnginePlugin`,
`HistoricalCollectorPlugin`, `VolumeCollectorPlugin` or `RedisStreamsBus`, and
nothing ever calls `get_session_factory()` from a running process.
`ExchangeMonitorPlugin` registers no callbacks by default, so detections are
logged and discarded.

```
$ grep -rn 'EventPersistencePipeline(\|ResearchEnginePlugin(\|RedisStreamsBus(' src/
src/hermes/core/bus.py:125:class RedisStreamsBus(MessageBus):        <- the definition
src/hermes/plugins/research_engine/__init__.py:48:class ResearchEnginePlugin(...)  <- the definition
(no construction sites)
```

**Why it matters.** The shipped entry point cannot write a single row. Every
end-to-end claim about the platform — live collection, database growth, recovery
after restart, throughput — is unprovable against the shipped binary, because
there is no code path from a collector to PostgreSQL. This is the single largest
gap between "the tests are green" and "the platform works".

**Fix.** Add an application composition root that builds the session factory and
the message bus, constructs the plugins, wires
`EventPersistencePlugin(session_factory=..., exchange_monitor=...)` (whose
constructor already exists precisely for this), and manages ordered startup and
shutdown. Expose it as `python -m hermes run` alongside `run-monitor`.

**Resolution.** `src/hermes/app.py` is the composition root, exposed as
`python -m hermes run`. It uses only APIs that already existed; no component was
replaced, no framework was added.

What it wires, in dependency order:

1. one shared `AsyncEngine` from `get_engine()` and one shared
   `async_sessionmaker` from `get_session_factory()` — every plugin receives that
   same factory by constructor injection;
2. a `MessageBus`: `InMemoryBus`, or `RedisStreamsBus` with `--bus redis`;
3. `ExchangeMonitorPlugin`, now **with** a `state_path` (see TD-19);
4. `EventPersistencePlugin`, which owns the `EventPipeline` and registers its
   `process_listing` / `process_delisting` / `process_change` on the monitor's
   `on_listing` / `on_delisting` / `on_change` seam — the constructor argument
   `session_factory` that already existed for exactly this purpose;
5. `HistoricalCollectorPlugin` and `VolumeCollectorPlugin`, the collectors;
6. `ResearchEnginePlugin`, which owns the validation layer.

Startup order is infrastructure, then consumers, then the monitor **last**, so no
detection can fire before a subscriber exists. Shutdown is the exact reverse, is
idempotent, and runs every step even when one raises, so an exception or a signal
still stops every plugin, stops the bus and disposes the engine. `run()` installs
`SIGINT` / `SIGTERM` handlers and calls `shutdown()` from a `finally` block.

`run-monitor` is unchanged and still writes nothing; it is kept for backwards
compatibility.

**Verification.** `tests/test_app_composition_root.py`, 45 tests, including a
detection reaching `EventPipeline.process_listing` through the registered
callback, the shared engine and factory identity, monitor-starts-last ordering,
stop-exactly-once, idempotent shutdown, engine disposal on exception, and both CLI
commands' parsing. No test touches the network or a real database.

**Residual risk.** The wiring is proven by unit tests only. That it writes rows to
a real PostgreSQL over 24 hours is `BLOCKED — needs user's machine`; see
`VERIFICATION_CHECKLIST.md` phases 2 and 3.

---

## TD-02

**Alembic created 12 of the 26 tables the ORM declares.** — P0, **FIXED**

**Description.** `001_initial_schema.py` created 12 tables. `hermes/database/models.py`
declares 26. The 14 `historical_research_*` tables added in Stage 2.5 never got a
migration, so `alembic upgrade head` produced a schema in which every
research-engine write fails with `UndefinedTableError`.

Reproduced statically with the checker added by this milestone:

```
$ git stash push src/hermes/database/migrations/versions/002_research_tables.py
$ python3 scripts/check_migration_parity.py
ORM tables:       26
Migration tables: 12
FAILED: 14 ORM/migration parity problem(s):
  - table historical_research_backfill_status: declared by the ORM but never created by a migration
  ... (13 more)
```

**Why it matters.** P0 for any real deployment. `ResearchPersistence`,
`MarketSnapshotCollector`, `BackfillEngine`, `SearchEngine` and `FeatureEngineer`
all target these tables. Nothing caught it because the test suite builds its
schema with `Base.metadata.create_all`, which never consults a migration.

**Fix (applied).** `002_research_tables.py` creates all 14 tables with their
columns, 59 indexes, 5 named unique constraints and the 2 `CASCADE` foreign keys
onto `historical_research_events`, and drops them children-first on downgrade.

Guards added so it cannot regress:

- `scripts/check_migration_parity.py` — static, `ast`-only comparison of tables,
  columns, index names and named unique constraints. Runs offline. Now 26/26.
- `tests/test_migration_parity.py` — 54 tests around that check, plus revision
  chain linearity, single head, single base and a 63-byte identifier guard.
- `scripts/verify_schema.py` — the authoritative check, run by CI job
  `integration` against real PostgreSQL 16 after `alembic upgrade head`.
- a CI step that independently asserts `count(*) = 26` in
  `information_schema.tables`, and a downgrade/re-upgrade reversibility step.

---

## TD-03

**Dual schema: 12 original and 14 research tables model overlapping concepts.** — P1, DEFERRED

**Description.** The schema carries two parallel models of the same domain:

| Concept | Original table | Research table |
|---------|----------------|----------------|
| listings | `exchange_listings` | `historical_research_listings` |
| unlocks | `token_unlocks` | `historical_research_unlocks` |
| burns | `token_burns` | `historical_research_burns` |
| mainnets | `mainnet_events` | `historical_research_mainnets` |
| partnerships | `partnerships` | `historical_research_partnerships` |
| governance | `governance` | `historical_research_governance` |
| prices | `historical_prices` | `historical_research_price_snapshots` |
| volumes | `historical_volumes` | `historical_research_volume_snapshots` |
| events | `events` | `historical_research_events` |

The two families differ structurally: the originals use `Integer` primary keys
and a `token_id` foreign key to `tokens`; the research tables use `UUID` primary
keys and a denormalised `token_symbol` string with no foreign key.

**Why it matters.** Data-authority ambiguity. For a given listing there is no
rule saying which table is the source of truth, and no constraint keeping them
consistent. Two writers (`EventPipeline` and `ResearchPersistence`) can disagree
and nothing detects it. Any consumer must know which family to trust, and that
knowledge lives nowhere.

**Fix.** Choose one authority per concept. Either make the research tables the
warehouse and the originals a projection, or unify on `token_id` and drop the
denormalised `token_symbol`. Either direction needs a data-migration plan and a
documented ownership rule per table.

**Why deferred.** Consolidating the schema is a redesign, explicitly frozen.
Document only.

---

## TD-04

**`MarketSnapshotCollector` populates 6 of 14 context fields.** — P1, DEFERRED

**Description.** `historical_research_market_snapshots` declares 15 columns of
market context. `MarketSnapshotCollector.capture_snapshot()`
(`src/hermes/plugins/research_engine/market_snapshot.py:75-88`) hardcodes eight
of them to `None`:

```python
total_market_cap=None,
btc_dominance=None,
fear_greed_index=None,
funding_rates=None,
open_interest=None,
stablecoin_market_cap=None,
average_funding=None,
volatility=None,
```

Populated: `snapshot_time`, `btc_price`, `eth_price`, `total_volume`,
`btc_trend`, `eth_trend`, `altcoin_trend`.

**Why it matters.** Everything downstream that reasons about market context —
`MarketRegimeEngine`, `ScenarioEngine`, `FeatureEngineer` — sees `None` for
volatility, dominance and funding. `MarketRegimeEngine` needs `volatility` for
`HIGH_VOLATILITY` / `LOW_VOLATILITY` and `fear_greed_index` for `PANIC` /
`EUPHORIA`, so those regimes are unreachable in production for the same reason
BULL and BEAR are (TD-07). The schema looks complete; the data is not.

**Fix.** Add the missing sources: total market cap, BTC dominance and stablecoin
market cap from a market-data API; fear and greed from its index API; funding
rates and open interest from the exchanges' derivatives endpoints; volatility
computed from the OHLCV the collector already fetches. Volatility is the cheapest
and unblocks two regimes.

**Why deferred.** Needs new external data sources, i.e. new collectors. Frozen.

---

## TD-05

**`ListingCollector` ignores its `start_date` / `end_date`.** — P1, DEFERRED

**Description.** `ListingCollector.collect(exchange, start_date, end_date)`
accepts a date range and never reads either argument (`ruff --select ARG002`
flags both). It calls `fetch_markets()`, which returns the exchange's **current**
state, and yields an event per market regardless of the requested window. Where
the exchange supplies no listing date the collector stamps `datetime.now(UTC)`.

Pinned by tests so the gap stays visible:
`tests/plugins/test_listing_collector.py::TestDocumentedDateRangeLimitation`
asserts that a 2020 listing is returned for a 2024 request.

**Why it matters.** `BackfillEngine` requests bounded windows and silently gets
unbounded current state, so "backfill 2020 H1" and "backfill 2024 H1" return the
same rows with different `now()` timestamps. Any date-based analysis built on
backfilled listings is unsound. The module docstring already admits the date
problem; the ignored range is the operational consequence.

**Fix.** Two parts, in order. First make the limitation explicit rather than
silent: either raise on a range the collector cannot honour, or return only
events whose date provenance is `"exchange"` and whose date falls inside the
window (now possible thanks to TD-06). Second, add a real historical source —
exchange announcement pages or a third-party listings API — and filter on it.

**Why deferred.** Part two needs a new data source. Part one changes the
collector's contract and would empty `BackfillEngine`'s output for most
exchanges, which is a behavioural decision beyond a reality check.

---

## TD-06

**`listing_date_source` always claimed "exchange".** — P1, **FIXED**

**Description.** `ListingCollector.collect()` recorded date provenance as:

```python
"listing_date_source": (
    "exchange" if listing_date != datetime.now(UTC) else "fallback_now"
),
```

The right-hand `datetime.now(UTC)` is evaluated microseconds after the fallback's
own `now()`, so the two are never equal and the expression always yielded
`"exchange"`. Reproduced before the fix: a market with no date in `created`,
`info.listTime` or `info.created_at` was labelled `"exchange"`.

**Why it matters.** The module docstring names the CCXT listing-date limitation
and offers this flag as the mitigation. The flag lied, so a `now()` placeholder
was indistinguishable from a genuine historical date. Any consumer filtering on
provenance to get trustworthy dates got the whole set, including the placeholders.

**Fix (applied).** `_extract_listing_date` now returns
`tuple[datetime, str]`, so the provenance comes from the code path actually taken
instead of being inferred from the value. The collector had zero tests, which is
how this survived; 24 tests were added, three of which fail against the old code.

---

## TD-07

**BULL and BEAR regimes unreachable in `ScenarioEngine`.** — P1, DEFERRED

**Description.** `MarketRegimeEngine.classify()` derives BULL and BEAR from a
7-day BTC change computed from its `btc_price_7d_ago` argument.
`ScenarioEngine._filter_historical_events` calls
`self._regime_engine.classify(market_context=event.market_context)` and never
passes it, so `btc_7d_change` is always `None` and priorities 3 and 4 (RECOVERY,
BULL, BEAR) can never fire. A scenario with `market_regime=BULL` matches zero
events and silently returns an empty result.

Already documented in `docs/adr/ADR-015-scenario-engine.md` ("Known Limitation:
BULL and BEAR Regimes Are Unreachable") and pinned by
`tests/plugins/test_scenario_engine.py::TestFilters::test_bull_regime_is_unreachable_with_real_engine`.

**Why it matters.** "What if this unlock lands in a bear market?" is the headline
use case in ADR-015 itself, and it cannot be answered. The failure is silent — an
empty result reads as "no historical precedent" rather than "this filter cannot
match".

**Fix.** Carry 7-day-prior BTC price with each event, either as a field on
`HistoricalReplayEvent` or as a per-scenario market-history argument, and pass it
to `classify()`. Until then, make the impossible filter raise instead of
returning empty.

**Why deferred.** Changes the `HistoricalReplayEvent` contract or the
`run_scenario` signature. Architecture; frozen.

---

## TD-08

**`docker compose up` fails on a fresh clone; no migration step.** — P1, **FIXED**
in `milestone1-composition-root`

**Description.** Two separate problems in `docker-compose.yml`:

1. The `app` service declares `env_file: - .env`. `.env` is gitignored and is not
   in the repository, so on a fresh clone `docker compose up` fails before
   starting anything. Nothing in the compose file or the README warns of this.
2. No service and no entrypoint runs `alembic upgrade head`. `app` goes straight
   to `python -m hermes`, so the database it connects to has no tables unless a
   human remembered to migrate.

**Why it matters.** The documented way to bring the stack up does not work from a
clean checkout, and if it did, it would run against an empty schema. First-run
experience is broken.

**Fix.** Either make the env file optional (`env_file: [{path: .env, required:
false}]`, Compose 2.24+) and rely on the defaults already in `Settings`, or ship a
`.env` generation step. Add a one-shot `migrate` service that runs
`alembic upgrade head` with `app` depending on its successful completion.

**Resolution.** Both halves fixed in `docker-compose.yml`:

1. `app` and `migrate` declare `env_file: [{path: .env, required: false}]`, so a
   fresh clone comes up on the defaults already in `Settings`. `cp .env.example
   .env` is now optional rather than mandatory. This needs Compose **2.24 or
   newer**, which the file documents in a header comment.
2. A one-shot `migrate` service runs `alembic upgrade head` against the `postgres`
   service, and `app` declares
   `depends_on: {migrate: {condition: service_completed_successfully}}`, so the
   application can never start against an empty or stale schema. `alembic upgrade
   head` is idempotent, so this is safe on every boot.

`app` also now runs the composition root, `command: ["run", "--exchanges",
"binance"]`, and mounts a named volume at `/app/var` so detector checkpoints
outlive the container — otherwise the TD-19 fix would be defeated by container
recreation.

**Verification status.** `BLOCKED — needs user's machine`. Docker Hub is
unreachable from the sandbox, so `postgres:16-alpine` and `redis:7-alpine` cannot
be pulled and `docker compose config` cannot be run. The change is structural and
reviewed but **not executed**. Checks 1.19, 1.21 and 2.1 through 2.17 in
`VERIFICATION_CHECKLIST.md` are the commands that confirm it.

---

## TD-09

**5 of 1100 tests are integration-marked; the pool is fully mocked.** — P1, DEFERRED

**Description.** The suite has 1100 tests. Exactly five carry
`@pytest.mark.integration`, all in one class in `tests/test_core.py`, and they
exercise the ORM declarative layer against in-memory SQLite. Meanwhile
`tests/test_database_session.py` — the only test of `get_engine`,
`get_session_factory` and `dispose_engine` — patches `create_async_engine`
itself:

```python
@patch("hermes.database.session.create_async_engine")
def test_get_engine_creates_singleton(self, mock_settings, mock_create):
```

So it asserts that a singleton wrapper caches a `MagicMock`. `pool_size`,
`max_overflow`, real connection checkout, transaction boundaries and
`dispose_engine()` closing real sockets are unverified against any engine, real
or SQLite.

**Why it matters.** The green suite proves the deterministic research algorithms
and nothing about infrastructure. Connection-pool exhaustion, session leaks and
transaction-scope bugs are precisely the failures that only appear against a real
server, and no test could catch them.

**Fix.** Point the existing `async_engine` fixture at PostgreSQL when
`HERMES_DATABASE_URL` names one, and add `integration`-marked tests for pool
sizing, overflow behaviour under concurrency, commit/rollback boundaries and
`dispose_engine()`.

**Partial mitigation applied.** `scripts/verify_schema.py`, run by CI job
`integration`, exercises the real pool and the async session lifecycle against
real PostgreSQL: pool sizing from settings, `pool_size` concurrent session
checkouts, commit and rollback. That covers the behaviour but as a script, not as
tests. Converting it into `integration`-marked tests is the real fix.

---

## TD-10

**`python -m hermes`, the only entry point, has no tests.** — P1, **FIXED** in
`milestone1-composition-root`

**Description.** `src/hermes/__main__.py` is never named by any file under
`tests/`. Its argument parsing, signal handling (`SIGINT` / `SIGTERM` via
`loop.add_signal_handler`) and shutdown sequence are entirely unverified.

**Why it matters.** This is the only way a user starts the software, and graceful
shutdown is what the recovery test in the runbook (task 9) depends on. A
regression here breaks everything while the suite stays green.

**Fix.** Add tests for the parser (`run-monitor` defaults, `--interval`,
`--exchanges`, `--log-level`, no-command exit code 1) and an async test that
`run_monitor` starts the plugin, responds to the shutdown event and calls
`stop()` exactly once.

**Resolution.** `tests/test_app_composition_root.py` covers the entry point:
`build_parser()` for both subcommands (`run` and `run-monitor` defaults and
overrides, `--interval`, `--exchanges`, `--state-path` including the empty-string
"memory-only" form, `--bus` with an unknown value rejected, `--log-level` with an
unknown value rejected), the no-command exit code `1`, and that `main()` dispatches
`run` to the composition root and `run-monitor` to the legacy path. Shutdown is
covered on the `HermesApplication` side: `run()` stops when its event is set, stops
when the body raises, removes its own signal handlers, stops each plugin exactly
once, and disposes the engine in every case.

---

## TD-19

**Detector state persistence is dead code in the shipped path.** — P1, **FIXED**
in `milestone1-composition-root`

**Description.** `ListingDetector.__init__(state_path: Path | None = None)` writes
and reads its snapshot state only when `state_path` is set. Both `save_state` and
`load_state` return immediately when it is `None`:

```python
target_path = path or self._state_path
if target_path is None:
    return
```

`ExchangeMonitorPlugin` constructs `ListingDetector()` with no argument
(`src/hermes/plugins/exchange_monitor/__init__.py:105`), and `CollectionScheduler`
does the same (`scheduler.py:84`). `load_state` is never called anywhere in
`src/`. So in every shipped configuration the state is memory-only and the
persistence code never executes.

**Why it matters.** Two consequences, both operational:

1. **Every restart re-detects every market as new.** With no prior snapshot, the
   first detection cycle after a restart reports the entire market list as fresh
   listings. `exchange_listings` is protected by `uq_exchange_listing`, but
   `events` has **no** unique constraint, so each restart inserts one duplicate
   `Event` row per market. Restart a few times and the event table is mostly
   noise. The "semantic duplicates" section of
   `scripts/verify_data_integrity.sql` exists to quantify exactly this.
2. **The restart-recovery behaviour the code was written for cannot happen.** Task
   9 of the reality check tests continuity across a kill; there is no continuity
   to test.

It also means TD-12 (blocking, non-atomic file I/O in `save_state`) is currently
unreachable in production. Fixing TD-19 without fixing TD-12 would activate that
bug, so they must be fixed together.

**Fix.** Give `ExchangeMonitorPlugin` a `state_path` argument, default it to a
sensible location, pass it to `ListingDetector`, and `await
detector.load_state()` during `initialize()`. Fix TD-12 at the same time so the
newly live write path is atomic and non-blocking. Separately, add a unique
constraint or an idempotent upsert to the `events` write path so a lost snapshot
cannot produce duplicate rows.

**Resolution.** `ExchangeMonitorPlugin` takes a `state_path` argument, defaulting
to the module constant `DEFAULT_STATE_PATH`
(`var/hermes/exchange_monitor_state.json`), passes it to `ListingDetector`, and
**awaits `detector.load_state()` during `initialize()`**. `save_state()` is called
on shutdown, so the snapshot survives a restart and the first cycle after a restart
no longer reports every market as new. The composition root threads the path
through `AppConfig.state_path`, and `python -m hermes run --state-path ''` keeps
the old memory-only behaviour when that is wanted. The Compose `app` service mounts
a named volume at `/app/var` so the file outlives the container.

TD-12 was fixed in the same commit, as this entry required, so the newly live
write path is atomic and off the event loop.

The duplicate-`Event` consequence is addressed separately, and deliberately
without a schema change; see [TD-20](#td-20) for the decision and its
justification.

**Verification.** `tests/test_detector_persistence.py` (18 tests) and the
`state_path` / `load_state` cases in `tests/test_app_composition_root.py`,
including a simulated restart in which a listing that appeared while the process
was down is detected afterwards, a control proving the same listing is **missed**
without a checkpoint, and a second restart that does **not** re-emit it.

---

## TD-11

**Migration 002 declares server defaults the ORM does not.** — P2, DEFERRED

**Description.** `002_research_tables.py` gives UUID primary keys
`server_default=gen_random_uuid()` and gives `validation_status`, `status`,
`version`, `total_records`, `processed_records` and `resumed_count` server
defaults matching their ORM Python-side defaults. The ORM declares only
`default=`, which SQLAlchemy applies in Python. The divergence is intentional and
documented in the migration docstring: without it, any writer that is not
SQLAlchemy (psql, raw asyncpg, `COPY`) must generate UUIDs by hand.

**Why it matters.** `alembic revision --autogenerate` will propose dropping these
server defaults on the next model change, and someone will accept the diff.

**Fix.** Declare the same `server_default` on the ORM columns so both sides agree.
Doing so needs care: `server_default=text("gen_random_uuid()")` is PostgreSQL-only
and would be emitted by `Base.metadata.create_all` against the SQLite used by the
`integration`-marked tests, where `DEFAULT gen_random_uuid()` is not valid. A
dialect-conditional default is the correct answer.

**Why not fixed.** P2, and the safe version needs a dialect guard in `models.py`,
which is the frozen schema module.

---

## TD-12

**Detector state persistence does sync file I/O inside `async def`.** — P2,
promoted to P1 by the TD-19 fix, **FIXED** in `milestone1-composition-root`

**Description.** `src/hermes/plugins/exchange_monitor/detector.py`:

```python
async def save_state(self, path: Path | None = None) -> None:
    ...
    target_path.write_text(json.dumps(state, indent=2))   # line 86, blocking

async def load_state(self, path: Path | None = None) -> None:
    ...
    raw = json.loads(target_path.read_text())             # line 107, blocking
```

**Why it matters.** Blocks the event loop for the duration of the write. The
state file holds every known market for every monitored exchange, so it is large
enough to matter, and `save_state` runs on the detection cycle alongside the
collectors' network I/O. Also not atomic: an interrupted write leaves a truncated
JSON file that `load_state` cannot parse, which is exactly the restart-recovery
path task 9 in the runbook tests.

**Currently unreachable.** `ExchangeMonitorPlugin` never passes a `state_path`, so
both methods return before touching the disk (TD-19). This is P2 rather than P1
only because of that. Activating state persistence without fixing this promotes it
to P1 immediately, so TD-19 and TD-12 must be fixed together.

**Resolution.** Fixed together with TD-19, in the same commit, exactly as this
entry required — fixing TD-19 alone would have promoted this to a live P1.

`save_state()` now serialises and writes inside a single `asyncio.to_thread` call,
into a temporary file created in the **same directory** as the target, then
`os.replace()`s it over the target. `os.replace()` is atomic within a filesystem,
so a reader sees either the complete old file or the complete new one, never a
truncation. Missing parent directories are created. If the write fails, the
temporary file is removed and the previous state file is left intact.
`load_state()` reads and parses inside `asyncio.to_thread` too, so neither
direction blocks the event loop.

**Verification.** `tests/test_detector_persistence.py`: `save_state` replaces
through a temp file, leaves no temp files behind, leaves the previous state intact
when the write fails, creates missing parent directories, and both serialisation
and I/O run off the event loop — the last asserted by patching `asyncio.to_thread`
rather than by timing, so it cannot pass by accident.

---

## TD-13

**`pandas-ta>=0.3.14b1` never built or imported anywhere.** — P2, DEFERRED

**Description.** `pandas-ta` is a hard runtime dependency in `pyproject.toml` but
no module under `src/` imports it. The pinned floor is a beta with a history of
build failures on modern toolchains (it imports `numpy.NaN`, removed in NumPy 2).
It has never been installed here: PyPI is unreachable in this sandbox.

**Why it matters.** An unused dependency that can fail to build blocks every
`pip install` of the project, including CI, for no benefit.

**Fix.** Remove it, or move it to an optional extra, until something imports it.
CI job `quality` runs `pip install -e '.[dev]'` and will be the first place this
is exercised for real.

---

## TD-14

**`ValidationStatus` and `InvestorType` unused; raw strings used instead.** — P2, DEFERRED

**Description.** Both `StrEnum`s in
`src/hermes/plugins/research_engine/models.py` (lines 42 and 61) are referenced
nowhere in `src/`, `tests/` or `docs/`. The values they define are the allowed
contents of the `validation_status` column on all 14 research tables and of
`historical_research_unlocks.investor_type`, but the code writes bare strings
(`default="pending"` in `ResearchBaseMixin`).

**Why it matters.** The canonical vocabulary is declared in one place and ignored
everywhere, so a typo in a status string is undetectable.

**Fix.** Use them at the write sites, or drop them.

**Why not deleted.** They are the only declaration of those domain constraints;
deleting them removes information rather than dead weight. Under the milestone's
"if removal would change architecture, do not remove it" bar, this is documented
rather than cut.

---

## TD-15

**`feature_vector_with_id` is a module-level patch helper.** — P2, DEFERRED

**Description.** `src/hermes/plugins/research_engine/__init__.py` defines
`feature_vector_with_id(features, event_id)` at module level, *below* the class
that calls it, doing nothing but `dataclasses.replace`. The briefing recorded it
as non-PEP8 `FeatureVector_with_id`; it has since been renamed, so only the
structural smell remains.

**Why it matters.** A free function in the package's `__init__.py` that patches
one field of a dataclass belongs on `FeatureEngineer` or on `FeatureVector`
itself. Defined after its use site, it is easy to miss.

**Fix.** Make it `FeatureEngineer.with_event_id()` or a `FeatureVector`
method and delete the module-level function.

---

## TD-16

**Weak default credentials `hermes:hermes` in three files.** — P2, DEFERRED

**Description.** The full-history secret sweep (82 commits, 400 blobs) found **no
real credentials**. It did find the same development placeholder in three places:

- `src/hermes/core/config.py:24` — `Settings.database_url` default
- `alembic.ini:34` — `sqlalchemy.url`
- `.env.example:5` — documented example

**Why it matters.** Not a leak, but the default is usable. If a deployment ever
forgets `HERMES_DATABASE_URL`, the process silently tries `hermes:hermes` on
`localhost` instead of failing, and the same string in `alembic.ini` means a
mistyped environment variable can migrate the wrong database.

**Fix.** Leave `.env.example` as the documented example. Consider making
`Settings.database_url` required with no default so a missing configuration fails
loudly, and remove the credential from `alembic.ini` given `env.py` overrides it
from settings anyway.

---

## TD-17

**`docker-compose.yml` uses the obsolete `version:` key.** — P2, **FIXED** in
`milestone1-composition-root`

**Description.** The file opens with `version: "3.9"`. Compose v2 ignores it and
warns on every invocation.

**Why it matters.** Cosmetic, but it is the first output a new user sees, next to
the real failure in TD-08.

**Resolution.** The line is gone, fixed opportunistically while TD-08 was being
fixed in the same file. `grep -c '^version:' docker-compose.yml` returns `0`,
verified in the sandbox.

---

## TD-18

**6 third-party packages stubbed in the sandbox; local green is partial.** — P2, DEFERRED

**Description.** With no PyPI access, `tests/stubs.py` substitutes `structlog`,
`pydantic`, `pydantic_settings`, `sqlalchemy`, `ccxt` and `aiosqlite`. The suite's
own header says so:

```
WARNING: stubbed third-party package: sqlalchemy
WARNING: RUN IS PARTIALLY STUBBED - not a full verification.
```

This is well engineered and honestly reported, per ADR-016: stubs are installed
only when `importlib.util.find_spec` proves the real package is absent, Hermes's
own modules are never stubbed, and `integration`-marked tests skip rather than
pass against fakes.

**Why it matters.** It is not a defect, it is a limit on what a green local run
means: 1095 of 1100 tests prove deterministic Python logic, and no test in the
sandbox proves anything about SQLAlchemy, pydantic validation or CCXT.

**Fix.** None needed in the sandbox. The mitigation is CI: both jobs run
`pip install -e '.[dev]'`, and job `integration` now fails outright if any of the
nine required packages is missing, so the real-dependency path can never
silently degrade to stubs.

---

## TD-20

**Decision record: duplicate `events` rows are prevented in the `EventPipeline`
write path, not by a unique constraint.** — **DECIDED** in
`milestone1-composition-root`

**The requirement.** Phase 5 of the reality check requires **no duplicate
events**. The `events` table has no unique constraint, so before this decision a
lost or absent detector snapshot inserted one duplicate `Event` row per market on
every restart. `exchange_listings` was already protected by `uq_exchange_listing`;
`events` was not.

**The two options considered.**

- **(a) Schema.** Migration `003` adding a unique constraint on `events`, plus
  `ON CONFLICT DO NOTHING` on the insert.
- **(b) Application.** Idempotency in the `EventPipeline` write path, with no
  schema change.

**Decision: (b).**

**Justification.**

1. **A unique constraint cannot express this identity.** An event's natural
   identity is `(event_type, source, title, description)`, all derived
   deterministically from the detected event. Its `event_date` is the wall-clock
   moment of **detection**, so it differs on every re-detection of the same
   real-world event. A unique constraint must therefore either
   *include* `event_date`, in which case it never matches a duplicate and is
   decoration, or *exclude* it, in which case it permanently forbids legitimate
   recurrence — delist, relist, delist again — and turns a correct second event
   into a hard `IntegrityError`. Neither is correct. "Duplicate" here is
   inherently **time-windowed**, and a unique constraint cannot be.
2. **Option (a) could not be verified offline, and would have shipped unproven.**
   There is no PostgreSQL in the development sandbox, so a migration `003` would
   have been exercised only by the static parity checker and CI. Shipping a schema
   change to solve a problem whose correct form the schema cannot express, while
   unable to run it, is the worse of the two risks.
3. **Option (b) is testable here, and is tested.** The probe is ordinary
   application logic and is covered by unit tests, including across a simulated
   restart.
4. **It keeps migration parity at full strength.** `scripts/check_migration_parity.py`
   and `tests/test_migration_parity.py` stay green at full parity — 26 ORM tables,
   26 migration tables — because the ORM and the migrations were not changed at
   all. Verified in the sandbox.

**Implementation.** `EventPipeline._is_duplicate_event()` runs before each insert
in `process_listing`, `process_delisting` and `process_change`. It selects any
existing `Event` matching `(event_type, source, title, description)` whose
`event_date` falls within `dedup_window_seconds` before the incoming event's
`event_date`, and skips the write if one exists. The window defaults to
`DEFAULT_DEDUP_WINDOW_SECONDS = 86_400` (24 hours), is injectable per pipeline, is
threaded through `AppConfig.dedup_window_seconds`, and setting it to `0` disables
the probe.

**Verification.** `tests/plugins/test_event_persistence.py`: an identical listing,
delisting and change are each written once; the probe is what suppresses it, not
an incidental constraint; the probe is skipped when the window is `0`; the probe
returns true only when a row genuinely matches; the default window is 24 hours;
and the plugin passes the window through to the pipeline. Plus
`tests/test_detector_persistence.py`, which shows a second restart does not re-emit
a known listing.

**Accepted limitations, stated honestly.**

1. **Two concurrent writers can still race.** The probe is a read followed by a
   write, not an atomic upsert, so two processes inserting the same event in the
   same instant can both see nothing and both insert. Hermes runs one collector
   process, so this is not currently reachable — but it becomes reachable the
   moment a second replica is deployed. If that is ever wanted, revisit with a
   partial unique index over a *derived* identity column plus `ON CONFLICT DO
   NOTHING`, which is option (a) done correctly, rather than the naive constraint
   rejected above.
2. **It costs one indexed `SELECT` per event.** Negligible at the observed event
   rate, and `benchmark.py` measures `db_indexed_select_p95_ms` against a 50 ms
   threshold so a regression is caught.
3. **A re-detection outside the 24-hour window is written again**, by design: at
   that point it is a legitimately recurring event, not a duplicate.

**How to falsify this claim on real hardware.** Checks 5.1, 5.7, 5.9 and 7.9 in
`VERIFICATION_CHECKLIST.md`. 5.9 deliberately deletes the checkpoint to force
re-detection of every market and requires the `events` count to stay unchanged.

---

## TD-21

**`database.session.create_engine()` is dead and duplicates `get_engine()`.** — P2,
DEFERRED

**Description.** `src/hermes/database/session.py:98` defines
`create_engine(database_url=None)`. Nothing calls it:

```
$ grep -rn '\bcreate_engine\b' src tests scripts
src/hermes/database/session.py:98:def create_engine(database_url: str | None = None) -> AsyncEngine:
```

One hit — its own definition. Its body is also a copy of the engine construction
inside `get_engine()`, minus the module-level singleton cache, which its docstring
states plainly: "creates a NEW engine instance (not the singleton)".

**Why it matters.** TD-01 established the invariant that the application owns
**exactly one** engine and one session factory, wired by the composition root and
disposed once. A public, non-singleton engine factory sitting in the same module is
the precise shape of the bug TD-01 fixed: the next caller who reaches for the
obvious-looking `create_engine` gets a second connection pool that nothing disposes.
`create_session_factory()` next to it *is* used and is fine — only
`create_engine` is dead.

**Why it was not fixed.** It causes no defect today, because nothing calls it, so
it does not meet the P0/P1 bar under the production-validation freeze. Deleting a
public name is an API change rather than a bug fix.

**Fix.** Delete `create_engine` in the next unfrozen change. Callers who genuinely
need a second engine should take one from the composition root, not construct one.
`tests/test_app_composition_root.py` already asserts the one-engine invariant
(checklist 1.12), so the deletion is covered.

---

## TD-22

**Three token-bucket rate limiters, one method duplicated in-file, one formula in
four modules.** — P2, DEFERRED

**Description.** A structural AST hash over all 518 non-trivial definitions in
`src/` found four groups of identical bodies, three of them real duplication.

1. **Three rate limiters.** `RateLimiter.acquire`
   (`plugins/exchange_monitor/scheduler.py:38`) and `VolumeRateLimiter.acquire`
   (`plugins/volume_collector/scheduler.py:41`) have byte-identical normalised
   bodies. `CollectionRateLimiter.acquire`
   (`plugins/historical_collector/scheduler.py:53`) is a near-identical third
   variant. The `__init__` of all three schedulers is identical.
2. **One method duplicated inside one file.** `_events_to_outcome_data` appears
   twice in `plugins/research_engine/notebook.py`, at lines 168 and 482, on
   `ExchangeComparisonExperiment` and `ThresholdFilterExperiment` — two subclasses
   of the same ABC, `ResearchExperiment`, which is where it belongs.
3. **One formula in four modules.** The same sample-size confidence computation
   appears as `_compute_sample_size_factor` (`confidence.py:217`),
   `_compute_sample_size_confidence` (`correlation.py:626`),
   `_compute_data_quality_from_sample` (`explainability.py:760`) and
   `_compute_sample_size_confidence` (`impact.py:250`).

**Why it matters.** Each is a place where a fix must be applied N times and can
silently be applied fewer. A rate-limit correction that reaches only one of three
collectors would get a real exchange ban on the other two. Four copies of a
statistical formula can diverge without any test noticing, because each has its own
tests asserting its own copy.

**Why it was not fixed.** Consolidating the rate limiters means moving shared code
across three plugin packages, and hoisting `_events_to_outcome_data` changes an
ABC. Both are architecture changes, which this milestone's freeze forbids. No
behavioural defect is present today: the copies are currently identical.

**Fix.** One `hermes.core.ratelimit.TokenBucket` used by all three schedulers; hoist
`_events_to_outcome_data` to `ResearchExperiment`; one shared
`sample_size_confidence()` helper. Do it in one change, with the existing tests of
each copy repointed at the shared implementation, not deleted.

---

## TD-23

**`community_score` and `developer_activity` are hardcoded to `0.0`, inconsistent
with `scenario.py` writing `None`.** — P2, DEFERRED

**Description.** `plugins/research_engine/features.py:124-126`:

```python
# Placeholders for future integration
community_score = Decimal("0.0")
developer_activity = Decimal("0.0")
```

Both are declared features of `FeatureVector` and are persisted to
`historical_research_event_features.community_score` and `.developer_activity`
(`database/models.py:735-736`; migration `002_research_tables.py:568-569`). Neither
is ever computed. The module docstring is honest — "community_score: placeholder
0.0".

**Why it matters.** The problem is not that the placeholders exist, it is that they
are **inconsistent and lossy**. Both columns are nullable, and
`plugins/research_engine/scenario.py:596-597` passes `None` for exactly these two
fields. So the same two columns receive `NULL` from the scenario path and `0.0`
from the feature-extraction path. A consumer reading the table cannot tell
"measured, and it was zero" from "never measured" in the rows the extractor wrote.
This is the same class of defect as TD-06, where `listing_date_source` claimed
`exchange` for a value that was really a fallback: a placeholder that does not
announce itself.

**Why it was not fixed.** Writing `None` is the honest fix, but it changes
persisted behaviour and requires changing two existing assertions
(`tests/plugins/test_research_features.py:279-280`). The milestone forbids feature
work and forbids loosening or rewriting tests to get green. Nothing consumes these
two columns for a decision yet — the Stage 4B consumer is unmerged, TD-27 — so the
blast radius today is zero and the severity is P2.

**Fix.** Return `None` for both from `FeatureExtractor`, matching `scenario.py`, and
update the two assertions to `is None` in the same commit. Then either compute them
or drop them from `FeatureVector`.

---

## TD-24

**Deployment hardening: the container runs as root, Redis is unauthenticated, and
both infrastructure ports are published to the host.** — P1, DEFERRED

**Description.** Observed by reading `docker/Dockerfile` and `docker-compose.yml`,
and confirmed by grep:

```
$ grep -q '^USER ' docker/Dockerfile && echo present || echo "NO USER directive"
NO USER directive
$ grep -q 'requirepass' docker-compose.yml && echo present || echo "no requirepass"
no requirepass
$ grep -nE '"(5432|6379|8000):' docker-compose.yml
19:      - "5432:5432"
33:      - "6379:6379"
89:      - "8000:8000"
```

1. `docker/Dockerfile` has no `USER` directive, so `python -m hermes` runs as
   **root** inside the container.
2. `build-essential` and `libpq-dev` stay in the final image; there is no
   multi-stage build, so a compiler toolchain ships to production.
3. Redis has no `requirepass`, and `6379` is published to the host.
4. PostgreSQL `5432` is published to the host with the default `hermes:hermes`
   credentials (TD-16).
5. `app` bind-mounts `./src:/app/src`, so the container executes host source
   rather than the copy installed in the image.

**Why it matters.** Items 1–4 are each a standard production hardening failure. In
combination, a container escape starts as root, and both datastores are reachable
from the host network with weak or absent authentication. Item 5 means the artefact
that was built is not the code that runs.

**Why it was not fixed.** This is the one finding where the sandbox actively
prevents a safe fix. Measured here: `registry-1.docker.io` returns HTTP 000, and
`docker` is a Podman 5.2.3 shim whose compose provider is absent
(`docker compose version` → `exec: "docker-compose": executable file not found`).
No image can be built, run or inspected. Adding a non-root `USER` changes the
ownership requirements of the `hermes_state` named volume mounted at `/app/var`,
which is where detector checkpoints are written; Docker initialises a fresh named
volume from the image path's ownership, so an untested change here can silently
produce a container that cannot persist state — converting a hardening gap into a
P0 data-loss bug. Shipping that unverified is worse than documenting it.

**Fix, to be applied and then verified on the user's machine.** In
`docker/Dockerfile`, after `pip install -e .`:

```dockerfile
RUN useradd --create-home --uid 10001 hermes \
 && mkdir -p /app/var/hermes \
 && chown -R hermes:hermes /app
USER hermes
```

and use a multi-stage build so `build-essential` and `libpq-dev` stay in the
builder. In `docker-compose.yml`: set `command: ["redis-server", "--requirepass",
"${REDIS_PASSWORD:?set REDIS_PASSWORD}"]` on `redis` and thread the password into
`HERMES_REDIS_URL`; bind the published ports to loopback
(`127.0.0.1:5432:5432`) or drop them entirely once nothing on the host needs them;
and move the `./src:/app/src` mount into a compose override used only for
development. Verify with checklist items 2.16 and 2.17 (`docker compose up -d app`
must reach `hermes started`, and `docker compose stop app` must reach
`hermes stopped`) plus 3.10 and 5.5, which prove the checkpoint file is still
written and still valid JSON **as the non-root user**.

---

## TD-25

**Speculative abstractions: three single-implementation ABCs, three unimported
exports, two unread settings, one over-broad `except`.** — P2, DEFERRED

**Description.** Four separate low-severity findings, grouped because the fix for
each is "use it or lose it" and none is a defect.

1. **Three ABCs have exactly one implementation and no second use:**
   `BaseCollector` → `ListingCollector` only
   (`plugins/research_engine/collectors/base.py:18`), `LLMCache` →
   `InMemoryLLMCache` only (`llm/cache.py:56`), `StorageBackend` →
   `InMemoryBackend` only (`plugins/research_engine/audit.py:88`). By contrast
   `HermesPlugin` (5), `LLMProvider` (3), `MessageBus` (2) and
   `ResearchExperiment` (4) are earned.
2. **Three `__all__` entries have no importer anywhere** — `BudgetStatus` and
   `SpendRecord` (`llm/__init__.py`), `VolumeRateLimiter`
   (`plugins/volume_collector/__init__.py`). All three are used inside their own
   module; they are public re-exports with no external consumer yet.
3. **Two settings are declared and never read.** `telegram_bot_token` and
   `telegram_chat_id` (`core/config.py:33-34`) have exactly one grep hit each,
   their own declaration, yet `.env.example` advertises both. The Telegram
   notification layer is Stage 5 and is not built.
4. **One over-broad `except`.** `core/bus.py:229-232` catches bare `Exception`
   around `xgroup_create` with the comment "Group already exists - this is
   expected", which also swallows a genuine connection error.

**Why it matters.** Little, individually. An ABC with one implementation costs a
reader an indirection for a substitution that has not happened. Item 3 is mildly
misleading: `.env.example` documents two variables that do nothing. Item 4 is not
currently reachable as a defect, because the subsequent `xadd` still raises, so
`publish()` cannot silently succeed while Redis is down — which is exactly what
checklist item 6.2 requires.

**Why it was not fixed.** Collapsing an ABC is an architecture change. Removing a
public export or a documented setting is an API change. Both are frozen, and none
of the four is a bug.

**Fix.** When the second implementation of `LLMCache` (Redis) or `StorageBackend`
(PostgreSQL) lands, items 1 resolves itself; if Stage 5 is cut, delete the two
Telegram settings and their `.env.example` lines. Narrow `bus.py`'s except to the
`redis.exceptions.ResponseError` that `BUSYGROUP` actually raises, and let a
connection error propagate.

---

## TD-26

**Nine moot open pull requests, eleven orphaned merged branches, local `main` 72
commits stale.** — P2, DEFERRED

**Description.** Verified against remote `main` at `4aff63a`:

```
$ for b in $(git for-each-ref --format='%(refname:short)' refs/heads/); do
    git merge-base --is-ancestor "$b" 4aff63a && echo "MERGED $b" || echo "AHEAD $b"
  done
```

- **11 branches are fully merged** into `main` and serve no purpose: the ten
  `feature/*` branches from `p0-p1-infrastructure-fixes` through
  `stage4a-llm-foundation`, plus `milestone1-reality-check` (which sits exactly on
  `4aff63a`).
- **Local `main` is at `3cecb97`, 72 commits behind** remote `main`
  (`git rev-list --count 3cecb97..4aff63a` → `72`). Anyone diffing against local
  `main` gets a 72-commit-wide false diff.
- **PRs #1 through #9 are open but moot** — their content is already in `4aff63a`.
  Not directly observable from the sandbox (`git branch -r` is empty here); carried
  from the milestone briefing and consistent with the 10 merged `feature/*`
  branches above.

**Why it matters.** Nine unmergeable PRs bury the one PR that matters (#10), so
review attention goes to the wrong place or nowhere. A stale local `main` produces
misleading diffs and misleading "what changed this milestone" answers.

**Why it was not fixed.** Closing PRs and deleting branches are remote operations;
this milestone is explicitly forbidden to push. Deleting the local branches would
also destroy the only copy of TD-27's work if the wrong one were caught by a
pattern.

**Fix.** Close #1–#9 with a comment pointing at `4aff63a`. Merge #10. Then
`git fetch origin && git branch -f main origin/main`, and delete the 11 merged
branches — **excluding `feature/stage4b-decision-engine`**, which is not merged
(TD-27).

---

## TD-27

**2,706 lines of unpushed, unreviewed Stage 4B source exist only on a local
branch.** — P1, DEFERRED

**Description.** `feature/stage4b-decision-engine` is 11 commits ahead of its merge
base with `main` (`9b174e9`) and exists on no remote:

```
$ base=$(git merge-base feature/stage4b-decision-engine 4aff63a)
$ git diff --stat $base feature/stage4b-decision-engine -- src/ | tail -1
 8 files changed, 2706 insertions(+)
$ git diff --stat $base feature/stage4b-decision-engine | tail -1
 23 files changed, 6594 insertions(+)
```

`src/hermes/llm/`: `decision_engine.py` (789 lines), `guard.py` (677),
`calibration.py` (320), `lexicon.py` (308), `decision_rule.py` (270),
`annotation.py` (181), `persistence.py` (153), and `core/config.py` (+8). Plus 13
test files, `docs/adr/ADR-019-decision-authority.md`,
`docs/adr/ADR-020-hallucination-guard.md`, and `.env.example` (+6).

This is the Stage 4B consumer of the Stage 4A LLM foundation.
`docs/DEVELOPMENT_ROADMAP.md:127` records Stage 4B as **not done**, which is
consistent: the code exists but has never been pushed, reviewed or merged.

**Why it matters.** Two ways:

1. **It is one command from gone.** 2,706 lines of source and 3,888 lines of tests
   and ADRs live in exactly one place, a local working copy, with no remote copy.
   A `git branch -D`, a reclaimed sandbox or a lost machine destroys it, and it is
   large enough that re-deriving it is expensive.
2. **It is unreviewed code that touches the spend path.** Its own last commit
   message is "prove the spend gate ships closed". Decision authority and a
   hallucination guard are exactly the code that must not reach a release without
   review. Because it is invisible on the remote, no reviewer knows it exists.

**Why it was not fixed.** This milestone is forbidden to push, and merging
unreviewed decision-engine code into a release branch during a feature freeze
would be worse than leaving it where it is. It also cannot be "fixed" by a code
change: it needs a human decision.

**Fix.** Decide, and record the decision:

- **Keep it** — push the branch and open a PR so it is backed up and reviewable,
  even if the PR stays open through Milestone 2. This is the cheap, reversible
  option and it removes the data-loss risk immediately.
- **Abandon it** — say so in `docs/DEVELOPMENT_ROADMAP.md` and delete the branch
  deliberately.

Doing neither is the only bad outcome, and is the current state.

---

## TD-28

**Coverage is declared in CI, never measurable locally, and never gated.** — P2,
DEFERRED

**Description.** `.github/workflows/ci.yml` runs, in the `quality` job:

```yaml
pytest tests/ -v --cov=hermes --cov-report=term-missing --cov-report=xml -m "unit or integration"
```

Locally this cannot run at all:

```
$ PYTHONPATH=$PYSP python3 -c "import importlib.util as u; print(u.find_spec('pytest_cov'), u.find_spec('coverage'))"
None None
$ PYTHONPATH=$PYSP python3 -m pytest -q --cov=hermes
ERROR: unrecognized arguments: --cov=hermes
```

`pytest-cov` is declared in the `dev` extra but is not installed in the sandbox and
cannot be, because `pypi.org` returns HTTP 000. So:

1. **No coverage number has ever been observed** for this repository, here or in a
   CI run seen by anyone.
2. **Coverage is not gated.** There is no `--cov-fail-under`, and `coverage.xml` is
   written but never uploaded as an artefact or to a coverage service. The flags
   currently only print a table into a log that nobody reads.

**Why it matters.** A declared-but-ungated coverage step is worse than none,
because it looks like a control and is not one. It also means the 1157-test suite's
actual reach over the 67 source modules is unknown — plausibly high, but unmeasured,
and TD-09 already records that only 5 tests are integration-marked.

**Why it was not fixed.** Adding `--cov-fail-under` without ever having seen a
coverage number would pick a threshold at random: too low and it is decoration, too
high and it breaks the build on the first real CI run. Choosing it requires one
observed measurement, which needs PyPI.

**Fix.** On a machine with network: `pip install -e '.[dev]'` then
`pytest -q --cov=hermes --cov-report=term-missing`. Record the number in
`REALITY_CHECK_REPORT.md`, then set `--cov-fail-under` a few points below it and
upload `coverage.xml` as a CI artefact.
