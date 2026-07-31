"""End-to-end composition of router + prompts + cache + budget + MockProvider.

The composition lives **in the test**, not in production code: the orchestrator that
wires these pieces together is the Stage 4B Decision Engine. What this file proves is
that the Stage 4A seams actually fit, that the second identical request costs nothing,
that a scheduled-task request never reaches either the cache or the provider, and
that an exhausted budget still leaves the caller with something to show.
"""

from __future__ import annotations

import socket
from dataclasses import replace

import pytest

from hermes.core.config import Settings
from hermes.core.metrics import MetricsRegistry
from hermes.llm.budget import BudgetExhaustedError, BudgetTracker
from hermes.llm.cache import InMemoryLLMCache
from hermes.llm.fallback import render_explanation_deterministically
from hermes.llm.prompts import build_request, default_registry, explanation_to_slots
from hermes.llm.provider import LLMRequest, LLMResponse, MockProvider
from hermes.llm.router import (
    CallContext,
    DisallowedCallContextError,
    ModelRouter,
    ModelTier,
    TaskType,
)
from hermes.plugins.research_engine.explainability import Evidence, Explanation
from tests.llm.conftest import NETWORK_FORBIDDEN_MESSAGE, run_async


class CountingMockProvider(MockProvider):
    """MockProvider that also reports a per-instance cost, for budget assertions."""

    def __init__(self, cost_usd: float = 0.0) -> None:
        super().__init__()
        self._cost_usd = cost_usd

    async def _complete(self, request: LLMRequest) -> LLMResponse:
        """Delegate to MockProvider, then stamp the configured cost."""
        response = await super()._complete(request)
        return replace(response, cost_usd=self._cost_usd)


class Pipeline:
    """Minimal composition of the Stage 4A pieces, for test purposes only."""

    def __init__(
        self,
        *,
        provider: MockProvider | None = None,
        budget_total: float = 100.0,
        reserve_fraction: float = 0.0,
        estimated_credits: float = 1.0,
    ) -> None:
        self.settings = Settings()
        self.router = ModelRouter(
            settings=self.settings, default_models={tier: f"mock-{tier}" for tier in ModelTier}
        )
        self.registry = default_registry()
        self.cache = InMemoryLLMCache(ttl_seconds=3600, max_entries=10)
        self.metrics = MetricsRegistry()
        self.budget = BudgetTracker(
            budget_total,
            warning_thresholds="0.5,0.8,0.95",
            reserve_fraction=reserve_fraction,
            credits_per_usd=1.0,
            metrics_registry=self.metrics,
        )
        self.provider = provider if provider is not None else CountingMockProvider()
        self.estimated_credits = estimated_credits

    def run(
        self,
        explanation: Explanation,
        *,
        task_type: TaskType = TaskType.RENDER_EXPLANATION,
        call_context: CallContext = CallContext.USER_REQUEST,
    ) -> tuple[LLMResponse, str]:
        """Route, budget-check, cache-check, call, record. Returns response and tier."""
        slots = explanation_to_slots(explanation)
        template = self.registry.latest(task_type.value)

        decision = self.router.route(
            task_type,
            call_context=call_context,
            input_chars=sum(len(value) for value in slots.values()),
        )
        request = build_request(
            template, slots, call_context=call_context, tier=decision.tier
        )

        cached = self.cache.get(request.cache_key)
        if cached is not None:
            self.budget.record_spend(cached, task_type=task_type, tier=decision.tier)
            return cached, str(decision.tier)

        self.budget.check_affordable(
            self.estimated_credits, task_type=task_type, tier=decision.tier
        )
        response = run_async(self.provider.complete(request))
        self.cache.set(request.cache_key, response)
        self.budget.record_spend(response, task_type=task_type, tier=decision.tier)
        return response, str(decision.tier)


def explanation() -> Explanation:
    """A small but complete Stage 3C explanation."""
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
        risk_factors=["High outcome variance"],
        assumptions=["Historical patterns repeat"],
        data_quality=0.75,
        sample_size=50,
    )


class TestFirstPassThroughTheWholeLayer:
    """A cold request routes small, misses, calls the provider, costs nothing."""

    def test_first_pass_routes_small_and_calls_provider(self) -> None:
        """RENDER_EXPLANATION is a SMALL-tier transcription task."""
        pipeline = Pipeline()
        response, tier = pipeline.run(explanation())
        assert tier == "small"
        assert response.cached is False
        assert pipeline.provider.call_count == 1
        assert pipeline.cache.stats().misses == 1

    def test_first_pass_records_zero_credits(self) -> None:
        """MockProvider is free, so the budget does not move."""
        pipeline = Pipeline()
        pipeline.run(explanation())
        assert pipeline.budget.status().spent == 0.0
        assert len(pipeline.budget.spend_records()) == 1

    def test_response_text_is_produced(self) -> None:
        """The composed path returns usable text."""
        response, _ = Pipeline().run(explanation())
        assert response.text


