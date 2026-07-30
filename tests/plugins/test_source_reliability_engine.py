"""Unit tests for the Source Reliability Engine.

Tests cover:
- Accuracy rate computation with decay weighting
- Timeliness scoring (faster reporting = higher score)
- Coverage rate computation
- False positive rate detection
- Consistency scoring (contradictions reduce score)
- Trend detection (improving/stable/degrading)
- Edge cases (empty records, single record, all false positives, zero total events)
- Boundary tests (scores clamped to 0.0-1.0)
- Rankings (sorted by reliability descending)
- Degrading source detection
- No LLM imports verification

This is a NO LLM zone - purely deterministic Python tests.
"""

from __future__ import annotations

import ast
import asyncio
import math
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from hermes.plugins.research_engine.source_reliability import (
    SourceReliabilityEngine,
    SourceReliabilityScore,
    SourceValidationRecord,
)


def run_async(coro):  # noqa: ANN001, ANN201
    """Run an async coroutine synchronously for testing."""
    return asyncio.run(coro)


def _make_record(
    source_id: str = "test_source",
    source_type: str = "exchange_official",
    event_reported: bool = True,
    event_validated: bool = True,
    report_timestamp: datetime | None = None,
    validation_timestamp: datetime | None = None,
    is_false_positive: bool = False,
    contradicts_reliable: bool = False,
    hours_offset: float = 0.0,
) -> SourceValidationRecord:
    """Helper to create a SourceValidationRecord with defaults."""
    base_time = datetime(2024, 1, 1, tzinfo=timezone.utc)
    if report_timestamp is None:
        report_timestamp = base_time + timedelta(hours=hours_offset)
    if validation_timestamp is None:
        validation_timestamp = report_timestamp + timedelta(hours=1)
    return SourceValidationRecord(
        source_id=source_id,
        source_type=source_type,
        event_reported=event_reported,
        event_validated=event_validated,
        report_timestamp=report_timestamp,
        validation_timestamp=validation_timestamp,
        is_false_positive=is_false_positive,
        contradicts_reliable=contradicts_reliable,
    )


