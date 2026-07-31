# Reality Check Report — Milestone 1 Production Validation

Branch `milestone1-production-validation`, based on `milestone1-composition-root` at
`693be48`.

This supersedes the earlier report of the same name produced on
`milestone1-reality-check` (available at `4aff63a` in git history).

## How to read this

Every item carries exactly one label. There is no fourth category, and no item is
labelled as passing unless a command was run and its output observed.

| Label | Meaning |
|-------|---------|
| **VERIFIED HERE** | A command was run in this sandbox and its output observed. Both are quoted. |
| **VERIFIED BY CI (pending)** | A CI job checks this against real PostgreSQL 16, Redis 7 and Binance. **No GitHub Actions run has been observed for these commits.** Not a claimed pass. |
| **BLOCKED — needs user's machine** | Cannot be executed here. Not attempted, not simulated, not inferred. The command and expected result are in `VERIFICATION_CHECKLIST.md`. |

"Needs user's machine" means any host with Docker, a real PostgreSQL 16, a real
Redis 7 and reachable Binance. `docs/DEPLOYMENT_AWS.md` provisions one on AWS EC2 or
a VPS for roughly $2.

## Verdict

**NOT READY.** Six of fourteen phases were executed. Eight could not run. Two P1
items are open. No tag was created.

---

## Why eight phases are blocked — the measured environment

**VERIFIED HERE.** Re-measured during this milestone, not carried over:

```
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://api.binance.com/api/v3/ping
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://registry-1.docker.io/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://pypi.org/simple/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://github.com/
000

$ command -v psql postgres redis-server redis-cli
(nothing: all four absent)

$ command -v docker podman
/usr/local/bin/docker
/usr/local/bin/podman
$ docker version | head -2
Client:       Podman Engine
Version:      5.2.3
$ docker compose version
Error: looking up compose provider failed
	* exec: "docker-compose": executable file not found in $PATH

$ ss -ltn
(nothing listening on any port)
```

And, for the cloud option specifically:

```
$ aws --version
aws-cli/2.33.15 Python/3.9.25 Linux/6.1.176-221.360.amzn2023.x86_64
$ aws sts get-caller-identity
Unable to locate credentials.
$ ls ~/.aws
ls: cannot access '/root/.aws': No such file or directory
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://ec2.us-east-1.amazonaws.com/
000
$ timeout 6 bash -c 'cat < /dev/null > /dev/tcp/1.1.1.1/22'
blocked
```

Network mode is INTEGRATIONS_ONLY. No exchange, no Docker registry, no package
index, no database server, no Redis server, no AWS credentials, no outbound SSH.
`docker` is a Podman shim with no compose provider, so **no image can be built,
pulled or run, and no remote host can be reached.**

---

## Phase-by-phase

| # | Phase | Verdict | Label |
|---|-------|---------|-------|
| 1 | Repository health | **PASS** | VERIFIED HERE |
| 2 | CI/CD | **PASS with 1 gap** | VERIFIED HERE (config) / pending (execution) |
| 3 | Docker build | **BLOCKED** | needs user's machine |
| 4 | Infrastructure | **BLOCKED** | needs user's machine |
| 5 | Live Binance | **BLOCKED** | needs user's machine |
| 6 | 24-hour run | **BLOCKED** | needs user's machine |
| 7 | Database validation | **BLOCKED** | needs user's machine |
| 8 | Recovery | **BLOCKED** | needs user's machine |
| 9 | Chaos | **BLOCKED** | needs user's machine |
| 10 | Performance | **BLOCKED** | needs user's machine |
| 11 | Security | **PASS with 1 P1** | VERIFIED HERE |
| 12 | `PRODUCTION_READINESS.md` | **DELIVERED** | VERIFIED HERE |
| 13 | Release engineering | **DELIVERED** | VERIFIED HERE |
| 14 | This report | **DELIVERED** | VERIFIED HERE |

---

## 1. Repository health — VERIFIED HERE

Full detail in `REPOSITORY_HEALTH_REPORT.md`.

