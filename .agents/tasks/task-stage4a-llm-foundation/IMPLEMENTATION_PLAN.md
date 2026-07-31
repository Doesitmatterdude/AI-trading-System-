# Implementation Plan — Stage 4A: LLM Foundation (cost-control layer)

## Verified environment facts (measured, not assumed)

- Branch to create: `feature/stage4a-llm-foundation` off `feature/stage3e-scenario-engine`.
- `network_mode: INTEGRATIONS_ONLY`. **PyPI is unreachable — never run `pip install`.**
- Console shims for `pytest` / `mypy` / `black` are broken (pyenv 3.12.13 resolves `sys.prefix`
  to `/usr`). Canonical local commands, per `docs/adr/ADR-016-test-execution-strategy.md`:

  ```bash
  export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages
  PYTHONPATH=$PYSP python3 -m pytest -q                  # tests
  PYTHONPATH=$PYSP python3 -m mypy src/                  # types
  PYTHONPATH=$PYSP python3 -m black --check src/ tests/   # format
  ruff check src/ tests/                                  # lint (standalone binary)
  ```

- **Baseline measured in this sandbox before any change: `733 passed, 5 skipped, 1 warning`**
  (the warning is the known `asyncio_mode` config warning; `pytest-asyncio` is absent locally).
  ruff clean, black clean (90 files), mypy clean (56 files). Do not regress this.
- `tests/stubs.py` stubs **third-party packages only**, gated on `importlib.util.find_spec`:
  `structlog`, `pydantic`, `pydantic_settings`, `sqlalchemy`, `ccxt`, `aiosqlite`. Hermes's own
  modules are never stubbed. Stage 4A introduces **no new third-party runtime dependency**, so
  `tests/stubs.py` needs no change — verify this explicitly in the final item.
- Constraint discovered by reading `tests/stubs.py::_StubBaseSettings`: the offline settings stub
  supports **scalar fields only** (`str` / `int` / `float` / `bool`, coerced from the default's
  type) and supports **no pydantic validators**. Therefore every new setting must be a scalar, and
  list-shaped settings must be comma-separated strings parsed by the consuming module — exactly the
  existing precedent `historical_collector_intervals: str = "15m,30m,1h,4h,24h,7d"`.
- Existing `NO LLM ZONE` tests (`tests/plugins/test_impact_engine.py`,
  `test_correlation_engine.py`, `test_explainability_engine.py`, `test_audit_trail.py`,
  `test_replay_engine.py`, `test_scenario_engine.py`, `test_source_reliability_engine.py`,
  `test_research_notebook.py`) AST-scan **only their own module's source** via
  `inspect.getsource(module)`. No test walks the whole `src/` tree. Creating `src/hermes/llm/`
  therefore cannot trip them — provided nothing under `src/hermes/plugins/research_engine/`
  is touched. It must not be.

## Design decisions (no design document was supplied; each decided here, with rationale)

1. **Mirror `src/hermes/core/bus.py` / ADR-002 exactly: ABC + zero-dependency implementation +
   real backends.** `LLMProvider` (ABC) → `MockProvider` (deterministic, zero cost) →
   `AnthropicProvider` / `OpenAIProvider`. Rationale: the codebase already proved this shape works
   for Redis (`MessageBus` → `InMemoryBus` → `RedisStreamsBus`), including the "import the SDK
   inside the method that needs it" trick that keeps the package importable offline.

2. **Module dependency order is one-way to avoid import cycles:**
   `router.py` (imports nothing from the package) ← `provider.py` ← {`prompts.py`, `cache.py`,
   `budget.py`}. Consequence: `ModelTier`, `TaskType` and `CallContext` are defined in
   `router.py` (as the task requires for `ModelTier`/`TaskType`) and imported by `provider.py`
   for the `LLMRequest` fields. `compute_cache_key()` lives in `provider.py` because it is a
   property of the request; `cache.py` imports it rather than re-deriving it, so request keys and
   cache keys can never diverge.

3. **The context guard is enforced by a template method, not by convention.** `LLMProvider.complete()`
   is *concrete* and `final`-by-docstring: it validates the call context, then delegates to the
   abstract `_complete()`. Subclasses implement `_complete()` only. Rationale: the requirement is
   "make that structurally impossible, not merely documented" — if the guard lived in each
   subclass, a future provider could omit it. `ModelRouter.route()` performs the same check, so a
   caller is refused at routing time *and* at call time.

