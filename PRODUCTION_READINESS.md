# Production Readiness

Assessed on branch `milestone1-production-validation` (base
`milestone1-composition-root` at `693be48`).

## Verdict

**NOT production ready.** Eight of the fourteen production-validation phases could
not be executed, including every phase that touches a database, a Redis server, a
container or a real exchange. Nothing in this document claims a pass that was not
observed.

The software has never been run against PostgreSQL, Redis, Docker or Binance by
anyone, at any point in its history. That is not a suspicion; it is what the
evidence in `REALITY_CHECK_REPORT.md` records.

---

## Versions

| Field | Value | Source |
|-------|-------|--------|
| Release version | **0.1.0** | `pyproject.toml` `version`, `src/hermes/__init__.py` `__version__` — both agree |
| Git tag | **none** | `git tag` returns nothing. Deliberate: see below |
| Architecture version | **ADR-001 … ADR-018**, 18 accepted decision records | `docs/adr/` on this branch |
| Python | **3.12** required (`requires-python = ">=3.12"`); 3.12.13 used here | `pyproject.toml`, `python3 --version` |
| Schema version | Alembic head **`002_research`**, 26 tables | `check_migration_parity.py`, migration `002_research_tables.py` |
| Stage reached | Stage 4A complete. **Stage 4B not merged** (TD-27) | `docs/DEVELOPMENT_ROADMAP.md:124-127` |

ADR-019 and ADR-020 exist only on the unmerged `feature/stage4b-decision-engine`
branch and are **not** part of this architecture version.

### No tag has been created, on purpose

`v0.1.0-alpha` was **not** tagged and no release candidate was prepared. A tag is a
claim that a specific commit was validated. Eight phases are unverified, so the
claim would be false. Tag only after `scripts/reality_check.sh` completes with
`RESULT: PASS` and `VERIFICATION_CHECKLIST.md` is fully ticked on real hardware.

---

## Deployment requirements

### Required

| Requirement | Version | Why |
|-------------|---------|-----|
| Python | ≥ 3.12 | `requires-python`; the code uses 3.12 syntax |
| PostgreSQL | **16** | ADR-001. CI uses `postgres:16`, compose uses `postgres:16-alpine`. Not tested against any other major version |
| Redis | **7** | Only needed for `--bus redis`. CI uses `redis:7`, compose `redis:7-alpine` |
| Docker Compose | **≥ 2.24** | `env_file: required: false` (TD-08). Older versions fail to parse `docker-compose.yml`. Check with `docker compose version` |
| Outbound HTTPS to `api.binance.com` | — | The collector's only data source. Binance geo-blocks some regions with HTTP 451 |

### Python dependencies

15 runtime dependencies (`pyproject.toml`), installed with `pip install -e .`.
Two carry known risk:

- **`pandas-ta>=0.3.14b1`** — TD-13. Never built or imported anywhere in the
  codebase, and it has a history of build failures on modern toolchains. If
  `pip install` dies, this is the most likely cause. It is a declared dependency
  that nothing uses; removing it is a candidate cleanup.
- **`playwright>=1.40.0`** — installs a Python package but **not** the browser
  binaries. Anything needing a browser also needs `playwright install`, which is
  not in the Dockerfile.

The `llm` extra (`anthropic`, `openai`) is deliberately **not** a runtime or dev
dependency, so `hermes.llm` stays importable with no vendor SDK present.

### Hardware requirements

**Stated as thresholds the benchmark enforces, not as measurements.** No figure
below has been observed; `scripts/benchmark.py` is the thing that will produce real
numbers, and it has never run (Phase 10 BLOCKED).

| Resource | Threshold enforced by `scripts/benchmark.py` | Status |
|----------|---------------------------------------------|--------|
| RAM | `peak_rss_mb ≤ 1024` — so **provision ≥ 2 GB** for the app, plus PostgreSQL and Redis | **never measured** |
| Memory growth | `≤ +5.00 MB/h` over the 24-hour window | **never measured** |
| CPU | reported, no threshold. Single collector process, mostly awaiting network | **never measured** |
| Disk throughput | `disk_write_mb_s ≥ 5`, `disk_read_mb_s ≥ 10` at PostgreSQL's data path | **never measured** |
| Disk capacity | not modelled. Depends entirely on event volume, which is also unmeasured | **unknown** |

Checklist items 7.2–7.4, 7.7 and 7.10 are where these become real numbers.

### Docker requirements

