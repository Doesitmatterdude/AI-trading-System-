"""Tests for the latching credit budget breaker.

The assertions that matter most: at the cap ``check_affordable`` **raises** (it does
not log and allow), the breaker stays tripped, and the reserve cannot be drained by
a run of routine calls.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from hermes.core.metrics import MetricsRegistry
from hermes.llm import budget as budget_module
from hermes.llm.budget import (
    HIGH_VALUE_TASKS,
    BudgetError,
    BudgetExhaustedError,
    BudgetTracker,
    ReserveProtectedError,
    parse_thresholds,
)
from hermes.llm.provider import LLMResponse
from hermes.llm.router import ModelTier, TaskType


def response(cost_usd: float, *, cached: bool = False, model: str = "m") -> LLMResponse:
    """Build a response with a known USD cost."""
    return LLMResponse(
        text="t",
        model_used=model,
        prompt_tokens=10,
        completion_tokens=5,
        cost_usd=cost_usd,
        cached=cached,
        provider="anthropic",
    )


def tracker(
    total: float = 100.0,
    *,
    reserve_fraction: float = 0.2,
    thresholds: str = "0.5,0.8,0.95",
    credits_per_usd: float = 1.0,
) -> BudgetTracker:
    """Build a tracker with explicit, hand-checkable parameters."""
    return BudgetTracker(
        total,
        warning_thresholds=thresholds,
        reserve_fraction=reserve_fraction,
        credits_per_usd=credits_per_usd,
    )


class TestParseThresholds:
    """The comma-separated setting must be parsed strictly."""

    def test_parses_the_default(self) -> None:
        """The documented default parses to three ascending fractions."""
        assert parse_thresholds("0.5,0.8,0.95") == (0.5, 0.8, 0.95)

    def test_tolerates_whitespace(self) -> None:
        """Whitespace around components is ignored."""
        assert parse_thresholds(" 0.5 , 0.8 ") == (0.5, 0.8)

    def test_deduplicates_and_sorts(self) -> None:
        """Duplicates collapse and order is normalised."""
        assert parse_thresholds("0.8,0.5,0.8") == (0.5, 0.8)

    def test_ignores_empty_components(self) -> None:
        """Trailing commas do not produce a bogus threshold."""
        assert parse_thresholds("0.5,,0.9,") == (0.5, 0.9)

    def test_empty_string_yields_no_thresholds(self) -> None:
        """An empty setting disables warnings without erroring."""
        assert parse_thresholds("") == ()

    def test_rejects_zero(self) -> None:
        """A zero threshold would fire before anything was spent."""
        with pytest.raises(ValueError, match="out of range"):
            parse_thresholds("0,0.5")

    def test_rejects_above_one(self) -> None:
        """A threshold above the whole budget could never fire."""
        with pytest.raises(ValueError, match="out of range"):
            parse_thresholds("0.5,1.5")

    def test_rejects_negative(self) -> None:
        """Negative thresholds are meaningless."""
        with pytest.raises(ValueError, match="out of range"):
            parse_thresholds("-0.2")

    def test_accepts_exactly_one(self) -> None:
        """A threshold of 1.0 (the cap itself) is valid."""
        assert parse_thresholds("1.0") == (1.0,)

    def test_rejects_non_numeric(self) -> None:
        """A typo must fail loudly at construction."""
        with pytest.raises(ValueError, match="not a number"):
            parse_thresholds("0.5,high")


class TestConstructorValidation:
    """Invalid configuration must fail at construction, not at spend time."""

    def test_negative_total_rejected(self) -> None:
        """A negative budget is a configuration error."""
        with pytest.raises(ValueError, match="total_credits"):
            BudgetTracker(-1.0)

    def test_reserve_fraction_of_one_rejected(self) -> None:
        """A reserve of the entire budget would block every routine task."""
        with pytest.raises(ValueError, match="reserve_fraction"):
            BudgetTracker(100.0, reserve_fraction=1.0)

    def test_bad_threshold_rejected(self) -> None:
        """Threshold parsing happens at construction."""
        with pytest.raises(ValueError):
            BudgetTracker(100.0, warning_thresholds="nope")


class TestSpendAccounting:
    """status() arithmetic must be exact."""

    def test_spend_accumulates(self) -> None:
        """Two calls sum."""
        tr = tracker()
        tr.record_spend(response(10.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        tr.record_spend(response(5.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        assert tr.status().spent == pytest.approx(15.0)

    def test_status_arithmetic(self) -> None:
        """remaining, reserve, spendable_remaining and fraction_used all agree."""
        tr = tracker(100.0, reserve_fraction=0.2)
        tr.record_spend(response(40.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        status = tr.status()
        assert status.total == 100.0
        assert status.spent == pytest.approx(40.0)
        assert status.remaining == pytest.approx(60.0)
        assert status.reserve == pytest.approx(20.0)
        assert status.spendable_remaining == pytest.approx(40.0)
        assert status.fraction_used == pytest.approx(0.4)

    def test_spendable_remaining_never_negative(self) -> None:
        """Once inside the reserve, spendable_remaining floors at zero."""
        tr = tracker(100.0, reserve_fraction=0.2)
        tr.record_spend(
            response(95.0), task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
        )
        assert tr.status().spendable_remaining == 0.0

    def test_cached_response_costs_nothing(self) -> None:
        """A cache hit is recorded but consumes zero credits."""
        tr = tracker()
        tr.record_spend(
            response(10.0, cached=True), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL
        )
        assert tr.status().spent == 0.0
        assert len(tr.spend_records()) == 1

    def test_usd_to_credit_conversion(self) -> None:
        """A non-unit credits_per_usd scales the spend."""
        tr = tracker(100.0, credits_per_usd=2.5)
        tr.record_spend(response(4.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        assert tr.status().spent == pytest.approx(10.0)

    def test_zero_total_does_not_divide_by_zero(self) -> None:
        """A zero budget reports 0.0 fraction_used rather than raising."""
        assert BudgetTracker(0.0).status().fraction_used == 0.0


class TestHardCapLatches:
    """At the cap, calls are refused with an error, permanently."""

    def test_check_affordable_raises_at_cap(self) -> None:
        """A call that would breach the cap raises BudgetExhaustedError."""
        tr = tracker(100.0)
        tr.record_spend(
            response(100.0), task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
        )
        with pytest.raises(BudgetExhaustedError):
            tr.check_affordable(
                0.01, task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
            )

    def test_second_identical_call_still_raises(self) -> None:
        """The breaker latches: it does not recover between calls."""
        tr = tracker(100.0)
        tr.record_spend(
            response(100.0), task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
        )
        for _ in range(2):
            with pytest.raises(BudgetExhaustedError):
                tr.check_affordable(
                    0.01, task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
                )
        assert tr.is_tripped is True

    def test_smaller_request_cannot_slip_through_after_trip(self) -> None:
        """A tiny request is refused too once the breaker has tripped."""
        tr = tracker(100.0)
        with pytest.raises(BudgetExhaustedError):
            tr.check_affordable(
                1000.0, task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
            )
        with pytest.raises(BudgetExhaustedError):
            tr.check_affordable(
                0.000_001, task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
            )

    def test_affordable_call_is_permitted(self) -> None:
        """Below the reserve boundary, a routine call passes."""
        tr = tracker(100.0, reserve_fraction=0.2)
        tr.check_affordable(10.0, task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL)
        assert tr.is_tripped is False

    def test_exhausted_is_a_budget_error(self) -> None:
        """Both enforcement errors share a base class for one except clause."""
        assert issubclass(BudgetExhaustedError, BudgetError)
        assert issubclass(ReserveProtectedError, BudgetError)
        assert issubclass(BudgetError, RuntimeError)


class TestWarningThresholds:
    """Each threshold fires once, at its own level, in order."""

    def test_each_threshold_fires_once_in_order(self, recording_logger) -> None:
        """0.5, 0.8 and 0.95 fire in ascending order across successive spends."""
        recorder = recording_logger(budget_module)
        tr = tracker(100.0, thresholds="0.5,0.8,0.95")
        for amount in (55.0, 30.0, 12.0):
            tr.record_spend(
                response(amount), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL
            )
        crossed = [
            kwargs["threshold"]
            for _, event, kwargs in recorder.records
            if event == "llm_budget_threshold_crossed"
        ]
        assert crossed == [0.5, 0.8, 0.95]

    def test_highest_threshold_logs_at_error(self, recording_logger) -> None:
        """The lower thresholds warn; the highest is an error."""
        recorder = recording_logger(budget_module)
        tr = tracker(100.0, thresholds="0.5,0.8,0.95")
        tr.record_spend(response(96.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        levels = {
            kwargs["threshold"]: level
            for level, event, kwargs in recorder.records
            if event == "llm_budget_threshold_crossed"
        }
        assert levels == {0.5: "warning", 0.8: "warning", 0.95: "error"}

    def test_crossed_threshold_does_not_refire(self, recording_logger) -> None:
        """A threshold already crossed stays quiet on the next spend."""
        recorder = recording_logger(budget_module)
        tr = tracker(100.0, thresholds="0.5")
        tr.record_spend(response(60.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        tr.record_spend(response(5.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        crossed = [e for _, e, _ in recorder.records if e == "llm_budget_threshold_crossed"]
        assert len(crossed) == 1

    def test_no_threshold_fires_below_the_lowest(self, recording_logger) -> None:
        """Spending under the lowest threshold is silent."""
        recorder = recording_logger(budget_module)
        tr = tracker(100.0, thresholds="0.5")
        tr.record_spend(response(10.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        assert recorder.records == []

    def test_thresholds_are_exposed_sorted(self) -> None:
        """The parsed thresholds are readable for reporting."""
        assert tracker(thresholds="0.9,0.5").thresholds == (0.5, 0.9)


class TestReserveProtection:
    """The reserve is reachable only by high-value tasks."""

    def test_routine_task_refused_inside_reserve(self) -> None:
        """At 85% spent with a 20% reserve, rendering is refused."""
        tr = tracker(100.0, reserve_fraction=0.2)
        tr.record_spend(
            response(85.0), task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
        )
        with pytest.raises(ReserveProtectedError, match="reserve"):
            tr.check_affordable(1.0, task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL)

    def test_high_value_task_permitted_inside_reserve(self) -> None:
        """The same state permits PROBABILITY_REASONING."""
        tr = tracker(100.0, reserve_fraction=0.2)
        tr.record_spend(
            response(85.0), task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
        )
        tr.check_affordable(
            1.0, task_type=TaskType.PROBABILITY_REASONING, tier=ModelTier.MEDIUM
        )

    def test_reserve_cannot_be_drained_by_repeated_routine_calls(self) -> None:
        """A run of cheap routine calls stops at the reserve floor, not the cap."""
        tr = tracker(100.0, reserve_fraction=0.2)
        refusals = 0
        for _ in range(200):
            try:
                tr.check_affordable(
                    1.0, task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL
                )
            except ReserveProtectedError:
                refusals += 1
                break
            tr.record_spend(
                response(1.0), task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL
            )
        assert refusals == 1
        assert tr.status().spent == pytest.approx(80.0)
        assert tr.status().remaining == pytest.approx(tr.reserve)
        assert tr.is_tripped is False

    def test_high_value_task_set_is_pinned(self) -> None:
        """Exactly two task types may spend the reserve."""
        assert HIGH_VALUE_TASKS == frozenset(
            {TaskType.PROBABILITY_REASONING, TaskType.REPORT_GENERATION}
        )
        assert TaskType.RENDER_EXPLANATION not in HIGH_VALUE_TASKS

    def test_zero_reserve_allows_routine_task_to_the_cap(self) -> None:
        """With reserve_fraction=0 the reserve check never fires."""
        tr = tracker(100.0, reserve_fraction=0.0)
        tr.check_affordable(100.0, task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL)

    def test_reserve_refusal_does_not_trip_the_breaker(self) -> None:
        """A reserve refusal is not budget exhaustion."""
        tr = tracker(100.0, reserve_fraction=0.2)
        tr.record_spend(
            response(85.0), task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
        )
        with pytest.raises(ReserveProtectedError):
            tr.check_affordable(1.0, task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        assert tr.is_tripped is False


class TestBreakdowns:
    """Per-task and per-tier attribution against a hand-computed fixture."""

    @staticmethod
    def loaded() -> BudgetTracker:
        """Tracker with three task types across two tiers."""
        tr = tracker(1000.0, reserve_fraction=0.0)
        tr.record_spend(
            response(1.0), task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL
        )
        tr.record_spend(
            response(2.0), task_type=TaskType.RENDER_EXPLANATION, tier=ModelTier.SMALL
        )
        tr.record_spend(response(4.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        tr.record_spend(
            response(8.0), task_type=TaskType.PROBABILITY_REASONING, tier=ModelTier.MEDIUM
        )
        return tr

    def test_spend_by_task_type(self) -> None:
        """Credits attribute to the right task types."""
        assert self.loaded().spend_by_task_type() == {
            "render_explanation": pytest.approx(3.0),
            "summarize": pytest.approx(4.0),
            "probability_reasoning": pytest.approx(8.0),
        }

    def test_spend_by_tier(self) -> None:
        """Credits attribute to the right tiers."""
        assert self.loaded().spend_by_tier() == {
            "small": pytest.approx(7.0),
            "medium": pytest.approx(8.0),
        }

    def test_breakdowns_sum_to_total(self) -> None:
        """Neither breakdown can lose or invent credits."""
        tr = self.loaded()
        assert sum(tr.spend_by_task_type().values()) == pytest.approx(tr.status().spent)
        assert sum(tr.spend_by_tier().values()) == pytest.approx(tr.status().spent)

    def test_empty_breakdowns(self) -> None:
        """A fresh tracker has empty breakdowns, not zeros for every key."""
        assert tracker().spend_by_task_type() == {}
        assert tracker().spend_by_tier() == {}

    def test_spend_records_carry_a_timestamp(self) -> None:
        """The timestamp key is what makes windowed metrics work."""
        records = self.loaded().spend_records()
        assert len(records) == 4
        for record in records:
            assert isinstance(record["timestamp"], datetime)
            assert "credits" in record
            assert "model_used" in record


class TestMetricsRegistryIntegration:
    """Spend reports through the existing registry, not a parallel path."""

    def test_credits_spent_metric_matches_status(self) -> None:
        """compute_metric agrees with status().spent exactly."""
        registry = MetricsRegistry()
        tr = tracker(1000.0, reserve_fraction=0.0)
        tr.register_metrics(registry)
        for amount in (1.5, 2.5, 6.0):
            tr.record_spend(
                response(amount), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL
            )
        result = registry.compute_metric("llm_credits_spent", tr.spend_records())
        assert result.value == pytest.approx(tr.status().spent)
        assert result.sample_size == 3

    def test_registered_via_constructor(self) -> None:
        """Passing the registry to __init__ registers the four metrics."""
        registry = MetricsRegistry()
        BudgetTracker(100.0, metrics_registry=registry)
        for name in (
            "llm_credits_spent",
            "llm_calls_total",
            "llm_cached_call_rate",
            "llm_avg_credits_per_call",
        ):
            assert name in registry.list_metrics()

    def test_calls_total_and_cached_rate(self) -> None:
        """Two of three calls cached gives a rate of 2/3."""
        registry = MetricsRegistry()
        tr = tracker(1000.0, reserve_fraction=0.0)
        tr.register_metrics(registry)
        tr.record_spend(response(3.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        tr.record_spend(
            response(3.0, cached=True), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL
        )
        tr.record_spend(
            response(3.0, cached=True), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL
        )
        records = tr.spend_records()
        assert registry.compute_metric("llm_calls_total", records).value == 3.0
        assert registry.compute_metric("llm_cached_call_rate", records).value == pytest.approx(
            2 / 3
        )
        assert registry.compute_metric(
            "llm_avg_credits_per_call", records
        ).value == pytest.approx(1.0)

    def test_empty_records_yield_zeroes(self) -> None:
        """The metrics handle an empty record list without dividing by zero."""
        registry = MetricsRegistry()
        tracker().register_metrics(registry)
        for name in (
            "llm_credits_spent",
            "llm_calls_total",
            "llm_cached_call_rate",
            "llm_avg_credits_per_call",
        ):
            assert registry.compute_metric(name, []).value == 0.0

    def test_windowed_metric_filters_by_timestamp(self) -> None:
        """compute_windowed_metric excludes records outside the window."""
        registry = MetricsRegistry()
        tr = tracker(1000.0, reserve_fraction=0.0)
        tr.register_metrics(registry)
        tr.record_spend(response(5.0), task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL)
        records = tr.spend_records()
        stale = dict(records[0])
        stale["timestamp"] = datetime.now(UTC) - timedelta(days=90)
        stale["credits"] = 999.0

        windowed = registry.compute_windowed_metric(
            "llm_credits_spent", [*records, stale], window_days=30
        )
        assert windowed.value == pytest.approx(5.0)
        assert windowed.sample_size == 1
