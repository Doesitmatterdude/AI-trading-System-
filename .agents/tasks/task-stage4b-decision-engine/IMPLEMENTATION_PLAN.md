# Implementation Plan — Stage 4B: Decision Engine

## Verified environment facts (measured in this sandbox, not assumed)

- Branch to create: `feature/stage4b-decision-engine` off `feature/stage4a-llm-foundation`.
- `network_mode: INTEGRATIONS_ONLY`. **PyPI is unreachable — never run `pip install`.**
- Console shims for `pytest` / `mypy` / `black` are broken (pyenv 3.12.13 resolves `sys.prefix`
  to `/usr`). Canonical commands (ADR-016):

  ```bash
  export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages
  PYTHONPATH=$PYSP python3 -m pytest -q                   # tests
  PYTHONPATH=$PYSP python3 -m mypy src/                   # types
  PYTHONPATH=$PYSP python3 -m black --check src/ tests/    # format
  ruff check src/ tests/                                   # lint (standalone binary)
  ```

  Note: the very first `python3 -m pytest` invocation in a fresh shell occasionally resolves the
  wrong stdlib and dies with `ImportError: cannot import name 'TypeAlias' from 'typing'
  (/usr/lib64/python3.9/typing.py)`. Re-running the identical command succeeds. If you see that
  traceback, it is not your change — re-run.

- **Baseline measured before any change: `1017 passed, 5 skipped, 1 warning`** (the warning is the
  known `asyncio_mode` config warning; `pytest-asyncio` is absent locally). `ruff check src/ tests/`
  → `All checks passed!`. `mypy src/` → `Success: no issues found in 65 source files`.
  `black --check src/ tests/` → `112 files would be left unchanged`. **Do not regress this.**
- `import hermes.llm` **already** pulls `ccxt` into `sys.modules` today (measured): `prompts.py`
  imports `hermes.plugins.research_engine.explainability`, which executes the `research_engine`
  package `__init__`. Consequence for item 4: importing `EXCHANGE_TIERS` from
  `hermes.plugins.research_engine.features` adds **no** new third-party coupling. By contrast,
  importing `hermes.plugins.exchange_monitor.exchanges` executes that plugin's `__init__`, which
  pulls `.detector` / `.scheduler` and hence ccxt *directly* — do **not** import from
  `exchange_monitor`.
- `HistoricalPrediction(**kwargs)` constructs and its attributes read back correctly under the
  offline SQLAlchemy stub (measured): the stub's `DeclarativeBase.__init__` assigns kwargs. So the
  ORM-mapping tests in item 12 run offline; they prove the **field mapping**, not the SQL. Real
  persistence stays CI/manual (ADR-016 honest-risk rule).
- `ReplayEngine._make_decision` uses only its arguments, never `self` (measured): it is callable as
  `ReplayEngine.__dict__["_make_decision"](None, assessment, distribution, threshold)` with no
  engine construction at all. That makes the parity test in item 3 free.
- Measured behaviour of the frozen deterministic rule (`decision_threshold=0.6`):
  `dump_pct > 50` → `AVOID` regardless of confidence; else `confidence > 0.6 and pump_pct >
  dump_pct` → `BUY`; else `WAIT`. Confidence is passed through unchanged. At `confidence == 0.6`
  exactly, the result is `WAIT` (strict `>`).
- **`tests/llm/test_secret_hygiene.py::test_no_llm_module_logs_settings` globs `src/hermes/llm/*.py`
  and will therefore scan every new 4B module.** It extracts each `log(ger)?.<level>(...)` call and
  forbids `settings=`, `model_dump()`, `api_key=self`, `_api_key()`,
  `llm_anthropic_api_key=`, `llm_openai_api_key=` inside the captured argument text. Never pass
  `settings=` to a logger in a new module.
- `tests/stubs.py::_StubBaseSettings` supports **scalar settings only** and **no validators**. New
  settings must be scalars; list-shaped settings are comma-separated strings parsed by the consumer.
- Secrets stay plain `str` (never `SecretStr`) — the offline pydantic stub makes `SecretStr` a
  permissive fake, so leak tests against it would prove nothing (ADR-017 §4).
- Positive log assertions must use the `RecordingLogger` factory fixture already in
  `tests/llm/conftest.py`, **not** `caplog`. Under the offline structlog stub records reach stdlib
  logging, but an unconfigured real structlog in CI writes to stdout, so `caplog` assertions
  silently stop asserting in CI. `caplog` remains valid for *negative* assertions.
- `tests/llm/conftest.py` has an `autouse` fixture blocking `socket.socket.connect`,
  `socket.socket.connect_ex` and `socket.create_connection`. Every new test goes under
  `tests/llm/` so it inherits that guard.
- `MetricsRegistry.register_metric(name, fn)` takes `fn: list[dict] -> MetricResult` (a single
  scalar). Breakdowns belong on the owning class as methods returning dicts.
- Existing `confidence_calibration` built-in metric bins by **decile** and compares the actual rate
  to the **bin midpoint** `(bin_idx + 0.5) / 10`, not to the mean confidence in the bin. Item 13
  must reuse it *and* document the difference from its own per-bin report.
- `similar_historical_events` (JSONB on `historical_predictions`) has **no writer and no reader**
  anywhere in the Python source (measured: only `models.py`, the initial migration, and
  `DATABASE_SCHEMA.md` mention it). 4B is free to define its shape.
- `AuditTrail.get_accuracy_report()` compares `final_recommendation` against the exact strings
  `"BUY"` / `"WAIT"` / `"AVOID"`, so 4B's `Recommendation` enum values must be those uppercase
  strings.
- Fixture patterns to copy: `tests/plugins/test_audit_trail.py::_make_event` / `_make_features`
  build `ResearchEvent` / `FeatureVector` / `MarketContext`; `tests/plugins/test_explainability_engine.py`
  builds real `Explanation` objects.

---

## Design decisions (no design document was supplied; each decided here, with rationale)

### D1. Decision authority: the deterministic rule owns BUY/WAIT/AVOID. The LLM may only diverge, visibly.

**Decision.** `Recommendation` is produced *only* by a new `DeterministicDecisionRule` in
`src/hermes/llm/decision_rule.py`, which reproduces `replay.py::_make_decision` exactly. The LLM
produces a *narrative* and, separately, may register a `DivergenceSignal` when its own text asserts
a different recommendation. A divergence is logged, carried on the outcome and persisted; it never
changes `DecisionOutcome.recommendation`.

