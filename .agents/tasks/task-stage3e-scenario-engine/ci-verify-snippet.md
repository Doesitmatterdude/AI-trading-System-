# Item 13 verification detail

PyYAML is **not** installed in this sandbox, so the workflow file cannot be parsed locally.
Verify it instead by (a) running the exact gate sequence the workflow runs, and (b) grepping
for forbidden environment-dumping constructs.

```bash
export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages

# (a) same gates, same order as ci.yml
ruff check src/ tests/ \
  && PYTHONPATH=$PYSP python3 -m black --check src/ tests/ \
  && PYTHONPATH=$PYSP python3 -m mypy src/ \
  && PYTHONPATH=$PYSP python3 -m pytest -q -m "unit or integration"

# (b) security scan of the workflow — must print nothing
grep -nE 'printenv|export -p|os\.environ|dict\(os\.environ\)|process\.env|/proc/self/environ|run:[[:space:]]*(env|set)[[:space:]]*$' \
  .github/workflows/ci.yml
```

Expected: every gate exits 0, and the grep produces no output.
