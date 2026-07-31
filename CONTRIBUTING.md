# Contributing

## Read this first: the local test commands are not the obvious ones

The `pytest`, `mypy` and `black` **console scripts are broken** in the offline
development sandbox. The pyenv 3.12.13 interpreter resolves `sys.prefix` to `/usr`,
so each shim looks for its packages in the wrong place and fails. Invoke them as
modules with pyenv's `site-packages` on `PYTHONPATH` instead:

```bash
export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages

PYTHONPATH=$PYSP python3 -m pytest -q
PYTHONPATH=$PYSP python3 -m mypy src/
PYTHONPATH=$PYSP python3 -m black --check src/ tests/ scripts/
ruff check src/ tests/ scripts/          # standalone binary, no PYTHONPATH needed
python3 scripts/validate_ast.py          # no PYTHONPATH needed
PYTHONPATH=$PYSP python3 scripts/check_migration_parity.py
```

`pythonpath = ["src"]` in `[tool.pytest.ini_options]` makes `hermes` importable
without `pip install -e`, which is impossible offline.

**On a normal machine with network access**, install properly and use the plain
commands:

```bash
pip install -e '.[dev]'
pytest -q && ruff check src/ tests/ scripts/ && black --check src/ tests/ scripts/ && mypy src/
```

### Two quirks that are not your fault

1. **The first `pytest` run in a fresh shell may fail** with:

   ```
   ImportError: cannot import name 'TypeAlias' from 'typing' (/usr/lib64/python3.9/typing.py)
   ```

   A stale Python 3.9 leaks onto the path. **Re-run the command**; it passes. This
   is not caused by your change.

2. **`asyncio_mode` warning.** Every local run prints:

   ```
   PytestConfigWarning: Unknown config option: asyncio_mode
   ```

   `pytest-asyncio` is not installable offline. The setting is correct for CI. The
   root `conftest.py` runs coroutine tests with `asyncio.run` only when
   `pytest_asyncio` is genuinely absent.

## The expected baseline

Any change must leave all of these exactly as they are or better:

| Check | Expected output |
|-------|-----------------|
| `pytest -q` | `1157 passed, 5 skipped, 1 warning` |
| `ruff check src/ tests/ scripts/` | `All checks passed!` |
| `black --check src/ tests/ scripts/` | `124 files would be left unchanged.` |
| `mypy src/` | `Success: no issues found in 67 source files` |
| `scripts/validate_ast.py` | `OK: all 124 Python files parse` |
| `scripts/check_migration_parity.py` | `OK: migrations create every table, column, index and named unique constraint the ORM declares (26 tables)` |

**Run the full suite, every time.** Do not run a subset and infer the rest.

**Never get to green by weakening a test.** Do not loosen an assertion, delete a
test, or add a skip to make a failure go away. If a test fails, either your change
is wrong or the test found a real bug in the source — fix the source and say so in
the commit message.

## Understand what a green local run does and does not prove

Local runs are **partially stubbed** (ADR-016, TD-18). The header says so:

```
WARNING: stubbed third-party package: sqlalchemy
WARNING: RUN IS PARTIALLY STUBBED - not a full verification.
```

`tests/stubs.py` substitutes `structlog`, `pydantic`, `pydantic_settings`,
`sqlalchemy`, `ccxt` and `aiosqlite` when — and only when —
`importlib.util.find_spec` proves the real package absent.

- A stubbed run **proves** algorithm logic and control flow: similarity scoring,
  regime classification, confidence, correlation, impact, explanation building,
  scenario filtering, detector state machines, and the composition root's wiring,
  ordering, shutdown and disposal.
- A stubbed run **proves nothing** about real SQLAlchemy mapping or transactions,
  pydantic validation and `.env` loading, structlog output format, or CCXT
  responses.

CI is the authoritative gate, because it installs the real packages. Treat local
green as necessary, not sufficient. A faithful run prints
`dependencies: all real packages present` instead.

**Hermes's own modules are never stubbed.** If you find yourself putting a
`MagicMock` into `sys.modules` for a `hermes.*` module, stop and read ADR-016 —
that approach was removed because roughly 40 tests were asserting against mocks and
passing regardless of what the source did.

## Adding a database model

Migration parity is enforced statically and by 54 tests. A model added without a
migration **fails CI**. That check exists because Alembic once created 12 of the 26
tables the ORM declared (TD-02).

After changing `src/hermes/database/models.py`, add the matching Alembic revision
and confirm:

```bash
PYTHONPATH=$PYSP python3 scripts/check_migration_parity.py
PYTHONPATH=$PYSP python3 -m pytest tests/test_migration_parity.py -q   # 54 passed
```

Both `upgrade()` and `downgrade()` are required: CI asserts `alembic downgrade base`
leaves zero tables and that re-`upgrade head` works.

## Markers

Two markers, with `--strict-markers`:

- `unit` — pure logic, no external infrastructure. Applied automatically to
  anything not marked `integration`.
- `integration` — needs real dependencies. **Skipped** while any package is
  stubbed, so it can never fake-pass against a stub.

Do not add an availability probe of the form `try: import sqlalchemy / except
ImportError: skip`. Under stubs the import succeeds and the test runs against a
fake. Mark it `integration` instead.

## Secrets

- Never commit a real credential. `.env` is gitignored; `.env.example` holds
  placeholders only.
- **Never log settings**, a settings dump, or any `*_api_key` field.
  `Settings.model_dump()` *does* contain the key — `tests/llm/test_secret_hygiene.py`
  asserts that explicitly to keep the risk visible. The protection is that nothing
  logs it, and `test_no_llm_module_logs_settings` enforces it by source inspection.
- Redact credentials in `__repr__`. Use the `REDACTED` constant from
  `hermes.llm.provider`.
- Do not add a step to `.github/workflows/ci.yml` that echoes the environment: no
  `env`, `printenv`, `set`, `export -p`, no `os.environ` dumps, no
  `/proc/self/environ`.

## Commits and branches

- Conventional commit prefixes: `feat:`, `fix:`, `test:`, `docs:`, `chore:`,
  `refactor:`.
- Branch from the current remote `main`. **Do not diff against local `main`** —
  it goes stale; it was 72 commits behind at the time of writing (TD-26). Use
  `origin/main` or the branch's merge base.
- Never commit to `main` directly. Open a pull request.
- Record any new defect you find but do not fix in `TECH_DEBT.md`, with severity
  (`P0` blocks deployment, `P1` real defect, `P2` cost of ownership), the evidence
  that proves it, why it was not fixed, and the fix.
- Architectural decisions go in `docs/adr/` as a numbered ADR.

## Reporting a result honestly

This project is strict about the difference between checked and assumed. When you
report a result, label it:

- **VERIFIED HERE** — you ran the command and observed the output. Quote both.
- **VERIFIED BY CI (pending)** — a CI job checks it; the run has not been observed.
- **BLOCKED** — you could not run it. Say what would verify it and where the
  command lives.

Never write a number you did not measure. `REALITY_CHECK_REPORT.md`,
`REALITY_CHECK.md` and `VERIFICATION_CHECKLIST.md` all follow this convention;
match it.
