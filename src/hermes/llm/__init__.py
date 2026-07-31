"""Hermes LLM layer - cost-controlled reasoning, built before anything spends.

The whole project has roughly 1900 AI credits. This package therefore exists to
*constrain* LLM usage, not to enable it: it was built before the Decision Engine so
the controls could not be retrofitted around code that was already spending.

Four rules are enforced in code, not documentation:

1. **Hermes never depends on an LLM vendor.** :class:`~hermes.llm.provider.LLMProvider`
   is an ABC with :class:`~hermes.llm.provider.MockProvider` as the zero-cost
   default, mirroring ``MessageBus``/``InMemoryBus`` per ADR-002. A vendor SDK may
   be named **only** inside its own provider module
   (``hermes.llm.anthropic_provider``, ``hermes.llm.openai_provider``) and only
   inside the method that needs it. Those modules are deliberately **not** imported
   here, so this package stays free of vendor coupling; import them by name at the
   call site.
2. **Every task goes to the smallest capable model.**
   :data:`~hermes.llm.router.TASK_TIER_MAP` has no ``LARGE`` entry;
   ``ModelTier.LARGE`` is reachable only by escalation.
3. **LLM calls from loops, polling jobs, scheduled tasks and background tasks are
   impossible**, not discouraged: :func:`~hermes.llm.router.assert_context_allowed`
   runs in ``ModelRouter.route()`` *and* again in the concrete
   ``LLMProvider.complete()`` template method, which subclasses cannot override.
4. **The credit budget is a latching circuit breaker.** At the cap
   :meth:`~hermes.llm.budget.BudgetTracker.check_affordable` raises; a protected
   reserve is unreachable by routine tasks;
   :func:`~hermes.llm.fallback.render_explanation_deterministically` gives that
   refusal a defined, zero-cost degradation path.

See ``docs/adr/ADR-017-llm-provider-abstraction.md`` and
``docs/adr/ADR-018-model-routing-and-cost-control.md``.
"""

from hermes.llm.budget import (
    HIGH_VALUE_TASKS,
    BudgetError,
    BudgetExhaustedError,
    BudgetStatus,
    BudgetTracker,
    ReserveProtectedError,
    SpendRecord,
    parse_thresholds,
)
from hermes.llm.cache import CacheStats, InMemoryLLMCache, LLMCache
from hermes.llm.fallback import render_explanation_deterministically
from hermes.llm.prompts import (
    BUILTIN_TEMPLATES,
    GROUNDING_INSTRUCTION,
    DuplicateTemplateError,
    MissingSlotError,
    PromptRegistry,
    PromptTemplate,
    UnknownSlotError,
    build_request,
    default_registry,
    explanation_to_slots,
)
from hermes.llm.provider import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    MockProvider,
    compute_cache_key,
)
from hermes.llm.router import (
    ALLOWED_CALL_CONTEXTS,
    FORBIDDEN_CALL_CONTEXTS,
    TASK_TIER_MAP,
    CallContext,
    DisallowedCallContextError,
    ModelRouter,
    ModelTier,
    RoutingDecision,
    TaskType,
    assert_context_allowed,
)

__all__ = [
    "ALLOWED_CALL_CONTEXTS",
    "BUILTIN_TEMPLATES",
    "FORBIDDEN_CALL_CONTEXTS",
    "GROUNDING_INSTRUCTION",
    "HIGH_VALUE_TASKS",
    "TASK_TIER_MAP",
    "BudgetError",
    "BudgetExhaustedError",
    "BudgetStatus",
    "BudgetTracker",
    "CacheStats",
    "CallContext",
    "DisallowedCallContextError",
    "DuplicateTemplateError",
    "InMemoryLLMCache",
    "LLMCache",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "MissingSlotError",
    "MockProvider",
    "ModelRouter",
    "ModelTier",
    "PromptRegistry",
    "PromptTemplate",
    "ReserveProtectedError",
    "RoutingDecision",
    "SpendRecord",
    "TaskType",
    "UnknownSlotError",
    "assert_context_allowed",
    "build_request",
    "compute_cache_key",
    "default_registry",
    "explanation_to_slots",
    "parse_thresholds",
    "render_explanation_deterministically",
]
