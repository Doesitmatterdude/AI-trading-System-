# ADR-016: Test Execution Strategy

## Status

Accepted

## Context

The Hermes test suite could not be executed. The development sandbox has no PyPI
access, so the heavy runtime dependencies declared in `pyproject.toml`
(`sqlalchemy`, `pydantic`, `pydantic-settings`, `structlog`, `ccxt`, `aiosqlite`,
`pandas`, `redis`, ...) cannot be installed. Because `hermes` modules import those
packages at module scope, `import hermes.*` failed and nothing ran.

The workaround that had grown up around this was worse than the problem.
`tests/plugins/conftest.py` replaced **Hermes's own modules** — `hermes.core.logging`,
`hermes.core.plugin` and seven `hermes.plugins.research_engine.*` submodules — with
`MagicMock` objects in `sys.modules`. Consequences measured before this change:

- Roughly 40 tests asserted against `MagicMock` attributes instead of production
  code, so they passed no matter what the source did. For example
  `test_no_llm_imports_in_notebook` was reading the source of a mock, and a
  `persistence` test's incomplete mock hid a live code path.
- The `sys.modules` mutation leaked into unrelated test files, making results
  order-dependent.
- The first full run that completed reported **651 collected, 509 passed, 121
  failed, 21 skipped, 1 collection error**.

A probe established the key fact: **every hermes module imports cleanly under
third-party stubs alone**, including `hermes.database.models`, which evaluates
`Mapped[...]` annotations at runtime. No first-party mocking was ever necessary.

## Decision

### 1. Stub third-party packages only, in one place

`tests/stubs.py` exposes `install_stubs() -> list[str]`, called from the root
`tests/conftest.py` before any hermes import (the root conftest is the earliest
hook available). It provides minimal stand-ins for `structlog`, `pydantic`,
`pydantic_settings`, `sqlalchemy` (with `.orm`, `.ext.asyncio`,
`.dialects.postgresql`, `.exc`, `.engine`), `ccxt` (with `.async_support`) and
`aiosqlite`.

Hermes's own modules are **never** stubbed. Tests always run production code.

### 2. Stub only when the real package is genuinely absent

Presence is detected with `importlib.util.find_spec(name) is None`, never a bare
`try/except ImportError`. A broken real installation must surface as an error, not
be silently replaced by a fake. In CI, where `pip install -e '.[dev]'` provides
the real libraries, `install_stubs()` returns an empty list and `tests/stubs.py`
is inert.

### 3. Stub shape: permissive sentinel, with real behaviour only where needed

Stub modules resolve unknown attributes to an `_Any` sentinel that is callable,
subscriptable, attribute-permissive, `|`-able (for runtime `Mapped[...]`
evaluation) and orderable (SQLAlchemy column comparisons yield expressions, not
booleans). Real behaviour is implemented only where test logic depends on it:

- `structlog.get_logger(**ctx)` returns a logger supporting `.bind()` and the
  five level methods, rendering `event key=value` through
  `logging.getLogger("hermes.stub")`.
- `pydantic_settings.BaseSettings` populates fields from class defaults, accepts
  and ignores `_env_file`, and applies `os.environ` overrides using
  `model_config["env_prefix"]` with bool/int/float coercion.
- `sqlalchemy.orm.DeclarativeBase` is a real subclassable class with a permissive
  `metadata` and a kwargs-assigning `__init__`.
- `sqlalchemy.exc.SQLAlchemyError` / `StatementError` / `IntegrityError` are real
  exception classes with the real `(statement, params, orig)` constructor.

### 4. `unit` vs `integration`, with skip-on-stub

Two markers are declared in `pyproject.toml` (with `--strict-markers`):

- `unit` — pure-logic tests with no external infrastructure. Applied
  automatically by `pytest_collection_modifyitems` to anything not marked
  `integration`.
- `integration` — requires real dependencies. Currently only
  `tests/test_core.py::TestModels`, which exercises the real SQLAlchemy
  declarative mapping against `sqlite+aiosqlite`.

Skipping is keyed on **stub activity, not on ImportError**. With stubs installed,
`try/except ImportError` availability probes succeed, so a database test would
otherwise "run" against fakes and report a meaningless pass. Instead, while
`STUBBED_PACKAGES` is non-empty every `integration` item gets a skip marker with a
reason naming the stubbed packages. They skip cleanly; they never error.