4. **Tier mapping — LARGE is unreachable by default:**
   `RENDER_EXPLANATION → SMALL`, `SUMMARIZE → SMALL`, `RISK_NARRATIVE → SMALL`,
   `PROBABILITY_REASONING → MEDIUM`, `REPORT_GENERATION → MEDIUM`. Rationale: Stage 3C's
   `ExplanationBuilder.build_composite_explanation()` already produces `conclusion`, `confidence`,
   `supporting_evidence`, `counter_evidence`, `risk_factors`, `assumptions`, `data_quality`,
   `sample_size` — the reasoning is *already done deterministically*. Rendering, summarising and
   narrating pre-computed `risk_factors` are transcription tasks, and transcription is what small
   models are for. Only `PROBABILITY_REASONING` (weighing several engine outputs against each
   other) and `REPORT_GENERATION` (long multi-section coherence) start at MEDIUM. LARGE is
   reachable **only** via escalation, which is asserted by a test — that alone caps the worst-case
   spend of the whole stage.

5. **Escalation is a single declarative rule with two testable triggers:** escalate exactly one
   tier when `input_chars > settings.llm_escalation_input_char_threshold` (default 8000) **or**
   `previous_attempt_failed_validation is True`; never above LARGE; always returned as
   `RoutingDecision(tier, escalated=True, reason=...)` and logged at WARNING with the reason.
   Rationale: "a stated, testable condition" rules out fuzzy heuristics, and a one-tier step keeps
   a single bad input from jumping straight to the most expensive model.

6. **Budget unit is the *credit*, converted from the provider-reported `cost_usd`** via
   `settings.llm_credits_per_usd` (default `1.0`, i.e. 1 credit == 1 USD-equivalent). Rationale:
   the hard cap in the brief is denominated in credits (~1900) while providers bill in USD; one
   documented conversion constant keeps both representable without a second accounting path.

7. **Spend metrics go through the existing `MetricsRegistry`** (`register_metric(name, fn)` with
   `fn: list[dict] -> MetricResult`), fed by `BudgetTracker.spend_records()`. Per-task-type and
   per-tier attribution are `BudgetTracker` methods returning dicts, because `MetricResult` holds a
   single scalar and cannot express a breakdown. Rationale: the instruction forbids a parallel
   metrics path; this reuses the registry for scalars and keeps breakdowns where the data lives.
   A side benefit: `compute_windowed_metric(..., timestamp_field="timestamp")` works for free
   because spend records carry a `timestamp`.

8. **No orchestrating `LLMClient` in 4A.** The Decision Engine that wires provider + router +
   prompts + cache + budget is explicitly Stage 4B. The seam is the shared `LLMRequest` /
   `LLMResponse` contract. To prove the pieces actually fit, item 12 composes them **in a test**
   rather than shipping production glue that 4B would immediately rework.

9. **Secrets are plain `str` settings defaulting to `""`, never `SecretStr`.** Rationale: the
   offline `pydantic` stub resolves unknown attributes to a permissive sentinel, so `SecretStr`
   would silently become a fake and the leak tests would prove nothing. Leak protection is instead
   real code that is testable offline: redacting `__repr__`, no key field on `LLMRequest`, and no
   key in any log call.

10. **`llm_enabled` defaults to `False`** and `llm_provider` defaults to `"mock"`. Rationale: with
    ~1900 credits total, the safe default for a freshly deployed cost-control layer is "spends
    nothing until explicitly switched on".

11. **A deterministic fallback renderer is in scope** (`src/hermes/llm/fallback.py`).
    `docs/ARCHITECTURE.md` "LLM Call Requirements" #2 already mandates "a deterministic fallback if
    the LLM is unavailable", and the budget circuit breaker creates exactly that state. It is one
    pure function over `Explanation`, it adds no dependency, and without it the hard cap turns an
    exhausted budget into an unhandled error path.

## Scope boundary (restated, and enforced by these items)

**Not in this task:** Decision Engine, response/hallucination validation, Telegram alerting, human
approval workflow (4B/4C). **Never:** paper trading, execution, order placement, portfolio
management. **Frozen:** everything under `src/hermes/plugins/research_engine/` and every other
Stage 1–3E module. The only pre-existing source file this plan modifies is
`src/hermes/core/config.py`, which the task explicitly instructs to extend.

---

# Implementation Plan

- [ ] 1. Create the working branch and the task bookkeeping directory, then re-measure the baseline
      so any later regression is attributable.
      Files: (branch only; `.agents/tasks/task-stage4a-llm-foundation/task.json` and `context.json`
      already exist alongside this plan)
      Verify: `git rev-parse --abbrev-ref HEAD` prints `feature/stage4a-llm-foundation`, and
      `export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages && PYTHONPATH=$PYSP python3 -m pytest -q`
      reports `733 passed, 5 skipped`.

