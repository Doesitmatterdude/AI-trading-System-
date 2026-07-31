# Support

Hermes is pre-release software with **no tagged version** and no support
commitment. There is no SLA. Eight of fourteen production-validation phases have
never run — read `REALITY_CHECK_REPORT.md` before relying on it for anything.

## Before opening an issue

Most problems reported so far are one of these five.

### 1. `pytest` / `mypy` / `black` "not found" or import errors

The console shims are broken in the offline sandbox: the pyenv 3.12.13 interpreter
resolves `sys.prefix` to `/usr`. Invoke them as modules:

```bash
export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages
PYTHONPATH=$PYSP python3 -m pytest -q
```

Full detail in `CONTRIBUTING.md`.

### 2. `ImportError: cannot import name 'TypeAlias' from 'typing'`

```
ImportError: cannot import name 'TypeAlias' from 'typing' (/usr/lib64/python3.9/typing.py)
```

A stale Python 3.9 leaks onto the path on the first run in a fresh shell.
**Re-run the command.** Not a code defect.

### 3. `PytestConfigWarning: Unknown config option: asyncio_mode`

Expected offline. `pytest-asyncio` is not installable without PyPI; the setting is
correct for CI. Harmless.

### 4. `docker compose up` fails to parse `docker-compose.yml`

You need **Compose ≥ 2.24** for `env_file: required: false` (TD-08):

```bash
docker compose version
```

Below 2.24, install Compose from Docker's own apt repository.

### 5. Binance returns HTTP 451, or the collector finds nothing

`451` means your IP is **geo-blocked** — Binance blocks US ranges, including US AWS
regions. Check:

```bash
curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 https://api.binance.com/api/v3/ping
```

`200` fine, `451` wrong region, `000` no egress. See `docs/DEPLOYMENT_AWS.md` §0.

## Diagnosing a failure

`scripts/reality_check.sh` returns one exit code per phase, so a failure localises
immediately:

| Exit | Phase | Checklist |
|------|-------|-----------|
| `2` | preconditions not met | — |
| `10` | startup / infrastructure | 2.1–2.17 |
| `20` | 24-hour run | 3.1–3.10 |
| `30` | database verification | 4.1–4.9 |
| `40` | recovery, no duplicates | 5.1–5.10 |
| `50` | chaos | 6.1–6.11 |
| `60` | performance | 7.1–7.11 |

Artefacts land in `reality-check-<timestamp>/`: `SUMMARY.txt`, `run-hermes.log`,
`run-samples.csv`, `memory-growth.txt`. Targeted checks:

```bash
python3 scripts/validate_ast.py            # every file parses
python3 scripts/check_migration_parity.py  # ORM vs Alembic, static
python3 scripts/verify_schema.py           # live schema vs ORM
python3 scripts/verify_redis.py            # RedisStreamsBus vs real Redis
scripts/verify_data_integrity.sh           # FKs, duplicates, NULLs, timestamps
python3 scripts/smoke_binance.py --exchange binance --timeout 60
```

`smoke_binance.py` exit `75` means the network flaked — retry. Exit `1` is a real bug.

## Reporting a bug

Include:

1. The **exact command** and its **full output**, not a paraphrase.
2. Whether the run was stubbed. The header says: a stubbed run prints
   `WARNING: RUN IS PARTIALLY STUBBED`, a faithful one prints
   `dependencies: all real packages present`. This changes what your result means.
3. `git rev-parse HEAD` and the branch.
4. `python3 --version`, `docker compose version`, PostgreSQL and Redis versions.
5. The relevant `reality-check-*/` artefacts if a phase failed.

Please check `TECH_DEBT.md` first — 28 items are already recorded with severity,
evidence and the intended fix. If your issue is one of them, say which; that is
still useful, because it tells us the item is being hit in practice.

**Never paste a credential** into an issue. Redact API keys, connection strings and
tokens. If you believe you have committed a secret, treat it as compromised and
rotate it before reporting.

## Security issues

**Do not open a public issue for a vulnerability.** Report it privately to the
maintainers.

Known and already documented, so not worth a report:

- The container runs as **root**; Redis is unauthenticated; PostgreSQL and Redis
  ports are published to the host (TD-24, P1).
- Default credentials `hermes:hermes` in three files (TD-16).
- `Settings.model_dump()` contains API keys. Nothing logs it, and
  `tests/llm/test_secret_hygiene.py` asserts both facts.

## What is not supported

- Any deployment of Stage 4B — it is not merged (TD-27).
- Telegram notifications — Stage 5 is not built, though `.env.example` advertises
  two settings for it (TD-25).
- **More than one collector process.** Duplicate suppression is a read-then-write
  probe (TD-20); two replicas can both insert the same event.
- Any PostgreSQL other than 16, or Python below 3.12.
- Automated trading. Hermes detects and explains; it does not trade, and by design
  all decisions require human approval.