### 5. Async fallback runner

`pytest-asyncio` is not installable in the sandbox. A `pytest_pyfunc_call` hook in
the root conftest runs coroutine tests with `asyncio.run` **only** when
`importlib.util.find_spec("pytest_asyncio")` is `None`, deferring entirely to the
real plugin in CI. Most async paths in the suite are already driven by local
`run_async()` helpers; those were switched from the removed
`asyncio.get_event_loop().run_until_complete(...)` to `asyncio.run(...)` for
Python 3.12.

### 6. Every stubbed run says so, loudly

`pytest_report_header` prints one line per stubbed package plus:

```
WARNING: RUN IS PARTIALLY STUBBED - not a full verification.
```

A fully faithful run instead prints `dependencies: all real packages present`. A
stubbed run can therefore never be mistaken for a verified one, in a log or in a
screenshot.

### 7. CI is the authoritative gate

`.github/workflows/ci.yml` installs the real dependencies and runs, as separate
failing steps, `ruff check src/ tests/`, `black --check src/ tests/`, `mypy src/`
and `pytest -m "unit or integration"`. Formatter and type-checker versions are
pinned in the `dev` extra (`ruff`, `black`, `mypy` upper bounds) so `--check`
gates give the same verdict locally and in CI; unpinned formatters make those
gates non-reproducible over time.

## Local Invocation Quirk

The `pytest` / `mypy` / `black` console shims in the sandbox are broken: the pyenv
3.12.13 interpreter resolves `sys.prefix` to `/usr`, so the shims cannot find
their own packages. Invoke them as modules with pyenv's site-packages on
`PYTHONPATH`:

```bash
export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages

PYTHONPATH=$PYSP python3 -m pytest -q
PYTHONPATH=$PYSP python3 -m mypy src/
PYTHONPATH=$PYSP python3 -m black --check src/ tests/
ruff check src/ tests/            # standalone binary, no PYTHONPATH needed
```

`pythonpath = ["src"]` in `[tool.pytest.ini_options]` makes `hermes` importable
without `pip install -e`, which is impossible offline.

## Honest Risk Statement

A stubbed run proves **algorithm logic**: similarity scoring, regime
classification, confidence computation, correlation statistics, impact profiling,
explanation building, scenario filtering, detector state machines, content
validation. Those tests execute real production code and real assertions.

A stubbed run proves **nothing** about:

- SQLAlchemy declarative mapping, table definitions, query construction or
  transaction behaviour.
- pydantic / pydantic-settings validation, coercion and `.env` loading.
- structlog processor chains and rendered output format.
- ccxt exchange interaction, and anything else that touches a stubbed package.

Those are verified only when CI installs the real dependencies. Treat a green
sandbox run as necessary, not sufficient.

**Known CI risk (documented, not solved):** `pip install -e '.[dev]'` pulls
`pandas-ta>=0.3.14b1`, which has a history of build failures on modern
toolchains. It could not be tested here because there is no PyPI access. If the
first CI run dies during dependency installation, that is the most likely cause.

## Consequences

**Positive:**

- The suite actually runs offline: 121 failures and 1 collection error became 0.
- Tests assert against production code, so a source bug can no longer be masked
  by a mock. Fixing the mocking exposed several real defects (correlation
  significance, similarity degenerate range, `sum()` over `Decimal`, scenario
  `custom_filters`).
- Stub activity is centralised, explicit and announced.
- Database-dependent tests skip with a clear reason instead of erroring or
  fake-passing.
- The same commands run locally and in CI.

**Negative:**

- `tests/stubs.py` is code that must be maintained alongside the real
  dependencies' APIs; a stub can drift from reality.
- A newly stubbed API surface may need a small addition to `tests/stubs.py` before
  a new test can run offline.
- Local green is a weaker signal than CI green, and that distinction has to be
  respected by anyone reading a test report.

**Neutral:**

- `asyncio_mode = "auto"` emits an "Unknown config option" warning locally because
  `pytest-asyncio` is absent; the setting is correct for CI.
- Only one test class is currently `integration`. As real database coverage grows,
  the marker (not the stub layer) is where it belongs.
