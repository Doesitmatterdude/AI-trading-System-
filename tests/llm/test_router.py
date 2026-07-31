"""Tests for the model router: tier mapping, escalation, and the loop prohibition.

The two most important assertions in this file are that ``LARGE`` never appears in
``TASK_TIER_MAP`` (so the most expensive tier is unreachable by default) and that
every forbidden call context is refused in code.
"""

from __future__ import annotations

import pytest

from hermes.core.config import Settings
from hermes.llm import router as router_module
from hermes.llm.router import (
    ALLOWED_CALL_CONTEXTS,
    FORBIDDEN_CALL_CONTEXTS,
    TASK_TIER_MAP,
    TIER_ORDER,
    CallContext,
    DisallowedCallContextError,
    ModelRouter,
    ModelTier,
    RoutingDecision,
    TaskType,
    assert_context_allowed,
    escalate_tier,
)


def make_settings(**overrides: object) -> Settings:
    """Build a Settings instance with explicit overrides and no env dependency."""
    return Settings(**overrides)  # type: ignore[arg-type]


@pytest.fixture
def settings() -> Settings:
    """Settings with the default 8000-character escalation threshold."""
    return make_settings(llm_escalation_input_char_threshold=8000)


@pytest.fixture
def router(settings: Settings) -> ModelRouter:
    """Router with no provider default models configured."""
    return ModelRouter(settings=settings)


class TestTaskTierMap:
    """The mapping itself is the primary cost control."""

    @pytest.mark.parametrize(
        ("task_type", "expected"),
        [
            (TaskType.RENDER_EXPLANATION, ModelTier.SMALL),
            (TaskType.SUMMARIZE, ModelTier.SMALL),
            (TaskType.RISK_NARRATIVE, ModelTier.SMALL),
            (TaskType.PROBABILITY_REASONING, ModelTier.MEDIUM),
            (TaskType.REPORT_GENERATION, ModelTier.MEDIUM),
        ],
    )
    def test_each_task_lands_on_its_mapped_tier(
        self, router: ModelRouter, task_type: TaskType, expected: ModelTier
    ) -> None:
        """route() returns the mapped tier for each task type."""
        decision = router.route(task_type, call_context=CallContext.USER_REQUEST)
        assert decision.tier is expected
        assert decision.escalated is False

    def test_large_is_not_reachable_by_default(self) -> None:
        """No task type maps to LARGE: it is escalation-only."""
        assert ModelTier.LARGE not in TASK_TIER_MAP.values()

    def test_render_explanation_is_small(self) -> None:
        """Rendering an already-structured Explanation is a transcription task."""
        assert TASK_TIER_MAP[TaskType.RENDER_EXPLANATION] is ModelTier.SMALL

    def test_every_task_type_is_mapped(self) -> None:
        """A new TaskType cannot silently inherit a default tier."""
        assert set(TASK_TIER_MAP) == set(TaskType)

    def test_tier_order_is_cheapest_first(self) -> None:
        """TIER_ORDER must list every tier exactly once, cheapest first."""
        assert TIER_ORDER == (ModelTier.SMALL, ModelTier.MEDIUM, ModelTier.LARGE)
        assert set(TIER_ORDER) == set(ModelTier)


class TestEscalation:
    """Escalation is one declarative rule with exactly two triggers."""

    def test_no_escalation_below_char_threshold(self, router: ModelRouter) -> None:
        """Input at or below the threshold does not escalate."""
        decision = router.route(
            TaskType.RENDER_EXPLANATION,
            call_context=CallContext.USER_REQUEST,
            input_chars=8000,
        )
        assert decision.escalated is False
        assert decision.tier is ModelTier.SMALL

    def test_escalation_above_char_threshold(self, router: ModelRouter) -> None:
        """Input above the threshold escalates exactly one tier."""
        decision = router.route(
            TaskType.RENDER_EXPLANATION,
            call_context=CallContext.USER_REQUEST,
            input_chars=8001,
        )
        assert decision.escalated is True
        assert decision.tier is ModelTier.MEDIUM
        assert decision.reason

    def test_escalation_on_failed_validation(self, router: ModelRouter) -> None:
        """A previous validation failure escalates exactly one tier."""
        decision = router.route(
            TaskType.SUMMARIZE,
            call_context=CallContext.USER_REQUEST,
            previous_attempt_failed_validation=True,
        )
        assert decision.escalated is True
        assert decision.tier is ModelTier.MEDIUM
        assert "failed validation" in decision.reason

    def test_escalation_is_capped_at_large(self, router: ModelRouter) -> None:
        """A MEDIUM task escalates to LARGE and no further."""
        decision = router.route(
            TaskType.REPORT_GENERATION,
            call_context=CallContext.USER_REQUEST,
            input_chars=100_000,
            previous_attempt_failed_validation=True,
        )
        assert decision.tier is ModelTier.LARGE

        assert escalate_tier(ModelTier.LARGE) is ModelTier.LARGE

    def test_escalation_never_skips_a_tier(self, router: ModelRouter) -> None:
        """Both triggers firing at once still moves only one tier."""
        decision = router.route(
            TaskType.RENDER_EXPLANATION,
            call_context=CallContext.USER_REQUEST,
            input_chars=1_000_000,
            previous_attempt_failed_validation=True,
        )
        assert decision.tier is ModelTier.MEDIUM

    def test_escalation_is_logged_at_warning(self, router: ModelRouter, recording_logger) -> None:
        """Escalation emits a WARNING carrying the reason."""
        recorder = recording_logger(router_module)
        router.route(
            TaskType.RENDER_EXPLANATION,
            call_context=CallContext.USER_REQUEST,
            input_chars=9000,
        )
        assert recorder.events("warning") == ["llm_tier_escalated"]
        _, _, kwargs = recorder.records[0]
        assert kwargs["tier"] == "medium"
        assert "8000" in kwargs["reason"]

    def test_no_escalation_emits_no_warning(
        self, router: ModelRouter, recording_logger
    ) -> None:
        """The common path is silent, so escalations stand out in the logs."""
        recorder = recording_logger(router_module)
        router.route(TaskType.RENDER_EXPLANATION, call_context=CallContext.USER_REQUEST)
        assert recorder.records == []

    def test_threshold_comes_from_settings(self) -> None:
        """A lowered threshold escalates a smaller input."""
        router = ModelRouter(settings=make_settings(llm_escalation_input_char_threshold=10))
        decision = router.route(
            TaskType.SUMMARIZE, call_context=CallContext.USER_REQUEST, input_chars=11
        )
        assert decision.escalated is True