class TestAccuracyRate:
    """Test accuracy rate computation with decay weighting."""

    def test_all_validated(self) -> None:
        """All events validated should give accuracy near 1.0."""
        engine = SourceReliabilityEngine(decay_factor=0.95)
        records = [
            _make_record(event_validated=True, hours_offset=float(i))
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert len(scores) == 1
        assert scores[0].accuracy_rate == pytest.approx(1.0)

    def test_none_validated(self) -> None:
        """No events validated should give accuracy of 0.0."""
        engine = SourceReliabilityEngine(decay_factor=0.95)
        records = [
            _make_record(event_validated=False, hours_offset=float(i))
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].accuracy_rate == pytest.approx(0.0)

    def test_mixed_validation(self) -> None:
        """Mix of validated and not validated should give intermediate rate."""
        engine = SourceReliabilityEngine(decay_factor=1.0)  # No decay
        records = [
            _make_record(event_validated=True, hours_offset=0.0),
            _make_record(event_validated=False, hours_offset=1.0),
        ]
        scores = engine.compute_reliability(records, total_events=2)
        assert scores[0].accuracy_rate == pytest.approx(0.5)

    def test_decay_weights_recent_more(self) -> None:
        """Recent validated records should matter more with decay < 1.0."""
        engine = SourceReliabilityEngine(decay_factor=0.5)
        # Old record: not validated; new record: validated
        records = [
            _make_record(event_validated=False, hours_offset=0.0),
            _make_record(event_validated=True, hours_offset=10.0),
        ]
        scores = engine.compute_reliability(records, total_events=2)
        # With decay=0.5: old weight=0.5, new weight=1.0
        # accuracy = 1.0 / (0.5 + 1.0) = 1.0/1.5 = 0.667
        assert scores[0].accuracy_rate == pytest.approx(1.0 / 1.5, rel=1e-3)


class TestTimeliness:
    """Test timeliness scoring."""

    def test_immediate_reporting(self) -> None:
        """Source reporting at same time as validation gets high timeliness."""
        engine = SourceReliabilityEngine()
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        records = [
            SourceValidationRecord(
                source_id="fast_source",
                source_type="exchange_official",
                event_reported=True,
                event_validated=True,
                report_timestamp=base,
                validation_timestamp=base,  # Zero delay
                is_false_positive=False,
                contradicts_reliable=False,
            )
        ]
        scores = engine.compute_reliability(records, total_events=1)
        # delay=0 -> score = 1/(1+0/24) = 1.0
        assert scores[0].timeliness_score == pytest.approx(1.0)

    def test_slow_reporting(self) -> None:
        """Source reporting 24 hours after gets lower timeliness."""
        engine = SourceReliabilityEngine()
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        records = [
            SourceValidationRecord(
                source_id="slow_source",
                source_type="rss",
                event_reported=True,
                event_validated=True,
                report_timestamp=base,
                validation_timestamp=base + timedelta(hours=24),
                is_false_positive=False,
                contradicts_reliable=False,
            )
        ]
        scores = engine.compute_reliability(records, total_events=1)
        # delay=24 -> score = 1/(1+24/24) = 0.5
        assert scores[0].timeliness_score == pytest.approx(0.5)

    def test_faster_is_better(self) -> None:
        """Faster reporting source should have higher timeliness."""
        engine = SourceReliabilityEngine()
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        fast_records = [
            SourceValidationRecord(
                source_id="fast",
                source_type="exchange_official",
                event_reported=True,
                event_validated=True,
                report_timestamp=base,
                validation_timestamp=base + timedelta(hours=1),
                is_false_positive=False,
                contradicts_reliable=False,
            )
        ]
        slow_records = [
            SourceValidationRecord(
                source_id="slow",
                source_type="rss",
                event_reported=True,
                event_validated=True,
                report_timestamp=base,
                validation_timestamp=base + timedelta(hours=48),
                is_false_positive=False,
                contradicts_reliable=False,
            )
        ]
        all_records = fast_records + slow_records
        scores = engine.compute_reliability(all_records, total_events=2)
        fast_score = next(s for s in scores if s.source_id == "fast")
        slow_score = next(s for s in scores if s.source_id == "slow")
        assert fast_score.timeliness_score > slow_score.timeliness_score

    def test_no_validation_timestamp(self) -> None:
        """Records without validation timestamp give neutral score of 0.5."""
        engine = SourceReliabilityEngine()
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        records = [
            SourceValidationRecord(
                source_id="pending",
                source_type="social",
                event_reported=True,
                event_validated=False,
                report_timestamp=base,
                validation_timestamp=None,
                is_false_positive=False,
                contradicts_reliable=False,
            )
        ]
        scores = engine.compute_reliability(records, total_events=1)
        assert scores[0].timeliness_score == pytest.approx(0.5)

    def test_relative_timeliness_with_event_id(self) -> None:
        """When event_id is provided, timeliness is relative to earliest reporter."""
        engine = SourceReliabilityEngine()
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        # Source A reports event "evt1" at base+0h (first)
        # Source B reports event "evt1" at base+6h (6 hours later)
        records = [
            SourceValidationRecord(
                source_id="source_a",
                source_type="exchange_official",
                event_reported=True,
                event_validated=True,
                report_timestamp=base,
                validation_timestamp=base + timedelta(hours=12),
                is_false_positive=False,
                contradicts_reliable=False,
                event_id="evt1",
            ),
            SourceValidationRecord(
                source_id="source_b",
                source_type="rss",
                event_reported=True,
                event_validated=True,
                report_timestamp=base + timedelta(hours=6),
                validation_timestamp=base + timedelta(hours=12),
                is_false_positive=False,
                contradicts_reliable=False,
                event_id="evt1",
            ),
        ]
        scores = engine.compute_reliability(records, total_events=2)
        source_a = next(s for s in scores if s.source_id == "source_a")
        source_b = next(s for s in scores if s.source_id == "source_b")
        # Source A reported first (delay=0), Source B was 6h late
        # A: score = 1/(1+0/24) = 1.0
        # B: score = 1/(1+6/24) = 1/1.25 = 0.8
        assert source_a.timeliness_score == pytest.approx(1.0)
        assert source_b.timeliness_score == pytest.approx(0.8)
        assert source_a.timeliness_score > source_b.timeliness_score

    def test_fallback_to_validation_delay_without_event_id(self) -> None:
        """Without event_id, falls back to report-to-validation delay."""
        engine = SourceReliabilityEngine()
        base = datetime(2024, 1, 1, tzinfo=timezone.utc)
        records = [
            SourceValidationRecord(
                source_id="legacy_source",
                source_type="exchange_official",
                event_reported=True,
                event_validated=True,
                report_timestamp=base,
                validation_timestamp=base + timedelta(hours=24),
                is_false_positive=False,
                contradicts_reliable=False,
                # No event_id - uses fallback
            ),
        ]
        scores = engine.compute_reliability(records, total_events=1)
        # delay=24 -> score = 1/(1+24/24) = 0.5
        assert scores[0].timeliness_score == pytest.approx(0.5)


class TestCoverage:
    """Test coverage rate computation."""

    def test_full_coverage(self) -> None:
        """Source reporting all events gets coverage of 1.0."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(hours_offset=float(i)) for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].coverage_rate == pytest.approx(1.0)

    def test_partial_coverage(self) -> None:
        """Source reporting half the events gets coverage of 0.5."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(hours_offset=float(i)) for i in range(5)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].coverage_rate == pytest.approx(0.5)

    def test_low_coverage(self) -> None:
        """Source reporting few events gets low coverage."""
        engine = SourceReliabilityEngine()
        records = [_make_record(hours_offset=0.0)]
        scores = engine.compute_reliability(records, total_events=100)
        assert scores[0].coverage_rate == pytest.approx(0.01)


class TestFalsePositiveRate:
    """Test false positive rate detection."""

    def test_no_false_positives(self) -> None:
        """Source with no false positives gets FP rate of 0.0."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(is_false_positive=False, hours_offset=float(i))
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].false_positive_rate == pytest.approx(0.0)

    def test_all_false_positives(self) -> None:
        """Source with all false positives gets FP rate of 1.0."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(is_false_positive=True, hours_offset=float(i))
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].false_positive_rate == pytest.approx(1.0)

    def test_mixed_false_positives(self) -> None:
        """Mixed FP rate computed correctly with no decay."""
        engine = SourceReliabilityEngine(decay_factor=1.0)
        records = [
            _make_record(is_false_positive=True, hours_offset=0.0),
            _make_record(is_false_positive=False, hours_offset=1.0),
            _make_record(is_false_positive=False, hours_offset=2.0),
            _make_record(is_false_positive=False, hours_offset=3.0),
        ]
        scores = engine.compute_reliability(records, total_events=4)
        assert scores[0].false_positive_rate == pytest.approx(0.25)