class TestSecondPassHitsCache:
    """The same semantic request must not be paid for twice."""

    def test_second_pass_does_not_call_the_provider(self) -> None:
        """The provider call counter stays at one across two identical requests."""
        pipeline = Pipeline()
        pipeline.run(explanation())
        pipeline.run(explanation())
        assert pipeline.provider.call_count == 1
        assert pipeline.cache.stats().hits == 1

    def test_second_pass_is_marked_cached(self) -> None:
        """The second response reports cached=True."""
        pipeline = Pipeline()
        pipeline.run(explanation())
        second, _ = pipeline.run(explanation())
        assert second.cached is True

    def test_cache_hit_increments_credits_saved(self) -> None:
        """A hit on a priced response accumulates credits_saved."""
        pipeline = Pipeline(provider=CountingMockProvider(cost_usd=2.0))
        pipeline.run(explanation())
        pipeline.run(explanation())
        assert pipeline.cache.stats().credits_saved == pytest.approx(2.0)

    def test_cached_call_contributes_zero_credits(self) -> None:
        """Only the first, uncached call is charged."""
        pipeline = Pipeline(provider=CountingMockProvider(cost_usd=2.0))
        pipeline.run(explanation())
        pipeline.run(explanation())
        assert pipeline.budget.status().spent == pytest.approx(2.0)
        assert pipeline.budget.spend_by_task_type() == {
            "render_explanation": pytest.approx(2.0)
        }

    def test_metrics_registry_reports_the_composed_spend(self) -> None:
        """Spend flows through the existing registry, not a parallel path."""
        pipeline = Pipeline(provider=CountingMockProvider(cost_usd=2.0))
        pipeline.run(explanation())
        pipeline.run(explanation())
        records = pipeline.budget.spend_records()
        assert pipeline.metrics.compute_metric("llm_calls_total", records).value == 2.0
        assert pipeline.metrics.compute_metric(
            "llm_cached_call_rate", records
        ).value == pytest.approx(0.5)
        assert pipeline.metrics.compute_metric(
            "llm_credits_spent", records
        ).value == pytest.approx(pipeline.budget.status().spent)


class TestForbiddenContextShortCircuits:
    """A scheduled task is refused before cache or provider is touched."""

    @pytest.mark.parametrize(
        "context",
        [
            CallContext.SCHEDULED_TASK,
            CallContext.POLLING_JOB,
            CallContext.LOOP,
            CallContext.BACKGROUND_TASK,
        ],
    )
    def test_refused_before_cache_and_provider(self, context: CallContext) -> None:
        """Neither the cache nor the provider records any activity."""
        pipeline = Pipeline()
        with pytest.raises(DisallowedCallContextError):
            pipeline.run(explanation(), call_context=context)
        assert pipeline.provider.call_count == 0
        stats = pipeline.cache.stats()
        assert stats.hits == 0
        assert stats.misses == 0
        assert pipeline.budget.status().spent == 0.0

    def test_warm_cache_does_not_serve_a_forbidden_context(self) -> None:
        """Even with the answer already cached, a scheduled task is refused."""
        pipeline = Pipeline()
        pipeline.run(explanation())
        hits_before = pipeline.cache.stats().hits
        with pytest.raises(DisallowedCallContextError):
            pipeline.run(explanation(), call_context=CallContext.SCHEDULED_TASK)
        assert pipeline.cache.stats().hits == hits_before


class TestExhaustedBudgetFallsBack:
    """An exhausted budget raises, and the caller degrades deterministically."""

    def test_composed_path_raises_when_exhausted(self) -> None:
        """check_affordable refuses once the cap is reached."""
        pipeline = Pipeline(
            provider=CountingMockProvider(cost_usd=6.0),
            budget_total=10.0,
            estimated_credits=6.0,
        )
        pipeline.run(explanation())
        with pytest.raises(BudgetExhaustedError):
            pipeline.run(
                Explanation(conclusion="a different question", confidence=0.5),
                task_type=TaskType.SUMMARIZE,
            )

    def test_fallback_still_produces_output(self) -> None:
        """The caller's deterministic fallback covers the refusal."""
        pipeline = Pipeline(
            provider=CountingMockProvider(cost_usd=6.0),
            budget_total=10.0,
            estimated_credits=6.0,
        )
        pipeline.run(explanation())
        source = Explanation(conclusion="a different question", confidence=0.5)
        try:
            pipeline.run(source, task_type=TaskType.SUMMARIZE)
            rendered = ""
        except BudgetExhaustedError:
            rendered = render_explanation_deterministically(source)
        assert "a different question" in rendered
        assert "without an LLM" in rendered

    def test_breaker_stays_tripped_across_the_composed_path(self) -> None:
        """A later, cheaper request is still refused."""
        pipeline = Pipeline(
            provider=CountingMockProvider(cost_usd=6.0),
            budget_total=10.0,
            estimated_credits=6.0,
        )
        pipeline.run(explanation())
        for _ in range(2):
            with pytest.raises(BudgetExhaustedError):
                pipeline.run(
                    Explanation(conclusion="another", confidence=0.5),
                    task_type=TaskType.SUMMARIZE,
                )
        assert pipeline.budget.is_tripped is True


class TestRanUnderTheNetworkGuard:
    """This whole module ran offline, by construction."""

    def test_network_guard_is_active_in_this_module(self) -> None:
        """The autouse guard from tests/llm/conftest.py is installed here too."""
        with pytest.raises(AssertionError, match=NETWORK_FORBIDDEN_MESSAGE):
            socket.create_connection(("127.0.0.1", 9))

    def test_pipeline_provider_is_a_mock(self) -> None:
        """No real provider is reachable from this composition."""
        pipeline = Pipeline()
        assert isinstance(pipeline.provider, MockProvider)
        assert pipeline.provider.name == "mock"
