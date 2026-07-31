"""Tests for the versioned prompt template system.

The load-bearing assertions: a missing slot raises and returns nothing, an unknown
slot is rejected, every built-in system prompt carries the grounding instruction,
and bumping a template version changes the cache key (so a prompt edit cannot serve
a stale cached answer).
"""

from __future__ import annotations

import pytest

from hermes.llm.prompts import (
    BUILTIN_TEMPLATES,
    EMPTY_SLOT_TEXT,
    EXPLANATION_SLOTS,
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
from hermes.llm.router import CallContext, ModelTier, TaskType
from hermes.plugins.research_engine.confidence import ConfidenceAssessment
from hermes.plugins.research_engine.correlation import CorrelationResult
from hermes.plugins.research_engine.explainability import (
    Evidence,
    Explanation,
    ExplanationBuilder,
)
from hermes.plugins.research_engine.impact import EventImpactProfile
from hermes.plugins.research_engine.models import EventCategory, ResearchEvent
from hermes.plugins.research_engine.regime import MarketRegime, RegimeClassification
from hermes.plugins.research_engine.similarity import (
    ProbabilityDistribution,
    SimilarEvent,
)


def full_slots(**overrides: str) -> dict[str, str]:
    """Return a complete slot dict for the built-in templates."""
    slots = {name: f"value-for-{name}" for name in EXPLANATION_SLOTS}
    slots.update(overrides)
    return slots


def tiny_template(version: str = "1.0.0") -> PromptTemplate:
    """Return a two-slot template for focused slot-filling tests."""
    return PromptTemplate(
        template_id="tiny",
        version=version,
        task_type=TaskType.SUMMARIZE,
        system_prompt=f"Role.\n\n{GROUNDING_INSTRUCTION}",
        user_template="A={alpha} B={beta}",
        required_slots=frozenset({"alpha", "beta"}),
    )


class TestSlotFilling:
    """Rendering succeeds only when the slot set matches exactly."""

    def test_all_slots_substituted(self) -> None:
        """Every placeholder is replaced and no brace survives."""
        system, user = tiny_template().render({"alpha": "1", "beta": "2"})
        assert user == "A=1 B=2"
        assert "{" not in user
        assert GROUNDING_INSTRUCTION in system

    def test_builtin_renders_without_leftover_braces(self) -> None:
        """A built-in template fully renders from a complete slot dict."""
        template = default_registry().get("render_explanation", "1.0.0")
        _, user = template.render(full_slots())
        assert "{" not in user
        for name in EXPLANATION_SLOTS:
            assert f"value-for-{name}" in user

    def test_missing_slot_raises_and_names_it(self) -> None:
        """The error names the missing slot and no prompt is produced."""
        with pytest.raises(MissingSlotError) as excinfo:
            tiny_template().render({"alpha": "1"})
        assert "beta" in str(excinfo.value)
        assert "No prompt was rendered" in str(excinfo.value)

    def test_missing_slot_names_every_missing_slot(self) -> None:
        """All missing slots are reported at once, not one per attempt."""
        with pytest.raises(MissingSlotError) as excinfo:
            tiny_template().render({})
        message = str(excinfo.value)
        assert "alpha" in message
        assert "beta" in message

    def test_missing_slot_returns_nothing(self) -> None:
        """No partially filled prompt escapes: the call raises instead."""
        result: tuple[str, str] | None = None
        try:
            result = tiny_template().render({"alpha": "1"})
        except MissingSlotError:
            pass
        assert result is None

    def test_unknown_slot_is_rejected(self) -> None:
        """A typo'd slot name would silently drop a value, so it raises."""
        with pytest.raises(UnknownSlotError, match="gamma"):
            tiny_template().render({"alpha": "1", "beta": "2", "gamma": "3"})

    def test_missing_is_reported_before_unknown(self) -> None:
        """A request that is both incomplete and wrong reports the missing slot."""
        with pytest.raises(MissingSlotError):
            tiny_template().render({"alpha": "1", "gamma": "3"})


class TestBuiltinTemplates:
    """One grounded template per task type, no gaps."""

    def test_one_template_per_task_type(self) -> None:
        """Every TaskType has exactly one built-in template."""
        assert len(BUILTIN_TEMPLATES) == len(TaskType)
        assert {t.task_type for t in BUILTIN_TEMPLATES} == set(TaskType)

    @pytest.mark.parametrize("template", BUILTIN_TEMPLATES, ids=lambda t: t.template_id)
    def test_system_prompt_is_grounded(self, template: PromptTemplate) -> None:
        """Every built-in system prompt embeds the grounding instruction."""
        assert GROUNDING_INSTRUCTION in template.system_prompt

    @pytest.mark.parametrize("template", BUILTIN_TEMPLATES, ids=lambda t: t.template_id)
    def test_grounding_forbids_invention_and_requires_uncertainty(
        self, template: PromptTemplate
    ) -> None:
        """The clause must actually say both things, not merely exist."""
        prompt = template.system_prompt
        assert "ONLY from the structured evidence" in prompt
        assert "state the uncertainty" in prompt
        assert "never invent a specific" in prompt

    @pytest.mark.parametrize("template", BUILTIN_TEMPLATES, ids=lambda t: t.template_id)
    def test_declares_the_explanation_slot_set(self, template: PromptTemplate) -> None:
        """Built-ins consume exactly a flattened Stage 3C Explanation."""
        assert template.required_slots == EXPLANATION_SLOTS

    @pytest.mark.parametrize("template", BUILTIN_TEMPLATES, ids=lambda t: t.template_id)
    def test_every_declared_slot_is_used(self, template: PromptTemplate) -> None:
        """A declared but unused slot would be dead weight in the cache key."""
        for slot in template.required_slots:
            assert "{" + slot + "}" in template.user_template

    def test_default_registry_contains_all_builtins(self) -> None:
        """default_registry() registers every built-in."""
        registry = default_registry()
        assert len(registry.list_template_ids()) == len(TaskType)

    def test_default_registry_is_not_shared(self) -> None:
        """Each call returns a fresh registry, so callers cannot cross-contaminate."""
        first = default_registry()
        first.register(tiny_template())
        assert "tiny" not in default_registry().list_template_ids()


class TestRegistryVersioning:
    """Versions coexist; latest() picks the highest."""

    def test_two_versions_are_distinct_and_both_retrievable(self) -> None:
        """Same id, different version: two separate objects, both stored."""
        registry = PromptRegistry()
        v1 = tiny_template("1.0.0")
        v2 = tiny_template("1.1.0")
        registry.register(v1)
        registry.register(v2)
        assert registry.get("tiny", "1.0.0") is v1
        assert registry.get("tiny", "1.1.0") is v2
        assert v1 is not v2

    def test_latest_returns_highest_version(self) -> None:
        """Version components are compared numerically, not as strings."""
        registry = PromptRegistry()
        registry.register(tiny_template("1.9.0"))
        registry.register(tiny_template("1.10.0"))
        assert registry.latest("tiny").version == "1.10.0"

    def test_list_versions_is_sorted_lowest_first(self) -> None:
        """list_versions() gives a deterministic order."""
        registry = PromptRegistry()
        for version in ("2.0.0", "1.0.0", "1.2.0"):
            registry.register(tiny_template(version))
        assert registry.list_versions("tiny") == ["1.0.0", "1.2.0", "2.0.0"]

    def test_duplicate_registration_raises(self) -> None:
        """Overwriting a version in place would orphan cached responses."""
        registry = PromptRegistry()
        registry.register(tiny_template())
        with pytest.raises(DuplicateTemplateError, match="already"):
            registry.register(tiny_template())

    def test_unknown_template_raises(self) -> None:
        """get() and latest() raise KeyError for unknown templates."""
        registry = PromptRegistry()
        with pytest.raises(KeyError):
            registry.get("nope", "1.0.0")
        with pytest.raises(KeyError):
            registry.latest("nope")
        assert registry.list_versions("nope") == []


class TestCacheKeyDerivation:
    """The template version must participate in the cache key."""

    def test_same_version_same_slots_same_key(self) -> None:
        """Two semantically identical requests share a key."""
        template = tiny_template()
        slots = {"alpha": "1", "beta": "2"}
        first = build_request(
            template, slots, call_context=CallContext.USER_REQUEST, tier=ModelTier.SMALL
        )
        second = build_request(
            template, slots, call_context=CallContext.USER_REQUEST, tier=ModelTier.SMALL
        )
        assert first.cache_key == second.cache_key

    def test_version_bump_changes_key(self) -> None:
        """Editing a template and bumping its version invalidates the cache."""
        slots = {"alpha": "1", "beta": "2"}
        old = build_request(
            tiny_template("1.0.0"),
            slots,
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )
        new = build_request(
            tiny_template("2.0.0"),
            slots,
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )
        assert old.cache_key != new.cache_key

    def test_slot_change_changes_key(self) -> None:
        """A different slot value is a different question."""
        template = tiny_template()
        first = build_request(
            template,
            {"alpha": "1", "beta": "2"},
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )
        second = build_request(
            template,
            {"alpha": "1", "beta": "3"},
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )
        assert first.cache_key != second.cache_key

    def test_call_context_is_not_part_of_the_key(self) -> None:
        """The answer does not depend on who asked, so the key must not either."""
        template = tiny_template()
        slots = {"alpha": "1", "beta": "2"}
        user = build_request(
            template, slots, call_context=CallContext.USER_REQUEST, tier=ModelTier.SMALL
        )
        event = build_request(
            template, slots, call_context=CallContext.EVENT_TRIGGERED, tier=ModelTier.SMALL
        )
        assert user.cache_key == event.cache_key


class TestBuildRequest:
    """build_request() produces a complete, credential-free request."""

    def test_request_carries_template_identity(self) -> None:
        """template_id and version travel with the request for auditability."""
        request = build_request(
            tiny_template("1.2.3"),
            {"alpha": "1", "beta": "2"},
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.MEDIUM,
        )
        assert request.template_id == "tiny"
        assert request.template_version == "1.2.3"
        assert request.tier is ModelTier.MEDIUM
        assert request.task_type is TaskType.SUMMARIZE

    def test_defaults_are_deterministic(self) -> None:
        """Temperature defaults to 0.0 so responses are reproducible."""
        request = build_request(
            tiny_template(),
            {"alpha": "1", "beta": "2"},
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )
        assert request.temperature == 0.0
        assert request.max_tokens == 1024

    def test_missing_slot_prevents_request_construction(self) -> None:
        """No LLMRequest exists if the prompt could not be fully rendered."""
        with pytest.raises(MissingSlotError):
            build_request(
                tiny_template(),
                {"alpha": "1"},
                call_context=CallContext.USER_REQUEST,
                tier=ModelTier.SMALL,
            )


class TestExplanationToSlots:
    """The Stage 3C to Stage 4A seam."""

    def test_slot_keys_match_the_declared_set(self) -> None:
        """explanation_to_slots produces exactly the declared slot names."""
        slots = explanation_to_slots(Explanation(conclusion="c", confidence=0.5))
        assert set(slots) == EXPLANATION_SLOTS

    def test_empty_lists_render_as_placeholder(self) -> None:
        """No slot is ever blank, so a prompt never has an empty section."""
        slots = explanation_to_slots(Explanation(conclusion="c", confidence=0.5))
        assert slots["supporting_evidence"] == EMPTY_SLOT_TEXT
        assert slots["risk_factors"] == EMPTY_SLOT_TEXT
        assert slots["similar_events_summary"] == EMPTY_SLOT_TEXT

    def test_evidence_is_flattened_with_factor_and_weight(self) -> None:
        """Evidence dataclasses become citable lines."""
        explanation = Explanation(
            conclusion="c",
            confidence=0.5,
            supporting_evidence=[
                Evidence(
                    factor="exchange_tier",
                    value="tier_1",
                    weight=0.8,
                    direction="supporting",
                    source="impact_engine",
                )
            ],
        )
        rendered = explanation_to_slots(explanation)["supporting_evidence"]
        assert "exchange_tier" in rendered
        assert "tier_1" in rendered
        assert "impact_engine" in rendered
        assert "0.800" in rendered

    def test_all_values_are_strings(self) -> None:
        """Slots must be strings so the cache key is stable."""
        explanation = Explanation(
            conclusion="c", confidence=0.5, data_quality=0.25, sample_size=42
        )
        for value in explanation_to_slots(explanation).values():
            assert isinstance(value, str)

    def test_composite_explanation_flows_into_a_request(self) -> None:
        """A real Stage 3C composite Explanation renders every built-in template."""
        builder = ExplanationBuilder()
        explanation = builder.build_composite_explanation(
            similar_events=[
                SimilarEvent(event_id="evt_1", similarity_score=0.9, outcome="pump")
            ],
            probability_distribution=ProbabilityDistribution(
                pump_pct=70.0,
                dump_pct=20.0,
                neutral_pct=10.0,
                average_return=5.0,
                sample_size=5,
            ),
            impact_profile=EventImpactProfile(
                event_type=EventCategory.LISTING,
                sample_size=50,
                avg_return_1h=2.0,
                avg_return_4h=3.5,
                avg_return_24h=5.0,
                avg_return_7d=3.0,
                median_return_24h=4.0,
                std_dev_24h=18.0,
                win_rate_24h=70.0,
                max_impact=20.0,
                min_impact=-25.0,
                confidence=0.85,
            ),
            current_event=ResearchEvent(
                event_type=EventCategory.LISTING,
                token_symbol="XYZ",
                title="XYZ listing",
            ),
            correlation_result=CorrelationResult(
                factors={"event_type": "listing", "market_regime": "bull"},
                sample_size=30,
                avg_return=7.0,
                win_rate=72.0,
                baseline_avg_return=4.0,
                baseline_win_rate=60.0,
                lift=75.0,
                statistical_significance=True,
                confidence=0.75,
            ),
            regime_classification=RegimeClassification(
                regime=MarketRegime.BULL,
                confidence=0.8,
                evidence=["BTC up 12%"],
            ),
            confidence_assessment=ConfidenceAssessment(
                confidence=0.82,
                evidence=["freshness=0.95", "source_quality=0.9"],
                freshness=0.95,
                source_quality=0.9,
                uncertainty=0.18,
            ),
        )
        assert isinstance(explanation, Explanation)

        slots = explanation_to_slots(explanation)
        for template in BUILTIN_TEMPLATES:
            request = build_request(
                template,
                slots,
                call_context=CallContext.USER_REQUEST,
                tier=ModelTier.SMALL,
            )
            assert request.prompt
            assert "{" not in request.prompt
            assert explanation.conclusion in request.prompt
            assert GROUNDING_INSTRUCTION in request.system_prompt