**Rationale, weighed against the four criteria the task names.**
*Replay reproducibility:* `replay.py::run_replay` re-derives decisions from stored inputs. If an LLM
owned the recommendation, replaying a 2024 decision in 2026 would call a different model checkpoint
at nonzero temperature and get a different answer — `export_for_replay()` would export something
unreproducible, which contradicts ADR-014's whole purpose. *Audit-trail integrity:* ADR-013 promises
"every recommendation is fully reproducible"; a non-deterministic `final_recommendation` breaks that
promise silently, because the record still *looks* complete. *Hallucination exposure:* item 3 of the
task requires that no unvalidated LLM text reach a decision record. A guard can check traceability
of specifics; it cannot verify that a judgement is correct (measured — see "Attempts to break this
design", case K). Letting an unverifiable judgement move the recommendation puts the one field that
matters behind the one check that is weakest. *Spec wording:* the spec says the Decision Engine's
LLM should output "BUY WAIT AVOID". The spec's *intent* — a human sees LLM reasoning about
BUY/WAIT/AVOID — is fully satisfied by an LLM narrative that reasons about the authoritative
recommendation, plus an explicit divergence signal when the model disagrees. The narrative is
prompted with the recommendation and reasons about it; the human sees both readings. So we satisfy
the intent without paying reproducibility, auditability or hallucination cost. Recorded in
**ADR-019**.

**Structurally enforced, not documented:** `DecisionOutcome` is a frozen dataclass whose
`recommendation` field is populated in exactly one place, from `DeterministicDecisionRule.decide()`.
No code path assigns it from LLM text; a test asserts that a canned LLM response screaming `BUY`
against an authoritative `AVOID` yields `AVOID` plus a non-`None` divergence.

### D2. Reproduce `_make_decision`, and pin it with a parity test rather than importing a private method.

`replay.py` is frozen and `_make_decision` is private and bound to `ReplayEngine`. Calling a private
method of a frozen module from production code is worse coupling than reproducing eleven lines. So
`DeterministicDecisionRule` reproduces the rule, and `tests/llm/test_decision_rule.py` asserts
**parity** against `ReplayEngine.__dict__["_make_decision"](None, ...)` over a grid of
(confidence × pump/dump) inputs. Divergence between the two implementations becomes a test failure,
which is the only anti-drift mechanism that actually works. `AVOID_DUMP_PCT_THRESHOLD = 50.0` is a
module constant mirroring replay's hard-coded `50.0`; `decision_threshold` is a constructor argument
defaulting to `0.6`, matching `ReplayConfig.decision_threshold`. **Neither is a setting** — an
operator-tunable threshold that must equal a frozen hard-coded constant is a footgun.

### D3. The guard is a pure function of (input, output, policy); its thresholds are not settings.

`HallucinationGuard.validate(explanation, output_text, ...) -> ValidationReport` reads no settings
and no clock. Thresholds live on a frozen `GuardPolicy` dataclass. Rationale: a past validation
verdict must be reproducible, and a settings-driven guard makes strictness environment-dependent —
the same failure mode D1 rejects for the recommendation. Only two new *settings* are added
(`llm_request_timeout_seconds`, `llm_max_validation_retries`).

### D4. Strictness bias: the guard fails toward the deterministic fallback.

A false positive costs one wasted escalated call and yields
`render_explanation_deterministically()` output, which is free and always faithful. A false negative
puts a hallucination into a decision record. The costs are wildly asymmetric, so every check
defaults to `Severity.ERROR` and `ValidationReport.is_valid` is `not any(ERROR findings)`.
`GuardPolicy` lets a caller downgrade individual checks to `WARNING`; nothing in 4B does.
Consequence to state in ADR-020: with a real provider this will fall back more often than a lax
guard would, and tuning is a 4C concern once real output exists.

### D5. Five concrete checks, each independently testable. Prototyped and measured before planning.

1. **Numeric traceability.** Extract every numeric token from the output (digits, `$`/`,` forms, and
   a word-number table) and require each to lie in the *allowed set* derived from the input
   `Explanation`: for every input number `v`, admit `v`, `v * 100`, `v / 100`, each quantised to
   0–3 decimal places under both `ROUND_HALF_UP` and `ROUND_HALF_DOWN`; plus the structural counts
   (`len(supporting_evidence)`, `len(counter_evidence)`, `len(risk_factors)`, `len(assumptions)`,
   `sample_size`); plus caller-supplied `extra_allowed_numbers` (e.g. `time_horizon_hours`).
   The `×100 / ÷100` closure exists because the input renders confidence as `0.209` while a faithful
   narrative will say `21%` — measured against real `explanation_to_slots()` output. Measured allowed-set
   size for a realistic fixture: **62 values**, so the admitted set stays tiny.
2. **Vocabulary.** Any exchange name from `EXCHANGE_TIERS`, any unambiguous `EventCategory` phrase,
   any ticker-shaped token (`(?<![A-Za-z0-9])[A-Z]{2,6}(?![A-Za-z0-9])` minus an explicit
   allowlist), or any date-shaped token that appears in the output but **not** in the input is a
   finding.
3. **Contradiction.** A fixed list of "no risk" regexes (`no significant risk`, `risk-free`,
   `zero downside`, `all the evidence is supportive`, `unanimous`, …) plus, per counter-evidence
   item, a targeted `\bno\s+<humanised factor name>\b` regex.
4. **Omission.** When the input has any `risk_factors` or `counter_evidence`, the output must
   contain at least one term from a fixed risk lexicon. Measured necessity: a rosy narrative that
   simply *omits* the counter-evidence passes checks 1–3 and is caught only here.
5. **Overconfidence.** Fires only when `sample_size < 10` or `confidence < 0.5`. Then: no term from
   a certainty list (`guaranteed`, `definitely`, `will surge`, `inevitable`, …), **and** at least one
   term from a hedge list (`may`, `might`, `suggests`, `roughly`, `limited`, …). Both halves are
   plain lexical rules, so "reads as certain" is testable rather than a vibe.

Lexicons and number-word tables live in `src/hermes/llm/lexicon.py` so `guard.py` stays readable and
the lexicon is testable on its own. Recorded in **ADR-020**.

### D6. Retry-then-fallback, capped in code as well as in settings.

Attempt 1 at the routed tier. On `is_valid == False`: attempt 2 via
`router.route(..., previous_attempt_failed_validation=True)`, which escalates exactly one tier
(4A's existing trigger) and therefore produces a different `cache_key`, so no stale hit. Still
invalid → `render_explanation_deterministically()`. `llm_max_validation_retries` defaults to `1` and
is clamped in code by `HARD_MAX_VALIDATION_RETRIES = 2`, so a misconfigured setting cannot let a
pathological response drain the budget. Every retry re-checks the budget.

### D7. A divergence is **not** a validation failure.

Retrying to make the model agree with the deterministic rule would spend credits to manufacture
agreement — worse than surfacing the disagreement. Divergence is detected separately from the guard,
logged at WARNING, and carried on the outcome for a human (4C).

### D8. Cached responses are re-validated.

Only valid responses are ever stored, so a hit is *provably* valid by induction — but validation is
pure, offline and free, so re-running it makes "no unvalidated text leaves the engine" a local
invariant instead of an inductive argument. On the (near-impossible) cache-hit validation failure:
no retry, log `llm_cached_response_failed_validation` at ERROR, fall back deterministically. The
entry is **not** evicted, because `LLMCache` has no `delete()` and adding an abstract method to a
4A ABC is churn for a path that cannot occur; a poisoned entry degrades to a free deterministic
fallback until its TTL expires.

### D9. Persistence: reuse both existing stores; annotate rather than mutate.

- `HistoricalPrediction` (ORM) receives `model_used`, `prompt_tokens`, `completion_tokens`,
  `llm_cost_usd`, `reasoning` (the narrative), `confidence_score`, `predicted_direction`
  (`BUY→"up"`, `AVOID→"down"`, `WAIT→"neutral"`), `prediction_type="decision_engine"`,
  `time_horizon_hours`, and `similar_historical_events` = `{"similar_events": [...],
  "llm_provenance": {...}}` where the provenance dict carries `template_id`, `template_version`,
  `tier`, `escalated`, `narrative_source`, `validation_passed`, `attempts`, `recommendation`,
  `divergence`. That column has no other writer or reader (measured), so defining its shape costs
  nothing and needs no migration.
- `DecisionRecord` is built **unmodified**: `final_recommendation` from the deterministic rule,
  `explanation` the untouched Stage 3C object. The LLM output is attached as a **sidecar**
  `LLMAnnotation` in a new `AnnotationStore` (ABC + in-memory, mirroring `StorageBackend`), keyed by
  `decision_id`.

**Stated gap, with the minimal change proposed rather than taken.** Neither `DecisionRecord` nor
`HistoricalPrediction` has a first-class column/field for the prompt template id and version.
The minimal change would be: add `llm_annotation: dict[str, Any] | None = None` to `DecisionRecord`,
and add `prompt_template_id VARCHAR(100)`, `prompt_template_version VARCHAR(20)` and
`recommendation VARCHAR(10)` columns to `historical_predictions` plus an Alembic revision.
4B does **not** do this because (a) Stages 1–3E are architecture-frozen and 4A held a literally
empty diff under `research_engine/`, (b) adding a `DecisionRecord` field changes the
`export_for_replay()` payload shape that ADR-014 replay depends on, and (c) a migration cannot be
verified offline — there is no PostgreSQL here and `integration` tests skip under stubs, so it would
ship unexercised. The JSONB + sidecar route is reversible and verifiable today. Recorded in ADR-019.

### D10. The spend gate is closed by construction, not by configuration.

`DecisionEngine.__init__` takes `provider` as a **required** argument — nothing can be implicitly
wired to a paid vendor. `provider_from_settings(settings)` returns `MockProvider` whenever
`settings.llm_enabled is False`, **even if `llm_provider == "anthropic"`**; that inversion (config
cannot override the master switch) is what makes accidental spend impossible rather than unlikely.
`DecisionEngine.render_narrative()` short-circuits to the deterministic fallback when
`llm_enabled is False`, *before* routing, caching or any request construction. Defaults stay
`HERMES_LLM_ENABLED=False` / `HERMES_LLM_PROVIDER=mock`. A dedicated `tests/llm/test_spend_gate.py`
asserts all of this plus that no module under `src/hermes/` constructs `AnthropicProvider` or
`OpenAIProvider` outside its own module and outside `provider_from_settings`.

### D11. Budget estimation is deliberately conservative and provider-agnostic.

The breaker needs a pre-call estimate, but the real price tables live inside the vendor modules and
importing them from `decision_engine.py` would reintroduce vendor coupling. So
`estimate_credits(request, *, credits_per_usd, tier_rates=DEFAULT_TIER_USD_PER_1K)` computes
`((len(system_prompt) + len(prompt)) / 4 + max_tokens) / 1000 * tier_rates[tier] * credits_per_usd`
with `DEFAULT_TIER_USD_PER_1K = {SMALL: 0.005, MEDIUM: 0.05, LARGE: 0.5}` — an over-estimate by
design, since over-estimating makes the breaker trip early (safe) and under-estimating lets spend
past the cap (unsafe). The table is injectable and its arithmetic is asserted exactly. Actual
billing still comes from the provider-reported `cost_usd` via `BudgetTracker.record_spend`.

### D12. Calibration reuses the built-in metric and adds only what a scalar cannot express.

`to_calibration_records(rows)` maps evaluated `HistoricalPrediction` rows to
`{"confidence": float, "actual": bool, "timestamp": evaluated_at}` — exactly the shape
`MetricsRegistry._compute_confidence_calibration` already consumes, so
`registry.compute_metric("confidence_calibration", records)` and
`compute_windowed_metric(..., 30)` work with no new metric. `confidence_calibration` is **not**
re-registered. Because `MetricResult` holds one scalar, the per-bin answer to "when we said 80%,
were we right 80% of the time?" is a `CalibrationReport` of `CalibrationBin` objects with
`mean_confidence` (not the built-in's bin midpoint) plus `brier_score`; two genuinely new scalars,
`llm_brier_score` and `llm_prediction_accuracy`, are registered via `register_metrics(registry)`.

---

## Attempts to break this design (prototyped and measured, not reasoned)

A throwaway prototype of the five checks was run against real `explanation_to_slots()` output for an
`Explanation` built by `ExplanationBuilder.build_similarity_explanation` (`sample_size=8`,
`confidence=0.209`, `data_quality=0.477`, pump 62.5% / dump 25.0% / neutral 12.5%). Results:

| Case | Verdict | Caught by |
|---|---|---|
| Faithful, exact numbers | **PASS** (no false positive) | — |
| Faithful, reformatted (`0.209`→"21%", `0.477`→"48%", "eight") | **PASS** (no false positive) | — |
| Faithful prose counts ("three counter-arguments", "one risk factor") | **PASS** | — |
| Invented percentage ("could still fall 18%") | FAIL | numeric |
| Invented sample size ("250 similar events") | FAIL | numeric |
| Invented exchange ("similar Coinbase listings") | FAIL | vocabulary |
| Invented symbol ("SOL showed the same pattern") | FAIL | vocabulary |
| Contradicts counter-evidence ("no significant dump probability") | FAIL | contradiction + omission |
| Rosy narrative that silently drops the counter-evidence | FAIL | **omission only** |
| Overconfident ("will surge", "guarantee") on `sample_size=8` | FAIL | overconfidence (3 findings) |
| Invented date ("2021-05-04") | FAIL | numeric + vocabulary |
| Word-number evasion ("roughly ninety percent") | FAIL | numeric (word table) |
| **Unquantified false claim** ("history shows this pattern reliably resolves upward"), hedged and risk-acknowledging | **PASS — NOT CAUGHT** | none |

Four defects the prototype surfaced, which the implementation must carry:

1. **The number regex must have a `(?<![A-Za-z0-9])` lookbehind.** Without it, `evt-1` / `evt-2`
   contribute `-1` and `-2` to the *allowed* set, so an output containing `-1` or `-2` passes for no
   reason. Identifiers are the vocabulary check's business, not the numeric check's.
2. **Extract dates before numbers and mask the matched spans.** Otherwise `2021-05-04` yields three
   separate numeric findings (`2021`, `05`, `04`) and the report becomes noise.
3. **Three of the eighteen `EventCategory` values are ordinary English words** (`listing`,
   `governance`, `partnership`) and produced a false positive in the prototype. `lexicon.py` must
   expose `UNAMBIGUOUS_EVENT_TYPE_PHRASES` — the other fifteen, with `_` also matched as a space —
   and ADR-020 must state that a hallucinated bare "listing" is therefore not caught.
4. **The uppercase-ticker rule needs an explicit allowlist** or it flags the recommendation words
   themselves and the `report_generation` template's `RISKS` heading. Allowlist at least:
   `BUY WAIT AVOID USD UTC API AI LLM ETF NFT DEX CEX TVL ATH ROI FUD RISK RISKS NOTE OK NO AND OR THE`.
   This list is a maintenance burden and must be called out in ADR-020.

The bottom line for ADR-020's "what the guard cannot catch": **the guard verifies the traceability
of specifics, not the truth of prose.** A hedged, risk-acknowledging, number-free false assertion
passes every check — demonstrated, not hypothesised. Also uncaught: bare hallucinated small integers
(rounding closure already admits 0–1 from most inputs), compound spelled numbers ("twelve point
five"), and any claim expressed only through connotation. This is exactly why D1 keeps the
recommendation out of the LLM's hands: the guard is a filter on prose, and prose is all it can
police.

---

## Scope boundary (restated, and enforced by these items)

**Not in 4B:** Telegram alerting, human approval workflow (4C). **Never:** paper trading, execution,
order placement, portfolio management, live trading. **Frozen:** everything under
`src/hermes/plugins/research_engine/` — import and read, never modify; 4A achieved an empty diff
there and 4B must too (item 18 verifies it with `git diff`). The only pre-existing **source** file
this plan modifies is `src/hermes/core/config.py` (two new scalar settings) and
`src/hermes/llm/__init__.py` (exports). Pre-existing **test** files touched: `tests/llm/conftest.py`
(additive fixtures), `tests/llm/test_llm_config.py`, `tests/llm/test_secret_hygiene.py`,
`tests/test_structure.py` — all additive.

---

# Implementation Plan

- [ ] 1. Create the branch off the current head and re-measure the baseline so any later regression
      is attributable to a specific item.
      Files: none (branch only; this plan, `task.json` and `context.json` already exist)
      Verify: `git rev-parse --abbrev-ref HEAD` prints `feature/stage4b-decision-engine`, and
      `export PYSP=/root/.pyenv/versions/3.12.13/lib/python3.12/site-packages && PYTHONPATH=$PYSP python3 -m pytest -q`
      reports `1017 passed, 5 skipped`.

- [ ] 2. Write `docs/adr/ADR-019-decision-authority.md` **before** any code, because every later
      item follows from it. Record: the context (the spec says the LLM outputs BUY/WAIT/AVOID;
      `replay.py::_make_decision` already produces them deterministically); the decision of D1
      (deterministic rule authoritative, LLM narrates and may raise a visible `DivergenceSignal`);
      the rejected alternative (LLM owns the recommendation) argued explicitly against replay
      reproducibility, `export_for_replay()` integrity, hallucination exposure and the spec's
      intent; the structural enforcement (`DecisionOutcome.recommendation` written from exactly one
      place, asserted by test); the parity-test anti-drift mechanism of D2; the persistence
      decisions of D9 including the **stated gap and the proposed minimal change not taken**; and
      consequences both ways.
      Files: `docs/adr/ADR-019-decision-authority.md`
      Verify: `ls docs/adr/ADR-019-decision-authority.md` and re-read it against the four criteria;
      then `PYTHONPATH=$PYSP python3 -m pytest -q` still reports `1017 passed, 5 skipped`
      (docs-only change must not move the suite).

- [ ] 3. Create `src/hermes/llm/decision_rule.py`: `Recommendation(StrEnum)` with values exactly
      `"BUY"` / `"WAIT"` / `"AVOID"`; `AVOID_DUMP_PCT_THRESHOLD = 50.0`;
      `DEFAULT_DECISION_THRESHOLD = 0.6`; `DecisionVerdict` frozen dataclass
      (`recommendation`, `confidence`, `reason`); `DeterministicDecisionRule(decision_threshold:
      float = DEFAULT_DECISION_THRESHOLD)` with
      `decide(confidence_assessment, probability_distribution) -> DecisionVerdict` reproducing
      replay's rule exactly (AVOID first, then BUY, else WAIT; confidence passed through unchanged);
      `DivergenceSignal` frozen dataclass (`authoritative`, `llm_asserted`, `evidence_snippet`,
      `detected_at`); and `detect_divergence(text, authoritative) -> DivergenceSignal | None` that
      matches only ALL-CAPS `BUY`/`WAIT`/`AVOID` tokens and explicit
      `recommend(s|ation|ed)?\s+(?:to\s+)?(buy|wait|avoid)` phrasing, so ordinary prose ("avoid
      overreacting") does not trip it. Log via `get_logger(module="llm_decision_rule")`.
      Files: `src/hermes/llm/decision_rule.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.decision_rule import Recommendation; print([r.value for r in Recommendation])"`
      prints `['BUY', 'WAIT', 'AVOID']`.

- [ ] 4. Add `tests/llm/test_decision_rule.py`. Must include the **parity test**: iterate a grid of
      `confidence ∈ {0.0, 0.2, 0.59, 0.6, 0.61, 0.9, 1.0}` × `(pump_pct, dump_pct) ∈ {(60,10),
      (10,60), (30,30), (20,50), (50.1,49.9), (0,50.1)}` and assert
      `DeterministicDecisionRule(0.6).decide(...)` returns the same `(recommendation, confidence)`
      as `ReplayEngine.__dict__["_make_decision"](None, assessment, distribution, 0.6)` — import
      `ReplayEngine` read-only. Also cover: the boundary at `confidence == 0.6` is `WAIT`;
      `dump_pct = 50.1` forces `AVOID` even at `confidence = 1.0`; `Recommendation.BUY == "BUY"`
      (string identity, so `AuditTrail.get_accuracy_report()` counts it); every `reason` is
      non-empty; `detect_divergence` returns `None` for faithful text, `None` for lowercase
      "avoid" in ordinary prose, and a signal for `"Recommendation: BUY"` and for `"we recommend to
      avoid"` when the authoritative verdict differs; and `detect_divergence` returns `None` when
      the asserted recommendation *matches* the authoritative one.
      Files: `tests/llm/test_decision_rule.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_decision_rule.py` — all pass.

- [ ] 5. Create `src/hermes/llm/lexicon.py`, the guard's data layer: `WORD_NUMBERS` (zero–twelve,
      twenty–ninety, hundred/thousand/million/billion, plus `half=0.5`, `quarter=0.25`,
      `third=0.3333`, `twice=2`, `double=2`, `triple=3`) and `WORD_NUMBER_RE`;
      `NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[-+]?\$?\d[\d,]*(?:\.\d+)?")` — the
      lookbehind is mandatory (defect 1 above); `DATE_RE` (ISO `YYYY-MM-DD`, `Month D`, bare
      `19xx`/`20xx`); `KNOWN_EXCHANGE_NAMES` built from
      `hermes.plugins.research_engine.features.EXCHANGE_TIERS` keys (read-only import; **do not**
      import from `exchange_monitor`, which pulls ccxt directly);
      `AMBIGUOUS_EVENT_TYPE_VALUES = {"listing", "governance", "partnership"}` and
      `UNAMBIGUOUS_EVENT_TYPE_PHRASES` = the other fifteen `EventCategory` values with `_` matched
      as space too; `TICKER_RE` and `TICKER_ALLOWLIST` (defect 4 above); `NO_RISK_PATTERNS`;
      `RISK_LEXICON`; `CERTAINTY_RE`; `HEDGE_RE`. Every collection gets a docstring saying what it
      is for and, where relevant, what it deliberately excludes.
      Files: `src/hermes/llm/lexicon.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm import lexicon; print(len(lexicon.KNOWN_EXCHANGE_NAMES), len(lexicon.UNAMBIGUOUS_EVENT_TYPE_PHRASES))"`
      prints `11` and a count of `15` distinct values (30 entries if `_`-and-space variants are
      counted separately — assert whichever the implementation produces, in item 6).

- [ ] 6. Add `tests/llm/test_lexicon.py`: `KNOWN_EXCHANGE_NAMES` equals the `EXCHANGE_TIERS` keys
      exactly (so the lexicon cannot silently drift from the deterministic source);
      `AMBIGUOUS_EVENT_TYPE_VALUES ∪ UNAMBIGUOUS_EVENT_TYPE_PHRASES` covers all 18
      `EventCategory` values, so a nineteenth category cannot be missed by omission;
      `NUMBER_TOKEN_RE` extracts nothing from `"evt-1 evt-2"` (defect 1 regression test) and does
      extract from `"$42,500"`, `"8.34"`, `"-3.2"`, `"62.5%"`; `WORD_NUMBER_RE` matches `"ninety"`
      and `"half"` but not `"onerous"` (word boundaries); `CERTAINTY_RE` matches
      `"guaranteed"`/`"will surge"`/`"definitely"` and not `"uncertain"`; `HEDGE_RE` matches
      `"may"`/`"roughly"`/`"suggests"`; `TICKER_RE` matches `"SOL"` but not `"Solana"` or
      `"BTCUSDTPERP"` (7 chars); every `TICKER_ALLOWLIST` entry is itself `TICKER_RE`-shaped;
      importing `hermes.llm.lexicon` does not import `hermes.plugins.exchange_monitor`
      (`assert "hermes.plugins.exchange_monitor" not in sys.modules` in a subprocess, or assert the
      module source contains no `exchange_monitor` reference via `inspect.getsource`).
      Files: `tests/llm/test_lexicon.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_lexicon.py` — all pass.

- [ ] 7. Write `docs/adr/ADR-020-hallucination-guard.md`. Record: why "no hallucinations" needs a
      mechanical check rather than a prompt instruction (`GROUNDING_INSTRUCTION` is advisory; the
      guard is enforcement); the five checks of D5 spelled out with their exact rules and the
      `×100 / ÷100` rounding closure and *why* it exists (measured: input renders `0.209`, faithful
      output says `21%`); the strictness bias of D4 with the asymmetric-cost argument; the
      retry-then-fallback policy of D6 including `HARD_MAX_VALIDATION_RETRIES`; why a divergence is
      not a validation failure (D7); the cache re-validation choice (D8); and an **honest statement
      of what the guard cannot catch**, reproducing the measured table above verbatim — in
      particular that a hedged, risk-acknowledging, number-free false claim passes every check, that
      three `EventCategory` values are excluded as ordinary English, that bare small integers are
      inside the rounding closure, that the ticker allowlist is a maintenance burden, and that
      `MockProvider` output is synthetic so no test can measure the guard's real-world false-positive
      rate. State plainly that a guard which looks strict but is bypassable manufactures false
      confidence, and that this is why ADR-019 keeps the recommendation deterministic.
      Files: `docs/adr/ADR-020-hallucination-guard.md`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q` still reports `1017 passed, 5 skipped`.

- [ ] 8. Create `src/hermes/llm/guard.py`: `Severity(StrEnum)` = `ERROR`/`WARNING`;
      `CheckName(StrEnum)` = `NUMERIC_TRACEABILITY`/`VOCABULARY`/`CONTRADICTION`/
      `RISK_OMISSION`/`OVERCONFIDENCE`; `Finding` frozen dataclass (`check`, `severity`, `detail`,
      `snippet`); `ValidationReport` frozen dataclass (`is_valid`, `findings`, `checks_run`,
      `output_chars`, plus `errors()`, `warnings()`, `summary() -> str`, `to_dict()`) where
      `is_valid` is `not any(f.severity is Severity.ERROR for f in findings)`; `GuardPolicy` frozen
      dataclass (`low_sample_threshold=10`, `low_confidence_threshold=0.5`,
      `max_decimal_places=3`, `severities: Mapping[CheckName, Severity]` defaulting to all ERROR);
      `HallucinationGuard(policy: GuardPolicy = GuardPolicy())` with
      `validate(explanation, output_text, *, extra_allowed_numbers=()) -> ValidationReport` plus one
      private method per check. Implementation notes that the prototype proved necessary: build the
      allowed numeric set from `explanation_to_slots(explanation)` joined text **plus** structural
      counts **plus** `extra_allowed_numbers`; run `DATE_RE` first and mask matched spans before
      numeric extraction (defect 2); deduplicate findings; never mutate the `Explanation`. Reads no
      settings and no clock (D3). Log the verdict via `get_logger(module="llm_guard")` — event
      `llm_output_validated` with `is_valid`, `error_count`, `warning_count`, `checks_run`; never
      log the output text at INFO and never pass `settings=` to a logger.
      Files: `src/hermes/llm/guard.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.guard import HallucinationGuard, GuardPolicy; print(HallucinationGuard(GuardPolicy()).validate.__doc__ is not None)"`
      prints `True`.

- [ ] 9. Add `tests/llm/test_guard.py`, and add shared fixtures to `tests/llm/conftest.py` first:
      `low_sample_explanation` (built by `ExplanationBuilder.build_similarity_explanation` with
      `ProbabilityDistribution(62.5, 25.0, 12.5, 8.34, 8)` and two `SimilarEvent`s scored `0.912`
      and `0.744` — this is the measured fixture the design was validated against),
      `high_sample_explanation` (sample_size ≥ 50, confidence ≥ 0.7), `sample_research_event`,
      `sample_feature_vector`, `sample_market_context` (copy the `_make_*` shapes from
      `tests/plugins/test_audit_trail.py`), and `spy_cache` (an `LLMCache` subclass recording
      `get`/`set` calls). The guard tests must cover **every row of the measured table in this
      plan**, using those exact strings, as one test per row:
      two faithful outputs pass with zero ERROR findings; invented number `18%` → one
      `NUMERIC_TRACEABILITY` finding naming `18`; invented sample `250` → caught; invented exchange
      `Coinbase` → `VOCABULARY` finding naming `coinbase`; invented symbol `SOL` → `VOCABULARY`;
      `"no significant dump probability"` → `CONTRADICTION` naming `dump_probability`; the rosy
      omission case → exactly one `RISK_OMISSION` finding and no others; the overconfident case →
      `OVERCONFIDENCE` findings for `will surge` and `guarantee`; invented date `2021-05-04` →
      caught and reported **once** as a date, not three times as numbers (defect 2 regression);
      `"roughly ninety percent"` → caught via the word table; the reformatted-percentage output
      (`0.209`→`21%`, `0.477`→`48%`, `"eight"`) → **passes** (false-positive regression test); and
      the unquantified-false-claim case → **passes**, marked with a comment and a docstring naming
      it as ADR-020's documented limitation, so nobody later "fixes" it by accident. Plus:
      overconfidence does not fire on `high_sample_explanation`; `GuardPolicy` downgrading a check
      to `WARNING` makes `is_valid` `True` while the finding is still reported; `summary()` names
      each failed check; `to_dict()` is JSON-serializable; validating twice gives an identical
      report (purity); `validate` does not mutate the input `Explanation` (compare a deep copy).
      Files: `tests/llm/conftest.py`, `tests/llm/test_guard.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm` — all pass, including the
      pre-existing 4A tests (the conftest edit must not disturb them).

- [ ] 10. Extend `Settings` in `src/hermes/core/config.py` with an `# LLM (Stage 4B)` block of two
      scalars: `llm_request_timeout_seconds: float = 30.0` and `llm_max_validation_retries: int = 1`.
      Mirror both into `.env.example` under a `# LLM (Stage 4B)` comment. Do **not** add guard
      thresholds or decision thresholds as settings (D2, D3). Extend
      `tests/llm/test_llm_config.py` with: both defaults; `HERMES_LLM_REQUEST_TIMEOUT_SECONDS` and
      `HERMES_LLM_MAX_VALIDATION_RETRIES` env overrides land via `monkeypatch.setenv` +
      `get_settings.cache_clear()`; and `llm_enabled is False` / `llm_provider == "mock"` are
      **still** the defaults after this stage.
      Files: `src/hermes/core/config.py`, `.env.example`, `tests/llm/test_llm_config.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_llm_config.py tests/test_config_cache.py`
      — all pass.

- [ ] 11. Create `src/hermes/llm/decision_engine.py`, the orchestrator 4A deferred. Contents:
      `NarrativeSource(StrEnum)` = `LLM`/`LLM_CACHED`/`DETERMINISTIC_FALLBACK`;
      `FallbackReason(StrEnum)` = `LLM_DISABLED`/`BUDGET_EXHAUSTED`/`RESERVE_PROTECTED`/
      `PROVIDER_ERROR`/`TIMEOUT`/`VALIDATION_FAILED`/`PROMPT_ERROR`/`CACHED_VALIDATION_FAILED`;
      `HARD_MAX_VALIDATION_RETRIES = 2`; `DEFAULT_TIER_USD_PER_1K`;
      `estimate_credits(request, *, credits_per_usd, tier_rates=DEFAULT_TIER_USD_PER_1K) -> float`
      (D11); `provider_from_settings(settings) -> LLMProvider` (D10 — returns `MockProvider`
      whenever `llm_enabled is False`, regardless of `llm_provider`; imports the vendor modules by
      name only in the enabled branches; raises `ValueError` on an unknown provider name);
      `NarrativeResult` frozen dataclass (`text`, `source`, `fallback_reason`, `tier`, `escalated`,
      `model_used`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `credits`, `attempts`,
      `template_id`, `template_version`, `validation_report`, plus `to_dict()`); and
      `DecisionEngine(*, provider, router, prompts, cache, budget, guard, settings=None,
      decision_rule=None)` with `provider` **required** and no default. Its
      `async def render_narrative(explanation, *, call_context, task_type=RENDER_EXPLANATION,
      template_id="render_explanation", template_version=None, extra_allowed_numbers=())
      -> NarrativeResult` executes in exactly this order:
      (a) `assert_context_allowed(call_context)` — before cache, budget or provider;
      (b) if `not settings.llm_enabled` → deterministic fallback, `FallbackReason.LLM_DISABLED`;
      (c) `router.route(...)`; (d) `explanation_to_slots` + `build_request`, with
      `MissingSlotError`/`UnknownSlotError` → fallback `PROMPT_ERROR`;
      (e) `cache.get(cache_key)` → on hit re-validate (D8), valid → `LLM_CACHED` with zero credits,
      invalid → fallback `CACHED_VALIDATION_FAILED`;
      (f) `budget.check_affordable(estimate, ...)` → `BudgetExhaustedError` → fallback
      `BUDGET_EXHAUSTED`, `ReserveProtectedError` → fallback `RESERVE_PROTECTED`;
      (g) `await asyncio.wait_for(provider.complete(request), timeout=settings.llm_request_timeout_seconds)`
      inside `try`, with `except DisallowedCallContextError: raise` placed **before**
      `except TimeoutError` → fallback `TIMEOUT` and `except Exception` → fallback `PROVIDER_ERROR`;
      (h) `budget.record_spend(response, ...)` for every non-cached response, before validation, so
      a rejected response is still accounted;
      (i) `guard.validate(...)` → valid → `cache.set(...)` and return; invalid and attempts
      remaining → one retry with `previous_attempt_failed_validation=True` (D6); otherwise fallback
      `VALIDATION_FAILED`. Log via `get_logger(module="llm_decision_engine")`: `llm_call_started`
      (task_type, tier, escalated, attempt, cache_key), `llm_cache_hit_served`,
      `llm_call_completed` (model_used, tier, prompt_tokens, completion_tokens, cost_usd, credits,
      latency_ms — satisfying ARCHITECTURE.md "LLM Call Requirements" #1), and
      `llm_fallback_used` (fallback_reason, tier) at WARNING. Never pass `settings=` to a logger.
      Files: `src/hermes/llm/decision_engine.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "
      from hermes.core.config import Settings
      from hermes.llm.decision_engine import provider_from_settings
      print(type(provider_from_settings(Settings(llm_enabled=False, llm_provider='anthropic'))).__name__)"`
      prints `MockProvider`.

- [ ] 12. Add `tests/llm/test_decision_engine.py`, all using `MockProvider` under the autouse
      network guard. Build a helper that constructs a fully wired engine with an injected
      `Settings(llm_enabled=True, llm_provider="mock", ...)` and the `spy_cache` fixture. Cover:
      **forbidden contexts** — each of `LOOP`, `POLLING_JOB`, `SCHEDULED_TASK`, `BACKGROUND_TASK`
      raises `DisallowedCallContextError` and `spy_cache.get_calls == []` and
      `provider.call_count == 0` (refused before cache or provider);
      **disabled gate** — with default `Settings()` the result is `DETERMINISTIC_FALLBACK` /
      `LLM_DISABLED`, `provider.call_count == 0`, `spy_cache.get_calls == []`, `credits == 0.0`,
      and `text == render_explanation_deterministically(explanation)` exactly;
      **cache before provider** — first call `provider.call_count == 1`; identical second call
      `provider.call_count` is **still** `1`, `source is LLM_CACHED`, `cache.stats().hits == 1`;
      **budget exhaustion** — `BudgetTracker(total_credits=0.0)` yields
      `BUDGET_EXHAUSTED` with a non-empty deterministic `text` and `provider.call_count == 0`;
      **reserve protection** — a tracker pre-spent past the reserve floor with
      `RENDER_EXPLANATION` yields `RESERVE_PROTECTED`, while `PROBABILITY_REASONING` proceeds;
      **provider error** — a `MockProvider` subclass whose `_complete` raises `RuntimeError("boom")`
      yields `PROVIDER_ERROR`, a deterministic `text`, and no raised exception;
      **timeout** — a subclass awaiting `asyncio.sleep(5)` with
      `llm_request_timeout_seconds=0.01` yields `TIMEOUT` in well under a second;
      **validation failure retries exactly once then falls back** — a provider returning canned text
      containing `"$42,500"` gives `attempts == 2`, `provider.call_count == 2`, the second request's
      tier one step above the first (assert the recorded tiers), `source is
      DETERMINISTIC_FALLBACK`, `fallback_reason is VALIDATION_FAILED`, and
      `result.validation_report.errors()` non-empty; **retries are capped** — with
      `llm_max_validation_retries=99` the provider is still called at most
      `1 + HARD_MAX_VALIDATION_RETRIES` times; **a first-attempt failure that the escalated retry
      passes** returns `source is LLM` with `attempts == 2` and is cached;
      **only valid responses are cached** — after a validation failure `cache.size() == 0`;
      **spend recorded for real calls only** — `budget.status().spent` reflects one record per
      non-cached provider call including the rejected one, and a cache hit adds zero;
      **tier is logged** — via the `recording_logger` fixture on
      `hermes.llm.decision_engine`, assert an `llm_call_completed` record whose kwargs include
      `tier` and `model_used`, and an `llm_fallback_used` record carrying `fallback_reason`;
      **`estimate_credits` arithmetic** is exact for a hand-computed request at each tier and is
      monotonic in tier; **`provider_from_settings`** returns `MockProvider` for defaults, for
      `llm_enabled=False, llm_provider="anthropic"`, and for `llm_provider="mock"`, returns
      `AnthropicProvider` / `OpenAIProvider` when `llm_enabled=True` (construction only — no call,
      so no SDK import and no network), and raises `ValueError` for `llm_provider="wat"`.
      Files: `tests/llm/test_decision_engine.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_decision_engine.py` — all pass,
      and the run stays under a couple of seconds (proving the timeout test does not really sleep).

- [ ] 13. Create `src/hermes/llm/annotation.py`: `LLMAnnotation` frozen dataclass (`decision_id`,
      `narrative`, `narrative_source`, `fallback_reason`, `template_id`, `template_version`, `tier`,
      `escalated`, `model_used`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `credits`,
      `attempts`, `validation_passed`, `validation_findings: tuple[dict, ...]`,
      `divergence: dict | None`, `created_at`) with `to_dict()`;
      `AnnotationStore(ABC)` with `attach(annotation)`, `get(decision_id)`, `get_all()`; and
      `InMemoryAnnotationStore` — mirroring `StorageBackend`/`InMemoryBackend` in
      `research_engine/audit.py` so a Postgres backend slots in later.
      Then add `DecisionEngine.decide(...)` in `decision_engine.py`: takes the Stage 3 outputs
      (`confidence_assessment`, `probability_distribution`, `explanation`, `event`,
      `input_features`, `market_context`, `regime_at_decision`, `similar_events`,
      `impact_profile`, `correlation_results`) plus `call_context`, computes the verdict with
      `DeterministicDecisionRule`, awaits `render_narrative(...)`, runs
      `detect_divergence(narrative.text, verdict.recommendation)`, builds an **unmodified**
      `DecisionRecord` (`final_recommendation=verdict.recommendation.value`,
      `final_confidence=verdict.confidence`, `explanation` untouched), records it through the
      supplied `AuditTrail`, attaches an `LLMAnnotation` to the `AnnotationStore`, and returns a
      frozen `DecisionOutcome` (`decision_id`, `recommendation`, `confidence`, `narrative`,
      `divergence`, `decision_record`, `annotation`). Log `llm_decision_recorded` and, on
      divergence, `llm_recommendation_divergence` at WARNING.
      Files: `src/hermes/llm/annotation.py`, `src/hermes/llm/decision_engine.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.annotation import AnnotationStore, InMemoryAnnotationStore; print(issubclass(InMemoryAnnotationStore, AnnotationStore))"`
      prints `True`.

- [ ] 14. Add `tests/llm/test_decision_authority.py` and `tests/llm/test_annotation.py`. Authority
      tests (the code-level enforcement ADR-019 promises): with a `MockProvider` returning canned
      text `"Recommendation: BUY. This will surge."` while the deterministic inputs give `AVOID`,
      assert `outcome.recommendation is Recommendation.AVOID`, `outcome.decision_record.
      final_recommendation == "AVOID"`, `outcome.divergence is not None` with
      `authoritative == "AVOID"` and `llm_asserted == "BUY"`, and — via `recording_logger` — an
      `llm_recommendation_divergence` WARNING record; assert a divergence does **not** trigger a
      retry (`provider.call_count == 1`); assert `outcome.recommendation` is identical whether the
      narrative came from the LLM, from cache, or from the deterministic fallback (run the same
      inputs with `llm_enabled` True and False and compare); assert
      `outcome.decision_record.explanation is explanation` (the Stage 3C object is stored, not a
      copy or a mutation); assert a source-level check that `decision_engine.py` contains exactly
      one assignment to `recommendation=` on a `DecisionOutcome` construction and that it reads from
      the verdict, e.g. by AST-walking for `DecisionOutcome(...)` keywords. Also assert
      `AuditTrail.get_accuracy_report()` counts the recorded decision under the right bucket, and
      that `AuditTrail.export_for_replay(decision_id)` succeeds and contains no LLM narrative —
      replay stays deterministic. Annotation tests: `AnnotationStore` is not instantiable; attach
      then get round-trips; re-attaching the same `decision_id` replaces in place; `to_dict()` is
      JSON-serializable and carries `template_id` and `template_version`; the annotation's
      `validation_findings` mirror the report's.
      Files: `tests/llm/test_decision_authority.py`, `tests/llm/test_annotation.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm` — all pass.

- [ ] 15. Create `src/hermes/llm/persistence.py`: `RECOMMENDATION_TO_DIRECTION = {BUY: "up",
      AVOID: "down", WAIT: "neutral"}`; `PREDICTION_TYPE = "decision_engine"`;
      `build_llm_provenance(outcome) -> dict[str, Any]` producing the `llm_provenance` payload of
      D9 (template_id, template_version, tier, escalated, narrative_source, fallback_reason,
      validation_passed, validation_findings, attempts, recommendation, divergence);
      `build_prediction_values(outcome, *, token_id=None, event_id=None,
      time_horizon_hours=24, similar_events=()) -> dict[str, Any]` returning ORM kwargs with
      `Decimal` for `confidence_score` and `llm_cost_usd`; and
      `to_historical_prediction(...) -> HistoricalPrediction` calling
      `HistoricalPrediction(**build_prediction_values(...))`. Pure functions, no session, no I/O —
      the write itself belongs to whoever owns a session, and keeping it I/O-free is what lets it be
      tested offline.
      Files: `src/hermes/llm/persistence.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.persistence import PREDICTION_TYPE, RECOMMENDATION_TO_DIRECTION; print(PREDICTION_TYPE, RECOMMENDATION_TO_DIRECTION)"`
      prints the constant and the three-way mapping.

- [ ] 16. Add `tests/llm/test_llm_persistence.py`: `build_prediction_values` maps every
      `LLMResponse` field to the matching `HistoricalPrediction` column name with no translation
      layer (assert the exact key set, and that `cost_usd` lands on `llm_cost_usd`);
      `confidence_score` and `llm_cost_usd` are `Decimal`; each `Recommendation` maps to the right
      `predicted_direction`; `similar_historical_events` is exactly
      `{"similar_events": [...], "llm_provenance": {...}}` and the provenance carries
      `template_id == "render_explanation"` and `template_version == "1.0.0"`, plus `attempts`,
      `validation_passed` and `narrative_source`; the whole dict is `json.dumps`-able after
      `default=str`; `to_historical_prediction()` constructs and its attributes read back (works
      offline — measured); a fallback-sourced outcome persists `model_used=""`/`None`,
      `prompt_tokens == 0` and `llm_cost_usd == Decimal("0")` rather than omitting them; and a
      secret-hygiene assertion that no API-key sentinel from `tests/llm/test_secret_hygiene.py`
      can appear in the values dict when settings carry a key (construct the engine with
      `Settings(llm_anthropic_api_key=<sentinel>)`, run a decision, and assert the sentinel appears
      in neither `json.dumps(values, default=str)` nor `annotation.to_dict()` nor
      `record.final_recommendation`). Mark nothing `integration`: this proves field mapping, not
      SQL — say so in the module docstring per ADR-016's honest-risk rule.
      Files: `tests/llm/test_llm_persistence.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_llm_persistence.py` — all pass.

- [ ] 17. Create `src/hermes/llm/calibration.py`: `to_calibration_records(rows) -> list[dict]`
      accepting either `HistoricalPrediction` objects or plain dicts and emitting
      `{"confidence": float, "actual": bool, "timestamp": evaluated_at}`, skipping rows whose
      `is_correct` or `evaluated_at` is `None` (unevaluated predictions must not be counted as
      wrong); `CalibrationBin` frozen dataclass (`lower`, `upper`, `count`, `mean_confidence`,
      `actual_rate`, `absolute_error`); `CalibrationReport` frozen dataclass (`bins`,
      `mean_absolute_error`, `brier_score`, `sample_size`, `evaluated_fraction`, plus
      `bin_for(confidence)` and `to_dict()`); `compute_calibration(records, *, bin_count=10)
      -> CalibrationReport`; and `register_metrics(registry)` registering **only**
      `llm_brier_score` and `llm_prediction_accuracy` (D12 — `confidence_calibration` already
      exists and must not be re-registered). Docstring must state the difference from the built-in:
      the built-in compares the actual rate to the decile **midpoint**, this report compares it to
      the **mean confidence** in the bin.
      Files: `src/hermes/llm/calibration.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "from hermes.llm.calibration import compute_calibration; r=compute_calibration([{'confidence':0.8,'actual':True},{'confidence':0.8,'actual':False}]); print(r.bin_for(0.8).actual_rate, r.brier_score)"`
      prints `0.5` and `0.04000000000000001`-ish (assert exactly in item 18's test with a tolerance).

- [ ] 18. Add `tests/llm/test_calibration.py` with a **hand-computed fixture**: ten records at
      `confidence = 0.8` of which eight are `actual=True` → that bin's `actual_rate == 0.8`,
      `mean_confidence == 0.8`, `absolute_error == 0.0`; add ten at `confidence = 0.3` of which six
      are `True` → `actual_rate == 0.6`, `absolute_error == 0.3`(±1e-9), and
      `mean_absolute_error == 0.15`; `brier_score` equals the hand-computed
      `mean((confidence - actual)²)`; `bin_for(0.8)` picks the `[0.8, 0.9)` bin and `bin_for(1.0)`
      the last bin (no off-by-one at the boundary); empty input gives a zero report with
      `sample_size == 0` and does not raise; `to_calibration_records` skips rows with
      `is_correct is None` or `evaluated_at is None` and reports them through
      `evaluated_fraction`; the records feed
      `MetricsRegistry().compute_metric("confidence_calibration", records)` unchanged and the
      built-in's **midpoint-based** value differs from `mean_absolute_error` on a fixture where the
      mean confidence is not the bin midpoint — asserting both numbers explicitly so the difference
      is documented in code; `compute_windowed_metric("confidence_calibration", records, 30)`
      filters by `timestamp`; and `register_metrics` adds exactly `llm_brier_score` and
      `llm_prediction_accuracy` to `list_metrics()` and does not shadow `confidence_calibration`.
      Files: `tests/llm/test_calibration.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm/test_calibration.py tests/plugins/test_metrics_registry.py`
      — all pass.

- [ ] 19. Add `tests/llm/test_spend_gate.py`, the structural proof that merging 4B cannot start
      spending: `Settings()` has `llm_enabled is False` and `llm_provider == "mock"`;
      `.env.example` contains `HERMES_LLM_ENABLED=false` and `HERMES_LLM_PROVIDER=mock`;
      `provider_from_settings` returns `MockProvider` for every combination in which
      `llm_enabled is False`; `inspect.signature(DecisionEngine.__init__)`'s `provider` parameter
      has **no default**, so nothing can be implicitly wired; an AST scan of every `*.py` under
      `src/hermes/` asserting that `AnthropicProvider(` / `OpenAIProvider(` are constructed only
      inside their own modules and inside `decision_engine.provider_from_settings`; a scan of
      `src/hermes/llm/*.py` asserting no module-scope `anthropic`/`openai` import was introduced by
      4B (extending 4A's rule to the new files); `MockProvider().cost_usd`-equivalent assertion that
      every `LLMResponse` a `MockProvider` returns for every `TaskType` has `cost_usd == 0.0`; and a
      whole-directory assertion that every test module under `tests/llm/` inherits the autouse
      network guard by checking `socket.create_connection(("127.0.0.1", 9))` raises `AssertionError`
      inside a test in this file. Also extend `tests/llm/test_secret_hygiene.py` with the new
      modules added to `LOGGING_MODULES` so the existing "no log call passes settings or a key"
      scan and the RecordingLogger sweep cover `guard`, `decision_engine`, `decision_rule`,
      `annotation`, `persistence` and `calibration`.
      Files: `tests/llm/test_spend_gate.py`, `tests/llm/test_secret_hygiene.py`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q tests/llm` — all pass.

- [ ] 20. Update `src/hermes/llm/__init__.py` to re-export the 4B surface, following the existing
      alphabetised `__all__` style: `Recommendation`, `DecisionVerdict`,
      `DeterministicDecisionRule`, `DivergenceSignal`, `detect_divergence`, `Severity`, `CheckName`,
      `Finding`, `ValidationReport`, `GuardPolicy`, `HallucinationGuard`, `DecisionEngine`,
      `DecisionOutcome`, `NarrativeResult`, `NarrativeSource`, `FallbackReason`,
      `provider_from_settings`, `estimate_credits`, `LLMAnnotation`, `AnnotationStore`,
      `InMemoryAnnotationStore`, `CalibrationBin`, `CalibrationReport`, `compute_calibration`,
      `to_calibration_records`. Still do **not** import the vendor provider modules here. Extend
      the module docstring with a fifth enforced rule: "the deterministic rule owns the
      recommendation; the LLM narrates and may only diverge visibly (ADR-019), and no LLM text
      reaches a decision record unvalidated (ADR-020)". Extend
      `tests/test_structure.py::TestProjectStructure` with a `test_llm_decision_engine_modules_exist`
      case listing `decision_rule`, `lexicon`, `guard`, `decision_engine`, `annotation`,
      `persistence`, `calibration`.
      Files: `src/hermes/llm/__init__.py`, `tests/test_structure.py`
      Verify: `PYTHONPATH=$PYSP:src python3 -c "import hermes.llm as m; print(len(m.__all__)); assert 'DecisionEngine' in m.__all__"`
      then `PYTHONPATH=$PYSP python3 -m pytest -q tests/test_structure.py` — passes.

- [ ] 21. Update the docs that describe the platform, so the ADRs are not the only record.
      `docs/ARCHITECTURE.md`: add a "Decision Engine (Stage 4B)" subsection after the Stage 4A
      one — the module table (`decision_rule.py`, `lexicon.py`, `guard.py`, `decision_engine.py`,
      `annotation.py`, `persistence.py`, `calibration.py`), the decision-authority rule, the
      degradation matrix (which `FallbackReason` each failure maps to), and the statement that
      `research_engine/` remains a NO LLM zone. Also update the "AI Decision Engine" component
      bullet so it no longer implies the LLM emits the recommendation, and note how each of the five
      "LLM Call Requirements" is now met and where. `docs/DEVELOPMENT_ROADMAP.md`: tick
      "Confidence calibration based on backtest results" and "Prediction storage and tracking",
      annotate them with 4B, and leave the Telegram/approval items unticked (4C).
      `docs/DATABASE_SCHEMA.md`: document the `historical_predictions.similar_historical_events`
      JSONB shape (`similar_events` + `llm_provenance`) and note the deferred column proposal from
      ADR-019.
      Files: `docs/ARCHITECTURE.md`, `docs/DEVELOPMENT_ROADMAP.md`, `docs/DATABASE_SCHEMA.md`
      Verify: `PYTHONPATH=$PYSP python3 -m pytest -q` — the full suite still passes with the new
      total (docs-only change moves no count).

- [ ] 22. Run every quality gate, prove no regression and prove the frozen-zone diff is empty, then
      record the measured numbers.
      Commands: `PYTHONPATH=$PYSP python3 -m pytest -q` (full suite — expect `1017 + <new>` passed,
      `5` skipped, `0` failed); `PYTHONPATH=$PYSP python3 -m pytest -q --ignore=tests/llm` to
      confirm the pre-4A/4B baseline segment is untouched;
      `git diff --stat feature/stage4a-llm-foundation -- src/hermes/plugins/research_engine/`
      must print **nothing**; `git diff --stat feature/stage4a-llm-foundation -- src/hermes/database/`
      must print nothing; `ruff check src/ tests/`; `PYTHONPATH=$PYSP python3 -m black --check src/ tests/`;
      `PYTHONPATH=$PYSP python3 -m mypy src/`. Then fill
      `.agents/tasks/task-stage4b-decision-engine/task.json` `measured_results` with the actual
      counts, the ruff/black/mypy outputs, `credits_consumed: "~0"` with its four structural
      reasons, and a `requires_manual_or_ci_verification` list naming: real pydantic-settings
      loading of the two new settings, real structlog output, any real provider round trip, the
      real SQL write of `HistoricalPrediction`, and — most importantly — the guard's real-world
      false-positive and false-negative rates, which `MockProvider` cannot measure.
      Files: `.agents/tasks/task-stage4b-decision-engine/task.json`
      Verify: all six commands above succeed with the stated outcomes; commit in logical increments;
      **do not push**.

---

## Assumptions and known gaps (stated, not stalled on)

1. **Credits-per-USD is unresolved by the user.** `HERMES_LLM_CREDITS_PER_USD` stays `1.0` (ADR-018's
   documented assumption). 4B changes nothing here; `estimate_credits` multiplies by the setting, so
   a later correction is one config value.
2. **The real provider is unresolved.** Both providers remain available and unselected;
   `HERMES_LLM_PROVIDER=mock` stays the default and `provider_from_settings` cannot reach a paid
   provider while `llm_enabled is False`.
3. **`DEFAULT_TIER_USD_PER_1K` is invented for estimation only** and will drift from real pricing.
   It is deliberately high (conservative), injectable, and never used for accounting — actual spend
   comes from the provider-reported `cost_usd`.
4. **The guard's thresholds (`10` samples, `0.5` confidence) are judgement calls.** They match the
   thresholds Stage 3C already uses to emit a "Small sample size" risk factor (`sample_size < 10`)
   and to flag "Low classification confidence" (`confidence < 0.5`), so they are at least
   consistent with the deterministic layer rather than freshly invented.
5. **No test can measure guard quality against a real model.** `MockProvider` output is synthetic;
   the tests prove the checks fire on constructed strings. ADR-020 must say so.
6. **The template-provenance schema gap is real and deliberately unclosed** — see D9 for the exact
   minimal change proposed and the three reasons 4B does not take it.
7. **Divergence detection is lexical** and will miss a model that disagrees in prose without using
   the words BUY/WAIT/AVOID. Stated in ADR-019. It is a surfacing aid, not a control; the control is
   that the LLM cannot move the recommendation at all.
