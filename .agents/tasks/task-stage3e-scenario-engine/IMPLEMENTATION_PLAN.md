# Implementation Plan — Task 1 (Fix Test Execution) + Task 2 (Finish Stage 3E)

## Environment facts (verified in this sandbox, not assumed)

- `pytest`/`mypy`/`black` shims are broken because the pyenv 3.12.13 interpreter resolves
  `sys.prefix` to `/usr`. They work only when its site-packages is on `PYTHONPATH`.
  **Canonical local commands** (used in every Verify line below):

  ```
  export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages
  PYTHONPATH=$PYSP python3 -m pytest -q                 # test runner
  PYTHONPATH=$PYSP python3 -m mypy src/                 # types
  PYTHONPATH=$PYSP python3 -m black --check src/ tests/  # format
  ruff check src/ tests/                                 # lint (standalone binary, no PYTHONPATH)
  ```

- Baseline measured **before any change** (`PYTHONPATH=$PYSP:src python3 -m pytest -q
  --continue-on-collection-errors`): **651 collected, 509 passed, 121 failed, 21 skipped,
  1 collection error**. So test logic *does* largely run once `hermes` is importable; the
  121 failures have four causes, all diagnosed below.
- `pytest-asyncio` and `pytest-cov` are **not** installed. `asyncio_mode = "auto"` in
  pyproject therefore emits `PytestConfigWarning: Unknown config option`. Only 5 tests are
  `async def` (all in `tests/test_core.py`); every other async code path is already driven
  by local `asyncio.run()` helpers.
- `ruff check src/ tests/` currently reports **72 errors**; `black --check` wants to
  reformat **54 files**; `mypy src/` reports **7 errors**. CI as specified would be red on
  day one, so lint/format/type cleanup is part of this task (items 11–12).
- A permissive stub prototype was written and **executed** at
  `/projects/sandbox/_probe/probe_stub.py` (outside the repo). Under it, all 22 probed
  hermes modules import cleanly — including `hermes.database.models`,
  `hermes.database.session`, `hermes.core.config`, every research_engine module, and all
  four collector plugins. Use it as the reference implementation for item 2 and delete the
  `_probe` directory when done.

## Diagnosed causes of the 121 failures

| Cause | Count (approx) | Fix |
| --- | --- | --- |
| `tests/plugins/conftest.py` replaces **hermes's own modules** (`hermes.core.logging`, `hermes.core.plugin`, `research_engine.{validation,features,search,backfill,market_snapshot,persistence,quality}`) with `MagicMock`, so tests assert against mocks and leak that state into other files | ~40 | item 4 |
| `pydantic_settings` missing | 38 | item 2 |
| `sqlalchemy.exc` / `sqlalchemy.dialects.postgresql` submodules not stubbed | 21 | item 2 |
| `asyncio.get_event_loop()` in two test helpers (removed behaviour in 3.12) | 13 | item 8 |
| Genuine source-logic bugs (correlation significance, similarity degenerate range) | 3 | items 6–7 |

## Design decisions made here (no design doc was supplied)

1. **Stubs live in one place: `tests/stubs.py`, installed from the root `tests/conftest.py`
   at import time.** Root conftest is imported before any test module, which is the only
   hook early enough. Per-directory stubbing is what caused the current order-dependent
   pollution, so `tests/plugins/conftest.py` loses all of it.
2. **Never stub hermes's own modules.** The probe proved every hermes module imports under
   third-party stubs alone, so mocking first-party code is both unnecessary and the largest
   single source of false failures.
3. **Stub shape: a `ModuleType` subclass whose `__getattr__` returns an `_Any` sentinel**
   that is callable, subscriptable, attribute-permissive and `|`-able (needed because
   `hermes.database.models` evaluates `Mapped[...]` at runtime). Only `structlog.get_logger`,
   `pydantic_settings.BaseSettings` and `sqlalchemy.orm.DeclarativeBase` need real
   behaviour; everything else can be permissive. Verified working.
4. **Skip-on-stub instead of skip-on-ImportError.** With stubs installed, `HAS_DEPS`-style
   try/except guards become True, so DB tests would run against fakes. A collection hook
   skips `integration`-marked tests whenever any stub is active, so they neither error nor
   silently "pass".
