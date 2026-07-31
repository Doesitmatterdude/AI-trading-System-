"""Versioned, slot-filled prompt templates for the Hermes LLM layer.

Prompts are data, not f-strings scattered through call sites. Three properties are
enforced in code:

* **Nothing partially filled ever escapes.** :meth:`PromptTemplate.render` computes
  the missing slots *before* formatting anything and raises
  :class:`MissingSlotError` naming every one of them. Unknown slots are rejected
  too, because a typo'd slot name means the intended value was silently dropped.
* **Templates are versioned, and the version is part of the cache key.** Bumping
  ``version`` invalidates every cached response for that template without an
  explicit purge (see :func:`hermes.llm.provider.compute_cache_key`).
* **Every system prompt is grounded.** :data:`GROUNDING_INSTRUCTION` is embedded in
  all of them, instructing the model to reason only from the supplied structured
  evidence and to state uncertainty rather than invent specifics. Stage 3C already
  did the reasoning deterministically; the model's job is to render it.

See ``docs/adr/ADR-018-model-routing-and-cost-control.md``.
"""

from __future__ import annotations

from dataclasses import dataclass

from hermes.core.logging import get_logger
from hermes.llm.provider import LLMRequest, compute_cache_key
from hermes.llm.router import CallContext, ModelTier, TaskType
from hermes.plugins.research_engine.explainability import Evidence, Explanation

logger = get_logger(module="llm_prompts")

#: Shared grounding clause embedded in every built-in system prompt.
GROUNDING_INSTRUCTION = (
    "Reason ONLY from the structured evidence supplied below. It was produced by "
    "deterministic analysis engines and is the complete set of facts available to "
    "you. Do not introduce prices, dates, percentages, token names, exchanges or "
    "any other specifics that do not appear in the supplied evidence. Cite the "
    "evidence you rely on by its factor name. Where the evidence is insufficient "
    "or conflicting, say so plainly and state the uncertainty; never invent a "
    "specific to fill a gap. Do not give financial advice or trading instructions."
)

#: The slots every built-in template consumes, i.e. a flattened Stage 3C Explanation.
EXPLANATION_SLOTS: frozenset[str] = frozenset(
    {
        "conclusion",
        "confidence",
        "supporting_evidence",
        "counter_evidence",
        "risk_factors",
        "assumptions",
        "data_quality",
        "sample_size",
        "similar_events_summary",
    }
)

#: Placeholder used where a Stage 3C field is empty, so a slot is never blank.
EMPTY_SLOT_TEXT = "none recorded"


class MissingSlotError(KeyError):
    """Raised when a required slot is absent; no prompt is produced."""


class UnknownSlotError(KeyError):
    """Raised when a slot is supplied that the template does not declare."""


class DuplicateTemplateError(ValueError):
    """Raised when the same ``(template_id, version)`` is registered twice."""


@dataclass(frozen=True)
class PromptTemplate:
    """An immutable, versioned prompt template.

    Attributes:
        template_id: Stable identifier, e.g. ``"render_explanation"``.
        version: Semantic version of this template's text.
        task_type: The task this template serves.
        system_prompt: System prompt; must contain :data:`GROUNDING_INSTRUCTION`.
        user_template: User prompt with ``{slot}`` placeholders.
        required_slots: Every slot name that must be supplied.
    """

    template_id: str
    version: str
    task_type: TaskType
    system_prompt: str
    user_template: str
    required_slots: frozenset[str]

    def render(self, slots: dict[str, str]) -> tuple[str, str]:
        """Render the system and user prompts from ``slots``.

        Validation happens before any formatting, so a partially filled prompt can
        never be returned or logged.

        Args:
            slots: Slot name to value.

        Returns:
            ``(system_prompt, user_prompt)``.

        Raises:
            MissingSlotError: If any required slot is absent. The message names
                every missing slot.
            UnknownSlotError: If a slot is supplied that is not declared.
        """
        missing = sorted(self.required_slots - set(slots))
        if missing:
            raise MissingSlotError(
                f"Template '{self.template_id}' v{self.version} is missing required "
                f"slot(s): {', '.join(missing)}. No prompt was rendered."
            )
        unknown = sorted(set(slots) - self.required_slots)
        if unknown:
            raise UnknownSlotError(
                f"Template '{self.template_id}' v{self.version} does not declare "
                f"slot(s): {', '.join(unknown)}. No prompt was rendered."
            )
        return self.system_prompt, self.user_template.format(**slots)