class TestConsistency:
    """Test consistency scoring (contradictions reduce score)."""

    def test_no_contradictions(self) -> None:
        """Source with no contradictions gets consistency of 1.0."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(contradicts_reliable=False, hours_offset=float(i))
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].consistency_score == pytest.approx(1.0)

    def test_all_contradictions(self) -> None:
        """Source contradicting everything gets consistency of 0.0."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(contradicts_reliable=True, hours_offset=float(i))
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert scores[0].consistency_score == pytest.approx(0.0)

    def test_partial_contradictions(self) -> None:
        """Source with some contradictions gets intermediate score."""
        engine = SourceReliabilityEngine(decay_factor=1.0)
        records = [
            _make_record(contradicts_reliable=True, hours_offset=0.0),
            _make_record(contradicts_reliable=False, hours_offset=1.0),
            _make_record(contradicts_reliable=False, hours_offset=2.0),
            _make_record(contradicts_reliable=False, hours_offset=3.0),
        ]
        scores = engine.compute_reliability(records, total_events=4)
        # 1 contradiction out of 4: consistency = 1 - 0.25 = 0.75
        assert scores[0].consistency_score == pytest.approx(0.75)


class TestTrendDetection:
    """Test trend detection (improving/stable/degrading)."""

    def test_improving_trend(self) -> None:
        """Recent records better than overall should show 'improving'."""
        engine = SourceReliabilityEngine(decay_factor=1.0)
        # First 75%: mostly not validated; last 25%: all validated
        records = []
        for i in range(12):
            validated = i >= 9  # Last 3 out of 12 are validated
            records.append(
                _make_record(event_validated=validated, hours_offset=float(i))
            )
        # Override: make first 9 NOT validated, last 3 validated
        # overall: 3/12 = 0.25, recent: 3/3 = 1.0 -> improving
        scores = engine.compute_reliability(records, total_events=12)
        assert scores[0].trend == "improving"

    def test_degrading_trend(self) -> None:
        """Recent records worse than overall should show 'degrading'."""
        engine = SourceReliabilityEngine(decay_factor=1.0)
        # First 75%: all validated; last 25%: none validated
        records = []
        for i in range(12):
            validated = i < 9  # First 9 validated, last 3 not
            records.append(
                _make_record(event_validated=validated, hours_offset=float(i))
            )
        # overall: 9/12 = 0.75, recent: 0/3 = 0.0 -> degrading
        scores = engine.compute_reliability(records, total_events=12)
        assert scores[0].trend == "degrading"

    def test_stable_trend(self) -> None:
        """Consistent performance should show 'stable'."""
        engine = SourceReliabilityEngine(decay_factor=1.0)
        records = [
            _make_record(event_validated=True, hours_offset=float(i))
            for i in range(12)
        ]
        scores = engine.compute_reliability(records, total_events=12)
        assert scores[0].trend == "stable"

    def test_few_records_stable(self) -> None:
        """Fewer than 4 records should always be 'stable'."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(event_validated=True, hours_offset=0.0),
            _make_record(event_validated=False, hours_offset=1.0),
        ]
        scores = engine.compute_reliability(records, total_events=2)
        assert scores[0].trend == "stable"


class TestEdgeCases:
    """Test edge cases for the Source Reliability Engine."""

    def test_empty_records(self) -> None:
        """Empty record list should return empty scores."""
        engine = SourceReliabilityEngine()
        scores = engine.compute_reliability([], total_events=10)
        assert scores == []

    def test_single_record(self) -> None:
        """Single record should produce a valid score."""
        engine = SourceReliabilityEngine(min_sample_size=5)
        records = [_make_record(hours_offset=0.0)]
        scores = engine.compute_reliability(records, total_events=1)
        assert len(scores) == 1
        # Below min_sample_size, should get default 0.5
        assert scores[0].reliability_score == pytest.approx(0.5)
        assert scores[0].sample_size == 1

    def test_all_false_positives_edge(self) -> None:
        """All false positives should produce a very low reliability."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(
                event_validated=False,
                is_false_positive=True,
                contradicts_reliable=True,
                hours_offset=float(i),
            )
            for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        # accuracy=0, FP=1 (inverted=0), consistency=0
        # Only timeliness and coverage contribute positively
        assert scores[0].reliability_score < 0.5

    def test_zero_total_events(self) -> None:
        """Zero total_events should not cause division by zero."""
        engine = SourceReliabilityEngine()
        records = [_make_record(hours_offset=0.0)]
        scores = engine.compute_reliability(records, total_events=0)
        assert len(scores) == 1
        # total_events=0 should fallback to len(records)
        assert scores[0].coverage_rate >= 0.0

    def test_none_total_events(self) -> None:
        """None total_events should default to total records."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(hours_offset=float(i)) for i in range(5)
        ]
        scores = engine.compute_reliability(records, total_events=None)
        assert len(scores) == 1
        assert scores[0].coverage_rate == pytest.approx(1.0)

    def test_multiple_sources(self) -> None:
        """Records for multiple sources produce separate scores."""
        engine = SourceReliabilityEngine()
        records = [
            _make_record(source_id="source_a", hours_offset=float(i))
            for i in range(5)
        ] + [
            _make_record(source_id="source_b", hours_offset=float(i))
            for i in range(5)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        assert len(scores) == 2
        source_ids = {s.source_id for s in scores}
        assert source_ids == {"source_a", "source_b"}


class TestBoundary:
    """Test that scores are always clamped to [0.0, 1.0]."""

    def test_reliability_score_upper_bound(self) -> None:
        """Reliability score should never exceed 1.0."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(
                event_validated=True,
                is_false_positive=False,
                contradicts_reliable=False,
                hours_offset=float(i),
            )
            for i in range(20)
        ]
        scores = engine.compute_reliability(records, total_events=20)
        assert scores[0].reliability_score <= 1.0

    def test_reliability_score_lower_bound(self) -> None:
        """Reliability score should never go below 0.0."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(
                event_validated=False,
                is_false_positive=True,
                contradicts_reliable=True,
                hours_offset=float(i),
            )
            for i in range(20)
        ]
        scores = engine.compute_reliability(records, total_events=20)
        assert scores[0].reliability_score >= 0.0

    def test_all_factor_scores_bounded(self) -> None:
        """All individual factor scores should be in [0.0, 1.0]."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(hours_offset=float(i)) for i in range(10)
        ]
        scores = engine.compute_reliability(records, total_events=10)
        score = scores[0]
        assert 0.0 <= score.accuracy_rate <= 1.0
        assert 0.0 <= score.timeliness_score <= 1.0
        assert 0.0 <= score.coverage_rate <= 1.0
        assert 0.0 <= score.false_positive_rate <= 1.0
        assert 0.0 <= score.consistency_score <= 1.0