5. **Async fallback runner.** A `pytest_pyfunc_call` hook in the root conftest runs
   coroutine tests via `asyncio.run` **only** when `pytest_asyncio` is absent. Without it
   the 5 async tests error instead of executing; with it they run locally and defer to the
   real plugin in CI.
6. **Regime filtering in scenario tests uses an injected stub regime engine for
   BULL/BEAR.** `ScenarioEngine._filter_historical_events` calls
   `regime_engine.classify(market_context=...)` without `btc_price_7d_ago`, and `BULL`/`BEAR`
   are only reachable from a 7-day change — so a `market_regime=BULL` scenario matches
   **0 events** with the real engine (measured). Engines are constructor-injected, so
   injecting a deterministic regime stub is the correct unit-test isolation; a second test
   exercises the *real* engine via a reachable regime (`EUPHORIA`, measured: 3 of 6 events).
   The BULL/BEAR gap is recorded as a known limitation in ADR-015 rather than papered over.
7. **Pin lint/format/type tool versions in the dev extra** (`ruff`, `black`, `mypy` upper
   bounds) so `black --check` and `ruff check` give the same verdict locally and in CI.
   Unpinned formatters make `--check` gates non-reproducible over time.

---

# Implementation Plan

- [ ] 1. Update `[tool.pytest.ini_options]` in `pyproject.toml`: add `pythonpath = ["src"]`
      (so `hermes` imports without `pip install -e`, which is impossible here), add
      `addopts = ["--strict-markers"]`, and declare the two new markers `unit` and
      `integration` with the descriptions from the task. Keep `asyncio_mode` and the
      existing `asyncio`/`slow` markers. In `[project.optional-dependencies].dev`, pin
      `ruff>=0.16.0,<0.17.0`, `black>=26.0.0,<27.0.0`, `mypy>=2.3.0,<3.0.0` to match the
      sandbox toolchain (decision 7).
      Files: `pyproject.toml`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/test_structure.py` — 11 tests
      pass **without** `src` on `PYTHONPATH`, and `--markers` lists `unit` and
      `integration`.

- [ ] 2. Create `tests/stubs.py` exposing `install_stubs() -> list[str]`, which registers
      lightweight `sys.modules` entries **only** for packages where
      `importlib.util.find_spec(name) is None` (never a bare try/except), and returns the
      list of names it stubbed. Cover exactly: `structlog` (+ `.stdlib`, `.processors`,
      `.dev`), `pydantic`, `pydantic_settings`, `sqlalchemy` (+ `.orm`, `.ext`,
      `.ext.asyncio`, `.dialects`, `.dialects.postgresql`, `.exc`, `.engine`), `ccxt`
      (+ `.async_support`), `aiosqlite`. Required real behaviour:
      `structlog.get_logger(**ctx)` returns a logger supporting `.bind()` and
      `.debug/.info/.warning/.error/.critical(event, **kw)` that formats `event key=value`
      and emits through `logging.getLogger("hermes.stub")`; `pydantic_settings.BaseSettings`
      subclasses instantiate from class-level defaults, accept and ignore `_env_file`, and
      override each field from `os.environ[f"{env_prefix}{FIELD}".upper()]` with
      bool/int/float coercion (`env_prefix` read from `model_config`);
      `sqlalchemy.orm.DeclarativeBase` is a real subclassable class with a permissive
      `metadata` and a kwargs-assigning `__init__`; `sqlalchemy.exc.IntegrityError` and
      `SQLAlchemyError` are real exception classes. Everything else resolves through a
      permissive `_Any` sentinel (callable, `__getitem__`, `__getattr__`, `__or__`).
      Use `/projects/sandbox/_probe/probe_stub.py` as the verified starting point.
      Files: `tests/stubs.py`
      Verify: `PYTHONPATH=$PYSP python3 -c "import sys; sys.path[:0]=['tests','src'];
      import stubs; print(stubs.install_stubs()); import hermes.database.models,
      hermes.core.config, hermes.plugins.research_engine.scenario as s;
      print(hermes.core.config.Settings(_env_file=None).log_level)"` — prints the 6+ stubbed
      package names and `INFO` with no traceback.

