# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning per [VERSIONING.md](VERSIONING.md).

**No release has been tagged.** `git tag` is empty. Everything below is unreleased
and, except where marked VERIFIED, unvalidated on real infrastructure — see
[REALITY_CHECK_REPORT.md](REALITY_CHECK_REPORT.md).

## [Unreleased]

### Milestone 1 — Production Validation (`milestone1-production-validation`)

No feature work. Architecture and feature freeze in force; only P0/P1, bug,
deployment, configuration and CI fixes were permitted.

#### Fixed
- `.gitignore` did not ignore the log files the project's own runbook tells the
  operator to create. `nohup scripts/reality_check.sh > reality-check.out`
  (`VERIFICATION_CHECKLIST.md:42`, `docs/REALITY_CHECK_RUNBOOK.md:154`) left an
  untracked multi-megabyte log at the repository root, easy to commit by accident.
  `reality-check-*/` matched directories only. Added `reality-check*.out` and
  `nohup.out`; verified with `git check-ignore`.

#### Added
- `REPOSITORY_HEALTH_REPORT.md` — full repository audit, performed by execution.
  Proves 67/67 modules import and 843/843 `from hermes... import` names resolve;
  records zero TODO/FIXME/XXX/HACK, zero tracked build artefacts, one dead function,
  three duplicate-implementation groups, three single-implementation ABCs, two
  hardcoded feature values, 11 orphaned branches and the unreviewed Stage 4B branch.
- `PRODUCTION_READINESS.md` — versions, deployment/hardware/Docker/database
  requirements and known limitations, each labelled with whether it was ever run.
- `REALITY_CHECK_REPORT.md` — rewritten. Every item labelled VERIFIED HERE,
  VERIFIED BY CI (pending) or BLOCKED — needs user's machine.
- `docs/DEPLOYMENT_AWS.md` — provisioning and execution runbook for AWS EC2 or a
  VPS, so the eight blocked phases can be run on real infrastructure. Includes the
  Binance `HTTP 451` US-region trap and instance sizing derived from the benchmark
  thresholds.
- `CONTRIBUTING.md`, `VERSIONING.md`, `CHANGELOG.md`, `RELEASE_NOTES.md`,
  `SUPPORT.md`.
- `TECH_DEBT.md`: TD-21 … TD-28. No new P0. Two new P1 (TD-24 deployment
  hardening, TD-27 unreviewed Stage 4B branch), neither fixable in the sandbox.

#### Not changed, on purpose
- No git tag, and no release candidate. Eight of fourteen validation phases have
  never run, so a tag would assert a validation that did not happen.
- `docker/Dockerfile` still runs as root (TD-24, P1). The fix is written out in
  TD-24 but was **not applied**: no image can be built or run here
  (`registry-1.docker.io` → HTTP 000; `docker` is a Podman shim with no compose
  provider), and adding a non-root `USER` changes the ownership requirements of the
  `hermes_state` volume where checkpoints are written. Shipping that untested risks
  turning a hardening gap into a P0 data-loss bug.
- `feature/stage4b-decision-engine` was not merged, pushed or deleted (TD-27).

### Milestone 1 — Composition Root (`milestone1-composition-root`)

#### Added
- **Composition root** and `python -m hermes run` (TD-01, TD-10). Wires collectors
  to PostgreSQL through the event bus: one shared engine, one shared session
  factory, monitor started last so no detection precedes its subscribers, shutdown
  idempotent and stopping each plugin exactly once, engine disposed on exception.
- Duplicate-event suppression in the `EventPipeline` write path, with a 24-hour
  default window (TD-20 records why this is not a unique constraint).
- `scripts/reality_check.sh` — automates phases 2–7 unattended, one exit code per
  phase (`10`/`20`/`30`/`40`/`50`/`60`).
- `VERIFICATION_CHECKLIST.md`, `REALITY_CHECK.md`, `docs/REALITY_CHECK_RUNBOOK.md`.
- +62 tests (1095 → 1157), none deleted, no assertion loosened.

#### Fixed
- **TD-19** — detector state persistence was dead code in the shipped path;
  `state_path` now reaches `ListingDetector` and `load_state` is awaited on
  initialize. Without this every restart re-baselined.
- **TD-12** — `save_state` did synchronous file I/O inside `async def`; now atomic
  (temp file in the target directory plus `os.replace`) and off the event loop.
- **TD-08** — `docker compose up` failed on a fresh clone; `.env` is now optional
  and a one-shot `migrate` service brings the schema to head before `app` starts.
- **TD-17** — removed the obsolete `version:` key from `docker-compose.yml`.

### Earlier milestones

Condensed; see `git log` and `TECH_DEBT.md`.

- **Stage 4A** — vendor-neutral LLM layer: provider abstraction (ADR-017), model
  routing and cost control (ADR-018), budget tracker, cache, fallback, prompt
  registry. Disabled by default (`HERMES_LLM_ENABLED=false`,
  `HERMES_LLM_PROVIDER=mock`) so nothing spends credits until switched on. Stage 4B,
  the consumer, is **not** merged.
- **Stage 3** — research core, intelligence layer, explainability (ADR-012), replay
  engine (ADR-014), scenario engine (ADR-015), decision audit trail (ADR-013).
- **Stage 2 / 2.5** — historical collector, volume collector, research engine,
  similarity (ADR-006), regime classification (ADR-007), event impact (ADR-009),
  correlation (ADR-010), source reliability (ADR-011).
- **Stage 1** — plugin framework, event bus (ADR-005), message bus abstraction
  (ADR-002), metrics registry (ADR-008), PostgreSQL (ADR-001), deterministic-first
  (ADR-003), no LLM in collectors (ADR-004).
- **TD-02** (P0) — Alembic created 12 of the 26 tables the ORM declared. Fixed;
  parity is now enforced statically by `scripts/check_migration_parity.py` and by 54
  tests.
- **TD-06** (P1) — `listing_date_source` always claimed `exchange` even for a
  fallback value. Fixed; `fallback_now` is now reported honestly, and checklist item
  2.13 fails if it ever disappears.
- **ADR-016** — test execution strategy. Replaced first-party `MagicMock` stubbing
  (which made ~40 tests pass regardless of the source) with third-party stubs only,
  in one place, announced in the run header.