- [ ] 2. Create the `tests/llm/` package with a conftest that makes network access structurally
      impossible for every test in the directory: an `autouse=True`, function-scoped fixture that
      monkeypatches `socket.socket.connect`, `socket.socket.connect_ex` and
      `socket.create_connection` to raise `AssertionError("network access is forbidden in LLM
      tests")`. Add `test_no_network.py` proving the guard bites (`socket.create_connection(("127.0.0.1", 9))`
      raises `AssertionError`) and that `MockProvider`-based work is unaffected by it (a plain
      `asyncio.run` of a no-op coroutine still succeeds).
      Files: `tests/llm/__init__.py`, `tests/llm/conftest.py`, `tests/llm/test_no_network.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm` — the guard tests pass.

- [ ] 3. Extend `Settings` in `src/hermes/core/config.py` with an `# LLM (Stage 4A)` block of
      scalar-only, `HERMES_`-prefixed fields: `llm_enabled: bool = False`,
      `llm_provider: str = "mock"`, `llm_model_small/medium/large: str = ""` (empty means "use the
      selected provider's default for that tier"), `llm_total_credit_budget: float = 1900.0`,
      `llm_credits_per_usd: float = 1.0`, `llm_budget_warning_thresholds: str = "0.5,0.8,0.95"`,
      `llm_budget_reserve_fraction: float = 0.2`, `llm_cache_ttl_seconds: int = 86400`,
      `llm_cache_max_entries: int = 1000`, `llm_escalation_input_char_threshold: int = 8000`,
      `llm_anthropic_api_key: str = ""`, `llm_openai_api_key: str = ""`. Mirror the block into
      `.env.example` with placeholder values only (`HERMES_LLM_ANTHROPIC_API_KEY=your-key-here`).
      Add `tests/llm/test_llm_config.py` asserting the defaults, that keys default to `""`, and
      that `HERMES_LLM_TOTAL_CREDIT_BUDGET` / `HERMES_LLM_ANTHROPIC_API_KEY` env overrides land
      (set via `monkeypatch.setenv` plus `get_settings.cache_clear()`, as
      `tests/test_config_cache.py` already does).
      Files: `src/hermes/core/config.py`, `.env.example`, `tests/llm/test_llm_config.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm tests/test_config_cache.py` — all pass.

- [ ] 4. Create `src/hermes/llm/router.py` with the routing vocabulary and the two prohibitions.
      Contents: `ModelTier(StrEnum)` = `SMALL/MEDIUM/LARGE`; `TaskType(StrEnum)` =
      `RENDER_EXPLANATION/SUMMARIZE/RISK_NARRATIVE/PROBABILITY_REASONING/REPORT_GENERATION`;
      `CallContext(StrEnum)` = `USER_REQUEST/EVENT_TRIGGERED/MANUAL_REPORT` (allowed) and
      `LOOP/POLLING_JOB/SCHEDULED_TASK/BACKGROUND_TASK` (forbidden), with module-level frozensets
      `ALLOWED_CALL_CONTEXTS` / `FORBIDDEN_CALL_CONTEXTS`; `TASK_TIER_MAP: dict[TaskType, ModelTier]`
      per design decision 4; `DisallowedCallContextError(RuntimeError)`;
      `assert_context_allowed(context: CallContext) -> None`; `RoutingDecision` dataclass
      (`task_type`, `tier`, `escalated`, `reason`); `ModelRouter` with
      `route(task_type, *, call_context, input_chars=0, previous_attempt_failed_validation=False) -> RoutingDecision`
      and `model_name_for(tier) -> str` (settings value if non-empty, else provider default table
      passed in at construction). Escalate exactly one tier per design decision 5, log escalation
      via `get_logger(module="llm_router")` at WARNING including `reason`. Also create a minimal
      `src/hermes/llm/__init__.py` (docstring only for now) so the package imports.
      Files: `src/hermes/llm/__init__.py`, `src/hermes/llm/router.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.router import ModelRouter, TaskType, TASK_TIER_MAP; print(TASK_TIER_MAP)"`
      prints the five mappings with no LARGE entry.

- [ ] 5. Add `tests/llm/test_router.py` covering: each `TaskType` lands on its mapped tier;
      `TASK_TIER_MAP` contains no `ModelTier.LARGE` (LARGE is escalation-only);
      `RENDER_EXPLANATION` is SMALL; every `TaskType` is present in the map (no silent gaps);
      escalation does **not** fire below the char threshold, **does** fire above it, **does** fire
      on `previous_attempt_failed_validation=True`, sets `escalated=True` with a non-empty `reason`,
      is capped at LARGE, and emits a log record (assert with `caplog` at WARNING); every
      `CallContext` in `FORBIDDEN_CALL_CONTEXTS` raises `DisallowedCallContextError` from
      `route()`; every allowed context does not; `ALLOWED_CALL_CONTEXTS | FORBIDDEN_CALL_CONTEXTS`
      covers the whole enum, so a newly added context cannot default to "allowed".
      Files: `tests/llm/test_router.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_router.py` — all pass.

- [ ] 6. Create `src/hermes/llm/provider.py`: the request/response contract, the deterministic key
      function, the ABC with the guard template method, and `MockProvider`.
      Contents: `compute_cache_key(*, template_id, template_version, tier, slots) -> str` =
      `sha256` over `json.dumps(..., sort_keys=True, default=str)` of exactly those four inputs;
      `LLMRequest` dataclass (`prompt`, `system_prompt`, `tier: ModelTier`, `task_type: TaskType`,
      `call_context: CallContext`, `max_tokens`, `temperature`, `template_id`, `template_version`,
      `cache_key`, plus `to_dict()` that contains no credential field); `LLMResponse` dataclass
      (`text`, `model_used`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `cached: bool`,
      `latency_ms`, `provider`, plus `to_dict()`) — field names deliberately match
      `HistoricalPrediction.model_used/prompt_tokens/completion_tokens/llm_cost_usd` in
      `src/hermes/database/models.py` so 4B can persist without a translation layer;
      `LLMProvider(ABC)` with concrete `async def complete(self, request) -> LLMResponse` that
      calls `assert_context_allowed(request.call_context)` then `await self._complete(request)`,
      abstract `async def _complete(...)`, abstract `name` property, and a redacting `__repr__`;
      `MockProvider(LLMProvider)` returning a canned response keyed by
      `(task_type, tier, cache_key)` with `cost_usd=0.0`, deterministic `latency_ms=0`,
      deterministic token counts derived from prompt length, and an optional
      `canned: dict[str, str]` constructor argument for tests. Log through
      `get_logger(module="llm_provider")`.
      Files: `src/hermes/llm/provider.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "import asyncio; from hermes.llm.provider import MockProvider"` exits 0.

- [ ] 7. Add `tests/llm/test_provider.py` covering: `LLMProvider` cannot be instantiated
      (`TypeError`) and `_complete` is abstract; `MockProvider` determinism — the same `LLMRequest`
      twice yields byte-identical `LLMResponse` fields (compare `to_dict()`), and two requests
      differing only in `cache_key` yield different text; `cost_usd == 0.0` and `provider == "mock"`
      always; a forbidden `call_context` raises `DisallowedCallContextError` from `complete()` even
      though the router was bypassed (this is the structural-impossibility test);
      `compute_cache_key` is stable across calls and process-independent (assert an exact expected
      digest for a fixed input), changes when the template version changes, and changes when a slot
      value changes; `LLMRequest.to_dict()` has no key-like field.
      Files: `tests/llm/test_provider.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_provider.py` — all pass.

- [ ] 8. Add the real providers, each in its own module so no vendor SDK name appears anywhere else:
      `AnthropicProvider` and `OpenAIProvider`, both subclassing `LLMProvider` and implementing
      `_complete`. Each imports its SDK **inside `_complete`** (the `RedisStreamsBus.start()`
      pattern: `try: import anthropic except ImportError: raise RuntimeError("... pip install ...")`),
      reads its key from `get_settings()` only — `__init__` takes `settings: Settings | None = None`
      and **no** key/token parameter — raises `RuntimeError` when the key is empty, holds a
      `DEFAULT_MODELS: dict[ModelTier, str]` table plus a `PRICE_PER_1K: dict[str, tuple[float, float]]`
      table, and computes `cost_usd` from token counts. Add the optional extra
      `llm = ["anthropic>=0.40.0", "openai>=1.50.0"]` under `[project.optional-dependencies]` in
      `pyproject.toml` (**not** to `dependencies`, and **not** to `dev`, so neither CI nor the
      sandbox tries to install them and the lazy-import path stays honest).
      Files: `src/hermes/llm/anthropic_provider.py`, `src/hermes/llm/openai_provider.py`,
      `pyproject.toml`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "import hermes.llm.anthropic_provider, hermes.llm.openai_provider; print('ok')"`
      prints `ok` with neither SDK installed.

- [ ] 9. Add `tests/llm/test_real_providers.py` — all offline, no instantiation of a network call.
      Cover: AST scan of both provider modules asserting the vendor SDK is imported **only** inside
      a function body and never at module scope (walk `ast.Module.body` for `Import`/`ImportFrom`
      naming `anthropic`/`openai` and assert none); `inspect.signature(__init__)` contains no
      parameter whose name matches `key|token|secret|credential`; constructing with an empty
      configured key then awaiting `complete()` raises `RuntimeError` mentioning the setting name
      and **not** containing any key material; cost computation from the price table is exact for a
      known token count; a forbidden `call_context` is refused *before* any SDK import is attempted
      (assert `DisallowedCallContextError`, which also proves the SDK is never reached).
      Files: `tests/llm/test_real_providers.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_real_providers.py` — all pass.

- [ ] 10. Create `src/hermes/llm/prompts.py`: `PromptTemplate` dataclass (`template_id`, `version`,
      `task_type`, `system_prompt`, `user_template`, `required_slots: frozenset[str]`) with
      `render(slots) -> tuple[str, str]` that raises `MissingSlotError(KeyError)` naming every
      missing slot before formatting anything (no partially filled prompt may escape) and also
      rejects unknown slots; `build_request(template, slots, *, call_context, tier, max_tokens,
      temperature)` returning an `LLMRequest` whose `cache_key` comes from
      `compute_cache_key(template_id, version, tier, slots)`; `PromptRegistry` keyed by
      `(template_id, version)` with `register`, `get(template_id, version)`,
      `latest(template_id)`, `list_versions(template_id)` and a duplicate-registration error;
      `BUILTIN_TEMPLATES` — one template per `TaskType`, each taking a Stage 3C `Explanation` as its
      primary structured input (slots such as `conclusion`, `confidence`, `supporting_evidence`,
      `counter_evidence`, `risk_factors`, `assumptions`, `data_quality`, `sample_size`) plus a
      helper `explanation_to_slots(explanation) -> dict[str, str]` that flattens `Evidence`
      dataclasses to text; and `GROUNDING_INSTRUCTION`, a shared constant embedded in **every**
      system prompt telling the model to reason only from the supplied structured evidence, to cite
      the given evidence, and to state uncertainty rather than invent specifics. Register the
      built-ins into a module-level `default_registry()`.
      Files: `src/hermes/llm/prompts.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.prompts import default_registry, BUILTIN_TEMPLATES; print(len(BUILTIN_TEMPLATES))"`
      prints `5`.

- [ ] 11. Add `tests/llm/test_prompts.py` covering: successful slot filling produces both prompts
      with every slot substituted and no leftover `{`; a missing required slot raises
      `MissingSlotError` whose message names the missing slot, and **nothing** is returned; an
      unknown slot is rejected; every `TaskType` has a built-in template and each built-in's
      `system_prompt` contains `GROUNDING_INSTRUCTION`; two registry entries with the same
      `template_id` and different `version` are distinct objects, both retrievable, and
      `latest()` returns the higher version; the same template+slots at two versions produce
      **different** `cache_key`s while identical version+slots produce the **same** key; a real
      `Explanation` built by `ExplanationBuilder.build_composite_explanation(...)` (imported from
      `hermes.plugins.research_engine.explainability`, constructed with the same fixture style as
      `tests/plugins/test_explainability_engine.py`) flows through `explanation_to_slots` into
      `build_request` without error — proving the Stage 3C → 4A seam.
      Files: `tests/llm/test_prompts.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_prompts.py` — all pass.

- [ ] 12. Create `src/hermes/llm/cache.py`: `LLMCache(ABC)` with `get(key) -> LLMResponse | None`,
      `set(key, response)`, `stats() -> CacheStats`, `clear()`, `size()` — shaped after
      `StorageBackend` in `audit.py` so a Postgres/Redis backend can be added without touching
      callers; `CacheStats` dataclass (`hits`, `misses`, `hit_rate`, `evictions`, `expirations`,
      `credits_saved`, `entries`); `InMemoryLLMCache(LLMCache)` built on `collections.OrderedDict`
      with `ttl_seconds` and `max_entries` from settings, a **LRU** eviction policy documented in
      the class docstring (least-recently-*used* wins over least-recently-inserted because a hot
      rendering template should survive a burst of one-off report requests), lazy TTL expiry on
      `get` plus an `_purge_expired()` sweep on `set`, an injectable `time_fn: Callable[[], float]`
      defaulting to `time.monotonic` so TTL is testable without `sleep`, `credits_saved`
      accumulated from the `cost_usd` of each cache hit converted via `credits_per_usd`, and
      `cached=True` set on every response served from cache (never mutating the stored copy —
      return a `dataclasses.replace` clone). Log hits/misses at DEBUG via
      `get_logger(module="llm_cache")`.
      Files: `src/hermes/llm/cache.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.cache import InMemoryLLMCache, LLMCache; print(issubclass(InMemoryLLMCache, LLMCache))"`
      prints `True`.

- [ ] 13. Add `tests/llm/test_cache.py` covering: `LLMCache` is not instantiable; a miss on an
      empty cache; store then hit on the **same** semantic request (identical `template_id`,
      version, tier and slots via `compute_cache_key`), with the served response having
      `cached=True` while the stored copy is unchanged; a **miss** when only the template version
      changes; a miss when a slot value changes; `hit_rate` arithmetic over a known
      hit/miss sequence; `credits_saved` equals the summed `cost_usd × credits_per_usd` of the
      hits; TTL expiry using an injected fake clock (entry present before the TTL boundary, gone
      after, `expirations` incremented); LRU eviction at `max_entries` — insert N+1, assert the
      least-recently-used key is gone, a recently *read* key survives, and `evictions` is
      incremented; `clear()` resets entries and counters.
      Files: `tests/llm/test_cache.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_cache.py` — all pass.

- [ ] 14. Create `src/hermes/llm/budget.py`: the hard-cap circuit breaker.
      Contents: `BudgetError(RuntimeError)` with subclasses `BudgetExhaustedError` and
      `ReserveProtectedError`; `HIGH_VALUE_TASKS: frozenset[TaskType]` =
      `{PROBABILITY_REASONING, REPORT_GENERATION}` (the two tasks whose output justifies drawing
      the reserve; routine rendering may not); `SpendRecord` dataclass and `BudgetStatus` dataclass
      (`total`, `spent`, `remaining`, `reserve`, `spendable_remaining`, `fraction_used`);
      `BudgetTracker` with `__init__(total_credits, *, warning_thresholds, reserve_fraction,
      credits_per_usd, metrics_registry=None)` — `warning_thresholds` parsed from the
      comma-separated setting by a module-level `parse_thresholds(raw: str) -> tuple[float, ...]`
      (sorted, deduplicated, each validated to `0 < t <= 1`), because the offline settings stub
      supports scalars only; `check_affordable(estimated_credits, *, task_type, tier) -> None`
      raising `BudgetExhaustedError` when the cap would be breached and `ReserveProtectedError`
      when a non-high-value task would eat into the reserve floor; `record_spend(response,
      *, task_type, tier) -> None` appending a `SpendRecord` and firing each crossed warning
      threshold **once** at escalating levels (WARNING for the low thresholds, ERROR for the
      highest) via `get_logger(module="llm_budget")`; `status()`, `spend_by_task_type()`,
      `spend_by_tier()`, `spend_records() -> list[dict[str, Any]]` (dicts with a `timestamp` key so
      `MetricsRegistry.compute_windowed_metric` works unchanged); and
      `register_metrics(registry: MetricsRegistry)` registering `llm_credits_spent`,
      `llm_calls_total`, `llm_cached_call_rate` and `llm_avg_credits_per_call` as custom metrics —
      reusing `MetricsRegistry` rather than adding a parallel metrics path. Depends on items 4
      and 6 for `TaskType`/`ModelTier`/`LLMResponse`.
      Files: `src/hermes/llm/budget.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.budget import BudgetTracker, HIGH_VALUE_TASKS; print(sorted(HIGH_VALUE_TASKS))"`
      prints the two high-value task types.

- [ ] 15. Add `tests/llm/test_budget.py` covering: spend accumulates and `status()` arithmetic is
      exact; at the hard cap `check_affordable` **raises** `BudgetExhaustedError` (assert the raise,
      not a log line) and a second identical call still raises — the breaker latches;
      each configured threshold (0.5 / 0.8 / 0.95) fires exactly once at its level, in order, with
      the highest at ERROR (`caplog.record_tuples`); a threshold already crossed does not re-fire
      on the next spend; `parse_thresholds` handles `"0.5,0.8,0.95"`, whitespace, duplicates and
      rejects `0`, `>1` and non-numeric input; reserve protection — with
      `reserve_fraction=0.2` and 85% spent, `RENDER_EXPLANATION` raises `ReserveProtectedError`
      while `PROBABILITY_REASONING` is permitted, and the reserve cannot be drained by repeated
      routine calls; `spend_by_task_type()` and `spend_by_tier()` sums match a hand-computed
      fixture across at least three task types and two tiers; a `cached=True` response contributes
      zero credits; USD→credit conversion honours `credits_per_usd != 1.0`; and
      `MetricsRegistry.compute_metric("llm_credits_spent", tracker.spend_records())` returns the
      same total as `status().spent`, with `compute_windowed_metric` filtering by `timestamp`.
      Files: `tests/llm/test_budget.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_budget.py tests/plugins/test_metrics_registry.py` — all pass.

- [ ] 16. Create `src/hermes/llm/fallback.py` with
      `render_explanation_deterministically(explanation: Explanation) -> str`: a pure, LLM-free
      renderer producing a readable multi-line summary (conclusion, confidence, supporting and
      counter evidence, risk factors, assumptions, data quality, sample size) from a Stage 3C
      `Explanation`. This satisfies `docs/ARCHITECTURE.md` "LLM Call Requirements" #2 and gives the
      budget breaker and provider failures a defined, zero-cost degradation path. Add
      `tests/llm/test_fallback.py` asserting determinism (same input → identical string), that
      every conclusion/risk factor/assumption appears in the output, that an empty `Explanation`
      renders without raising, and that the module imports nothing from `anthropic`/`openai`.
      Files: `src/hermes/llm/fallback.py`, `tests/llm/test_fallback.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_fallback.py` — all pass.

- [ ] 17. Fill in `src/hermes/llm/__init__.py` with the package docstring (stating the cost-control
      purpose, the ABC rule that no vendor SDK may be imported outside its provider module, and the
      loop/polling/scheduled prohibition) and an explicit `__all__` re-exporting `LLMProvider`,
      `MockProvider`, `LLMRequest`, `LLMResponse`, `compute_cache_key`, `ModelTier`, `TaskType`,
      `CallContext`, `DisallowedCallContextError`, `ModelRouter`, `RoutingDecision`,
      `PromptTemplate`, `PromptRegistry`, `MissingSlotError`, `LLMCache`, `InMemoryLLMCache`,
      `CacheStats`, `BudgetTracker`, `BudgetExhaustedError`, `ReserveProtectedError`,
      `render_explanation_deterministically` — following the style of `src/hermes/core/__init__.py`.
      Do **not** import the Anthropic/OpenAI provider modules here; they are imported by name at
      the call site so the package stays free of vendor coupling. Extend
      `tests/test_structure.py::TestProjectStructure` with a test asserting
      `src/hermes/llm/{__init__,provider,router,prompts,cache,budget}.py` all exist.
      Files: `src/hermes/llm/__init__.py`, `tests/test_structure.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/test_structure.py tests/llm` — all pass.

- [ ] 18. Add `tests/llm/test_llm_end_to_end.py`: compose router + prompts + cache + budget +
      `MockProvider` **inside the test** (no production orchestrator — that is Stage 4B) and drive
      the full path twice for the same semantic request. Assert: first pass routes to SMALL for
      `RENDER_EXPLANATION`, misses the cache, calls `MockProvider`, records zero credits; second
      pass hits the cache, does not call the provider (assert via a call counter on a
      `MockProvider` subclass), and increments `credits_saved`; a `CallContext.SCHEDULED_TASK`
      request is refused before either cache or provider is touched; once the budget is exhausted
      the composed path raises `BudgetExhaustedError` and the caller's fallback
      `render_explanation_deterministically` still produces output. Also assert the whole test
      module ran under the network guard from item 2.
      Files: `tests/llm/test_llm_end_to_end.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm` — all LLM tests pass.

- [ ] 19. Add `tests/llm/test_secret_hygiene.py`: set `HERMES_LLM_ANTHROPIC_API_KEY` and
      `HERMES_LLM_OPENAI_API_KEY` to distinctive sentinels via `monkeypatch.setenv` +
      `get_settings.cache_clear()`, then assert the sentinel appears in **none** of:
      `repr()` / `str()` of either provider; `LLMRequest.to_dict()` and `LLMResponse.to_dict()`;
      the rendered prompts from every built-in template; `caplog.text` after a complete
      MockProvider cycle plus a budget-warning cycle plus a router escalation (i.e. every log site
      this stage adds); and `Settings.model_dump()`-derived log context if any module logs
      settings. Assert the redaction marker (e.g. `api_key=***`) is what appears instead.
      Files: `tests/llm/test_secret_hygiene.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_secret_hygiene.py` — all pass.

- [ ] 20. Write the two ADRs, following the Status/Context/Decision/Consequences shape used by
      `ADR-002` and `ADR-016`. `ADR-017-llm-provider-abstraction.md`: why vendor-neutrality is
      non-negotiable, explicitly mirroring ADR-002's reasoning (testability, zero-infrastructure
      development, swappability), the ABC + MockProvider + real-backend shape, the lazy-SDK-import
      rule, the settings-only credential rule, and the template-method guard.
      `ADR-018-model-routing-and-cost-control.md`: the tier table from design decision 4 with the
      cost reasoning (Stage 3C already did the reasoning deterministically; LARGE is unreachable by
      default), the escalation rule and its two triggers, the loop/polling/scheduled prohibition and
      why it is enforced in code at two layers, budget enforcement as a latching circuit breaker
      with thresholds and reserve, the cache key derivation and eviction policy, and an explicit
      estimated credit-impact section stating that Stage 4A itself consumes ~0 credits because
      every test uses `MockProvider`.
      Files: `docs/adr/ADR-017-llm-provider-abstraction.md`,
      `docs/adr/ADR-018-model-routing-and-cost-control.md`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q` — still green (docs-only change must not
      affect the suite); both files exist and reference ADR-002 and ADR-016 by number.

- [ ] 21. Update the docs touched by this stage: add an `## LLM Foundation (Stage 4A)` subsection to
      `docs/ARCHITECTURE.md` under "LLM Usage Policy" pointing at ADR-017/ADR-018 and naming
      `src/hermes/llm/` as the only place vendor SDKs may appear; note in `docs/TESTING_STRATEGY.md`
      that `tests/llm/` blocks network access by an autouse fixture and that every LLM test uses
      `MockProvider`; tick the `LLM integration for reasoning` / `Deterministic fallback` items in
      `docs/DEVELOPMENT_ROADMAP.md` Stage 4 only if genuinely complete (the LLM foundation is; the
      Decision Engine is not — leave that unticked).
      Files: `docs/ARCHITECTURE.md`, `docs/TESTING_STRATEGY.md`, `docs/DEVELOPMENT_ROADMAP.md`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q` — unchanged pass count.

- [ ] 22. Confirm no new third-party dependency was introduced and `tests/stubs.py` needs no entry:
      grep the new modules' module-scope imports and check every third-party name against
      `STUBBABLE_PACKAGES`. Only `structlog` (already stubbed) and `pydantic_settings` (already
      stubbed, transitively via `hermes.core.config`) may appear; `anthropic`/`openai` must appear
      only inside function bodies and therefore need no stub. If anything else crept in, add it to
      `tests/stubs.py` *and* to `pyproject.toml` dependencies — otherwise change neither file.
      Files: `tests/stubs.py` (expected: no change)
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q` reports the stubbed-package header listing
      exactly the six pre-existing packages and no new one.

