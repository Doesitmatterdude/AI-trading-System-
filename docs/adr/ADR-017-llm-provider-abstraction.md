# ADR-017: LLM Provider Abstraction Over Vendor SDKs

## Status

Accepted

## Context

Stage 4 introduces the first component allowed to call an LLM. The platform must not
depend directly on any LLM vendor, for the same reasons ADR-002 gave for not
depending directly on Redis Streams:

- **Testability.** A test suite that needs a live API key and a network round trip is
  a test suite that does not run. Worse, here it would *spend credits* — the project
  has roughly 1900 AI credits in total, and a CI run that costs money is a CI run
  that gets disabled.
- **Zero-infrastructure development.** The development sandbox has no PyPI access
  (ADR-016) and no outbound network. `import hermes.llm` must succeed anyway.
- **Swappability.** Model pricing, availability and capability change monthly.
  Anthropic today, OpenAI tomorrow, a local model for bulk work later. Vendor choice
  must be a configuration value, not an architectural commitment.
- **Credential containment.** Every additional place a key can be passed is another
  place it can be logged, serialized or committed.

ADR-002 already proved the shape that solves this for a transport dependency:
`MessageBus` (ABC) → `InMemoryBus` (zero dependency) → `RedisStreamsBus` (real
backend, SDK imported inside the method that needs it). Stage 4A reuses it verbatim
rather than inventing a second pattern.

## Decision

### 1. ABC plus zero-cost implementation plus real backends

```
LLMProvider (ABC)  ->  MockProvider          deterministic, zero cost, no deps
                   ->  AnthropicProvider     hermes/llm/anthropic_provider.py
                   ->  OpenAIProvider        hermes/llm/openai_provider.py
```

`LLMProvider` defines `name`, the concrete `complete()`, and the abstract
`_complete()`. `MockProvider` is the default (`HERMES_LLM_PROVIDER=mock`) and is the
only provider any test uses.

The contract between layers is the pair of frozen dataclasses `LLMRequest` and
`LLMResponse`. `LLMResponse` field names deliberately match
`HistoricalPrediction.model_used` / `prompt_tokens` / `completion_tokens` /
`llm_cost_usd` in `src/hermes/database/models.py`, so Stage 4B can persist a response
without a translation layer.

### 2. No vendor SDK name outside its own provider module, and only lazily

`anthropic` may be named only in `hermes/llm/anthropic_provider.py`; `openai` only in
`hermes/llm/openai_provider.py`. In both cases the import is **inside `_complete()`**,
mirroring `RedisStreamsBus.start()`:

```python
try:
    import anthropic
except ImportError as exc:
    raise RuntimeError(
        "anthropic package is required for AnthropicProvider. "
        "Install it with: pip install 'hermes[llm]'"
    ) from exc
```

The SDKs are declared as a **new optional extra** `[project.optional-dependencies]
llm`, not as runtime `dependencies` and not under `dev`. Neither CI nor the sandbox
installs them, which keeps the lazy-import path honest instead of theoretically lazy.

`hermes/llm/__init__.py` does **not** import the two vendor provider modules; callers
import them by name. The package therefore stays free of vendor coupling even
transitively.

`tests/llm/test_real_providers.py` enforces all of this by AST scan: no module-scope
vendor import, the vendor import appears in exactly one function (`_complete`), and no
other file under `src/hermes/` contains an `import anthropic` / `import openai` line.

### 3. The call-context guard is a template method, not a convention

`LLMProvider.complete()` is **concrete and final by contract**:

```python
async def complete(self, request: LLMRequest) -> LLMResponse:
    assert_context_allowed(request.call_context)
    return await self._complete(request)
```

Subclasses implement `_complete()` only. If the guard lived in each subclass, a
future provider could omit it and nothing would notice. `ModelRouter.route()` performs
the same check, so a caller is refused at routing time *and* at call time — see
ADR-018 for why two layers.

### 4. Credentials come from settings only

Provider constructors take `settings: Settings | None = None` and **no** key, token or
secret parameter (asserted by `inspect.signature`). The key is read inside
`_api_key()` from `HERMES_LLM_ANTHROPIC_API_KEY` / `HERMES_LLM_OPENAI_API_KEY`, both
defaulting to `""`. An empty key raises `RuntimeError` naming the *setting*, never the
value.

Keys are plain `str`, not `SecretStr`. This is deliberate: under the offline pydantic
stub of ADR-016, unknown attributes resolve to a permissive sentinel, so `SecretStr`
would silently become a fake and the leak tests would prove nothing. Leak protection
is therefore real code that is testable offline:

- `LLMProvider.__repr__` / `__str__` render `api_key=***`.
- `LLMRequest` has no credential field at all, so `to_dict()` cannot expose one.
- No log call in `hermes/llm/` passes `settings`, `model_dump()` or a key field —
  verified by source inspection in `tests/llm/test_secret_hygiene.py`.

### 5. Every test uses MockProvider, enforced structurally

`tests/llm/conftest.py` installs an `autouse`, function-scoped fixture that patches
`socket.socket.connect`, `socket.socket.connect_ex` and `socket.create_connection` to
raise. A real provider accidentally wired into a test fails loudly rather than
spending credits. `tests/llm/test_no_network.py` proves the guard bites.

## Consequences

**Positive:**

- The entire LLM layer is exercised offline, at zero credit cost, against production
  code rather than mocks of production code.
- Vendor choice is a settings value; adding a third provider is one new module.
- `import hermes.llm` works with no SDK installed, so CI needs no new dependency.
- There is exactly one code path at which a credential is read, and one at which a
  forbidden call context is refused.

**Negative:**

- `MockProvider` responses are synthetic, so no test can validate real model output
  quality. That is Stage 4B's response-validation problem, not 4A's.
- The lazy import defers the "SDK missing" error to first call rather than to import
  time. Accepted: the alternative is making the SDK mandatory.
- `AnthropicProvider` / `OpenAIProvider` round trips are **not verified locally**.
  They need an installed SDK, a live key and network access, and therefore remain
  manual verification. ADR-016's honest-risk rule requires saying so rather than
  implying coverage.

**Neutral:**

- The shape is identical to `MessageBus` (ADR-002) and to `StorageBackend` in
  `research_engine/audit.py`, so it needs no separate explanation to a reader who
  knows either.
- `LLMCache` is an ABC for the same reason, so a Redis or Postgres cache backend slots
  in without touching callers.