- [ ] 3. Rewrite `tests/conftest.py` (depends on item 2). At module top, before any hermes
      import, call `install_stubs()` and keep the result in a module-level
      `STUBBED_PACKAGES`. Then add: `pytest_report_header` returning one warning line per
      stubbed package plus a single `RUN IS PARTIALLY STUBBED — not a full verification`
      line; `pytest_collection_modifyitems` that adds `unit` to every item lacking the
      `integration` marker and attaches a `skip` marker to `integration` items while
      `STUBBED_PACKAGES` is non-empty; and `pytest_pyfunc_call` that runs coroutine test
      functions with `asyncio.run` only when `importlib.util.find_spec("pytest_asyncio")`
      is None. Keep the existing DB fixtures but drop the `try/except ImportError` guard in
      favour of `pytest.skip` when `"sqlalchemy" in STUBBED_PACKAGES`.
      Files: `tests/conftest.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/test_logging.py
      tests/test_core.py` — header shows the stub warnings, `tests/test_logging.py`'s 6 tests
      pass for real, and `tests/test_core.py`'s DB tests report `skipped` (not errored).

- [ ] 4. Strip `tests/plugins/conftest.py` down to nothing but genuinely plugin-scoped
      pytest fixtures: delete every `sys.modules` assignment, all `_mock_attr_module`
      machinery, and in particular the mocks of `hermes.core.logging`,
      `hermes.core.plugin` and the seven `hermes.plugins.research_engine.*` submodules.
      If nothing plugin-specific remains, leave only a docstring pointing at
      `tests/stubs.py`. Depends on items 2–3.
      Files: `tests/plugins/conftest.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/test_validation_content.py
      tests/plugins/test_research_features.py tests/plugins/test_exchange_monitor.py` — the
      8 content-validation tests, the 16 feature-engineer tests and
      `test_plugin_repr` (which needs the real `HermesPlugin.__repr__`) all pass.

- [ ] 5. Run the whole suite and write the true baseline into the task notes:
      `PYTHONPATH=$PYSP python3 -m pytest -q --continue-on-collection-errors 2>&1 | tail -40`.
      Record exact passed/failed/skipped counts and classify every remaining failure as
      (a) needs a real database or network → mark `integration` in item 9, or (b) genuine
      bug → fix the source or the test per items 6–10. Do not loosen an assertion and do
      not delete a test. Depends on items 1–4.
      Files: none (measurement step; append findings to
      `.agents/tasks/task-stage3e-scenario-engine/IMPLEMENTATION_PLAN.md` or the task's
      review file)
      Verify: the command completes with **0 collection errors** and a failure list that is
      fully accounted for by items 6–10.

- [ ] 6. Fix statistical significance in `CorrelationEngine.compute_correlation`: the effect
      size is currently compared against the raw baseline standard deviation, which is not a
      significance test and makes strong, well-sampled effects report
      `statistical_significance=False`. Compare against the **standard error**
      (`baseline_std_dev / sqrt(sample_size)`) instead. Verified arithmetic: the two failing
      cases become effect 10.0 vs SE 3.24 and effect 15.0 vs SE 7.07 → both significant,
      while small-sample cases still fail the `min_sample_size` gate.
      Files: `src/hermes/plugins/research_engine/correlation.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/plugins/test_correlation_engine.py`
      — all tests pass, including
      `TestStatisticalSignificance::test_significant_when_sample_and_effect_sufficient` and
      `TestMinSampleSize::test_significance_respects_custom_threshold`.

- [ ] 7. Fix `SimilarityEngine._numeric_similarity` for degenerate ranges: when
      `range_size == 0` it returns `1.0` unconditionally, so with a single historical event
      every numeric feature scores a perfect match and two completely dissimilar events
      score 0.512 instead of ~0. Return `1.0 if target_val == hist_val else 0.0` in that
      branch (min-max normalisation carries no information when the range collapses).
      Files: `src/hermes/plugins/research_engine/similarity.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/plugins/test_similarity_engine.py`
      — all tests pass, including
      `TestDifferentEvents::test_completely_different_events_low_score`.

- [ ] 8. Replace `asyncio.get_event_loop().run_until_complete(coro)` with
      `asyncio.run(coro)` in the two `run_async` helpers — on Python 3.12 there is no
      implicit loop, which is the source of the 13 `RuntimeError: There is no current event
      loop` failures. Grep for any other occurrence in `tests/` and fix those too.
      Files: `tests/test_detector_persistence.py`, `tests/test_config_cache.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/test_detector_persistence.py
      tests/test_config_cache.py` — all tests pass (previously 8 failures + skips).