class PromptRegistry:
    """Registry of prompt templates keyed by ``(template_id, version)``.

    Multiple versions of a template coexist so a response cached under an older
    version stays attributable to the exact text that produced it.
    """

    def __init__(self) -> None:
        self._templates: dict[tuple[str, str], PromptTemplate] = {}

    def register(self, template: PromptTemplate) -> None:
        """Register a template.

        Args:
            template: The template to register.

        Raises:
            DuplicateTemplateError: If that id and version are already registered.
        """
        key = (template.template_id, template.version)
        if key in self._templates:
            raise DuplicateTemplateError(
                f"Template '{template.template_id}' v{template.version} is already "
                "registered. Bump the version instead of overwriting it."
            )
        self._templates[key] = template
        logger.debug(
            "prompt_template_registered",
            template_id=template.template_id,
            version=template.version,
            task_type=str(template.task_type),
        )

    def get(self, template_id: str, version: str) -> PromptTemplate:
        """Return one exact template version.

        Args:
            template_id: The template identifier.
            version: The exact version.

        Returns:
            The registered template.

        Raises:
            KeyError: If that id and version are not registered.
        """
        key = (template_id, version)
        if key not in self._templates:
            raise KeyError(f"No prompt template '{template_id}' v{version} is registered")
        return self._templates[key]

    def latest(self, template_id: str) -> PromptTemplate:
        """Return the highest registered version of a template.

        Versions are compared as tuples of integers where possible, falling back to
        string order for non-numeric components.

        Args:
            template_id: The template identifier.

        Returns:
            The template with the highest version.

        Raises:
            KeyError: If no version of that template is registered.
        """
        versions = self.list_versions(template_id)
        if not versions:
            raise KeyError(f"No prompt template '{template_id}' is registered")
        return self._templates[(template_id, versions[-1])]

    def list_versions(self, template_id: str) -> list[str]:
        """Return every registered version of a template, lowest first.

        Args:
            template_id: The template identifier.

        Returns:
            Sorted version strings; empty if the template is unknown.
        """
        versions = [tid_version for tid, tid_version in self._templates if tid == template_id]
        return sorted(versions, key=_version_sort_key)

    def list_template_ids(self) -> list[str]:
        """Return every registered template id, sorted."""
        return sorted({tid for tid, _ in self._templates})


def _version_sort_key(version: str) -> tuple[tuple[int, str], ...]:
    """Build a sort key that orders numeric version components numerically."""
    parts: list[tuple[int, str]] = []
    for part in version.split("."):
        if part.isdigit():
            parts.append((int(part), ""))
        else:
            parts.append((0, part))
    return tuple(parts)


def build_request(
    template: PromptTemplate,
    slots: dict[str, str],
    *,
    call_context: CallContext,
    tier: ModelTier,
    max_tokens: int = 1024,
    temperature: float = 0.0,
) -> LLMRequest:
    """Render a template into an :class:`~hermes.llm.provider.LLMRequest`.

    The request's ``cache_key`` is derived from the template id, the template
    version, the tier and the slots -- never from the rendered text -- so the key
    is stable against incidental whitespace changes and changes when the template
    version is bumped.

    Args:
        template: The template to render.
        slots: Slot values.
        call_context: Where the call originates from.
        tier: The tier the router chose.
        max_tokens: Upper bound on completion tokens.
        temperature: Sampling temperature; defaults to deterministic.

    Returns:
        A fully rendered request.

    Raises:
        MissingSlotError: If a required slot is absent.
        UnknownSlotError: If an undeclared slot is supplied.
    """
    system_prompt, user_prompt = template.render(slots)
    return LLMRequest(
        prompt=user_prompt,
        system_prompt=system_prompt,
        tier=tier,
        task_type=template.task_type,
        call_context=call_context,
        max_tokens=max_tokens,
        temperature=temperature,
        template_id=template.template_id,
        template_version=template.version,
        cache_key=compute_cache_key(
            template_id=template.template_id,
            template_version=template.version,
            tier=tier,
            slots=slots,
        ),
    )


def _format_evidence(items: list[Evidence]) -> str:
    """Flatten Evidence dataclasses into one line each.

    Args:
        items: The evidence to flatten.

    Returns:
        A newline-separated block, or :data:`EMPTY_SLOT_TEXT` when empty.
    """
    if not items:
        return EMPTY_SLOT_TEXT
    return "\n".join(
        f"- {item.factor}: {item.value} (weight={item.weight:.3f}, source={item.source})"
        for item in items
    )


def _format_bullets(items: list[str]) -> str:
    """Flatten a list of strings into a bullet block.

    Args:
        items: The strings to flatten.

    Returns:
        A newline-separated block, or :data:`EMPTY_SLOT_TEXT` when empty.
    """
    if not items:
        return EMPTY_SLOT_TEXT
    return "\n".join(f"- {item}" for item in items)


