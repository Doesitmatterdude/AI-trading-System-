# ADR-018: Model Routing and Cost Control

## Status

Accepted

## Context

The project has roughly **1900 AI credits** for its entire remaining lifetime, and
`docs/ARCHITECTURE.md` caps LLM usage at under 5% of workflow execution. Cost control
therefore cannot be a guideline that a future contributor is trusted to follow; it has
to be code that refuses.

Three specific failure modes had to be made impossible rather than discouraged:

1. **Over-provisioned models.** Reaching for a large model "to be safe" is the single
   fastest way to exhaust the budget, and it is almost always unnecessary here because
   Stage 3C already did the reasoning deterministically.
2. **LLM calls inside repetition.** One call from a polling job that runs every five
   minutes is 288 calls a day. This is the failure mode that ends the project, and it
   is invisible in review because the call site looks like any other.
3. **A budget that reports instead of enforcing.** A warning log at 95% spend is a
   record of a problem, not a prevention of one.

Stage 4A was deliberately built **before** the Decision Engine, so that the controls
exist before anything can spend. It sits on the vendor-neutral provider abstraction of
ADR-017, which in turn mirrors the transport abstraction of ADR-002, and it is verified
under the offline test strategy of ADR-016.

## Decision

### 1. Tier table: every task goes to the smallest capable model

| Task type               | Tier   | Why this is the smallest capable tier |
|-------------------------|--------|---------------------------------------|
| `RENDER_EXPLANATION`    | SMALL  | Stage 3C's `ExplanationBuilder` already produced `conclusion`, `confidence`, `supporting_evidence`, `counter_evidence`, `risk_factors`, `assumptions`, `data_quality` and `sample_size`. Turning that structure into prose is **transcription**, not analysis, and transcription is exactly what small models are for. |
| `SUMMARIZE`             | SMALL  | Compression of text that is already correct and already short. No inference required. |
| `RISK_NARRATIVE`        | SMALL  | The risk factors were *identified deterministically* by the impact, correlation and regime engines. The model narrates a supplied list; it does not rank or discover risks. |
| `PROBABILITY_REASONING` | MEDIUM | Weighing several engine outputs against each other is the one genuinely inferential task, and a small model degrades noticeably at holding multiple competing weights in view. |
| `REPORT_GENERATION`     | MEDIUM | Multi-section coherence over a long output. Small models lose structure; the retry cost of a bad report exceeds the price difference. |
| —                       | LARGE  | **Unreachable by default.** No task type maps to LARGE. |

`TASK_TIER_MAP` contains no `LARGE` entry, and
`tests/llm/test_router.py::test_large_is_not_reachable_by_default` asserts it. That
single assertion caps the worst-case spend of the whole stage: without an escalation
trigger, the most expensive class of model is simply not in play.

Concrete model names live in per-provider `DEFAULT_MODELS` tables and can be
overridden per tier with `HERMES_LLM_MODEL_SMALL` / `_MEDIUM` / `_LARGE`. A tier with
neither an override nor a default **raises** rather than falling back to a larger
model — a silent upgrade is a silent cost increase.

### 2. Escalation: one declarative rule, two triggers, one tier

`ModelRouter.route()` escalates **exactly one tier** when either:

- `input_chars > HERMES_LLM_ESCALATION_INPUT_CHAR_THRESHOLD` (default 8000); or
- `previous_attempt_failed_validation is True`.

Never above LARGE. Every escalation returns
`RoutingDecision(tier, escalated=True, reason=...)` with a non-empty reason and logs
`llm_tier_escalated` at WARNING, so escalations are visible in the log stream while
the common path stays silent.

Two triggers rather than a heuristic because the requirement is a *stated, testable
condition*. One tier at a time rather than a jump to LARGE, so a single oversized input
cannot reach the most expensive model in one step.

### 3. The loop prohibition, enforced at two layers

`CallContext` partitions into:

- **Allowed:** `USER_REQUEST`, `EVENT_TRIGGERED`, `MANUAL_REPORT` — human- or
  event-initiated, and therefore bounded in number.