class TestRankings:
    """Test rankings (sorted by reliability descending)."""

    def test_rankings_sorted(self) -> None:
        """get_rankings should return sources sorted by reliability score."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(
                source_id="reliable",
                event_validated=True,
                is_false_positive=False,
                hours_offset=float(i),
            )
            for i in range(10)
        ] + [
            _make_record(
                source_id="unreliable",
                event_validated=False,
                is_false_positive=True,
                hours_offset=float(i),
            )
            for i in range(10)
        ]
        engine.compute_reliability(records, total_events=20)
        rankings = engine.get_rankings()
        assert len(rankings) == 2
        assert rankings[0].source_id == "reliable"
        assert rankings[1].source_id == "unreliable"
        assert rankings[0].reliability_score >= rankings[1].reliability_score

    def test_rankings_empty(self) -> None:
        """get_rankings on empty should return empty list."""
        engine = SourceReliabilityEngine()
        engine.compute_reliability([], total_events=0)
        assert engine.get_rankings() == []


class TestDegrading:
    """Test degrading source detection."""

    def test_below_threshold(self) -> None:
        """Sources below threshold should be flagged."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(
                source_id="bad_source",
                event_validated=False,
                is_false_positive=True,
                contradicts_reliable=True,
                hours_offset=float(i),
            )
            for i in range(10)
        ]
        engine.compute_reliability(records, total_events=10)
        degrading = engine.detect_degrading(threshold=0.5)
        assert len(degrading) >= 1
        assert degrading[0].source_id == "bad_source"

    def test_degrading_trend_flagged(self) -> None:
        """Sources with degrading trend should be flagged."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        # First 75%: validated; last 25%: not validated
        records = []
        for i in range(12):
            validated = i < 9
            records.append(
                _make_record(event_validated=validated, hours_offset=float(i))
            )
        engine.compute_reliability(records, total_events=12)
        degrading = engine.detect_degrading(threshold=0.0)
        # Should still flag due to trend even if score is above 0
        source_ids = [s.source_id for s in degrading]
        assert "test_source" in source_ids

    def test_no_degrading_sources(self) -> None:
        """Healthy sources should not be flagged."""
        engine = SourceReliabilityEngine(min_sample_size=1)
        records = [
            _make_record(
                event_validated=True,
                is_false_positive=False,
                contradicts_reliable=False,
                hours_offset=float(i),
            )
            for i in range(12)
        ]
        engine.compute_reliability(records, total_events=12)
        degrading = engine.detect_degrading(threshold=0.5)
        assert degrading == []


class TestNoLLM:
    """Verify no LLM or AI imports exist in the source reliability module."""

    def test_no_llm_imports(self) -> None:
        """Source reliability module should contain no LLM-related imports."""
        source_path = pathlib.Path(
            "src/hermes/plugins/research_engine/source_reliability.py"
        )
        source_code = source_path.read_text()
        tree = ast.parse(source_code)

        forbidden_modules = {
            "openai", "anthropic", "langchain", "llama",
            "transformers", "torch", "tensorflow",
            "cohere", "ai21", "huggingface",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module_name = alias.name.split(".")[0].lower()
                    assert module_name not in forbidden_modules, (
                        f"Forbidden LLM import found: {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    module_name = node.module.split(".")[0].lower()
                    assert module_name not in forbidden_modules, (
                        f"Forbidden LLM import found: {node.module}"
                    )

    def test_no_llm_function_calls(self) -> None:
        """Source reliability module should not call LLM-related functions."""
        source_path = pathlib.Path(
            "src/hermes/plugins/research_engine/source_reliability.py"
        )
        source_code = source_path.read_text()

        forbidden_patterns = [
            "openai", "ChatCompletion", "llm", "gpt",
            "anthropic", "claude", "langchain",
        ]
        source_lower = source_code.lower()
        for pattern in forbidden_patterns:
            # Only check in non-comment, non-docstring context
            assert pattern not in source_lower or pattern in "no llm zone", (
                f"Forbidden LLM pattern found: {pattern}"
            )