- [ ] 9. Apply the `integration` marker to the tests that truly need a live database, and
      only those: `tests/test_core.py::TestModels` (the four `async def` tests that consume
      the `session` fixture). Add `unit` explicitly where a file's intent is worth stating;
      everything else is auto-marked `unit` by item 3. Confirmed by grep that no other test
      file uses `session`/`async_engine`/`session_factory`.
      Files: `tests/test_core.py` (plus any additional file identified in item 5)
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q -m unit` — passes with zero failures;
      `PYTHONPATH=$PYSP python3 -m pytest -q -m integration` — reports only skips with the
      "stubbed in sandbox" reason.

- [ ] 10. Resolve any failures still standing after items 6–9, deciding each on evidence:
      source bug → fix the source; wrong test expectation → fix the test *and* state why in
      the final report; needs real infrastructure → `integration`. Keep a running list of
      file + one-line description for the final report. Depends on item 5's classification.
      Files: as determined by item 5
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q` — 0 failed, 0 errors.

- [ ] 11. Fix the 7 `mypy src/` errors so the CI type gate can pass: `core/bus.py:221`
      (`await self._redis.ping()` returns `Any` → coerce to `bool`),
      `similarity.py:206` (`returns_map.get(e.outcome, 0.0)` with `str | None` key and
      float-typed generator), `volume_collector/persistence.py:152` and
      `event_persistence/pipeline.py:337` (`Any` returns → annotate/cast the query result),
      `market_snapshot.py:131` (`sum(closes)` is `Decimal | int`; use
      `sum(closes, Decimal("0"))` — this is a genuine `TypeError` risk, not just a type
      complaint). Also drop the three unused `[[tool.mypy.overrides]]` module entries mypy
      reports.
      Files: `src/hermes/core/bus.py`,
      `src/hermes/plugins/research_engine/similarity.py`,
      `src/hermes/plugins/research_engine/market_snapshot.py`,
      `src/hermes/plugins/volume_collector/persistence.py`,
      `src/hermes/plugins/event_persistence/pipeline.py`, `pyproject.toml`
      Verify: `PYTHONPATH=$PYSP python3 -m mypy src/` — `Success: no issues found in 56
      source files`; then `PYTHONPATH=$PYSP python3 -m pytest -q` still 0 failed.

- [ ] 12. Clean lint and formatting so the CI gates are meaningful: run
      `ruff check src/ tests/ --fix` (62 of 72 are autofixable — mostly `F401` unused
      imports and `UP017` datetime-UTC), then hand-fix the remainder (5 × `F841` unused
      variable, `F402` import shadowed by loop var, `N802` invalid function name, and the
      `F541` empty f-string), then run `PYTHONPATH=$PYSP python3 -m black src/ tests/`
      (54 files). Re-run the suite afterwards — deleting an "unused" import can change
      behaviour in a module that relies on import side effects.
      Files: across `src/` and `tests/` (54 formatted, ~20 lint-touched; no behaviour
      changes intended)
      Verify: `ruff check src/ tests/` → `All checks passed!`;
      `PYTHONPATH=$PYSP python3 -m black --check src/ tests/` → all files unchanged;
      `PYTHONPATH=$PYSP python3 -m pytest -q` → same pass count as item 10.

- [ ] 13. Create `.github/workflows/ci.yml`: a single `quality` job on
      `ubuntu-latest`, triggered by `pull_request` and `push` to `main`, with
      `permissions: contents: read`. Steps: `actions/checkout@v4`;
      `actions/setup-python@v5` with `python-version: "3.12"`, `cache: pip`,
      `cache-dependency-path: pyproject.toml`; `pip install -e '.[dev]'` (real sqlalchemy /
      pydantic / structlog, so nothing is stubbed there); then, as separate failing steps,
      `ruff check src/ tests/`, `black --check src/ tests/`, `mypy src/`, and
      `pytest tests/ -v --cov=hermes --cov-report=term-missing --cov-report=xml
      -m "unit or integration"` so integration tests run where a database is available.
      **Security constraints:** no step may print or serialise the environment — no `env`,
      `printenv`, `set`, `export -p`, `os.environ`, `dict(os.environ)`, `process.env`, and
      no read of `/proc/self/environ`; reference only specific named variables. This file
      must reach `main` through the Stage 3E pull request, never a direct push.
      Note: the integration tests use in-memory `sqlite+aiosqlite`, so no service
      containers are needed. Depends on items 11–12 (otherwise the first CI run is red).
      Files: `.github/workflows/ci.yml`
      Verify: PyYAML is not installed here, so the workflow cannot be parsed locally —
      instead run the exact gate sequence the workflow runs and the forbidden-construct
      grep, both spelled out in `ci-verify-snippet.md` next to this plan. Expected: every
      gate exits 0 and the grep prints nothing.

