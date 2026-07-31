"""Model routing and call-context prohibitions for the Hermes LLM layer.

This module owns the routing *vocabulary* (:class:`ModelTier`, :class:`TaskType`,
:class:`CallContext`) and deliberately imports nothing else from
``hermes.llm``, so the package dependency order stays one-way:

    router -> provider -> {prompts, cache, budget}

Two prohibitions are encoded here rather than documented elsewhere:

1. **Smallest capable model.** :data:`TASK_TIER_MAP` maps every task type to the
   smallest tier that can do it, and contains no ``LARGE`` entry at all. ``LARGE``
   is reachable only through :meth:`ModelRouter.route` escalation.
2. **No LLM calls from loops, polling jobs or scheduled tasks.**
   :func:`assert_context_allowed` raises :class:`DisallowedCallContextError` for
   every context in :data:`FORBIDDEN_CALL_CONTEXTS`. The same check runs again in
   ``LLMProvider.complete()``, so a caller is refused at routing time *and* at
   call time.

See ``docs/adr/ADR-018-model-routing-and-cost-control.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from hermes.core.config import Settings, get_settings
from hermes.core.logging import get_logger

logger = get_logger(module="llm_router")


class ModelTier(StrEnum):
    """Capability/cost tier of a model.

    Members are ordered cheapest-first in :data:`TIER_ORDER`.
    """

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


class TaskType(StrEnum):
    """A unit of work the LLM layer knows how to route.

    Every member must appear in :data:`TASK_TIER_MAP`; a test asserts this so a
    newly added task type cannot silently pick up a default tier.
    """

    RENDER_EXPLANATION = "render_explanation"
    SUMMARIZE = "summarize"
    RISK_NARRATIVE = "risk_narrative"
    PROBABILITY_REASONING = "probability_reasoning"
    REPORT_GENERATION = "report_generation"


class CallContext(StrEnum):
    """Where an LLM call originates from.

    Allowed contexts are human- or event-initiated and therefore bounded in
    number. Forbidden contexts repeat without human involvement and could drain
    the credit budget, so they are refused in code.
    """

    USER_REQUEST = "user_request"
    EVENT_TRIGGERED = "event_triggered"
    MANUAL_REPORT = "manual_report"
    LOOP = "loop"
    POLLING_JOB = "polling_job"
    SCHEDULED_TASK = "scheduled_task"
    BACKGROUND_TASK = "background_task"


#: Contexts from which an LLM call is permitted.
ALLOWED_CALL_CONTEXTS: frozenset[CallContext] = frozenset(
    {
        CallContext.USER_REQUEST,
        CallContext.EVENT_TRIGGERED,
        CallContext.MANUAL_REPORT,
    }
)

#: Contexts from which an LLM call is refused, because they repeat unattended.
FORBIDDEN_CALL_CONTEXTS: frozenset[CallContext] = frozenset(
    {
        CallContext.LOOP,
        CallContext.POLLING_JOB,
        CallContext.SCHEDULED_TASK,
        CallContext.BACKGROUND_TASK,
    }
)

#: Tiers cheapest-first. Escalation walks exactly one step along this tuple.
TIER_ORDER: tuple[ModelTier, ...] = (ModelTier.SMALL, ModelTier.MEDIUM, ModelTier.LARGE)

#: Smallest capable tier per task type. Intentionally contains no LARGE entry.
#:
#: Stage 3C's ``ExplanationBuilder`` already produced the conclusion, confidence,
#: evidence, risk factors and assumptions deterministically, so rendering,
#: summarising and narrating them are *transcription* tasks -- which is exactly
#: what small models are for. Only weighing several engine outputs against each
#: other (``PROBABILITY_REASONING``) and long multi-section coherence
#: (``REPORT_GENERATION``) start at MEDIUM.
TASK_TIER_MAP: dict[TaskType, ModelTier] = {
    TaskType.RENDER_EXPLANATION: ModelTier.SMALL,
    TaskType.SUMMARIZE: ModelTier.SMALL,
    TaskType.RISK_NARRATIVE: ModelTier.SMALL,
    TaskType.PROBABILITY_REASONING: ModelTier.MEDIUM,
    TaskType.REPORT_GENERATION: ModelTier.MEDIUM,
}

#: Settings attribute holding the operator's model override for each tier.
_TIER_SETTING_FIELD: dict[ModelTier, str] = {
    ModelTier.SMALL: "llm_model_small",
    ModelTier.MEDIUM: "llm_model_medium",
    ModelTier.LARGE: "llm_model_large",
}


class DisallowedCallContextError(RuntimeError):
    """Raised when an LLM call is attempted from a forbidden call context."""


def assert_context_allowed(context: CallContext) -> None:
    """Refuse LLM calls originating from a forbidden context.

    Args:
        context: Where the call came from.

    Raises:
        DisallowedCallContextError: If ``context`` is not in
            :data:`ALLOWED_CALL_CONTEXTS`.
    """
    if context not in ALLOWED_CALL_CONTEXTS:
        raise DisallowedCallContextError(
            f"LLM calls are forbidden from call context '{context.value}'. "
            f"Allowed contexts: {sorted(c.value for c in ALLOWED_CALL_CONTEXTS)}. "
            "Loops, polling jobs, scheduled tasks and background tasks must use "
            "deterministic logic."
        )


def escalate_tier(tier: ModelTier) -> ModelTier:
    """Return the next tier up, capped at :attr:`ModelTier.LARGE`.

    Args:
        tier: The tier to escalate from.

    Returns:
        Exactly one tier higher, or ``tier`` itself if already LARGE.
    """
    index = TIER_ORDER.index(tier)
    return TIER_ORDER[min(index + 1, len(TIER_ORDER) - 1)]


def resolve_model_name(
    tier: ModelTier,
    settings: Settings,
    default_models: dict[ModelTier, str],
) -> str:
    """Resolve the concrete model name for a tier.

    An operator override in settings wins; otherwise the provider's default table
    is used. A tier with neither raises rather than falling back to a larger (and
    more expensive) model.

    Args:
        tier: The tier to resolve.
        settings: Settings carrying the per-tier overrides.
        default_models: The provider's default model per tier.

    Returns:
        The model name to call.

    Raises:
        ValueError: If neither an override nor a provider default exists.
    """
    override = str(getattr(settings, _TIER_SETTING_FIELD[tier], "") or "")
    if override:
        return override
    default = default_models.get(tier, "")
    if not default:
        raise ValueError(
            f"No model configured for tier '{tier.value}'. Set "
            f"HERMES_{_TIER_SETTING_FIELD[tier].upper()} or give the provider a "
            "default for this tier. Refusing to fall back to a larger model."
        )
    return default


@dataclass(frozen=True)
class RoutingDecision:
    """The outcome of routing one task.

    Attributes:
        task_type: The task that was routed.
        tier: The tier chosen.
        escalated: True when the tier is one step above the mapped tier.
        reason: Why this tier was chosen; never empty.
    """

    task_type: TaskType
    tier: ModelTier
    escalated: bool
    reason: str


class ModelRouter:
    """Routes each task to the smallest capable model tier.

    Args:
        settings: Settings to read the escalation threshold and model overrides
            from. Defaults to :func:`hermes.core.config.get_settings`.
        default_models: The active provider's default model per tier, used by
            :meth:`model_name_for` when no override is configured.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        default_models: dict[ModelTier, str] | None = None,
    ) -> None:
        self._settings = settings if settings is not None else get_settings()
        self._default_models: dict[ModelTier, str] = dict(default_models or {})

    def route(
        self,
        task_type: TaskType,
        *,
        call_context: CallContext,
        input_chars: int = 0,
        previous_attempt_failed_validation: bool = False,
    ) -> RoutingDecision:
        """Choose a model tier for a task, refusing forbidden call contexts.

        Escalates exactly one tier when the input is larger than
        ``settings.llm_escalation_input_char_threshold`` or when a previous
        attempt failed validation. Never escalates above
        :attr:`ModelTier.LARGE`.

        Args:
            task_type: The task to route.
            call_context: Where the call originates from.
            input_chars: Size of the structured input, in characters.
            previous_attempt_failed_validation: True when a cheaper tier already
                produced output that failed validation.

        Returns:
            The :class:`RoutingDecision`.

        Raises:
            DisallowedCallContextError: If ``call_context`` is forbidden.
            KeyError: If ``task_type`` has no entry in :data:`TASK_TIER_MAP`.
        """
        assert_context_allowed(call_context)

        if task_type not in TASK_TIER_MAP:
            raise KeyError(f"No tier mapping for task type '{task_type}'")

        base_tier = TASK_TIER_MAP[task_type]
        threshold = int(self._settings.llm_escalation_input_char_threshold)

        triggers: list[str] = []
        if input_chars > threshold:
            triggers.append(f"input_chars={input_chars} exceeds threshold={threshold}")
        if previous_attempt_failed_validation:
            triggers.append("previous attempt failed validation")

        if not triggers:
            return RoutingDecision(
                task_type=task_type,
                tier=base_tier,
                escalated=False,
                reason=f"smallest capable tier for task '{task_type.value}'",
            )

        escalated_tier = escalate_tier(base_tier)
        reason = "escalated one tier: " + "; ".join(triggers)
        if escalated_tier == base_tier:
            reason = f"already at largest tier; {reason}"

        logger.warning(
            "llm_tier_escalated",
            task_type=task_type.value,
            call_context=call_context.value,
            base_tier=base_tier.value,
            tier=escalated_tier.value,
            reason=reason,
        )
        return RoutingDecision(
            task_type=task_type,
            tier=escalated_tier,
            escalated=True,
            reason=reason,
        )

    def model_name_for(self, tier: ModelTier) -> str:
        """Return the concrete model name to call for a tier.

        Args:
            tier: The tier to resolve.

        Returns:
            The operator override if set, otherwise the provider default.

        Raises:
            ValueError: If the tier has neither an override nor a default.
        """
        return resolve_model_name(tier, self._settings, self._default_models)
