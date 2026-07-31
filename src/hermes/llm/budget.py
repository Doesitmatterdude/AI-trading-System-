"""Credit budget tracking and the hard-cap circuit breaker.

The whole project has roughly 1900 credits. That makes the budget an enforcement
mechanism, not a report: at the cap, :meth:`BudgetTracker.check_affordable` **raises**
:class:`BudgetExhaustedError`. Nothing is logged-and-allowed.

Two properties worth stating plainly:

* **The breaker latches.** Once tripped it stays tripped for the lifetime of the
  tracker, so a request that is merely smaller cannot slip through after the cap
  has been reached. Clearing it is a deliberate operator act (construct a new
  tracker with a new budget), not an automatic recovery.
* **The reserve is undrainable by routine work.** A fraction of the budget is
  reachable only by :data:`HIGH_VALUE_TASKS`. Routine rendering hits
  :class:`ReserveProtectedError` first, so a loop of cheap calls can never consume
  the credits kept for the analysis that actually matters.

Spend is reported through the existing :class:`hermes.core.metrics.MetricsRegistry`
rather than a parallel metrics path. ``MetricResult`` holds a single scalar, so
per-task-type and per-tier breakdowns are methods here returning dicts.

See ``docs/adr/ADR-018-model-routing-and-cost-control.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from hermes.core.logging import get_logger
from hermes.core.metrics import MetricResult, MetricsRegistry
from hermes.llm.provider import LLMResponse
from hermes.llm.router import ModelTier, TaskType

logger = get_logger(module="llm_budget")

#: Tasks permitted to draw on the protected reserve.
#:
#: These two produce output whose value justifies spending the last credits:
#: weighing several engine outputs against each other, and assembling a full
#: report. Routine rendering, summarising and risk narration may not.
HIGH_VALUE_TASKS: frozenset[TaskType] = frozenset(
    {TaskType.PROBABILITY_REASONING, TaskType.REPORT_GENERATION}
)


class BudgetError(RuntimeError):
    """Base class for budget enforcement failures."""


class BudgetExhaustedError(BudgetError):
    """Raised when a call would exceed the hard credit cap."""


class ReserveProtectedError(BudgetError):
    """Raised when a routine task would draw on the protected reserve."""


def parse_thresholds(raw: str) -> tuple[float, ...]:
    """Parse the comma-separated warning-threshold setting.

    The setting is a string rather than a list because the offline settings stub
    supports scalar fields only, mirroring the existing
    ``historical_collector_intervals`` precedent.

    Args:
        raw: Comma-separated fractions, e.g. ``"0.5,0.8,0.95"``. Whitespace and
            duplicates are tolerated.

    Returns:
        Sorted, deduplicated thresholds.

    Raises:
        ValueError: If a component is not a number, or is outside ``0 < t <= 1``.
    """
    thresholds: set[float] = set()
    for part in raw.split(","):
        stripped = part.strip()
        if not stripped:
            continue
        try:
            value = float(stripped)
        except ValueError as exc:
            raise ValueError(
                f"Invalid budget warning threshold '{stripped}': not a number"
            ) from exc
        if not 0.0 < value <= 1.0:
            raise ValueError(
                f"Budget warning threshold {value} is out of range; "
                "each threshold must satisfy 0 < t <= 1"
            )
        thresholds.add(value)
    return tuple(sorted(thresholds))


@dataclass(frozen=True)
class SpendRecord:
    """One accounted LLM call.

    Attributes:
        timestamp: When the spend was recorded (UTC).
        task_type: The task the call served.
        tier: The tier the call was routed to.
        model_used: The concrete model that served it.
        credits: Credits consumed; zero for a cache hit.
        cost_usd: Provider-reported USD cost.
        prompt_tokens: Tokens consumed by the prompt.
        completion_tokens: Tokens produced in the completion.
        cached: True when the response came from cache.
    """

    timestamp: datetime
    task_type: TaskType
    tier: ModelTier
    model_used: str
    credits: float
    cost_usd: float
    prompt_tokens: int
    completion_tokens: int
    cached: bool

    def to_dict(self) -> dict[str, Any]:
        """Return a dict view carrying a ``timestamp`` key.

        The ``timestamp`` key is what makes
        :meth:`hermes.core.metrics.MetricsRegistry.compute_windowed_metric` work on
        spend records with no changes to the registry.

        Returns:
            A JSON-friendly dict of every field.
        """
        return {
            "timestamp": self.timestamp,
            "task_type": str(self.task_type),
            "tier": str(self.tier),
            "model_used": self.model_used,
            "credits": self.credits,
            "cost_usd": self.cost_usd,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cached": self.cached,
        }


@dataclass(frozen=True)
class BudgetStatus:
    """Snapshot of budget consumption.

    Attributes:
        total: Total credit budget.
        spent: Credits consumed so far.
        remaining: ``total - spent``.
        reserve: Credits withheld for high-value tasks.
        spendable_remaining: What a routine task may still spend.
        fraction_used: ``spent / total``, or 0.0 when ``total`` is 0.
    """

    total: float
    spent: float
    remaining: float
    reserve: float
    spendable_remaining: float
    fraction_used: float


class BudgetTracker:
    """Latching credit budget breaker with warning thresholds and a reserve.

    Args:
        total_credits: The hard cap. No spend may exceed it.
        warning_thresholds: Comma-separated fractions at which to warn, parsed by
            :func:`parse_thresholds`.
        reserve_fraction: Fraction of the budget reachable only by
            :data:`HIGH_VALUE_TASKS`.
        credits_per_usd: Conversion from provider-reported USD to credits.
        metrics_registry: Optional registry to register spend metrics into
            immediately.

    Raises:
        ValueError: If ``total_credits`` is negative, ``reserve_fraction`` is
            outside ``0 <= f < 1``, or a threshold is invalid.
    """

    def __init__(
        self,
        total_credits: float,
        *,
        warning_thresholds: str = "0.5,0.8,0.95",
        reserve_fraction: float = 0.2,
        credits_per_usd: float = 1.0,
        metrics_registry: MetricsRegistry | None = None,
    ) -> None:
        if total_credits < 0:
            raise ValueError(f"total_credits must be non-negative, got {total_credits}")
        if not 0.0 <= reserve_fraction < 1.0:
            raise ValueError(
                f"reserve_fraction must satisfy 0 <= f < 1, got {reserve_fraction}"
            )
        self._total = float(total_credits)
        self._thresholds = parse_thresholds(warning_thresholds)
        self._reserve_fraction = float(reserve_fraction)
        self._credits_per_usd = float(credits_per_usd)
        self._spent = 0.0
        self._records: list[SpendRecord] = []
        self._fired_thresholds: set[float] = set()
        self._tripped = False
        if metrics_registry is not None:
            self.register_metrics(metrics_registry)

    @property
    def is_tripped(self) -> bool:
        """True once the hard cap has refused a call; never resets."""
        return self._tripped

    @property
    def credits_per_usd(self) -> float:
        """Conversion from provider-reported USD to credits."""
        return self._credits_per_usd

    def credits_for(self, response: LLMResponse) -> float:
        """Convert a response's USD cost to credits.

        Args:
            response: The response to price. A cache hit costs nothing.

        Returns:
            Credits consumed by this response.
        """
        if response.cached:
            return 0.0
        return response.cost_usd * self._credits_per_usd

    def check_affordable(
        self,
        estimated_credits: float,
        *,
        task_type: TaskType,
        tier: ModelTier,
    ) -> None:
        """Refuse a call that would breach the cap or drain the reserve.

        Args:
            estimated_credits: Credits the call is expected to consume.
            task_type: The task the call would serve.
            tier: The tier the call would be routed to.

        Raises:
            BudgetExhaustedError: If the breaker has already tripped, or this call
                would take spend past ``total_credits``.
            ReserveProtectedError: If ``task_type`` is not in
                :data:`HIGH_VALUE_TASKS` and this call would eat into the reserve.
        """
        if self._tripped:
            raise BudgetExhaustedError(
                f"LLM credit budget breaker is tripped: {self._spent:.4f} of "
                f"{self._total:.4f} credits spent. It does not reset; raise "
                "HERMES_LLM_TOTAL_CREDIT_BUDGET deliberately to continue."
            )

        projected = self._spent + estimated_credits
        if projected > self._total:
            self._tripped = True
            logger.error(
                "llm_budget_exhausted",
                task_type=str(task_type),
                tier=str(tier),
                spent=self._spent,
                total=self._total,
                estimated_credits=estimated_credits,
            )
            raise BudgetExhaustedError(
                f"LLM credit budget exhausted: {self._spent:.4f} spent of "
                f"{self._total:.4f}; a further {estimated_credits:.4f} credits for "
                f"task '{task_type}' would breach the cap. Request refused."
            )

        reserve = self.reserve
        if task_type not in HIGH_VALUE_TASKS and projected > (self._total - reserve):
            logger.warning(
                "llm_budget_reserve_protected",
                task_type=str(task_type),
                tier=str(tier),
                spent=self._spent,
                reserve=reserve,
                estimated_credits=estimated_credits,
            )
            raise ReserveProtectedError(
                f"Task '{task_type}' may not draw on the protected reserve of "
                f"{reserve:.4f} credits: {self._spent:.4f} of {self._total:.4f} "
                f"already spent. Only {sorted(str(t) for t in HIGH_VALUE_TASKS)} "
                "may spend the reserve."
            )

    def record_spend(
        self,
        response: LLMResponse,
        *,
        task_type: TaskType,
        tier: ModelTier,
    ) -> None:
        """Account for a completed call and fire any newly crossed threshold.

        Each threshold fires exactly once for the lifetime of the tracker. The
        highest configured threshold logs at ERROR, the rest at WARNING.

        Args:
            response: The response to account for. A cache hit costs zero credits.
            task_type: The task the call served.
            tier: The tier the call was routed to.
        """
        credits = self.credits_for(response)
        self._spent += credits
        self._records.append(
            SpendRecord(
                timestamp=datetime.now(UTC),
                task_type=task_type,
                tier=tier,
                model_used=response.model_used,
                credits=credits,
                cost_usd=0.0 if response.cached else response.cost_usd,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                cached=response.cached,
            )
        )
        self._fire_thresholds(task_type=task_type, tier=tier)

    def _fire_thresholds(self, *, task_type: TaskType, tier: ModelTier) -> None:
        """Log each threshold the current spend has newly crossed."""
        if not self._thresholds:
            return
        highest = self._thresholds[-1]
        fraction = self.status().fraction_used
        for threshold in self._thresholds:
            if fraction < threshold or threshold in self._fired_thresholds:
                continue
            self._fired_thresholds.add(threshold)
            log = logger.error if threshold == highest else logger.warning
            log(
                "llm_budget_threshold_crossed",
                threshold=threshold,
                fraction_used=fraction,
                spent=self._spent,
                total=self._total,
                task_type=str(task_type),
                tier=str(tier),
            )

    @property
    def reserve(self) -> float:
        """Credits withheld for :data:`HIGH_VALUE_TASKS`."""
        return self._total * self._reserve_fraction

    @property
    def thresholds(self) -> tuple[float, ...]:
        """The parsed warning thresholds, ascending."""
        return self._thresholds

    def status(self) -> BudgetStatus:
        """Return a snapshot of budget consumption."""
        remaining = self._total - self._spent
        reserve = self.reserve
        return BudgetStatus(
            total=self._total,
            spent=self._spent,
            remaining=remaining,
            reserve=reserve,
            spendable_remaining=max(0.0, remaining - reserve),
            fraction_used=(self._spent / self._total) if self._total else 0.0,
        )

    def spend_by_task_type(self) -> dict[str, float]:
        """Return credits spent per task type.

        A dict rather than a registered metric because ``MetricResult`` holds a
        single scalar and cannot express a breakdown.

        Returns:
            Task type value to credits spent.
        """
        breakdown: dict[str, float] = {}
        for record in self._records:
            key = str(record.task_type)
            breakdown[key] = breakdown.get(key, 0.0) + record.credits
        return breakdown

    def spend_by_tier(self) -> dict[str, float]:
        """Return credits spent per model tier.

        Returns:
            Tier value to credits spent.
        """
        breakdown: dict[str, float] = {}
        for record in self._records:
            key = str(record.tier)
            breakdown[key] = breakdown.get(key, 0.0) + record.credits
        return breakdown

    def spend_records(self) -> list[dict[str, Any]]:
        """Return every spend record as a metrics-registry-compatible dict.

        Returns:
            One dict per call, each carrying a ``timestamp`` key.
        """
        return [record.to_dict() for record in self._records]

    def register_metrics(self, registry: MetricsRegistry) -> None:
        """Register the LLM spend metrics into an existing registry.

        Reuses :class:`hermes.core.metrics.MetricsRegistry` rather than adding a
        parallel metrics path. Every registered function takes ``list[dict]`` and
        returns a single-scalar ``MetricResult``, so
        :meth:`~hermes.core.metrics.MetricsRegistry.compute_windowed_metric` works
        on spend records unchanged.

        Args:
            registry: The registry to register into.
        """
        registry.register_metric("llm_credits_spent", _compute_credits_spent)
        registry.register_metric("llm_calls_total", _compute_calls_total)
        registry.register_metric("llm_cached_call_rate", _compute_cached_call_rate)
        registry.register_metric("llm_avg_credits_per_call", _compute_avg_credits_per_call)


def _compute_credits_spent(data: list[dict[str, Any]]) -> MetricResult:
    """Total credits across spend records."""
    total = sum(float(record.get("credits", 0.0)) for record in data)
    return MetricResult(name="llm_credits_spent", value=total, sample_size=len(data))


def _compute_calls_total(data: list[dict[str, Any]]) -> MetricResult:
    """Number of accounted LLM calls."""
    return MetricResult(name="llm_calls_total", value=float(len(data)), sample_size=len(data))


def _compute_cached_call_rate(data: list[dict[str, Any]]) -> MetricResult:
    """Fraction of accounted calls served from cache."""
    if not data:
        return MetricResult(name="llm_cached_call_rate", value=0.0, sample_size=0)
    cached = sum(1 for record in data if record.get("cached"))
    return MetricResult(
        name="llm_cached_call_rate", value=cached / len(data), sample_size=len(data)
    )


def _compute_avg_credits_per_call(data: list[dict[str, Any]]) -> MetricResult:
    """Mean credits per accounted call."""
    if not data:
        return MetricResult(name="llm_avg_credits_per_call", value=0.0, sample_size=0)
    total = sum(float(record.get("credits", 0.0)) for record in data)
    return MetricResult(
        name="llm_avg_credits_per_call", value=total / len(data), sample_size=len(data)
    )