- [ ] 14. Write `docs/adr/ADR-016-test-execution-strategy.md` following the
      Status/Context/Decision/Consequences shape of ADR-014. Content: the sandbox has no
      PyPI access so heavy runtime deps cannot be installed; stubs in `tests/stubs.py` make
      pure-logic tests genuinely executable; the `unit` vs `integration` split and the
      skip-when-stubbed rule; CI as the authoritative verification gate because it installs
      the real libraries; the honest risk statement that a stubbed run proves algorithm
      logic but proves nothing about SQLAlchemy mapping, pydantic validation or structlog
      rendering; and the sandbox invocation quirk (`PYTHONPATH=$PYSP python3 -m pytest`)
      plus the fact that every stubbed run prints a per-package warning header.
      Files: `docs/adr/ADR-016-test-execution-strategy.md`
      Verify: `ls docs/adr/ADR-016-test-execution-strategy.md` and re-run
      `ruff check src/ tests/` (unchanged); the ADR is prose, so the gate is that items
      12–13 still pass.

- [ ] 15. Fix the two `custom_filters` bugs in `scenario.py` found by execution (measured:
      `create_burn_scenario(burn_pct=5.0)` matches **0 of 5** real burn events, and
      `create_unlock_scenario(investor_type="vc")` matches **0 of 5** unlock events even
      when `raw_data={"investor_type": "vc"}`). Two minimal changes, no API change:
      in `_filter_historical_events`, resolve a `custom_filters` key against the
      `FeatureVector` attribute first and fall back to `event.event.raw_data` before
      rejecting the event; and stop injecting `burn_pct` into `custom_filters` in
      `create_burn_scenario` (a magnitude is not a categorical feature and no feature vector
      or data source carries that key, so it can only ever filter everything out). Leave the
      public API, dataclasses and factory signatures untouched — architecture freeze.
      Files: `src/hermes/plugins/research_engine/scenario.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/plugins/` after item 16 —
      the two regression tests
      (`test_burn_scenario_matches_burn_events`, `test_unlock_scenario_filters_by_investor_type`)
      pass and no previously passing research-engine test regresses.

- [ ] 16. Create `tests/plugins/test_scenario_engine.py` (depends on items 3–4 and 15),
      following `tests/plugins/test_replay_engine.py` for structure: module docstring
      declaring the NO LLM zone, `_make_*` helper factories, and one test class per concern.
      Build the engine with the real `SimilarityEngine`, `ConfidenceEngine`,
      `EventImpactEngine`, `CorrelationEngine(min_sample_size=5)`, `ExplanationBuilder`, and
      inject either the real `MarketRegimeEngine` or a deterministic regime stub depending on
      the case (decision 6). Cover, with expectations grounded in measured values:
      basic Binance listing in a bull market via a stubbed regime engine
      (8 matching events, `win_rate == 100.0`, `risk_assessment == "low"`,
      `pump_pct == 100.0`, 8 similar events);
      no matching events (`matching_events == 0`, `probability_distribution.sample_size == 0`,
      no exception, and confidence strictly lower than the many-match case — measured
      0.550 vs 0.684, so assert the ordering and `0.5 < c < 0.6`, not an arbitrary `< 0.3`);
      many matches (60 events → confidence ≈ 0.684, strictly greater than the single-match
      0.573 and the zero-match 0.550);
      all four factories `create_listing_scenario` / `create_unlock_scenario` /
      `create_burn_scenario` / `create_mainnet_scenario` (name strings, `event_type`,
      `exchange_tier == 1` for binance, `custom_filters` contents);
      `_assess_risk` at all four levels (`-5/0 → low`, `-20/0 → medium`, `-35/0 → high`,
      `-60/0 → extreme`) plus one end-to-end `extreme` through `run_scenario` using −60%
      dump events;
      `run_batch_scenarios` (2 scenarios → 2 results, order preserved);
      `compare_scenarios` (all five keys, correct winners, and the empty-input contract
      returning `None`s and empty lists);
      filters for exchange, regime, sector and tier independently **and** combined, driving
      `_filter_historical_events` directly for the independent cases and `run_scenario` for
      the combined one, including a real-`MarketRegimeEngine` regime filter via
      `funding_rates={"btc_24h_change": 20.0}` → `EUPHORIA` (measured: 3 of 6 events match);
      edge cases: empty historical list, a single match, and all outcomes identical;
      and a `TestNoLLMCalls` class mirroring `test_replay_engine.py`'s three AST/string
      scans, retargeted at `src/hermes/plugins/research_engine/scenario.py`.
      Files: `tests/plugins/test_scenario_engine.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/plugins/test_scenario_engine.py -v`
      — every test passes (no skips, no xfails); then
      `PYTHONPATH=$PYSP python3 -m pytest -q` — whole suite still 0 failed.

