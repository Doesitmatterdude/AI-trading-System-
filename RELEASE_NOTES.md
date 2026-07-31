# Release Notes

## There is no release

**No version of Hermes has been released or tagged.** `git tag` returns nothing.

These notes describe the state of `milestone1-production-validation` so the state is
not mistaken for a release. `v0.1.0-alpha` was deliberately **not** created: see
"Why no tag" below.

---

## What works, and how well it is known to work

| Capability | State | Evidence |
|------------|-------|----------|
| Plugin framework, event bus, metrics | Implemented | 1157 tests, **partially stubbed** |
| Exchange monitor, listing detection | Implemented | tested; never run against real Binance |
| Historical and volume collectors | Implemented | tested; never run against a real exchange |
| Research engine: similarity, regime, impact, correlation, source reliability, explainability, replay, scenarios | Implemented | tested; algorithm logic is the part stubs do prove |
| LLM layer (Stage 4A) | Implemented, **off by default** | 14 secret-hygiene tests pass |
| Composition root, `python -m hermes run` | Implemented | wiring, ordering, shutdown and disposal all tested |
| PostgreSQL persistence, 26 tables | Implemented | ORM/migration parity 26/26, **statically** |
| Duplicate-event suppression | Implemented | tested across a simulated restart |
| Telegram notifications (Stage 5) | **Not built** | two settings advertise it and are read by nothing |
| Decision engine (Stage 4B) | **Not merged** | 2,706 lines on a local-only branch (TD-27) |

### The caveat that qualifies every row above

Local test runs are **partially stubbed** (ADR-016, TD-18). `structlog`, `pydantic`,
`pydantic_settings`, `sqlalchemy`, `ccxt` and `aiosqlite` are substituted, and the
suite says so in its own header. So 1157 passing tests prove deterministic Python
logic and control flow, and prove **nothing** about real SQLAlchemy mapping or
transactions, pydantic validation, structlog output or CCXT responses.

---

## What has never been run

Eight of fourteen production-validation phases. Not estimated, not simulated — not
run:

1. **Docker build** — no image has ever been built. `registry-1.docker.io` → HTTP 000.
2. **Infrastructure** — no PostgreSQL or Redis server has ever been started.
3. **Live Binance** — `api.binance.com` → HTTP 000. The collector has never seen a
   real exchange response.
4. **24-hour run** — never attempted.
5. **Database validation** — the schema has never been created in a live database.
6. **Recovery** — no restart, SIGKILL or checkpoint-recovery test on real infrastructure.
7. **Chaos** — none of the seven scenarios has been executed.
8. **Performance** — no RAM, CPU, latency, throughput or disk figure has ever been
   measured.

Consequently: **no performance number, no memory figure and no throughput rate
exists for this software.** Where `PRODUCTION_READINESS.md` lists hardware
requirements, those are the thresholds `scripts/benchmark.py` will enforce, not
measurements.

Also never measured: **test coverage** (TD-28). Declared in CI, not installable
offline, not gated.

---

## Verified in this milestone

**VERIFIED HERE** — commands run and output observed in the development sandbox:

```
1157 passed, 5 skipped                                   (partially stubbed)
ruff check src/ tests/ scripts/    -> All checks passed!
black --check src/ tests/ scripts/ -> 124 files unchanged
mypy src/                          -> Success: no issues found in 67 source files
scripts/validate_ast.py            -> OK: all 124 Python files parse
check_migration_parity.py          -> 26 ORM tables / 26 migration tables, full parity
```

Plus, by execution: 67/67 modules under `src/` import, 843/843
`from hermes... import` names resolve, zero TODO/FIXME/XXX/HACK, zero tracked build
artefacts, and **no secret in 98 commits of git history** — the only matches are two
test sentinels, so **no credential rotation is required**.

---

## Known issues

Two open **P1** items:

- **TD-24 — the container runs as root**, Redis is unauthenticated, and PostgreSQL
  and Redis ports are published to the host. Not fixed: no image can be built or
  run in the sandbox, and an untested non-root change would alter the ownership
  requirements of the volume where checkpoints are written. Apply the fix in TD-24
  before any internet-facing deployment.
- **TD-27 — 2,706 lines of unreviewed Stage 4B decision-engine source exist only on
  a local branch**, on no remote. One `git branch -D` from gone. Needs a human
  decision: push it for review, or abandon it deliberately.

Six notable **P2** items: dual overlapping schema (TD-03), three duplicate rate
limiters (TD-22), hardcoded `community_score`/`developer_activity` (TD-23),
speculative abstractions (TD-25), 9 moot open PRs and 11 orphaned branches (TD-26),
unmeasured coverage (TD-28). Full register in `TECH_DEBT.md`.

Operational constraint worth repeating: **run exactly one collector process.**
Duplicate suppression is a read-then-write probe (TD-20), so two replicas can both
insert the same event.

---

## Why no tag

A tag asserts that a specific commit was validated. Eight phases are unverified, the
suite has never run against real dependencies, and two P1 items are open. Tagging
`v0.1.0-alpha` would assert a validation that did not happen — and `-alpha` does not
dilute that claim, which is why the suffix was not used as a loophole.

`VERSIONING.md` lists the four conditions for a tag. None of the first three is met.

## Getting to a release

1. Run the eight blocked phases on real infrastructure. `docs/DEPLOYMENT_AWS.md`
   provisions a suitable host (AWS EC2 or any VPS, ~$2). **Not a US region** —
   Binance answers HTTP 451 to US IPs.
2. Confirm the suite passes with **real** dependencies: `pytest -q` must report no
   stubbed package (checklist 1.22).
3. Record every observed value in `VERIFICATION_CHECKLIST.md` and replace the
   BLOCKED labels in `REALITY_CHECK_REPORT.md`.
4. Resolve TD-27; apply TD-24 if the deployment is not throwaway.
5. Then, and only then, tag.
