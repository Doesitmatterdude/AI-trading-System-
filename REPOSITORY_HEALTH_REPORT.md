# Repository Health Report

Produced by MILESTONE 1 — PRODUCTION VALIDATION on branch
`milestone1-production-validation` (branched from `milestone1-composition-root` at
`693be48`).

Every claim below is labelled:

| Label | Meaning |
|-------|---------|
| **VERIFIED HERE** | A command was run in this sandbox and its output observed. Command and result are given. |
| **VERIFIED BY CI (pending)** | A CI job checks this. No GitHub Actions run has been observed for these commits. |
| **BLOCKED — needs user's machine** | Not runnable here. Not attempted, not simulated, not inferred. |

Scope note: the audit was performed by **execution**, not by reading, wherever
execution was possible. The ad-hoc probe scripts used are reproduced inline so any
finding can be re-derived; they were deliberately **not** committed, because adding
tooling is outside this milestone's freeze.

---

## 1. Summary

| Area | Result | Label |
|------|--------|-------|
| Broken imports | **none** — 67/67 modules import; 843/843 imported names resolve | **VERIFIED HERE** |
| TODO / FIXME / XXX / HACK | **zero** across `src/`, `tests/`, `scripts/` and all config | **VERIFIED HERE** |
| Tracked build artefacts | **none** | **VERIFIED HERE** |
| `.gitignore` gaps | 1 found, **fixed** (P2 configuration fix) | **VERIFIED HERE** |
| Dead code | 1 genuinely dead function; 40 further candidates all disproved | **VERIFIED HERE** |
| Duplicate implementations | 4 groups, 3 of them real | **VERIFIED HERE** |
| Unused abstractions | 3 single-implementation ABCs; 3 unimported `__all__` exports; 2 unused settings | **VERIFIED HERE** |
| Temporary implementations | 2 hardcoded feature values, inconsistent with a sibling code path | **VERIFIED HERE** |
| Stale open pull requests | **9** (PRs #1–#9), all moot | reported from orchestrator context, not observable here |
| Orphaned branches | 11 fully-merged local branches; 1 unpushed unreviewed branch | **VERIFIED HERE** |

**Fixed in this phase:** 1 item (the `.gitignore` gap). Nothing else met the P0/P1
bar, so everything else is documented in `TECH_DEBT.md` as TD-21 … TD-28 rather
than changed. No P0 was found.

---

## 2. Baseline — not regressed

**VERIFIED HERE.** Run at the start and again at the end of this phase.

```
$ export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages
$ PYTHONPATH=$PYSP python3 -m pytest -q
1157 passed, 5 skipped, 1 warning in 3.31s

$ PYTHONPATH=$PYSP python3 -m mypy src/
Success: no issues found in 67 source files

$ PYTHONPATH=$PYSP python3 -m black --check src/ tests/ scripts/
All done! 124 files would be left unchanged.

$ ruff check src/ tests/ scripts/
All checks passed!

$ python3 scripts/validate_ast.py
OK: all 124 Python files parse

$ PYTHONPATH=$PYSP python3 scripts/check_migration_parity.py
ORM tables:       26
Migration tables: 26
OK: migrations create every table, column, index and named unique constraint the ORM declares (26 tables)
```

No test was deleted, skipped or weakened. No assertion was loosened.

**Caveat that applies to every test result in this document (TD-18, ADR-016).** The
suite header reports:

```
STUBBED: ['structlog', 'pydantic', 'pydantic_settings', 'sqlalchemy', 'ccxt', 'aiosqlite']
```

1157 passing tests therefore prove deterministic Python logic and control flow.
They prove **nothing** about real SQLAlchemy behaviour, real pydantic validation or
real CCXT responses.

---

## 3. Broken imports — proved by execution

### 3.1 Every module under `src/` imports

**VERIFIED HERE.** A probe walked `src/**/*.py`, converted each path to a module
name and called `importlib.import_module` on all 67:

```
modules attempted: 67
import failures:   3
  FAIL hermes.database.migrations.env:                          ModuleNotFoundError: No module named 'alembic'
  FAIL hermes.database.migrations.versions.001_initial_schema:  ModuleNotFoundError: No module named 'alembic'
  FAIL hermes.database.migrations.versions.002_research_tables: ModuleNotFoundError: No module named 'alembic'
```

**The 3 failures are environmental, not defects.** `alembic` is a declared runtime
dependency that is deliberately **not** stubbed by `tests/stubs.py`, and PyPI is
unreachable (HTTP 000), so it cannot be installed here. The three modules are
Alembic's own entry points and are imported by Alembic itself, never by Hermes.
Two independent facts confirm they are sound:

- `scripts/validate_ast.py` parses all 124 files, including these three.
- `scripts/check_migration_parity.py` reads both migration modules and derives 26
  tables from them at full parity, which it could not do if either were malformed.

Their runtime import is exercised by `alembic upgrade head` in the CI `integration`
job — **VERIFIED BY CI (pending)**.

### 3.2 No test imports a name that no longer exists

**VERIFIED HERE.** A plain collection run only proves module-scope imports. The
probe instead AST-scanned all 124 files in `src/`, `tests/` and `scripts/` for every
`from hermes... import NAME` — **including imports written inside function bodies**,
which collection never reaches — imported the target module and asserted the
attribute exists, falling back to a submodule import for `from pkg import module`:

```
files scanned:          124
imported names checked: 843
missing names:          0
unimportable modules:   0
```

All 843 resolve. There is no stale test import.

---

## 4. Dead code

Method: a probe hashed every top-level `def`/`class` in `src/` (209 of them) and
counted references to each name across `src/`, `tests/` and `scripts/`, counting
`ast.Name`, `ast.Attribute`, import aliases and string constants (so `__all__`
entries and `getattr` strings count). 41 had zero references outside their own
file. Each was then checked by hand. **40 of the 41 are not dead.**

### 4.1 Confirmed dead — 1 item

| Item | Location | Evidence |
|------|----------|----------|
| `create_engine()` | `src/hermes/database/session.py:98` | `grep -rn '\bcreate_engine\b' src tests scripts` returns **exactly one line: its own `def`** |

**VERIFIED HERE.** This is both dead code and a duplicate implementation: its body
is a copy of `get_engine()`'s engine construction, minus the singleton cache. Its
own docstring says it "creates a NEW engine instance (not the singleton)".

**Not removed. Documented as TD-21.** Reasons, in order:

1. It is a public name in `hermes.database.session`. Deleting a public function is
   an API change, not a bug fix, and the freeze permits only P0/P1 fixes.
2. It is a **footgun, not an active bug**: nothing calls it today, so it causes no
   defect now. TD-01 established that the application must own exactly one engine
   and one session factory; a stray non-singleton engine factory is the shape of
   the bug TD-01 fixed. That makes it worth *recording loudly* and worth deleting
   in the next unfrozen change, but it does not make it P0/P1 today.

### 4.2 Disproved candidates — the strict bar

| Candidate group | Count | Why it is **not** dead |
|-----------------|-------|------------------------|
| `upgrade` / `downgrade` in both migration versions | 4 | Alembic framework entry points, resolved **by name** at runtime. Removing them would break migrations. |
| `HistoricalResearchDelisting`, `…Unlock`, `…Burn`, `…Mainnet`, `…Partnership`, `…Governance`, `…PriceSnapshot`, `…VolumeSnapshot`, `…EventLabel` | 9 | SQLAlchemy declarative classes. Never referenced by name, but registered into `Base.metadata` by the declarative metaclass at class-creation time. **They are the schema.** Deleting any one drops a table and breaks 26/26 migration parity. Documented, not cut — exactly the "would delete a domain constraint" case. |
| `TimestampMixin`, `ResearchBaseMixin`, `_uuid_pk`, `_research_common` | 4 | Used inside their declaring file (13, 14, 14 and 14 uses respectively). The probe counts only *external* references. |
| Private helpers: `_compute_credits_spent`, `_compute_calls_total`, `_compute_cached_call_rate`, `_compute_avg_credits_per_call`, `_render_evidence`, `_render_bullets`, `_version_sort_key`, `_format_evidence`, `_format_bullets`, `_system_prompt`, `run_async_migrations`, `run_migrations_online`, and others | 22 | Module-private by intent and used within their own module. Not dead. |
| `ValidationStatus`, `InvestorType` | 2 | Genuinely unreferenced **StrEnums**, but they are declared domain vocabulary. Already registered as **TD-14** (P2, DEFERRED); re-confirmed here, still unreferenced. Domain constraint → documented, not cut. |

---

## 5. Duplicate modules and duplicate implementations

Method: a probe structurally hashed the body of every non-trivial `def`/`class` in
`src/` (518 definitions, bodies ≥ 240 chars of normalised AST, docstrings
excluded) and grouped identical hashes. **4 groups.**

**VERIFIED HERE.**

### 5.1 Three parallel rate limiters — real

```
  RateLimiter.acquire            (src/hermes/plugins/exchange_monitor/scheduler.py:38)
  VolumeRateLimiter.acquire      (src/hermes/plugins/volume_collector/scheduler.py:41)
```
byte-identical bodies (1289 chars of normalised AST), plus a third variant
`CollectionRateLimiter.acquire` (`historical_collector/scheduler.py:53`), and the
`__init__` of all three schedulers is identical (338 chars):

```
  __init__  (src/hermes/plugins/exchange_monitor/scheduler.py:27)
  __init__  (src/hermes/plugins/historical_collector/scheduler.py:32)
  __init__  (src/hermes/plugins/volume_collector/scheduler.py:30)
```

So the repository carries **three implementations of one token-bucket rate
limiter** under three names. A rate-limit bug must be fixed three times.
Documented as **TD-22**; consolidating them is a cross-plugin refactor, which the
architecture freeze forbids.

### 5.2 One duplicated method inside one file — real

```
  _events_to_outcome_data  (src/hermes/plugins/research_engine/notebook.py:168)
  _events_to_outcome_data  (src/hermes/plugins/research_engine/notebook.py:482)
```

Identical static methods on `ExchangeComparisonExperiment` and
`ThresholdFilterExperiment`, both subclasses of the same ABC `ResearchExperiment`.
The natural home is the base class. TD-22.

### 5.3 One formula in four places — real

```
  _compute_sample_size_factor       (research_engine/confidence.py:217)
  _compute_sample_size_confidence   (research_engine/correlation.py:626)
  _compute_data_quality_from_sample (research_engine/explainability.py:760)
  _compute_sample_size_confidence   (research_engine/impact.py:250)
```

The same sample-size confidence computation under four names in four modules. Four
copies of a statistical formula can silently diverge. TD-22.

### 5.4 Duplicate modules — none

The three collector plugins (`exchange_monitor`, `historical_collector`,
`volume_collector`) each have a parallel
`collector/models/persistence/scheduler` layout. That is the plugin contract
repeated, not module duplication: the `models` and `persistence` modules differ
substantively. Only the schedulers duplicate logic (5.1).

---

## 6. Unused abstractions

**VERIFIED HERE.**

### 6.1 ABCs by implementation count

```
  BaseCollector       subclasses: src= 1 total= 1   (research_engine/collectors/base.py:18)
  LLMCache            subclasses: src= 1 total= 1   (llm/cache.py:56)
  StorageBackend      subclasses: src= 1 total= 1   (research_engine/audit.py:88)
  HermesPlugin        subclasses: src= 5 total= 7   (core/plugin.py:10)
  LLMProvider         subclasses: src= 3 total= 4   (llm/provider.py:170)
  MessageBus          subclasses: src= 2 total= 4   (core/bus.py:22)
  ResearchExperiment  subclasses: src= 4 total= 6   (research_engine/notebook.py:54)
```

Four ABCs are well earned. Three have exactly one implementation
(`BaseCollector` → `ListingCollector`, `LLMCache` → `InMemoryLLMCache`,
`StorageBackend` → `InMemoryBackend`) and no second use.

**Documented as TD-25, not removed.** All three are deliberate substitution seams
whose second implementation is a named future item — a Redis-backed `LLMCache` and
a PostgreSQL-backed `StorageBackend` are the obvious ones, and both `InMemory*`
names announce it. Collapsing an ABC is an architecture change, explicitly frozen.
The finding worth recording is that the seams are **speculative today**.

### 6.2 Exports nothing imports

82 `__all__` entries across `src/`; 3 have no importer anywhere:

| Export | Declared in | Status |
|--------|-------------|--------|
| `BudgetStatus` | `hermes/llm/__init__.py` | Used internally (`budget.py:147`, and it is the **return type** of `BudgetTracker.status()`), so a caller receives it without importing it. Low severity. |
| `SpendRecord` | `hermes/llm/__init__.py` | Used internally (`budget.py:98`, `203`, `313`). Same. |
| `VolumeRateLimiter` | `hermes/plugins/volume_collector/__init__.py` | Used internally (`scheduler.py:90`). Same. |

None is dead; each is a public re-export with no external consumer yet. TD-25.

### 6.3 Settings fields nothing reads

`telegram_bot_token` and `telegram_chat_id` (`core/config.py:33-34`) are declared
and documented in `.env.example`, but:

```
$ grep -rn "telegram_bot_token" src --include='*.py'
src/hermes/core/config.py:33:    telegram_bot_token: str = ""
```

Nothing reads either. The Telegram notification layer is Stage 5 and is not built.
Not a defect — a declared-ahead-of-use setting — but it means `.env.example`
advertises two variables that currently do nothing. TD-25.

---

## 7. Temporary implementations

**VERIFIED HERE.** Searched for placeholder returns, hardcoded stubs, silently
empty functions and leftover scaffolding.

### 7.1 `...` and bare `pass` bodies — all legitimate

All 19 `...` bodies are abstract-method declarations in `core/plugin.py`,
`core/bus.py`, `research_engine/collectors/base.py`, `research_engine/notebook.py`,
`llm/provider.py` and `llm/cache.py`. All 12 bare `pass` bodies were read
individually; every one is a correct, commented idiom — `except asyncio.CancelledError:
pass` in four `stop()` paths, `except NotImplementedError: pass` for
`add_signal_handler` on Windows, `except (ValueError, TypeError): pass` around
float coercion of untrusted input. No function silently does nothing.

One nuance worth recording: `core/bus.py:229-232` catches bare `Exception` around
`xgroup_create` with the comment "Group already exists - this is expected". That
also swallows a genuine Redis connection error. It is **not** currently a defect
because the subsequent `xadd` still raises, so `publish()` cannot silently
succeed — the property checklist item 6.2 requires. Recorded in TD-25 as a
narrow-the-except candidate.

### 7.2 Two hardcoded feature values — real

`src/hermes/plugins/research_engine/features.py:124-126`:

```python
# Placeholders for future integration
community_score = Decimal("0.0")
developer_activity = Decimal("0.0")
```

Both are declared features, are persisted to
`historical_research_event_features.community_score` / `.developer_activity`
(`models.py:735-736`, migration `002:568-569`), and are never computed. The module
docstring is honest about it ("community_score: placeholder 0.0").

The finding is not that placeholders exist, but that **they are inconsistent with a
sibling path**: both DB columns are nullable, and `scenario.py:596-597` passes
`None` for exactly these two fields, while `features.py` writes `0.0`. A consumer
reading the table cannot distinguish "measured as zero" from "never measured" in
rows written by the feature extractor, but can in rows written by the scenario
engine.

**Not changed. Documented as TD-23.** Writing `None` instead of `0.0` would be the
honest fix and matches TD-06's precedent on `listing_date_source`, but it changes
persisted behaviour and would require changing two existing assertions in
`tests/plugins/test_research_features.py:279-280`. The instruction not to loosen
assertions and the feature freeze both point to documenting it. Nothing consumes
these two columns for a decision today (the Stage 4B consumer is unmerged, §9.3),
so it is P2, not P1.

---

## 8. TODO / FIXME / XXX / HACK

**VERIFIED HERE.**

```
$ grep -rn -E '\b(TODO|FIXME|XXX|HACK)\b' src tests scripts \
    --include='*.py' --include='*.sh' --include='*.sql' | wc -l
0

$ grep -rn -E '\b(TODO|FIXME|XXX|HACK)\b' .github docker docker-compose.yml \
    pyproject.toml alembic.ini .env.example
(no matches)
```

**Zero occurrences.** Nothing to classify, and therefore **no release-blocking
comment markers**. Outstanding work is tracked in `TECH_DEBT.md` instead of in
code comments, which is the better arrangement.

---

## 9. Repository hygiene

### 9.1 Tracked build artefacts — none

**VERIFIED HERE.**

```
$ git ls-files | grep -E '__pycache__|\.pyc$|\.egg-info|\.mypy_cache|\.pytest_cache|\.ruff_cache|\.coverage|coverage\.xml|^var/|^build/|^dist/'
(no matches)
```

`__pycache__`, `.mypy_cache`, `.pytest_cache`, `.ruff_cache` and `var/` all exist
in the working tree and are all correctly ignored.

### 9.2 `.gitignore` gap — found and **FIXED**

**VERIFIED HERE.** The repository's own instructions, in
`VERIFICATION_CHECKLIST.md:42`, `:134` and `docs/REALITY_CHECK_RUNBOOK.md:154`,
`:363`, `:925`, tell the operator to run:

```bash
nohup scripts/reality_check.sh > reality-check.out 2>&1 &
```

`reality-check-*/` was ignored, but the `.out` files were not, because the pattern
ends in `/` and matches directories only. Before:

```
reality-check.out       NOT IGNORED
reality-check-run.out   NOT IGNORED
nohup.out               NOT IGNORED
```

A user following the runbook would find the repository dirty with a multi-megabyte
24-hour log and could easily commit it. Fixed by adding `reality-check*.out` and
`nohup.out`. After:

```
reality-check.out                    IGNORED
reality-check-run.out                IGNORED
nohup.out                            IGNORED
reality-check-20250101/SUMMARY.txt   IGNORED
var/hermes/x.json                    IGNORED
README.md                            tracked ok
src/hermes/app.py                    tracked ok
scripts/reality_check.sh             tracked ok
```

This is a configuration fix, permitted under the freeze, and is the only source
change made in Phase 1.

### 9.3 Branches

**VERIFIED HERE.** `git remote -v` shows one remote; `git branch -r` is empty in
this clone, so remote state is not observable here. Against remote `main` at
`4aff63a`:

```
$ for b in $(git for-each-ref --format='%(refname:short)' refs/heads/); do
    git merge-base --is-ancestor "$b" 4aff63a && echo "MERGED  $b" || echo "NOT IN MAIN  $b"
  done
```

| Branch | State |
|--------|-------|
| `feature/p0-p1-infrastructure-fixes`, `feature/stage1-hermes-platform`, `feature/stage2-historical-collector`, `feature/stage2.5-research-engine`, `feature/stage3a-research-core`, `feature/stage3b-intelligence-layer`, `feature/stage3c-explainability`, `feature/stage3d-replay-engine`, `feature/stage3e-scenario-engine`, `feature/stage4a-llm-foundation` | **10 branches, fully merged into `main`.** Orphaned; safe to delete. Not deleted here. |
| `milestone1-reality-check` | at exactly `4aff63a` — merged. Orphaned. |
| `main` (local) | at `3cecb97`, **72 commits behind** remote `main` at `4aff63a`. Do not use as a diff base. |
| `milestone1-composition-root` | 9 commits ahead of `main`; open as PR #10. Live. |
| `feature/stage4b-decision-engine` | **11 commits ahead, unpushed, unreviewed. See below.** |

### 9.4 Orphaned unreviewed work — `feature/stage4b-decision-engine`

**VERIFIED HERE.** Diffed against its merge base with `main` (`9b174e9`):

```
 8 files changed, 2706 insertions(+)     # src/ only
23 files changed, 6594 insertions(+)     # including tests and ADRs
```

`src/hermes/llm/`: `decision_engine.py` (789), `guard.py` (677), `calibration.py`
(320), `lexicon.py` (308), `decision_rule.py` (270), `annotation.py` (181),
`persistence.py` (153), plus `core/config.py` (+8). Also 13 test files, 2 ADRs
(ADR-019 decision authority, ADR-020 hallucination guard) and `.env.example` (+6).

**2,706 lines of source that exists on no remote, has never been reviewed and is
not on any release path.** It is the Stage 4B consumer of the Stage 4A LLM
foundation — `docs/DEVELOPMENT_ROADMAP.md:127` explicitly records Stage 4B as "not
done".

**Reported, not touched.** Not merged, not pushed, not deleted, as instructed.
This is the single largest repository-health risk found: the work is one
`git branch -D`, or one lost laptop, away from gone, and it is large enough that
re-deriving it is expensive. TD-27.

### 9.5 Stale open pull requests

**Not observable from this sandbox** — `git branch -r` is empty and no GitHub API
call was made. Recorded from orchestrator context: **PRs #1 through #9 are open but
moot**, their content already contained in remote `main` at `4aff63a`, consistent
with §9.3's finding that the 10 corresponding `feature/*` branches are fully
merged. PR #10 (`milestone1-composition-root` → `main`) is open and awaiting merge.

Nine open PRs that cannot be merged and should not be reviewed are a real
repository-health problem: they hide the one PR that matters. Recommendation:
close #1–#9 with a note pointing at `4aff63a`, then delete the 11 merged branches.
TD-26.

---

## 10. New technical debt raised

All added to `TECH_DEBT.md`.

| ID | Severity | Summary |
|----|----------|---------|
| TD-21 | P2 | `database.session.create_engine()` is dead and duplicates `get_engine()`; a non-singleton engine factory is the TD-01 footgun |
| TD-22 | P2 | Three token-bucket rate limiters, one method duplicated in-file, one formula in four modules |
| TD-23 | P2 | `community_score` / `developer_activity` hardcoded to `0.0`, inconsistent with `scenario.py` writing `None` |
| TD-24 | P1 | Deployment hardening: container runs as **root**, no multi-stage build, Redis unauthenticated, PostgreSQL and Redis ports published to the host |
| TD-25 | P2 | Speculative abstractions: 3 single-implementation ABCs, 3 unimported exports, 2 unread settings, 1 over-broad `except` |
| TD-26 | P2 | 9 moot open PRs, 11 orphaned merged branches, local `main` 72 commits stale |
| TD-27 | **P1** | 2,706 lines of unpushed, unreviewed Stage 4B source on a local-only branch |
| TD-28 | P2 | Coverage is declared in CI but never measurable locally and never gated |

TD-24 and TD-27 are P1. Neither was fixed, and both are stated as blockers in
`REALITY_CHECK_REPORT.md`:

- **TD-24** cannot be fixed safely here. Adding a non-root `USER` to
  `docker/Dockerfile` changes the ownership requirements of the `hermes_state`
  named volume mounted at `/app/var`, and no image can be built or run in this
  sandbox (`registry-1.docker.io` → HTTP 000; `docker` is a Podman shim with no
  `docker-compose` provider). An untested privilege change to the only deployment
  artefact risks converting a hardening gap into a P0 "cannot write checkpoints".
  The precise recommended change is given in `PRODUCTION_READINESS.md`.
- **TD-27** is resolved by a human decision (review and merge, or explicitly
  abandon), not by a code change.

---

## 11. Reproducing this audit

The four probes were run from the repository root with
`PYTHONPATH=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages`. Each
installs `tests.stubs.install_stubs()` first, then:

1. **Imports** — walk `src/**/*.py`, convert to module names, `importlib.import_module` each.
2. **Names** — AST-scan all 124 files for `ast.ImportFrom` where the module starts with `hermes`, import the module, assert `hasattr` for each alias, falling back to importing `f"{mod}.{alias}"`.
3. **Dead code** — hash every top-level `def`/`class` in `src/`; count `ast.Name`, `ast.Attribute`, `ast.alias` and string constants per file; report names with zero references outside their own file.
4. **Duplicates** — `ast.dump(..., include_attributes=False)` each definition body, drop docstrings, ignore bodies under 240 chars, group by SHA-256.

Findings 4 and 5 depend on a reference counter that cannot see dynamic dispatch,
which is exactly why every candidate in §4 was verified by hand with `grep` before
being called dead, and why only one of 41 was.