- [ ] 17. Write `docs/adr/ADR-015-scenario-engine.md` in the ADR-014 style, documenting:
      why what-if simulation is valuable (analogy over prediction, no LLM, reproducible);
      how scenarios are matched (event-type gate, then exchange/tier, regime via the
      injected `MarketRegimeEngine`, sector, blockchain, market-cap category, ±30% token-age
      band, and `custom_filters` resolved against the feature vector then `raw_data`);
      how confidence degrades as matches thin out (`ConfidenceEngine`'s
      `log2(n+1)/log2(100)` sample-size factor at weight, with the measured 0.550 → 0.573 →
      0.684 ladder for 0 → 1 → 60 matches);
      how risk is assessed (severity-ordered `max_loss` / `dump_pct` thresholds for
      low/medium/high/extreme);
      the known limitation that `market_regime=BULL`/`BEAR` cannot match under the real
      regime engine because `run_scenario` does not supply `btc_price_7d_ago`, with
      plumbing that value through as the named follow-up;
      and the future path to user-defined scenarios over an API (validated
      `ScenarioDefinition` payloads, persisted scenario library, `compare_scenarios` as the
      response shape).
      Files: `docs/adr/ADR-015-scenario-engine.md`
      Verify: `ls docs/adr/ADR-015-scenario-engine.md`; gate remains items 12–13's command
      sequence passing.

- [ ] 18. Final full verification, then commit to `feature/stage3e-scenario-engine` (do not
      push). Run the complete gate and capture the exact numbers for the final report:
      `ruff check src/ tests/`, `PYTHONPATH=$PYSP python3 -m black --check src/ tests/`,
      `PYTHONPATH=$PYSP python3 -m mypy src/`,
      `PYTHONPATH=$PYSP python3 -m pytest -q` (record passed/failed/skipped), and
      `PYTHONPATH=$PYSP python3 -m pytest -q -m unit` / `-m integration` separately. Also
      delete the throwaway `/projects/sandbox/_probe/` directory. Commit the deliverables:
      `pyproject.toml`, `tests/stubs.py`, `tests/conftest.py`, `tests/plugins/conftest.py`,
      `tests/plugins/test_scenario_engine.py`, the bug-fixed `src/` files, the lint/format
      diff, `.github/workflows/ci.yml`, `docs/adr/ADR-015-scenario-engine.md`,
      `docs/adr/ADR-016-test-execution-strategy.md`, and the Stage 3E task-state file
      `.agents/tasks/task-stage3e-scenario-engine/features/FEAT-002.json` (matching the
      existing `chore: mark FEAT-00x as completed` convention).
      Files: git commit only
      Verify: `git status --short` shows no unstaged deliverables and
      `git log --oneline -3` shows the new commits on
      `feature/stage3e-scenario-engine`; the recorded pytest line shows 0 failed and 0
      errors.

## Final report must state (per the task)

1. Exact pytest passed / failed / skipped counts from item 18 — measured, never inferred.
2. Every genuine bug found and fixed, with file and one-line description. Already confirmed
   by execution: correlation significance (item 6), similarity degenerate range (item 7),
   `asyncio.get_event_loop()` test helpers (item 8), the 5 mypy correctness issues
   incl. `Decimal`/`int` `sum()` (item 11), scenario `custom_filters` burn/investor_type
   (item 15), plus first-party module mocking in `tests/plugins/conftest.py` (item 4).