- [ ] 23. Run the full quality gate and fix anything it reports, iterating until clean:
      `ruff check src/ tests/`, `PYTHONPATH=$PYSP python3 -m black --check src/ tests/`,
      `PYTHONPATH=$PYSP python3 -m mypy src/`, `PYTHONPATH=$PYSP python3 -m pytest -q`.
      Files: any new file needing formatting or type fixes
      Verify: ruff reports `All checks passed!`; black reports 0 files would be reformatted (file
      count risen from 90 by the number of new files); mypy reports `Success` (file count risen from
      56 by the number of new source modules); pytest reports `733 + <new count> passed, 0 failed,
      5 skipped` — the 733 baseline must be intact.

- [ ] 24. Commit in logical increments on `feature/stage4a-llm-foundation`, one commit per coherent
      group, and **do not push** (the orchestrator handles push and PR):
      (a) `feat: add LLM config settings and network-guarded test package` (items 2–3);
      (b) `feat: add LLM model router with tier mapping and call-context prohibition` (items 4–5);
      (c) `feat: add vendor-neutral LLM provider abstraction and MockProvider` (items 6–7);
      (d) `feat: add Anthropic and OpenAI providers with lazy SDK imports` (items 8–9);
      (e) `feat: add versioned prompt template system` (items 10–11);
      (f) `feat: add LLM response cache with TTL and LRU eviction` (items 12–13);
      (g) `feat: add credit budget tracker with hard cap and reserve` (items 14–15);
      (h) `feat: add deterministic explanation fallback renderer` (item 16);
      (i) `test: add LLM end-to-end composition and secret hygiene tests` (items 17–19);
      (j) `docs: add ADR-017 and ADR-018 for the LLM foundation` (items 20–21);
      (k) `chore: mark Stage 4A task complete with measured results` (item 23 output recorded in
      `.agents/tasks/task-stage4a-llm-foundation/task.json`).
      Files: `.agents/tasks/task-stage4a-llm-foundation/task.json`
      Verify: `git log --oneline feature/stage3e-scenario-engine..HEAD` lists the commits,
      `git status --short` is empty, and `git branch --contains HEAD` does not include `main`.

## Known gaps and assumptions (stated rather than stalled on)

- **Assumed pricing.** The `PRICE_PER_1K` tables in items 8 are best-effort published rates and
  will drift. They are isolated to the provider modules and asserted only against themselves, so a
  price correction is a one-line change with no test churn. Record this in ADR-018.
- **`llm_credits_per_usd` default of 1.0** is an assumption: the brief gives a credit budget while
  providers bill in USD, and no exchange rate was supplied. Documented as configurable.
- **Verified locally vs. requiring CI or manual testing.** Everything above is verifiable offline
  under stubs *except*: real `pydantic-settings` validation and `.env` loading of the new LLM
  settings (CI installs the real package — ADR-016 §Honest Risk Statement); real structlog
  processor output for the redaction assertions (locally the stub renders `key=value`); and any
  actual `AnthropicProvider`/`OpenAIProvider` round trip, which needs an installed SDK and a live
  key and therefore stays manual. The final report must draw this line explicitly rather than
  claiming end-to-end provider verification.
- **`llm_model_small/medium/large` default to `""`** meaning "use the selected provider's default
  table". If a future provider has no entry for a tier, `model_name_for` must raise rather than
  silently fall back to a larger model — cover that with a test in item 5.