| Item | State |
|------|-------|
| `docker/Dockerfile` | `python:3.12-slim`, single stage, `pip install -e .`, `ENTRYPOINT ["python", "-m", "hermes"]` |
| `docker-compose.yml` | 4 services: `postgres`, `redis`, `migrate`, `app`. No obsolete `version:` key (TD-17) |
| Migration ordering | `migrate` runs `alembic upgrade head` as a one-shot; `app` waits on `condition: service_completed_successfully`, so the app can never start against a stale schema |
| `.env` | Optional on both `app` and `migrate` (TD-08); a fresh clone needs no `cp .env.example .env` |
| State persistence | Named volume `hermes_state` at `/app/var`, so detector checkpoints outlive the container (TD-19) |
| **Image ever built** | **No.** `registry-1.docker.io` → HTTP 000 |
| **`docker compose config` ever run** | **No.** `docker` here is a Podman 5.2.3 shim and `docker compose version` fails with `exec: "docker-compose": executable file not found` |

**Every Docker claim above is a reading of the file, not an execution of it.**
Checklist items 1.19, 1.21, 2.16 and 2.17 are what confirm them.

Four hardening gaps, all TD-24, all P1, none fixed because none can be tested here:

1. **The container runs as root** — no `USER` directive.
2. **No multi-stage build** — `build-essential` and `libpq-dev` ship in the final
   image.
3. **Redis is unauthenticated** and `6379` is published to the host.
4. **PostgreSQL `5432` is published to the host** with default credentials.

TD-24 contains the exact recommended `Dockerfile` and compose changes and the
checklist items that must be re-run after applying them. Apply them **before** any
internet-facing deployment.

### Database requirements

| Item | Value |
|------|-------|
| Engine | PostgreSQL 16, async driver `asyncpg` (`postgresql+asyncpg://`) |
| Tables | **26**, plus `alembic_version` |
| Migrations | 2 revisions: `001_initial` → `002_research` |
| ORM/migration parity | 26/26 tables, every column, index and named unique constraint — **VERIFIED HERE** statically, and by 54 tests |
| Connection pool | `pool_size=10`, `max_overflow=20` (`core/config.py:26-27`) |
| Default credentials | `hermes:hermes` in three files — **change these** (TD-16) |
| Downgrade | `001` and `002` both define `downgrade()`; CI asserts `downgrade base` leaves 0 tables and re-`upgrade head` works | 
| **Ever run against a real PostgreSQL** | **No** |

Two structural notes:

- **TD-03**: the schema carries two overlapping families — 12 original tables and 14
  research tables. Deferred, not resolved.
- **TD-20**: duplicate `events` rows are prevented in the `EventPipeline` write path,
  **not** by a unique constraint, for the reasons recorded there. The consequence
  that matters operationally: **the probe is a read-then-write, so two concurrent
  writers can both insert.** Run exactly one collector process. Do not scale `app`
  to two replicas without first implementing the partial unique index described in
  TD-20.

### Configuration

All settings are environment variables with the `HERMES_` prefix, documented in
`.env.example`. Defaults in `core/config.py` are sufficient to start.

- `HERMES_DATABASE_URL`, `HERMES_REDIS_URL` — connection strings.
- `HERMES_LLM_ENABLED` defaults to **`false`** and `HERMES_LLM_PROVIDER` to
  **`mock`**: nothing spends credits until explicitly switched on.
- `HERMES_TELEGRAM_BOT_TOKEN` and `HERMES_TELEGRAM_CHAT_ID` are advertised in
  `.env.example` but **read by nothing** — Stage 5 is not built (TD-25).

---

## Security posture

Verified in Phase 11; full evidence in `REALITY_CHECK_REPORT.md` §11.

| Control | Result |
|---------|--------|
| Secrets in git history | **None.** 98 commits scanned for high-entropy vendor key formats; the only matches are two test sentinels (`sk-ant-SENTINEL-anthropic-must-never-appear`, `sk-ant-test-override`). **No rotation required** |
| Committed `.env` | None ever. Only `.env.example`, with placeholders |
| Credentials in logs | No log call anywhere in `src/` passes settings, `model_dump()`, an API key, a password or a connection URL. No `print()` in `src/` |
| Redaction | `LLMProvider.__repr__` renders `api_key=***`; 14 secret-hygiene tests pass |
| Credentials in constructors | No provider constructor accepts a credential; keys are read from `Settings` at call time |
| CI least privilege | `permissions: contents: read`; the workflow carries an explicit "never echo the environment" rule and honours it |
| **Runtime least privilege** | **FAILS** — container runs as root, Redis unauthenticated, datastore ports published (TD-24) |
| Known residual risk | `Settings.model_dump()` **does** contain the key. Protection is that nothing logs settings, asserted by test, but the scan covering it is scoped to `src/hermes/llm/` only |

