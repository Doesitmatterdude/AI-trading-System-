"""Deterministic, LLM-free renderer for Stage 3C explanations.

``docs/ARCHITECTURE.md`` "LLM Call Requirements" #2 requires a deterministic
fallback for every LLM operation, and the budget circuit breaker creates exactly
the state that needs one: once :class:`~hermes.llm.budget.BudgetExhaustedError` is
raised, something must still be shown to the user. Without this module an exhausted
budget would be an unhandled error path.

One pure function over an :class:`~hermes.plugins.research_engine.explainability.Explanation`,
no third-party dependency, no vendor SDK, no network, and byte-identical output for
identical input.
"""

from __future__ import annotations

from hermes.plugins.research_engine.explainability import Evidence, Explanation

#: Text used where a Stage 3C field is empty.
EMPTY_SECTION_TEXT = "  (none recorded)"


def _render_evidence(items: list[Evidence]) -> list[str]:
    """Render Evidence dataclasses as indented lines."""
    if not items:
        return [EMPTY_SECTION_TEXT]
    return [
        f"  - {item.factor}: {item.value} "
        f"(weight={item.weight:.3f}, source={item.source})"
        for item in items
    ]


def _render_bullets(items: list[str]) -> list[str]:
    """Render plain strings as indented lines."""
    if not items:
        return [EMPTY_SECTION_TEXT]
    return [f"  - {item}" for item in items]


def render_explanation_deterministically(explanation: Explanation) -> str:
    """Render an Explanation to readable text without calling an LLM.

    Output is a pure function of the input: the same Explanation always produces
    the same string, and no field is summarised, reordered or interpreted.

    Args:
        explanation: The structured explanation to render.

    Returns:
        A multi-line summary covering the conclusion, confidence, supporting and
        counter evidence, risk factors, assumptions, data quality and sample size.
    """
    lines: list[str] = [
        "Conclusion:",
        f"  {explanation.conclusion}" if explanation.conclusion else EMPTY_SECTION_TEXT,
        "",
        f"Confidence: {explanation.confidence:.3f}",
        f"Data quality: {explanation.data_quality:.3f}",
        f"Sample size: {explanation.sample_size}",
        "",
        "Supporting evidence:",
        *_render_evidence(explanation.supporting_evidence),
        "",
        "Counter-evidence:",
        *_render_evidence(explanation.counter_evidence),
        "",
        "Risk factors:",
        *_render_bullets(explanation.risk_factors),
        "",
        "Assumptions:",
        *_render_bullets(explanation.assumptions),
    ]

    if explanation.similar_events_summary:
        lines.extend(["", "Similar historical events:", f"  {explanation.similar_events_summary}"])

    lines.extend(
        [
            "",
            "(Rendered deterministically without an LLM.)",
        ]
    )
    return "\n".join(lines)