- **Forbidden:** `LOOP`, `POLLING_JOB`, `SCHEDULED_TASK`, `BACKGROUND_TASK` — repeat
  without human involvement.

`assert_context_allowed()` raises `DisallowedCallContextError` for anything forbidden,
and it runs in **two** places:

1. `ModelRouter.route()` — refuses at routing time.
2. `LLMProvider.complete()` — the concrete template method that all providers inherit
   and none override (ADR-017 §3), so the guard also fires when the router is bypassed
   entirely.

Why two layers rather than one: a single check is a single line that a refactor can
delete. The router check gives a clear early failure at the call site; the provider
check is the backstop that holds even if a caller constructs an `LLMRequest` by hand.
`tests/llm/test_provider.py::TestCallContextGuardAtProviderLayer` bypasses the router
and still gets refused — that is the structural-impossibility proof.

`ALLOWED_CALL_CONTEXTS | FORBIDDEN_CALL_CONTEXTS == set(CallContext)` is asserted, so a
newly added context cannot default to "allowed" by omission.

### 4. Budget as a latching circuit breaker

`BudgetTracker` denominates the budget in **credits**, converted from the
provider-reported `cost_usd` via `HERMES_LLM_CREDITS_PER_USD` (default `1.0`). One
documented conversion constant keeps the credit-denominated cap and USD-denominated
billing representable without a second accounting path. The default of 1.0 is an
assumption: the brief gives credits, providers bill USD, and no exchange rate was
supplied.

- **Hard cap.** `check_affordable(estimated_credits, task_type=..., tier=...)`
  **raises** `BudgetExhaustedError` when the projected spend would exceed
  `HERMES_LLM_TOTAL_CREDIT_BUDGET` (default 1900.0). Nothing is logged-and-allowed.
- **Latching.** Once tripped, the breaker stays tripped for the tracker's lifetime, so
  a merely *smaller* request cannot slip through afterwards. Clearing it is a
  deliberate operator act (raise the budget, construct a new tracker), not automatic
  recovery.
- **Warning thresholds.** `HERMES_LLM_BUDGET_WARNING_THRESHOLDS` (default
  `"0.5,0.8,0.95"`) fires each threshold **once**, in ascending order — the lower
  thresholds at WARNING, the highest at ERROR. A comma-separated string rather than a
  list because the offline settings stub of ADR-016 supports scalar fields only,
  mirroring the existing `historical_collector_intervals` precedent.
- **Protected reserve.** `HERMES_LLM_BUDGET_RESERVE_FRACTION` (default `0.2`, i.e. 380
  of 1900 credits) is reachable only by `HIGH_VALUE_TASKS =
  {PROBABILITY_REASONING, REPORT_GENERATION}`. A routine task that would eat into it
  gets `ReserveProtectedError`. A run of cheap `RENDER_EXPLANATION` calls therefore
  halts at 80% spend, leaving the reserve intact for the analysis that justifies it.
- **Degradation path.** `render_explanation_deterministically()` in
  `hermes/llm/fallback.py` renders a Stage 3C `Explanation` with no LLM at all, which
  satisfies `docs/ARCHITECTURE.md` "LLM Call Requirements" #2 and turns an exhausted
  budget from an unhandled error into a defined, zero-cost outcome.

Reporting reuses the existing `MetricsRegistry` rather than adding a parallel metrics
path: `llm_credits_spent`, `llm_calls_total`, `llm_cached_call_rate` and
`llm_avg_credits_per_call` are registered as custom metrics. Because `MetricResult`
holds a single scalar, per-task-type and per-tier breakdowns are `BudgetTracker`
methods returning dicts. Spend records carry a `timestamp` key, so
`compute_windowed_metric(...)` works unchanged.

### 5. Cache key derivation and eviction policy

The cache key is `sha256(json.dumps({template_id, template_version, tier, slots},
sort_keys=True))`, computed by `compute_cache_key()` in `provider.py` — not in
`cache.py` — so request keys and cache keys can never diverge. Consequences:

- Two **semantically identical** requests hit, regardless of incidental prompt
  formatting, because the key is derived from the slots rather than the rendered text.
- Slot dict ordering does not matter (`sort_keys=True`).
- Bumping a template's `version` **misses**, invalidating every cached response for
  that template with no explicit purge. Editing a prompt therefore cannot serve a
  stale answer.
- The tier is part of the key: the same question answered by a different model is a
  different answer.
- `call_context` is deliberately *not* part of the key: the answer does not depend on
  who asked.

Eviction is **LRU, not FIFO**: reading an entry refreshes its recency, so a hot
rendering template survives a burst of one-off report requests. Capacity is
`HERMES_LLM_CACHE_MAX_ENTRIES` (default 1000). TTL is
`HERMES_LLM_CACHE_TTL_SECONDS` (default 86400), checked lazily on `get` and swept on
`set` — no background sweeper, which is fitting since a background task may not call
an LLM anyway. The clock is injectable so TTL is tested without sleeping. A response
served from cache is a `dataclasses.replace` clone with `cached=True`; the stored copy
is never mutated, and `BudgetTracker` charges a cached response zero credits.

`CacheStats.credits_saved` accumulates the `cost_usd × credits_per_usd` of every hit,
which is the cache's justification expressed as a number.

### 6. Assumed pricing

The `PRICE_PER_1K` tables in the two provider modules are best-effort published rates
and **will drift**. They are isolated to those modules and asserted only against
themselves (relative ordering and exact arithmetic), so a price correction is a
one-line change with no test churn. An unpriced model raises `KeyError` rather than
being recorded as free.

## Estimated credit impact

**Stage 4A itself consumes approximately zero credits.**

- Every test in `tests/llm/` uses `MockProvider`, whose `cost_usd` is hard-coded to
  `0.0` and asserted to be so for every task type.
- `tests/llm/conftest.py` blocks socket connections for every test in the directory
  with an autouse fixture, so no test can reach a paid API even by mistake.
- No vendor SDK is installed in CI or in the sandbox (`llm` is an optional extra), so
  a real provider call would fail with `RuntimeError` before any network activity.
- `HERMES_LLM_ENABLED` defaults to `False` and `HERMES_LLM_PROVIDER` to `"mock"`, so a
  freshly deployed instance of this layer spends nothing until explicitly switched on.

Forward-looking budget shape, once Stage 4B enables real calls with defaults unchanged:

| Control | Effect on spend |
|---------|-----------------|
| Tier table (no LARGE) | Caps per-call cost at the MEDIUM rate absent escalation |
| Cache (24h TTL, 1000 entries) | A repeated question is paid for once |
| Reserve (20% = 380 credits) | Routine tasks cannot consume the last 380 credits |
| Hard cap (1900 credits) | Total spend cannot exceed the budget; the breaker latches |

## Consequences

**Positive:**

- The most expensive model class is unreachable without a logged, reasoned escalation.
- An LLM call from a loop, polling job, scheduled task or background task fails at two
  independent layers.
- Budget exhaustion is a refusal with a defined fallback, not an overrun.
- Cache correctness is tied to prompt versioning, so a prompt edit cannot silently
  reuse an old answer.

**Negative:**

- Task-to-tier mapping is a judgement call. If SMALL turns out to render explanations
  poorly, the fix is a table edit plus an ADR amendment, not a code change — but it
  will only be discovered with a real provider.
- The latching breaker means a single bad estimate can halt LLM work until an operator
  intervenes. That is the intended trade for a hard cap.
- `credits_per_usd = 1.0` is an unverified assumption and may need correcting once real
  billing data exists.

**Neutral:**

- Thresholds, reserve fraction, TTL, capacity and the escalation threshold are all
  settings, so tuning needs no code change.
- Reuses `MetricsRegistry` (ADR-008) rather than introducing a second metrics surface.
