"""Tests for the deterministic explanation fallback renderer.

This is the zero-cost path taken when the budget breaker trips or a provider fails,
so it must never raise and must never depend on a vendor SDK.
"""

from __future__ import annotations

import ast
import inspect
import pathlib
import re

from hermes.llm import fallback as fallback_module
from hermes.llm.fallback import render_explanation_deterministically
from hermes.plugins.research_engine.explainability import Evidence, Explanation


def rich_explanation() -> Explanation:
    """Build an Explanation with every field populated."""
    return Explanation(
        conclusion="Historical listings show a 5.00% average 24h return",
        confidence=0.82,
        supporting_evidence=[
            Evidence(
                factor="historical_win_rate",
                value="70.0%",
                weight=0.7,
                direction="supporting",
                source="impact_engine",
            )
        ],
        counter_evidence=[
            Evidence(
                factor="volatility_risk",
                value="std_dev=18.00%",
                weight=0.6,
                direction="opposing",
                source="impact_engine",
            )
        ],
        risk_factors=["High outcome variance", "Small sample size for tier 2"],
        assumptions=["Historical patterns repeat", "Event classification is accurate"],
        data_quality=0.75,
        sample_size=50,
        similar_events_summary="evt_1 (score=0.900, outcome=pump)",
    )


class TestDeterminism:
    """The same input must always produce the same output."""

    def test_repeated_calls_are_identical(self) -> None:
        """Rendering twice yields byte-identical strings."""
        explanation = rich_explanation()
        assert render_explanation_deterministically(
            explanation
        ) == render_explanation_deterministically(explanation)

    def test_equal_explanations_render_equally(self) -> None:
        """Two separately constructed but equal Explanations render the same."""
        assert render_explanation_deterministically(
            rich_explanation()
        ) == render_explanation_deterministically(rich_explanation())

    def test_output_is_a_non_empty_string(self) -> None:
        """The renderer returns text, not a structure."""
        rendered = render_explanation_deterministically(rich_explanation())
        assert isinstance(rendered, str)
        assert rendered.strip()


class TestContentCompleteness:
    """No field of the Explanation may be silently dropped."""

    def test_conclusion_appears(self) -> None:
        """The conclusion is rendered verbatim."""
        explanation = rich_explanation()
        assert explanation.conclusion in render_explanation_deterministically(explanation)

    def test_every_risk_factor_appears(self) -> None:
        """All risk factors are rendered."""
        explanation = rich_explanation()
        rendered = render_explanation_deterministically(explanation)
        for risk in explanation.risk_factors:
            assert risk in rendered

    def test_every_assumption_appears(self) -> None:
        """All assumptions are rendered."""
        explanation = rich_explanation()
        rendered = render_explanation_deterministically(explanation)
        for assumption in explanation.assumptions:
            assert assumption in rendered

    def test_evidence_factors_appear(self) -> None:
        """Supporting and counter evidence are both rendered with their factors."""
        explanation = rich_explanation()
        rendered = render_explanation_deterministically(explanation)
        assert "historical_win_rate" in rendered
        assert "volatility_risk" in rendered

    def test_numeric_fields_appear(self) -> None:
        """Confidence, data quality and sample size are all present."""
        rendered = render_explanation_deterministically(rich_explanation())
        assert "0.820" in rendered
        assert "0.750" in rendered
        assert "50" in rendered

    def test_similar_events_summary_appears_when_present(self) -> None:
        """The optional summary is rendered when set."""
        explanation = rich_explanation()
        rendered = render_explanation_deterministically(explanation)
        assert explanation.similar_events_summary is not None
        assert explanation.similar_events_summary in rendered


class TestEdgeCases:
    """The fallback must never raise; it is the last resort."""

    def test_empty_explanation_renders(self) -> None:
        """A default-constructed Explanation renders without raising."""
        rendered = render_explanation_deterministically(Explanation(conclusion="", confidence=0.0))
        assert "Conclusion:" in rendered
        assert "(none recorded)" in rendered

    def test_missing_optional_summary_is_omitted(self) -> None:
        """No 'Similar historical events' heading when there is no summary."""
        rendered = render_explanation_deterministically(
            Explanation(conclusion="c", confidence=0.1)
        )
        assert "Similar historical events" not in rendered

    def test_marks_itself_as_llm_free(self) -> None:
        """The output states that no LLM was involved."""
        rendered = render_explanation_deterministically(rich_explanation())
        assert "without an LLM" in rendered


class TestNoVendorDependency:
    """The fallback path must not import a vendor SDK, even lazily."""

    def test_no_vendor_import_anywhere_in_the_module(self) -> None:
        """AST walk finds no anthropic/openai import at any scope."""
        source = pathlib.Path(inspect.getsourcefile(fallback_module)).read_text()  # type: ignore[arg-type]
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in ("anthropic", "openai")
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in ("anthropic", "openai")

    def test_no_llm_provider_import(self) -> None:
        """The renderer does not reach into the provider layer at all."""
        source = pathlib.Path(inspect.getsourcefile(fallback_module)).read_text()  # type: ignore[arg-type]
        assert not re.search(r"^\s*from hermes\.llm\.provider", source, re.MULTILINE)