3. `ruff check src/ tests/` result.
4. `mypy src/` result.
5. Sandbox-executable vs CI-only split: `unit` runs here; `integration` is only
   `tests/test_core.py::TestModels` (real SQLAlchemy mapping against
   `sqlite+aiosqlite`), skipped here because SQLAlchemy is stubbed.
6. An honest statement: algorithm logic in the research engines is now genuinely executed
   and asserted; ORM mapping, pydantic validation, structlog rendering, ccxt calls and
   anything else touching a stubbed package remain unverified until CI runs with the real
   dependencies installed.

---

# Execution results (measured, not inferred)

Commands, all run from the repo root with
`export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages`.

| Gate | Before | After |
| --- | --- | --- |
| `PYTHONPATH=$PYSP python3 -m pytest -q` | 651 collected: 509 passed, **121 failed**, 21 skipped, **1 collection error** | 738 collected: **733 passed, 0 failed, 5 skipped, 0 errors** |
| `ruff check src/ tests/` | 72 errors (77 after re-count with the new files) | `All checks passed!` |
| `PYTHONPATH=$PYSP python3 -m black --check src/ tests/` | 54 files to reformat | 90 files unchanged |
| `PYTHONPATH=$PYSP python3 -m mypy src/` | 7 errors | `Success: no issues found in 56 source files` |
| `pytest -q -m unit` | n/a (markers did not exist) | 733 passed, 5 deselected |
| `pytest -q -m integration` | n/a | 5 skipped, 733 deselected (reason names the stubbed packages) |

`tests/plugins/test_scenario_engine.py` alone: **61 tests, all passing**, no skips,
no xfails.

## Failure classification from item 5 (after items 1–4, 10 failures remained)

| Failure | Cause | Resolution |
| --- | --- | --- |
| `test_correlation_engine` significance x2 | source bug | item 6, `correlation.py` |
| `test_similarity_engine` degenerate range | source bug | item 7, `similarity.py` |
| `test_research_notebook::test_no_llm_imports_in_notebook` | wrong test: substring scan forbids `"llm"`, which every NO LLM ZONE docstring contains. Previously "passed" only because the module was a MagicMock. | retargeted to the AST + provider-name scan used by `test_replay_engine.py` |
| `test_research_search` x2 | stub fidelity: SQLAlchemy column comparisons must yield expressions, not bools | added ordering operators to the `_Any` sentinel |
| `test_research_engine::test_capture_snapshot_*` | wrong test: patched `market_snapshot.ccxt`, which never existed (the import is function-local); only worked against the mocked module | patch target changed to `ccxt.async_support` (valid with real ccxt too) |
| `test_research_engine::test_persist_event_idempotent` | wrong test: incomplete mock, `session.execute` unset so `scalar_one_or_none()` returned a coroutine. Also needed the real `IntegrityError(statement, params, orig)` signature. | mock completed; `sqlalchemy.exc.StatementError` stub given the real constructor |
| `test_database_session::test_dispose_engine_resets_state` | `asyncio.coroutine`, removed in Python 3.11 | `AsyncMock` |
| `test_message_bus::test_stop_cancels_tasks_and_closes_redis` | `asyncio.gather()` needs an awaitable; a bare `AsyncMock` is not one | small `_AwaitableTask` helper with a spyable `cancel()` |

No assertion was loosened and no test was deleted.

## Deviations from the plan

- **Item 6** used **2** standard errors, not 1. At 1 SE,
  `test_not_significant_when_effect_small` fails: its effect is 0.25 against an
  SE of 0.131. 2 SE (~95% confidence, the conventional bar) satisfies all four
  significance tests on their real numbers: significant cases are 10.0 vs 6.49
  and 15.0 vs 14.14; the small-effect case is 0.25 vs 0.262.
- **Item 9** marks all of `tests/test_core.py::TestModels` `integration`, not only
  the four `async def` tests: `test_all_tables_defined` reads
  `Base.metadata.tables`, which requires the real declarative mapping.
- **Item 12** hand-fixes included one rename (`FeatureVector_with_id` ->
  `feature_vector_with_id`, N802; not exported in `__all__`, no external callers)
  and removing a redundant `get_exchange_config()` call in
  `historical_collector/collector.py` — `create_exchange_instance()` performs the
  same lookup and validation, so behaviour is unchanged.
- **Item 16** asserts `matching_events == 8` and `confidence ≈ 0.622` for the
  basic case (measured); the 0.550 / 0.573 / 0.684 ladder is asserted separately.
