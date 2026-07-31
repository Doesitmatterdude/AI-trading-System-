"""Correlation Engine for Hermes platform.

Studies combinations of events and market conditions to find compound
patterns. Computes outcome statistics for multi-factor queries, compares
against baselines, calculates lift, and determines statistical significance.

Questions this engine answers:
- "What happens when a listing occurs during a bull market on a tier-1 exchange?"
- "What happens when a token unlock occurs during a bear market?"
- "What's the historical outcome of burns during high volatility?"

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import itertools
import math
import statistics
from dataclasses import dataclass, field

from hermes.core.logging import get_logger

logger = get_logger(module="correlation_engine")

#: Effect size, in standard errors of the mean, required to call a correlation
#: statistically significant (~95% confidence for a two-sided comparison).
SIGNIFICANCE_SIGMA = 2.0


@dataclass
class CorrelationEvent:
    """A single historical event with factors and observed outcome.

    Attributes:
        event_type: The category of the event (e.g. "listing", "token_unlock").
        market_regime: Market regime at the time (e.g. "bull", "bear").
        exchange_tier: Exchange tier (1 = top tier, 2 = mid, 3 = lower).
        sector: Optional sector classification (e.g. "defi", "gaming").
        blockchain: Optional blockchain (e.g. "ethereum", "solana").
        return_24h: Price return 24 hours after the event (percentage).
    """

    event_type: str
    market_regime: str
    exchange_tier: int
    sector: str | None
    blockchain: str | None
    return_24h: float


@dataclass
class CorrelationResult:
    """Result of a multi-factor correlation analysis.

    Attributes:
        factors: Mapping of factor_name to factor_value used in the query.
        sample_size: Number of events matching ALL factors.
        avg_return: Average 24h return of matching events.
        win_rate: Percentage of matching events with positive return (0.0 to 100.0).
        baseline_avg_return: Average 24h return of all events with same event_type.
        baseline_win_rate: Baseline win rate for the event type (0.0 to 100.0).
        lift: Percentage improvement over baseline avg return.
        statistical_significance: Whether the result is statistically significant.
        confidence: Confidence score based on sample size (0.0 to 1.0).
    """

    factors: dict[str, str] = field(default_factory=dict)
    sample_size: int = 0
    avg_return: float = 0.0
    win_rate: float = 0.0
    baseline_avg_return: float = 0.0
    baseline_win_rate: float = 0.0
    lift: float = 0.0
    statistical_significance: bool = False
    confidence: float = 0.0


@dataclass
class CorrelationMatrix:
    """Correlation between a pair of factors and returns.

    Attributes:
        factor_pair: Tuple of (factor_name_1, factor_name_2).
        correlation_coefficient: Average of each factor's Pearson correlation
            with return_24h. Positive values indicate both factors tend to
            co-occur with positive returns.
        sample_size: Number of events used in the computation.
    """

    factor_pair: tuple[str, str]
    correlation_coefficient: float
    sample_size: int


class CorrelationEngine:
    """Engine for computing multi-factor correlations in historical events.

    Accepts multi-factor queries (event_type + market_regime + exchange_tier,
    plus optional sector and blockchain), filters historical events matching
    ALL criteria, and computes outcome statistics compared against a baseline
    of all events sharing the same event_type.

    Supports:
    - 2-factor correlations (e.g., event_type + regime)
    - 3-factor correlations (e.g., event_type + regime + tier)
    - Configurable minimum sample size threshold
    - Lift computation (percentage improvement over baseline)
    - Statistical significance testing

    All computations are deterministic - no LLM or AI calls.
    """

    # Factor names that can be extracted from CorrelationEvent
    FACTOR_NAMES: list[str] = [
        "event_type",
        "market_regime",
        "exchange_tier",
        "sector",
        "blockchain",
    ]

    def __init__(self, min_sample_size: int = 10) -> None:
        """Initialize the Correlation Engine.

        Args:
            min_sample_size: Minimum number of matching events required for
                statistical significance consideration. Default is 10.
        """
        self._min_sample_size = min_sample_size
        logger.info(
            "correlation_engine_initialized",
            min_sample_size=min_sample_size,
        )

    def compute_correlation(
        self,
        events: list[CorrelationEvent],
        factors: dict[str, str],
    ) -> CorrelationResult:
        """Compute correlation statistics for events matching all given factors.

        Filters events matching ALL factor criteria, computes average return
        and win rate, then compares against the baseline (all events of the
        same event_type, regardless of other conditions).

        Args:
            events: List of historical events to analyze.
            factors: Dictionary mapping factor names to required values.
                Example: {"event_type": "listing", "market_regime": "bull"}

        Returns:
            CorrelationResult with computed statistics and lift over baseline.
        """
        if not events or not factors:
            logger.debug(
                "compute_correlation_empty_input",
                events_count=len(events),
                factors_count=len(factors),
            )
            return CorrelationResult(factors=factors)

        # Filter events matching ALL factors
        matching = self._filter_events(events, factors)
        sample_size = len(matching)

        # Compute baseline: all events with same event_type (if specified)
        event_type = factors.get("event_type")
        if event_type is not None:
            baseline_events = [
                e for e in events if e.event_type == event_type
            ]
        else:
            baseline_events = events

        # Compute matching set statistics
        if sample_size == 0:
            avg_return = 0.0
            win_rate = 0.0
        else:
            returns = [e.return_24h for e in matching]
            avg_return = statistics.mean(returns)
            positive_count = sum(1 for r in returns if r > 0.0)
            win_rate = (positive_count / sample_size) * 100.0

        # Compute baseline statistics
        baseline_size = len(baseline_events)
        if baseline_size == 0:
            baseline_avg_return = 0.0
            baseline_win_rate = 0.0
            baseline_std_dev = 0.0
        else:
            baseline_returns = [e.return_24h for e in baseline_events]
            baseline_avg_return = statistics.mean(baseline_returns)
            baseline_positive = sum(1 for r in baseline_returns if r > 0.0)
            baseline_win_rate = (baseline_positive / baseline_size) * 100.0
            if baseline_size >= 2:
                baseline_std_dev = statistics.stdev(baseline_returns)
            else:
                baseline_std_dev = 0.0

        # Compute lift: percentage improvement over baseline
        if abs(baseline_avg_return) > 0.0:
            lift = ((avg_return - baseline_avg_return) / abs(baseline_avg_return)) * 100.0
        else:
            lift = 0.0

        # Statistical significance:
        # Requires sample_size >= min_sample_size AND an effect larger than
        # SIGNIFICANCE_SIGMA standard errors of the mean.
        #
        # Comparing the effect against the raw baseline standard deviation is
        # not a significance test: it ignores sample size entirely, so a large,
        # well-sampled effect gets reported as insignificant purely because the
        # baseline is dispersed. The standard error of the mean
        # (std_dev / sqrt(n)) is the correct denominator.
        standard_error = (
            baseline_std_dev / math.sqrt(sample_size) if sample_size > 0 else 0.0
        )
        statistical_significance = (
            sample_size >= self._min_sample_size
            and standard_error > 0.0
            and abs(avg_return - baseline_avg_return)
            > SIGNIFICANCE_SIGMA * standard_error
        )

        # Confidence from sample size (log2 scaling pattern)
        confidence = self._compute_sample_size_confidence(sample_size)

        logger.debug(
            "correlation_computed",
            factors=factors,
            sample_size=sample_size,
            avg_return=avg_return,
            lift=lift,
            significant=statistical_significance,
        )

        return CorrelationResult(
            factors=factors,
            sample_size=sample_size,
            avg_return=avg_return,
            win_rate=win_rate,
            baseline_avg_return=baseline_avg_return,
            baseline_win_rate=baseline_win_rate,
            lift=lift,
            statistical_significance=statistical_significance,
            confidence=confidence,
        )

    # Default cap on the number of factor-value combinations evaluated
    # to prevent combinatorial explosion with high-cardinality data.
    DEFAULT_MAX_ITERATIONS: int = 10_000

    def find_top_correlations(
        self,
        events: list[CorrelationEvent],
        max_factors: int = 3,
        top_n: int = 10,
        max_iterations: int | None = None,
    ) -> list[CorrelationResult]:
        """Find top N factor combinations ranked by absolute lift.

        Generates all 2-factor and 3-factor combinations from the unique
        factor values present in the data, computes correlation for each,
        and returns the top N results sorted by absolute lift descending.

        Pre-filters factor values to only those appearing at least
        ``min_sample_size`` times and enforces an iteration cap to prevent
        combinatorial explosion with high-cardinality data.

        Args:
            events: List of historical events to analyze.
            max_factors: Maximum number of factors per combination (2 or 3).
            top_n: Number of top results to return.
            max_iterations: Maximum number of factor-value combinations to
                evaluate. Defaults to DEFAULT_MAX_ITERATIONS (10,000). Once
                the cap is reached, evaluation stops early and the best
                results found so far are returned.

        Returns:
            List of CorrelationResult sorted by absolute lift (descending).
        """
        if not events:
            logger.debug("find_top_correlations_empty_input")
            return []

        iteration_cap = (
            max_iterations
            if max_iterations is not None
            else self.DEFAULT_MAX_ITERATIONS
        )

        # Collect unique values for each factor, pre-filtered to values
        # that appear at least min_sample_size times in the event list
        factor_values = self._collect_factor_values_filtered(events)

        # Generate all factor combinations (2-factor and up to max_factors)
        all_results: list[CorrelationResult] = []
        iterations = 0

        # Get factor names that have at least one value after filtering
        available_factors = [
            name for name, values in factor_values.items() if values
        ]

        # Generate combinations of factor names (2 to max_factors)
        for n_factors in range(2, min(max_factors + 1, len(available_factors) + 1)):
            if iterations >= iteration_cap:
                break
            for factor_combo in itertools.combinations(available_factors, n_factors):
                if iterations >= iteration_cap:
                    break
                # Generate all value combinations for this set of factors
                value_lists = [
                    [(name, val) for val in factor_values[name]]
                    for name in factor_combo
                ]

                for value_combo in itertools.product(*value_lists):
                    if iterations >= iteration_cap:
                        break
                    iterations += 1
                    factors = {name: val for name, val in value_combo}
                    result = self.compute_correlation(events, factors)

                    # Only include results with matching events
                    if result.sample_size > 0:
                        all_results.append(result)

        # Sort by absolute lift descending
        all_results.sort(key=lambda r: abs(r.lift), reverse=True)

        top_results = all_results[:top_n]

        logger.info(
            "find_top_correlations_complete",
            total_combinations=len(all_results),
            iterations_used=iterations,
            iteration_cap=iteration_cap,
            top_n=len(top_results),
        )

        return top_results

    def compute_correlation_matrix(
        self,
        events: list[CorrelationEvent],
        factor_names: list[str],
    ) -> list[CorrelationMatrix]:
        """Compute correlation coefficients between each factor and returns.

        For each pair of factor names, computes the Pearson correlation
        coefficient between each factor's encoded category values and the
        event return_24h values, then reports the pair with their respective
        factor-to-return correlations combined as the average.

        Additionally, for each unique pair of factors, computes the product
        of their individual factor-to-return correlations as a joint signal.

        The primary output is one CorrelationMatrix entry per factor pair,
        where the correlation_coefficient represents the Pearson correlation
        between each factor's encoded values and return_24h, averaged across
        the pair.

        Args:
            events: List of historical events to analyze.
            factor_names: List of factor names to include in the matrix.

        Returns:
            List of CorrelationMatrix entries, one per factor pair, where
            correlation_coefficient is the average of each factor's
            correlation with return_24h.
        """
        if not events or len(factor_names) < 2:
            logger.debug(
                "compute_correlation_matrix_insufficient_input",
                events_count=len(events),
                factor_names_count=len(factor_names),
            )
            return []

        # Encode each factor as numeric values
        factor_encodings: dict[str, list[float]] = {}
        for factor_name in factor_names:
            encoding = self._encode_factor(events, factor_name)
            if encoding is not None:
                factor_encodings[factor_name] = encoding

        # Get returns vector
        returns = [e.return_24h for e in events]

        # Compute each factor's correlation with returns
        factor_return_correlations: dict[str, float] = {}
        for factor_name, encoding in factor_encodings.items():
            factor_return_correlations[factor_name] = (
                self._pearson_correlation(encoding, returns)
            )

        # Report pairwise: for each pair, average the two factor-to-return correlations
        results: list[CorrelationMatrix] = []
        encoded_factors = list(factor_encodings.keys())

        for i in range(len(encoded_factors)):
            for j in range(i + 1, len(encoded_factors)):
                name_a = encoded_factors[i]
                name_b = encoded_factors[j]

                # Average of each factor's correlation with returns
                coeff = (
                    factor_return_correlations[name_a]
                    + factor_return_correlations[name_b]
                ) / 2.0

                results.append(
                    CorrelationMatrix(
                        factor_pair=(name_a, name_b),
                        correlation_coefficient=coeff,
                        sample_size=len(events),
                    )
                )

        logger.info(
            "correlation_matrix_computed",
            factor_count=len(encoded_factors),
            pairs_computed=len(results),
        )

        return results

    def _filter_events(
        self,
        events: list[CorrelationEvent],
        factors: dict[str, str],
    ) -> list[CorrelationEvent]:
        """Filter events matching ALL specified factors.

        Args:
            events: List of events to filter.
            factors: Dict of factor_name -> required_value.

        Returns:
            List of events matching all factors.
        """
        matching: list[CorrelationEvent] = []

        for event in events:
            if self._event_matches(event, factors):
                matching.append(event)

        return matching

    def _event_matches(
        self,
        event: CorrelationEvent,
        factors: dict[str, str],
    ) -> bool:
        """Check if an event matches ALL specified factor values.

        Args:
            event: The event to check.
            factors: Dict of factor_name -> required_value.

        Returns:
            True if the event matches all factors, False otherwise.
        """
        for factor_name, required_value in factors.items():
            event_value = self._get_factor_value(event, factor_name)
            if event_value is None:
                return False
            if str(event_value) != str(required_value):
                return False
        return True

    def _get_factor_value(
        self,
        event: CorrelationEvent,
        factor_name: str,
    ) -> str | None:
        """Extract a factor value from an event by factor name.

        Args:
            event: The event to extract from.
            factor_name: Name of the factor to extract.

        Returns:
            The factor value as a string, or None if not available.
        """
        if factor_name == "event_type":
            return event.event_type
        elif factor_name == "market_regime":
            return event.market_regime
        elif factor_name == "exchange_tier":
            return str(event.exchange_tier)
        elif factor_name == "sector":
            return event.sector
        elif factor_name == "blockchain":
            return event.blockchain
        return None

    def _collect_factor_values(
        self,
        events: list[CorrelationEvent],
    ) -> dict[str, list[str]]:
        """Collect unique values for each factor across all events.

        Args:
            events: List of events to analyze.

        Returns:
            Dict mapping factor_name to list of unique values found.
        """
        factor_values: dict[str, set[str]] = {
            name: set() for name in self.FACTOR_NAMES
        }

        for event in events:
            for name in self.FACTOR_NAMES:
                value = self._get_factor_value(event, name)
                if value is not None:
                    factor_values[name].add(value)

        return {
            name: sorted(values) for name, values in factor_values.items()
        }

    def _collect_factor_values_filtered(
        self,
        events: list[CorrelationEvent],
    ) -> dict[str, list[str]]:
        """Collect unique factor values that meet the minimum sample size.

        Only includes factor values that appear at least ``min_sample_size``
        times in the event list. This prunes rare values that would produce
        low-confidence results and reduces the combinatorial search space.

        Args:
            events: List of events to analyze.

        Returns:
            Dict mapping factor_name to sorted list of values meeting the
            minimum count threshold.
        """
        # Count occurrences of each factor value
        factor_counts: dict[str, dict[str, int]] = {
            name: {} for name in self.FACTOR_NAMES
        }

        for event in events:
            for name in self.FACTOR_NAMES:
                value = self._get_factor_value(event, name)
                if value is not None:
                    if value not in factor_counts[name]:
                        factor_counts[name][value] = 0
                    factor_counts[name][value] += 1

        # Filter to values meeting min_sample_size
        return {
            name: sorted(
                val
                for val, count in counts.items()
                if count >= self._min_sample_size
            )
            for name, counts in factor_counts.items()
        }

    def _encode_factor(
        self,
        events: list[CorrelationEvent],
        factor_name: str,
    ) -> list[float] | None:
        """Encode a factor's values as numeric categories.

        Maps each unique value to a sequential integer (0-based), then
        returns the encoded values for all events.

        Args:
            events: List of events to encode.
            factor_name: The factor to encode.

        Returns:
            List of float-encoded values, or None if all values are None.
        """
        # Collect unique values for mapping
        unique_values: list[str] = []
        for event in events:
            value = self._get_factor_value(event, factor_name)
            if value is not None and value not in unique_values:
                unique_values.append(value)

        if not unique_values:
            return None

        # Create value -> index mapping
        value_to_index = {v: float(i) for i, v in enumerate(unique_values)}

        # Encode all events
        encoded: list[float] = []
        for event in events:
            value = self._get_factor_value(event, factor_name)
            if value is not None:
                encoded.append(value_to_index[value])
            else:
                # Use -1.0 for missing values
                encoded.append(-1.0)

        return encoded

    @staticmethod
    def _pearson_correlation(x: list[float], y: list[float]) -> float:
        """Compute Pearson correlation coefficient between two sequences.

        Args:
            x: First sequence of values.
            y: Second sequence of values.

        Returns:
            Pearson correlation coefficient between -1.0 and 1.0.
            Returns 0.0 if computation is not possible (e.g., zero variance).
        """
        n = len(x)
        if n < 2 or len(y) != n:
            return 0.0

        mean_x = sum(x) / n
        mean_y = sum(y) / n

        # Compute covariance and standard deviations
        cov = 0.0
        var_x = 0.0
        var_y = 0.0

        for i in range(n):
            dx = x[i] - mean_x
            dy = y[i] - mean_y
            cov += dx * dy
            var_x += dx * dx
            var_y += dy * dy

        if var_x == 0.0 or var_y == 0.0:
            return 0.0

        std_x = math.sqrt(var_x)
        std_y = math.sqrt(var_y)

        return cov / (std_x * std_y)

    @staticmethod
    def _compute_sample_size_confidence(sample_size: int) -> float:
        """Compute confidence factor from sample size using log2 scaling.

        Replicates the pattern from ConfidenceEngine._compute_sample_size_factor:
            factor = min(1.0, log2(sample_size + 1) / log2(100))

        This means approximately 100 samples gives a confidence of 1.0.

        Args:
            sample_size: Number of matching events.

        Returns:
            Confidence score between 0.0 and 1.0.
        """
        if sample_size <= 0:
            return 0.0
        return min(1.0, math.log2(sample_size + 1) / math.log2(100))
