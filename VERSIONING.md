# Versioning

## Scheme

Hermes uses [Semantic Versioning 2.0.0](https://semver.org/): `MAJOR.MINOR.PATCH`.

While `MAJOR` is `0`, the public API is unstable and a `MINOR` bump may break
compatibility. That is the current state.

| Bump | When |
|------|------|
| `MAJOR` | Backwards-incompatible change to a plugin interface, the CLI, or the database schema requiring manual intervention |
| `MINOR` | New plugin, new collector, new capability; a backwards-compatible schema migration |
| `PATCH` | Bug fix, deployment fix, configuration fix, CI fix, documentation |

## Where the version lives

Two places, which **must** agree:

| File | Field |
|------|-------|
| `pyproject.toml` | `[project] version` |
| `src/hermes/__init__.py` | `__version__` |

Both are currently `0.1.0`. There is no automated check that they match; when you
change one, change the other in the same commit.

## Three things are versioned independently

1. **Release version** — `0.1.0`, above.
2. **Schema version** — the Alembic revision. Currently head `002_research`, 26
   tables. Advanced by adding a migration, never by editing one that has shipped.
   Every schema change must keep `scripts/check_migration_parity.py` at full parity
   and must define both `upgrade()` and `downgrade()`.
3. **Architecture version** — the set of accepted ADRs in `docs/adr/`. Currently
   **ADR-001 … ADR-018**. A new architectural decision adds the next number; it does
   not bump the release version by itself. ADR-019 and ADR-020 exist only on the
   unmerged `feature/stage4b-decision-engine` branch and are **not** part of the
   current architecture version (TD-27).

## Tagging policy

**A tag is a claim that a specific commit was validated. Do not tag otherwise.**

A tag requires all of:

1. `scripts/reality_check.sh` completed with `RESULT: PASS` on real hardware.
2. Every box in `VERIFICATION_CHECKLIST.md` marked `[P]`, with observed values
   recorded.
3. The suite passing against **real** dependencies — checklist item 1.22, the run
   header reporting no stubbed package (TD-18).
4. No open P0, and every open P1 explicitly accepted in writing.

Tag format: `v0.1.0`. Pre-releases: `v0.1.0-alpha.1`, `v0.1.0-rc.1`.

### No tag exists today, deliberately

`git tag` returns nothing. **`v0.1.0-alpha` was not created**, because eight of the
fourteen production-validation phases have never run — Docker build, infrastructure,
live Binance, the 24-hour run, database validation, recovery, chaos and performance.
Condition 1 is unmet, condition 2 is unmet, condition 3 is unmet, and two P1 items
(TD-24, TD-27) are open under condition 4.

Tagging `v0.1.0-alpha` now would assert a validation that did not happen. Even
`-alpha` carries that claim, which is why the suffix is not a loophole. See
`REALITY_CHECK_REPORT.md` for what is and is not verified.

## Deprecation

Before removing any public name, keep it for one `MINOR` release emitting a
`DeprecationWarning` that names the replacement, and record the removal in
`CHANGELOG.md` under `Deprecated` before it appears under `Removed`.