class TestCallContextProhibition:
    """Loops, polling jobs and scheduled tasks are refused, not warned about."""

    @pytest.mark.parametrize("context", sorted(FORBIDDEN_CALL_CONTEXTS))
    def test_forbidden_contexts_are_refused_by_route(
        self, router: ModelRouter, context: CallContext
    ) -> None:
        """Every forbidden context raises from route()."""
        with pytest.raises(DisallowedCallContextError, match=context.value):
            router.route(TaskType.RENDER_EXPLANATION, call_context=context)

    @pytest.mark.parametrize("context", sorted(ALLOWED_CALL_CONTEXTS))
    def test_allowed_contexts_are_permitted(
        self, router: ModelRouter, context: CallContext
    ) -> None:
        """Every allowed context routes normally."""
        decision = router.route(TaskType.RENDER_EXPLANATION, call_context=context)
        assert isinstance(decision, RoutingDecision)

    @pytest.mark.parametrize("context", sorted(FORBIDDEN_CALL_CONTEXTS))
    def test_assert_context_allowed_raises(self, context: CallContext) -> None:
        """The standalone guard raises for forbidden contexts."""
        with pytest.raises(DisallowedCallContextError):
            assert_context_allowed(context)

    def test_context_sets_partition_the_enum(self) -> None:
        """A newly added CallContext cannot default to 'allowed'."""
        assert ALLOWED_CALL_CONTEXTS | FORBIDDEN_CALL_CONTEXTS == set(CallContext)
        assert not ALLOWED_CALL_CONTEXTS & FORBIDDEN_CALL_CONTEXTS

    def test_loop_is_forbidden(self) -> None:
        """Spelled out explicitly so the intent survives refactors."""
        assert CallContext.LOOP in FORBIDDEN_CALL_CONTEXTS
        assert CallContext.POLLING_JOB in FORBIDDEN_CALL_CONTEXTS
        assert CallContext.SCHEDULED_TASK in FORBIDDEN_CALL_CONTEXTS
        assert CallContext.BACKGROUND_TASK in FORBIDDEN_CALL_CONTEXTS


class TestModelNameResolution:
    """Model names come from settings, else the provider table, else an error."""

    def test_settings_override_wins(self) -> None:
        """A non-empty settings override is used verbatim."""
        router = ModelRouter(
            settings=make_settings(llm_model_small="operator-choice"),
            default_models={ModelTier.SMALL: "provider-default"},
        )
        assert router.model_name_for(ModelTier.SMALL) == "operator-choice"

    def test_provider_default_used_when_override_empty(self) -> None:
        """An empty override falls through to the provider default table."""
        router = ModelRouter(
            settings=make_settings(llm_model_medium=""),
            default_models={ModelTier.MEDIUM: "provider-default"},
        )
        assert router.model_name_for(ModelTier.MEDIUM) == "provider-default"

    def test_missing_tier_raises_instead_of_upgrading(self) -> None:
        """A tier with no model must raise, never silently use a larger model."""
        router = ModelRouter(
            settings=make_settings(),
            default_models={ModelTier.SMALL: "small-model"},
        )
        with pytest.raises(ValueError, match="No model configured for tier 'large'"):
            router.model_name_for(ModelTier.LARGE)