def explanation_to_slots(explanation: Explanation) -> dict[str, str]:
    """Flatten a Stage 3C :class:`Explanation` into template slots.

    This is the Stage 3C to Stage 4A seam: the deterministic engines produced the
    structure, and this function turns it into the exact slot set every built-in
    template declares. No interpretation happens here.

    Args:
        explanation: The structured explanation to flatten.

    Returns:
        A dict whose keys are exactly :data:`EXPLANATION_SLOTS`.
    """
    return {
        "conclusion": explanation.conclusion or EMPTY_SLOT_TEXT,
        "confidence": f"{explanation.confidence:.3f}",
        "supporting_evidence": _format_evidence(explanation.supporting_evidence),
        "counter_evidence": _format_evidence(explanation.counter_evidence),
        "risk_factors": _format_bullets(explanation.risk_factors),
        "assumptions": _format_bullets(explanation.assumptions),
        "data_quality": f"{explanation.data_quality:.3f}",
        "sample_size": str(explanation.sample_size),
        "similar_events_summary": explanation.similar_events_summary or EMPTY_SLOT_TEXT,
    }


_EVIDENCE_BLOCK = """\
CONCLUSION (computed deterministically):
{conclusion}

CONFIDENCE: {confidence}
DATA QUALITY: {data_quality}
SAMPLE SIZE: {sample_size}

SUPPORTING EVIDENCE:
{supporting_evidence}

COUNTER-EVIDENCE:
{counter_evidence}

RISK FACTORS:
{risk_factors}

ASSUMPTIONS:
{assumptions}

SIMILAR HISTORICAL EVENTS:
{similar_events_summary}"""


def _system_prompt(role: str) -> str:
    """Compose a system prompt from a role sentence plus the grounding clause."""
    return f"{role}\n\n{GROUNDING_INSTRUCTION}"


#: One template per task type. Each takes a flattened Stage 3C Explanation.
BUILTIN_TEMPLATES: tuple[PromptTemplate, ...] = (
    PromptTemplate(
        template_id="render_explanation",
        version="1.0.0",
        task_type=TaskType.RENDER_EXPLANATION,
        system_prompt=_system_prompt(
            "You transcribe a structured analysis into two or three plain sentences "
            "for a human reader. The analysis is already complete; you are not "
            "performing it. Add no conclusions of your own."
        ),
        user_template=(
            "Restate the following analysis in plain prose. Keep every number "
            "exactly as given.\n\n" + _EVIDENCE_BLOCK
        ),
        required_slots=EXPLANATION_SLOTS,
    ),
    PromptTemplate(
        template_id="summarize",
        version="1.0.0",
        task_type=TaskType.SUMMARIZE,
        system_prompt=_system_prompt(
            "You compress a structured analysis into a single short paragraph, "
            "keeping the conclusion, the confidence and the single largest risk."
        ),
        user_template=(
            "Summarise the following analysis in at most three sentences.\n\n" + _EVIDENCE_BLOCK
        ),
        required_slots=EXPLANATION_SLOTS,
    ),
    PromptTemplate(
        template_id="risk_narrative",
        version="1.0.0",
        task_type=TaskType.RISK_NARRATIVE,
        system_prompt=_system_prompt(
            "You narrate the already-identified risk factors and counter-evidence "
            "so a human can weigh them. You do not rank, score or add risks."
        ),
        user_template=(
            "Describe the risks in the following analysis, using only the risk "
            "factors, counter-evidence and assumptions listed.\n\n" + _EVIDENCE_BLOCK
        ),
        required_slots=EXPLANATION_SLOTS,
    ),
    PromptTemplate(
        template_id="probability_reasoning",
        version="1.0.0",
        task_type=TaskType.PROBABILITY_REASONING,
        system_prompt=_system_prompt(
            "You explain how the supplied evidence items weigh against each other "
            "to produce the stated confidence. You may not recompute the "
            "confidence, and you may not state a probability that is not given."
        ),
        user_template=(
            "Explain how the supporting evidence and counter-evidence below "
            "combine to yield the stated confidence, and where that reasoning is "
            "weakest.\n\n" + _EVIDENCE_BLOCK
        ),
        required_slots=EXPLANATION_SLOTS,
    ),
    PromptTemplate(
        template_id="report_generation",
        version="1.0.0",
        task_type=TaskType.REPORT_GENERATION,
        system_prompt=_system_prompt(
            "You assemble a short multi-section report from a structured analysis. "
            "Use the sections: Finding, Evidence, Risks, Assumptions, Data Quality. "
            "Every statement must trace to a supplied evidence item."
        ),
        user_template=(
            "Write the report from the following analysis. Use the sections "
            "Finding, Evidence, Risks, Assumptions, Data Quality.\n\n" + _EVIDENCE_BLOCK
        ),
        required_slots=EXPLANATION_SLOTS,
    ),
)


def default_registry() -> PromptRegistry:
    """Return a new registry pre-populated with :data:`BUILTIN_TEMPLATES`.

    A fresh instance is returned on each call so a caller registering an extra
    template cannot mutate state shared with unrelated callers.

    Returns:
        A registry containing one template per :class:`TaskType`.
    """
    registry = PromptRegistry()
    for template in BUILTIN_TEMPLATES:
        registry.register(template)
    return registry