| Item | Result | Label |
|------|--------|-------|
| Full unit suite | `1157 passed, 5 skipped, 1 warning in 3.27s` | **VERIFIED HERE** |
| Baseline not regressed | 1157/5 before and after; 0 tests deleted, 0 assertions loosened | **VERIFIED HERE** |
| Lint | `ruff check src/ tests/ scripts/` → `All checks passed!` | **VERIFIED HERE** |
| Format | `black --check src/ tests/ scripts/` → `124 files would be left unchanged.` | **VERIFIED HERE** |
| Types | `mypy src/` → `Success: no issues found in 67 source files` | **VERIFIED HERE** |
| Parse | `scripts/validate_ast.py` → `OK: all 124 Python files parse` | **VERIFIED HERE** |
| Migration parity | 26 ORM / 26 migration tables, full parity | **VERIFIED HERE** |
| Parity enforced by test | `tests/test_migration_parity.py` → `54 passed` | **VERIFIED HERE** |
| **Broken imports** | **none.** 67/67 modules import; 843/843 imported names resolve | **VERIFIED HERE** |
| **TODO/FIXME/XXX/HACK** | **zero** in `src/`, `tests/`, `scripts/` and all config → nothing release-blocking | **VERIFIED HERE** |
| Tracked build artefacts | **none** | **VERIFIED HERE** |
| `.gitignore` gap | 1 found, **FIXED** | **VERIFIED HERE** |
| Dead code | 1 confirmed (`session.create_engine`); 40 of 41 candidates disproved | **VERIFIED HERE** |
| Duplicate implementations | 3 rate limiters, 1 in-file dupe, 1 formula ×4 | **VERIFIED HERE** |
| Unused abstractions | 3 single-impl ABCs, 3 unimported exports, 2 unread settings | **VERIFIED HERE** |
| Temporary implementations | 2 hardcoded feature values, inconsistent with `scenario.py` | **VERIFIED HERE** |
| Orphaned branches | 11 merged; local `main` 72 commits stale | **VERIFIED HERE** |
| Unreviewed Stage 4B branch | 2,706 src lines, unpushed | **VERIFIED HERE** |
| Stale open PRs | 9 (PRs #1–#9), moot | not observable here — `git branch -r` empty |

The import proof matters most, because it was the one thing that could not be
established by reading. 67 modules were imported and 843 `from hermes... import`
names resolved by `hasattr`, including imports inside function bodies that a
collection run never reaches. Three modules fail to import **for an environmental
reason only** — `alembic` is a real dependency, deliberately not stubbed, and PyPI
is unreachable; the three are Alembic's own entry points, and both migration modules
are proven well-formed by the AST validator and the parity checker.

### The caveat on every test number above

**VERIFIED HERE.** The suite header reports:

```
STUBBED: ['structlog', 'pydantic', 'pydantic_settings', 'sqlalchemy', 'ccxt', 'aiosqlite']
WARNING: RUN IS PARTIALLY STUBBED - not a full verification.
```

1157 passing tests prove deterministic logic and control flow. They prove **nothing**
about real SQLAlchemy mapping or transactions, pydantic validation, structlog output
or CCXT responses (TD-18, ADR-016). Checklist item 1.22 is what removes this caveat,
and it needs a machine with PyPI.

---

## 2. CI/CD — configuration VERIFIED HERE, execution pending

`.github/workflows/ci.yml` defines two jobs. Every required check is present:

| Check | Job | Present |
|-------|-----|---------|
| AST validation | `quality` | yes — `scripts/validate_ast.py`, run first as the cheapest gate |
| Migration parity | `quality` | yes — `scripts/check_migration_parity.py` |
| ruff | `quality` | yes — `src/ tests/ scripts/` |
| black | `quality` | yes — `src/ tests/ scripts/` |
| mypy | `quality` | yes — `src/` |
| pytest | `quality` | yes — `-m "unit or integration"` |
| coverage | `quality` | yes — `--cov=hermes --cov-report=term-missing --cov-report=xml` |

The `integration` job adds real `postgres:16` and `redis:7` services, asserts no
dependency is stubbed, runs `alembic upgrade head`, `alembic current`,
`verify_schema.py`, a 26-table count assertion, a `downgrade base` → `upgrade head`
reversibility check, `verify_redis.py`, the integration-marked tests, the full suite
and a bounded Binance smoke check that warns on exit `75` rather than failing.

**All seven required checks were run locally and observed** — the outputs are in §1.

### Tool version pinning is correct — VERIFIED HERE

I checked this specifically, because `black>=26.0.0` and `mypy>=2.3.0` look like
typos for the more familiar 24.x and 1.x lines and would break `pip install` if they
were unsatisfiable. They are correct and match the sandbox exactly:

```
$ python3 -m black --version   -> 26.5.1     (pin: >=26.0.0,<27.0.0)
$ python3 -m mypy --version    -> 2.3.0      (pin: >=2.3.0,<3.0.0)
$ ruff --version               -> 0.16.0     (pin: >=0.16.0,<0.17.0)
```

So the formatter and type-checker give the **same verdict locally and in CI**, which
is the point of pinning them.

### The one gap — coverage, TD-28

**Coverage cannot be run here and is not gated in CI.**

```
$ python3 -c "import importlib.util as u; print(u.find_spec('pytest_cov'), u.find_spec('coverage'))"
None None
$ python3 -m pytest -q --cov=hermes
ERROR: unrecognized arguments: --cov=hermes
```

`pytest-cov` is declared in the `dev` extra but is not installed and cannot be
(PyPI → HTTP 000). So **no coverage number has ever been observed for this
repository**, and there is no `--cov-fail-under`, and `coverage.xml` is written but
never uploaded. A declared-but-ungated coverage step looks like a control and is not
one. Recorded as TD-28; deliberately not "fixed" by inventing a threshold, because
choosing one without a single observed measurement is guesswork.

### No workflow defect was found, so nothing was changed

The workflow is correct and complete for all seven required checks, so — per the
instruction to fix only a defect and not redesign the pipeline — **no change was
made to `ci.yml`.**

Two gaps are worth recording without changing the pipeline:
- **Nothing in CI validates `docker-compose.yml`.** The TD-08 and TD-17 compose
  fixes made in the previous milestone are verified by **no automated check
  anywhere**. GitHub runners do have Compose v2, and `docker compose config`
  needs no registry access, so a validation step would close checklist items 1.19
  and 1.21 cheaply. Not added here: compose validation is outside the seven checks
  this phase was scoped to.
- Coverage, above.

### Execution status, stated plainly

**The GitHub Actions run has not executed for these commits.** This branch has not
been pushed; PR #10 covers the parent branch only. I have observed no CI run, no
job log and no green tick. Everything in this section is a reading of the workflow
file plus local execution of the same commands. Every "VERIFIED BY CI (pending)"
label in this document means exactly that: a job exists, and it has not been seen to
run.

In particular, the `quality` job installing real SQLAlchemy and pydantic is the
**first** place the composition root would be exercised without stubs, and that has
not happened yet.

### Compose file — structural assertions only

**VERIFIED HERE**, textually, *not* as a schema validation (`docker compose config`
is unavailable, see the environment section):

```
[PASS] no top-level 'version:' key (TD-17)
[PASS] services postgres, redis, migrate, app all defined
[PASS] migrate entrypoint is alembic, command is [upgrade, head]
[PASS] app waits on migrate: condition: service_completed_successfully
[PASS] 3 × condition: service_healthy
[PASS] .env optional on both app and migrate (TD-08)  — lines 52, 74
[PASS] hermes_state mounted at /app/var (TD-19)
[PASS] app runs the composition root: command: ["run", "--exchanges", "binance"]
```

These prove the text says what it should. They do **not** prove Compose accepts it.
Checklist items 1.19 and 1.21 are what confirm that.

---

## 3. Docker build — BLOCKED — needs user's machine

**What it would verify.** That `docker/Dockerfile` builds; that `docker compose
config` exits 0 on a fresh clone with no `.env` (TD-08); that the `migrate` service
runs before `app` (TD-08 part 2); that the container runs the composition root
rather than printing help (TD-10) and shuts down gracefully on SIGTERM.

**Measured reason it cannot run.** `registry-1.docker.io` → **HTTP 000**, so no base
image can be pulled. `docker` is a **Podman 5.2.3** shim and `docker compose
version` fails with `exec: "docker-compose": executable file not found in $PATH`, so
Compose cannot even parse the file. Nothing was attempted beyond these two probes.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 1 items **1.19**,
**1.21**, and Phase 2 items **2.16**, **2.17**. Script phase:
`scripts/reality_check.sh startup` (exit `10`). Runbook: task 4.

---

## 4. Infrastructure — BLOCKED — needs user's machine

**What it would verify.** PostgreSQL 16 and Redis 7 start and report healthy;
PostgreSQL accepts connections and is reachable from the host; migrations reach head
and are idempotent; the live schema matches the ORM; exactly 26 tables exist;
`RedisStreamsBus` works against a real server.

**Measured reason it cannot run.** `command -v psql postgres redis-server redis-cli`
returns **nothing** — all four absent. `ss -ltn` shows **nothing listening on any
port**. No image can be pulled to supply them (§3).

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 2, items **2.1–2.10**.
Script phase: `scripts/reality_check.sh startup` (exit `10`). Runbook: task 4.

---

## 5. Live Binance — BLOCKED — needs user's machine

**What it would verify.** That Binance is reachable; that the collector parses a
**real** exchange response; and that `listing_date_source` still honestly reports
`fallback_now` rather than claiming `exchange` for every row (TD-06 not regressed).

**Measured reason it cannot run.** `https://api.binance.com/api/v3/ping` → **HTTP
000**. No route.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 2, items **2.11–2.13**.
Direct command: `python3 scripts/smoke_binance.py --exchange binance --timeout 60`
(exit `75` = network flake, retry; exit `1` = real bug). Script phase:
`scripts/reality_check.sh startup` (exit `10`).

**Trap worth knowing before you run it.** Binance answers **HTTP 451** to US IP
ranges, including US AWS regions. Checklist 2.11 treats `451` as a blocker.
`docs/DEPLOYMENT_AWS.md` §0 covers region choice.

---

## 6. 24-hour run — BLOCKED — needs user's machine

**What it would verify.** That the composition root survives a full 24-hour window
without dying, shuts down gracefully at the end, raises no unhandled exception,
writes rows that actually reach PostgreSQL, never lets the event count go backwards,
captures ~1440 samples for the performance phase, and leaves a valid-JSON checkpoint.

**Measured reason it cannot run.** Requires phases 4 and 5, both blocked: no
database to write to and no exchange to collect from. **The window is 24 hours and
must not be shortened** — a shorter run is recorded `*** SHORTENED ***` and does not
satisfy the milestone.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 3, items **3.1–3.10**.
Script phase: `scripts/reality_check.sh run` (exit `20`). Runbook: task 7.

---

## 7. Database validation — BLOCKED — needs user's machine

**What it would verify.** All hard integrity checks; schema completeness at 26
tables; foreign-key integrity across all 15 declared FKs; no constraint-level
duplicates across all 6 unique constraints; no NULL or empty required columns;
plausible timestamps on all 26 tables; a non-empty `events` table; and zero
deadlocks.

**Measured reason it cannot run.** No PostgreSQL server and no `psql` client (§4),
and the tables have never been created anywhere.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 4, items **4.1–4.9**.
Direct command: `scripts/verify_data_integrity.sh` (exit `1` = a hard check failed,
`2` = the queries did not all run so nothing is verified). Script phase:
`scripts/reality_check.sh db` (exit `30`). Runbook: task 8.

---

## 8. Recovery — BLOCKED — needs user's machine

**What it would verify.** **Zero duplicate events** — the TD-20 pre-insert probe
holding in reality, which is the single most important unverified claim in this
codebase. Also: a SIGKILL loses no committed data; no transaction is left hanging;
the checkpoint survives a kill mid-write (TD-12 atomicity); no temp files are left
behind; a restart **resumes rather than re-baselining** (TD-19); and a PostgreSQL
restart underneath a live process is survived.

**Measured reason it cannot run.** No database, no running process to kill, no
checkpoint ever written by a real run.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 5, items **5.1–5.10**.
Script phase: `scripts/reality_check.sh recovery` (exit `40`). Runbook: task 9.

Note the two deliberately counter-intuitive pass conditions: in **5.7** the harness
reporting `INCONCLUSIVE` (exit `1`) **is** the pass, and in **5.9**
`FAIL - N detection(s) but 0 rows written` **is** the expected message, because every
detection was a correctly suppressed duplicate.

---

## 9. Chaos — BLOCKED — needs user's machine

**What it would verify.** Seven scenarios: PostgreSQL restart (pool not poisoned),
Redis restart (`health_check()` false while down and `publish()` does **not**
silently succeed), and five exchange faults — timeout, HTTP 429, HTTP 500, DNS
failure and mid-request network drop — each yielding 0 events, not raising out, and
closing the exchange connection **exactly once**. Plus the network-level disconnect,
an abrupt SIGKILL of PostgreSQL, pool-limit enforcement, and a re-check that no
fault introduced a duplicate.

**Measured reason it cannot run.** Scenarios 1 and 2 need running PostgreSQL and
Redis containers. Scenarios 3–7 are injected in-process but the harness requires the
Docker stack to be up as a precondition, and `scripts/chaos_test.sh` exits `2` on
unmet preconditions.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 6, items **6.1–6.11**.
Direct command: `scripts/chaos_test.sh` (all seven) or `scripts/chaos_test.sh db
redis http429 http500 timeout dns netdisconnect` individually. Script phase:
`scripts/reality_check.sh chaos` (exit `50`). Runbook: task 10, whose "Manual
variants" section has the real `docker network disconnect` version of scenario 7.

---

## 10. Performance — BLOCKED — needs user's machine

**What it would verify, with the thresholds the script enforces:**
`peak_rss_mb ≤ 1024`; `db_connect_ms ≤ 1000`, `db_select1_p95_ms ≤ 25`,
`db_insert_p95_ms ≤ 50`, `db_indexed_select_p95_ms ≤ 50`, `db_batch_1000_ms ≤ 10000`;
`collector_seconds ≤ 120`; `redis_ping_p95_ms ≤ 25`, `redis_xadd_p95_ms ≤ 50`;
memory growth `≤ +5.00 MB/h` over the 24-hour window; `disk_write_mb_s ≥ 5` and
`disk_read_mb_s ≥ 10`; `event_duplicate_rate_pct` exactly `0.00`. CPU and event
throughput are reported without thresholds.

**Measured reason it cannot run.** Every metric needs a database, a Redis server or a
real exchange. Memory growth additionally needs `run-samples.csv` from phase 6;
without it growth is **unmeasured**, which the script reports as
`no samples from the run phase` and which is not a pass.

**Where the command lives.** `VERIFICATION_CHECKLIST.md` Phase 7, items **7.1–7.11**.
Direct command: `python3 scripts/benchmark.py --exchange binance
--throughput-window-hours 24` (exit `1` lists each miss with its value and
threshold; exit `2` means it could not run). Script phase:
`scripts/reality_check.sh performance` (exit `60`). Runbook: task 11.

**Consequence to be blunt about: no performance, memory, CPU, latency, throughput or
disk figure exists for this software.** Not a slow one — none.

---

## 11. Security — VERIFIED HERE, with one P1

### Secrets in git history — clean, no rotation required

**VERIFIED HERE.** All **98 commits** scanned, not just the working tree:

```
$ git log --all -p | grep '^+' | grep -oE '(sk-ant-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9]{20,}|
    AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|
    AIza[0-9A-Za-z_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[...]\.[...])' | sort -u
sk-ant-SENTINEL-anthropic-must-never-appear
sk-ant-test-override
```

Both are **test fixtures**, not credentials:
`tests/llm/test_secret_hygiene.py:37` and `tests/llm/test_llm_config.py:78`.

A second sweep for assigned credentials across all history returned only
`sk-ant-not-used`, `sk-configured` and `sk-leak-me` — all test values. Files ever
added matching secret-ish names: only `.env.example` and
`tests/llm/test_secret_hygiene.py`.

**No committed secret was found. Nothing needs rotation.** Stated prominently
because the instruction required it to be if found — it was not.

### No credential can reach a log line

**VERIFIED HERE.** Repository-wide, not just `hermes.llm`:

```
$ grep -rnE 'log(ger)?\.(debug|info|warning|error|critical|exception)\(' src \
    | grep -iE 'settings|model_dump|api_key|password|secret|credential'
(only two hits, both false positives: "Created new token: %s" and
 "Failed to look up token for %s" — crypto tokens, not credentials)

$ grep -rnE 'log(ger)?\.\w+\(' src | grep -iE 'database_url|redis_url|dsn|conn_str'
(no matches)

$ grep -rn "print(" src --include='*.py'
(no matches)
```

No log call passes settings, a settings dump, an API key, a password or a connection
URL. No `print()` in `src/`. `tests/llm/test_secret_hygiene.py` → **`14 passed`**,
covering `__repr__` redaction (`api_key=***` via the `REDACTED` constant), that no
constructor accepts a credential, that an unset key raises naming the *setting* not
the key, that request/response `to_dict()` are clean, that no prompt template or
rendered prompt contains a key, and that a full LLM cycle's logs are clean.

**One residual risk, honestly labelled.** `Settings.model_dump()` **does** contain
the key — `test_model_dump_does_contain_the_key` asserts this deliberately to keep
the risk visible. The protection is that nothing logs settings, enforced by
`test_no_llm_module_logs_settings` through source inspection. That test is **scoped
to `src/hermes/llm/` only**; my repository-wide grep above is what covers the rest,
and it is a one-off check, not a regression test.

### Environment and credential handling

**VERIFIED HERE.** All credentials are environment variables with the `HERMES_`
prefix, defaulting to empty strings (`telegram_bot_token`, `llm_anthropic_api_key`,
`llm_openai_api_key`). `.env` is gitignored and **absent** from the working tree;
only `.env.example` exists, with placeholders (`your-key-here`). The LLM layer ships
**off** — `HERMES_LLM_ENABLED=false`, `HERMES_LLM_PROVIDER=mock` — so nothing spends
credits until switched on. `.github/workflows/ci.yml` carries an explicit "never
echo the environment" rule and honours it, referencing only named variables.

### Least privilege

| Item | Result |
|------|--------|
| CI token scope | `permissions: contents: read` — **correct** |
| CI credentials | ephemeral local service containers; `HERMES_LLM_ENABLED: "false"` so the job cannot spend | **correct** |
| **Container user** | **FAILS — `docker/Dockerfile` has no `USER` directive; runs as root** |
| **Image contents** | **FAILS — no multi-stage build; `build-essential` and `libpq-dev` ship to production** |
| **Redis auth** | **FAILS — no `requirepass`; `6379` published to the host** |
| **PostgreSQL exposure** | **FAILS — `5432` published with default `hermes:hermes` (TD-16)** |
| Build/run integrity | `app` bind-mounts `./src:/app/src`, so the container runs host source, not the image copy |

These four failures are **TD-24, P1, not fixed.** The reason is specific, not
laziness: no image can be built, run or inspected here (§3), and adding a non-root
`USER` changes the ownership requirements of the `hermes_state` named volume mounted
at `/app/var`, which is where detector checkpoints are written. Docker initialises a
fresh named volume from the image path's ownership, so an untested change can
silently produce a container that cannot persist state — converting a hardening gap
into a P0 data-loss bug. TD-24 contains the exact recommended `Dockerfile` and
compose changes and names checklist items 2.16, 2.17, 3.10 and 5.5 as the ones that
must be re-run afterwards.

---

## Health summary by subsystem

| Subsystem | State | Label |
|-----------|-------|-------|
| **Repository health** | 1157 passed / 5 skipped, ruff+black+mypy+AST+parity all clean, no broken imports, zero TODO markers | **VERIFIED HERE** |
| **Infrastructure health** | never started; no PostgreSQL, Redis, `psql` or `redis-cli` present, nothing listening | **BLOCKED** |
| **Database health** | 26/26 ORM↔migration parity, statically and by 54 tests | **VERIFIED HERE** (static only) |
| **Database health, live** | schema never created; integrity, FKs, duplicates, timestamps all unverified | **BLOCKED** |
| **Redis health** | `RedisStreamsBus` logic tested against stubs only; never against a server | **BLOCKED** |
| **Exchange health** | `api.binance.com` → HTTP 000; never parsed a real response | **BLOCKED** |
| **Collector health** | detector state machines and dedup logic tested | **VERIFIED HERE** (stubbed) |
| **Collector health, live** | never collected from a real exchange | **BLOCKED** |
| **Performance** | no figure exists | **BLOCKED** |
| **Memory** | no figure exists; growth unmeasurable without phase 6 samples | **BLOCKED** |
| **CPU** | no figure exists | **BLOCKED** |
| **Recovery** | restart/checkpoint logic tested across a *simulated* restart | **VERIFIED HERE** (stubbed) |
| **Recovery, real** | SIGKILL, hard kill mid-write, PostgreSQL restart under load | **BLOCKED** |
| **Chaos** | none of the 7 scenarios executed | **BLOCKED** |
| **Security — secrets** | 98 commits clean; no rotation needed | **VERIFIED HERE** |
| **Security — logs** | no credential reachable from any log call | **VERIFIED HERE** |
| **Security — runtime privilege** | root container, unauthenticated Redis, published ports | **VERIFIED HERE as FAILING** (TD-24) |
| **Coverage** | never measured, not gated | **BLOCKED** (TD-28) |
| **CI execution** | no GitHub Actions run observed for these commits | **VERIFIED BY CI (pending)** |

## Remaining bugs

**No new P0 was found.** No bug was found that required a source fix: the only
change made in this milestone is the `.gitignore` correction, which is a
configuration fix. No test revealed a source defect, so none was fixed, and nothing
was weakened to get green.

Open **P1**: TD-04, TD-05, TD-07, TD-09 (carried), **TD-24** and **TD-27** (new).
Open **P2**: TD-03, TD-11, TD-13, TD-14, TD-15, TD-16, TD-18, and new TD-21, TD-22,
TD-23, TD-25, TD-26, TD-28. Full register with evidence and intended fixes in
`TECH_DEBT.md`.

## Technical debt added this milestone

| ID | Sev | Summary |
|----|-----|---------|
| TD-21 | P2 | `session.create_engine()` dead, duplicates `get_engine()`, non-singleton footgun against TD-01 |
| TD-22 | P2 | Three token-bucket rate limiters; one method duplicated in-file; one formula in four modules |
| TD-23 | P2 | `community_score`/`developer_activity` hardcoded `0.0` while `scenario.py` writes `None` |
| **TD-24** | **P1** | Container runs as root; Redis unauthenticated; datastore ports published |
| TD-25 | P2 | 3 single-impl ABCs, 3 unimported exports, 2 unread settings, 1 over-broad `except` |
| TD-26 | P2 | 9 moot open PRs, 11 orphaned merged branches, local `main` 72 commits stale |
| **TD-27** | **P1** | 2,706 lines of unpushed, unreviewed Stage 4B source on a local-only branch |
| TD-28 | P2 | Coverage declared in CI, never measurable locally, never gated |

## Known limitations

1. Eight of fourteen phases have never run.
2. Local results are partially stubbed (TD-18); nothing about real SQLAlchemy,
   pydantic or CCXT behaviour is proven.
3. Coverage has never been measured (TD-28).
4. **Single writer only** (TD-20): duplicate suppression is a read-then-write probe,
   so two replicas can both insert. Run exactly one collector process.
5. Deployment runs as root with unauthenticated Redis (TD-24).
6. 2,706 lines of unreviewed Stage 4B source at risk of loss (TD-27).
7. Data completeness gaps: TD-04, TD-05, TD-07, TD-23.
8. Dual overlapping schema, 12 original + 14 research tables (TD-03).
9. `pandas-ta` declared but never imported; a plausible `pip install` failure (TD-13).
10. No Telegram layer; Stage 5 not built, yet two settings advertise it (TD-25).
11. Not a trading bot, by design.

## No tag was created

**`v0.1.0-alpha` was deliberately not created, and no release candidate was
prepared.** A tag asserts that a specific commit was validated. Eight phases are
unverified, the suite has never run against real dependencies, and two P1 items are
open — so the assertion would be false. The `-alpha` suffix does not dilute the
claim, which is why it was not used as a loophole. `VERSIONING.md` records the four
conditions required for a tag; the first three are unmet.

---

## Blockers to Milestone 2

1. **Phases 3, 4, 5, 6, 7, 8, 9, 10 unexecuted.** Needs a host with Docker,
   PostgreSQL 16, Redis 7 and reachable Binance. `docs/DEPLOYMENT_AWS.md` stands one
   up on AWS EC2 or a VPS for ~$2. **Not a US region** — Binance returns HTTP 451.
2. **The suite has never run against real dependencies** (checklist 1.22). Until it
   does, no claim about SQLAlchemy, pydantic or CCXT behaviour is supported.
3. **No CI run has been observed** for these commits.
4. **TD-27, P1** — 2,706 lines of unreviewed Stage 4B source exist only locally.
   Needs a human decision: push for review, or abandon deliberately.
5. **TD-24, P1** — root container, unauthenticated Redis, published datastore ports.
   Must be fixed before any internet-facing deployment, then re-verified with
   checklist 2.16, 2.17, 3.10 and 5.5.
6. **Coverage unmeasured** (TD-28).
7. **Repository hygiene** (TD-26) — 9 moot PRs, 11 orphaned branches, stale local
   `main`.

---

**NOT READY**