---

## Known limitations

Ordered by how much they should change a deployment decision.

1. **Eight of fourteen validation phases have never run** — Docker build,
   infrastructure, live Binance, the 24-hour run, database validation, recovery,
   chaos and performance. This is the limitation that subsumes the rest.
2. **Local test results are partially stubbed** (TD-18, ADR-016). `structlog`,
   `pydantic`, `pydantic_settings`, `sqlalchemy`, `ccxt` and `aiosqlite` are
   substituted. 1157 passing tests prove deterministic logic and control flow, and
   prove nothing about real SQLAlchemy, pydantic or CCXT behaviour.
3. **Coverage has never been measured** (TD-28). Declared in CI, not installable
   locally, not gated.
4. **Single-writer only** (TD-20). Duplicate suppression is a read-then-write probe.
   Two replicas can produce duplicates.
5. **Deployment runs as root with unauthenticated Redis** (TD-24, P1).
6. **2,706 lines of unreviewed Stage 4B decision-engine source exist on a local-only
   branch** (TD-27, P1). It is not in this release and is at risk of loss.
7. **Data completeness gaps, all deferred:** `MarketSnapshotCollector` populates 6 of
   14 context fields (TD-04); `ListingCollector` ignores `start_date`/`end_date`
   (TD-05); BULL and BEAR regimes are unreachable in `ScenarioEngine` (TD-07);
   `community_score` and `developer_activity` are hardcoded to `0.0` (TD-23).
8. **Dual overlapping schema** — 12 original and 14 research tables (TD-03).
9. **`pandas-ta` is a declared dependency that nothing imports** and is a plausible
   `pip install` failure (TD-13).
10. **No Telegram notification layer.** Stage 5 is not built; two settings advertise
    it anyway (TD-25).
11. **Not a trading bot.** By design (`docs/ARCHITECTURE.md`), Hermes detects and
    explains; it does not trade, and all decisions require human approval.

---

## What to run before deploying

In order. Stop at the first failure.

```bash
# 1. Real dependencies, real test suite. Expect no "stubbed" line in the header.
pip install -e '.[dev]'
pytest -q 2>&1 | grep -c 'stubbed third-party package'   # must print 0
pytest -q                                                # must print 1157 passed, 5 skipped

# 2. Everything from phase 2 onward, unattended. Takes over 24 hours.
export HERMES_DATABASE_URL='postgresql+asyncpg://hermes:hermes@localhost:5432/hermes'
export HERMES_REDIS_URL='redis://localhost:6379/0'
nohup scripts/reality_check.sh > reality-check.out 2>&1 &
```

Exit codes: `2` preconditions, `10` startup, `20` the 24-hour run, `30` database,
`40` recovery, `50` chaos, `60` performance.

Then tick `VERIFICATION_CHECKLIST.md` box by box and copy the observed values into
`REALITY_CHECK_REPORT.md`, replacing each `BLOCKED — needs user's machine` label.
Only once every box is `[P]` is a tag justified.

### Where to run it

The eight blocked phases need **any** host with Docker, a real PostgreSQL 16, a real
Redis 7 and reachable Binance — a laptop, an EC2 instance or any VPS all qualify.
`docs/DEPLOYMENT_AWS.md` is a provisioning and execution runbook for AWS EC2 or a
VPS, sized against the thresholds in this document (`t3.medium`, 30 GB `gp3`,
roughly $2 for the whole run).

**One warning from that document is load-bearing: do not use a US AWS region.**
Binance answers `HTTP 451` to US IP ranges, which fails checklist item 2.11 and
blocks every live-collection phase. Use `eu-central-1`, `eu-west-1`,
`ap-southeast-1` or `ap-northeast-1`, and verify with the `api/v3/ping` curl before
committing 24 hours to a run.

For a throwaway validation instance with an **egress-only** security group, the
TD-24 hardening gaps are acceptable because nothing can reach the published ports.
For anything persistent or internet-facing, apply the TD-24 fixes first and re-run
checklist items 2.16, 2.17, 3.10 and 5.5.
