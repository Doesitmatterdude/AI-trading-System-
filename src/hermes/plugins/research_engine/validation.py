"""Data Validation Engine for the Historical Research Engine.

Cross-checks data from multiple sources and assigns confidence scores.
Never overwrites historical data - creates versioned records instead.

This is a NO LLM zone - purely deterministic Python.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from hermes.plugins.research_engine.models import ResearchEvent, ValidationResult

logger = logging.getLogger(__name__)

# Source reliability ranking: higher weight = more trustworthy
SOURCE_RELIABILITY: dict[str, float] = {
    "exchange_official": 1.0,
    "rss": 0.7,
    "web_scrape": 0.5,
    "social": 0.3,
}


@dataclass
class ContentValidationResult:
    """Result of comparing content fields between two events.

    Holds per-field comparison results and an overall content match score.
    """

    content_match_score: float
    matching_fields: list[str] = field(default_factory=list)
    mismatching_fields: list[str] = field(default_factory=list)
    discrepancies: list[str] = field(default_factory=list)
    is_validated: bool = False
    needs_review: bool = False


class DataValidator:
    """Validates research events against multiple sources.

    Implements cross-source validation logic:
    - 2+ independent sources agree -> confidence >= 0.8
    - Single source -> confidence = 0.5
    - Sources conflict -> confidence based on source reliability

    Never overwrites historical data. Creates new versioned records
    with incremented version fields.
    """

    def __init__(self) -> None:
        """Initialize the data validator."""
        self.source_reliability = SOURCE_RELIABILITY.copy()

    def validate_event(
        self,
        event: ResearchEvent,
        existing_sources: list[str],
    ) -> ValidationResult:
        """Validate an event against existing sources.

        Calculates confidence based on how many independent sources
        confirm the event and their reliability rankings.

        Args:
            event: The research event to validate.
            existing_sources: List of source type strings that have
                already reported this same event.

        Returns:
            ValidationResult with confidence score and validation details.
        """
        all_sources = existing_sources + [event.source]
        unique_sources = list(set(all_sources))
        sources_count = len(unique_sources)

        if sources_count >= 2:
            # Multiple sources agree - high confidence
            confidence = self._calculate_multi_source_confidence(unique_sources)
            is_valid = True
        elif sources_count == 1:
            # Single source - medium confidence
            confidence = Decimal("0.5")
            is_valid = True
        else:
            # No sources - should not happen, but handle gracefully
            confidence = Decimal("0.0")
            is_valid = False

        return ValidationResult(
            is_valid=is_valid,
            confidence=confidence,
            sources_checked=sources_count,
            sources_confirmed=sources_count,
            discrepancies=[],
        )

    def _calculate_multi_source_confidence(
        self, sources: list[str]
    ) -> Decimal:
        """Calculate confidence when multiple sources agree.

        Weighted average of source reliability scores, scaled to
        ensure 2+ sources always produce confidence >= 0.8.

        Args:
            sources: List of source type strings.

        Returns:
            Confidence score as Decimal between 0.8 and 1.0.
        """
        total_weight = Decimal("0")
        for source in sources:
            weight = self.source_reliability.get(source, 0.5)
            total_weight += Decimal(str(weight))

        # Average weight, scaled to 0.8 - 1.0 range
        avg_weight = total_weight / Decimal(str(len(sources)))
        # Map [0, 1] -> [0.8, 1.0]
        confidence = Decimal("0.8") + avg_weight * Decimal("0.2")

        # Clamp to [0.8, 1.0]
        if confidence > Decimal("1.0"):
            confidence = Decimal("1.0")
        if confidence < Decimal("0.8"):
            confidence = Decimal("0.8")

        return confidence

    def validate_with_conflicts(
        self,
        event: ResearchEvent,
        existing_sources: list[str],
        conflicting_sources: list[str],
    ) -> ValidationResult:
        """Validate an event when some sources conflict.

        When sources disagree, confidence is based on the reliability
        of agreeing sources vs conflicting sources.

        Args:
            event: The research event to validate.
            existing_sources: Sources that agree with the event.
            conflicting_sources: Sources that report different data.

        Returns:
            ValidationResult with reduced confidence.
        """
        agreeing = existing_sources + [event.source]
        agreeing_weight = sum(
            self.source_reliability.get(s, 0.5) for s in agreeing
        )
        conflicting_weight = sum(
            self.source_reliability.get(s, 0.5) for s in conflicting_sources
        )

        total_weight = agreeing_weight + conflicting_weight
        if total_weight == 0:
            confidence = Decimal("0.3")
        else:
            ratio = agreeing_weight / total_weight
            confidence = Decimal(str(round(ratio, 4)))

        discrepancies = [
            f"Source '{s}' reports conflicting data"
            for s in conflicting_sources
        ]

        return ValidationResult(
            is_valid=confidence >= Decimal("0.5"),
            confidence=confidence,
            sources_checked=len(agreeing) + len(conflicting_sources),
            sources_confirmed=len(agreeing),
            discrepancies=discrepancies,
        )

    def detect_conflicts(
        self,
        event: ResearchEvent,
        existing_events: list[ResearchEvent],
    ) -> list[str]:
        """Detect conflicting fields between an event and existing records.

        Compares key fields (title, description, event_date) to identify
        discrepancies.

        Args:
            event: The new event to check.
            existing_events: Previously recorded events for the same entity.

        Returns:
            List of field names that have conflicting values.
        """
        conflicts: list[str] = []

        for existing in existing_events:
            if (
                event.token_symbol == existing.token_symbol
                and event.event_type == existing.event_type
            ):
                if (
                    event.title
                    and existing.title
                    and event.title != existing.title
                ):
                    conflicts.append("title")
                if (
                    event.event_date
                    and existing.event_date
                    and event.event_date != existing.event_date
                ):
                    conflicts.append("event_date")
                if (
                    event.description
                    and existing.description
                    and event.description != existing.description
                ):
                    conflicts.append("description")

        # Remove duplicates while preserving order
        seen: set[str] = set()
        unique_conflicts: list[str] = []
        for field in conflicts:
            if field not in seen:
                seen.add(field)
                unique_conflicts.append(field)

        return unique_conflicts

    def get_next_version(self, current_version: int) -> int:
        """Calculate the next version number for a record.

        Never overwrites - always increments version.

        Args:
            current_version: Current version number of the record.

        Returns:
            Next version number (current + 1).
        """
        return current_version + 1

    def get_source_reliability(self, source: str) -> float:
        """Get the reliability score for a source type.

        Args:
            source: Source type string.

        Returns:
            Reliability weight between 0.0 and 1.0.
        """
        return self.source_reliability.get(source, 0.5)

    def validate_content(
        self,
        event: ResearchEvent,
        reference_events: list[ResearchEvent],
    ) -> ContentValidationResult:
        """Validate an event by comparing actual field values with reference events.

        Compares key fields (title, event_date, description, token_symbol)
        between the event and reference events. Calculates a content_match_score
        as the ratio of matching fields to total compared fields.

        Rules:
        - content_match_score >= 0.8: mark as validated
        - content_match_score < 0.5: mark as needs_review with discrepancies

        Args:
            event: The research event to validate.
            reference_events: Previously recorded events to compare against.

        Returns:
            ContentValidationResult with per-field comparison details.
        """
        if not reference_events:
            return ContentValidationResult(
                content_match_score=0.0,
                needs_review=True,
                discrepancies=["No reference events available for comparison"],
            )

        # Compare against the first reference event that shares the same
        # token_symbol and event_type (most relevant comparison)
        best_score = 0.0
        best_result: ContentValidationResult | None = None

        for ref in reference_events:
            result = self._compare_events(event, ref)
            if result.content_match_score > best_score:
                best_score = result.content_match_score
                best_result = result

        if best_result is None:
            return ContentValidationResult(
                content_match_score=0.0,
                needs_review=True,
                discrepancies=["No comparable reference events found"],
            )

        # Apply validation rules
        if best_result.content_match_score >= 0.8:
            best_result.is_validated = True
            best_result.needs_review = False
        elif best_result.content_match_score < 0.5:
            best_result.is_validated = False
            best_result.needs_review = True
        else:
            best_result.is_validated = False
            best_result.needs_review = False

        return best_result

    def _compare_events(
        self,
        event: ResearchEvent,
        reference: ResearchEvent,
    ) -> ContentValidationResult:
        """Compare two events field-by-field and compute a match score.

        Compares: title, event_date, description, token_symbol.
        Only compares fields where both events have non-None values.

        Args:
            event: The event being validated.
            reference: The reference event to compare against.

        Returns:
            ContentValidationResult with field comparison details.
        """
        fields_to_compare = ["title", "event_date", "description", "token_symbol"]
        matching: list[str] = []
        mismatching: list[str] = []
        discrepancies: list[str] = []
        compared = 0

        for field_name in fields_to_compare:
            event_val = getattr(event, field_name, None)
            ref_val = getattr(reference, field_name, None)

            # Skip fields where either value is None
            if event_val is None or ref_val is None:
                continue

            compared += 1

            if event_val == ref_val:
                matching.append(field_name)
            else:
                mismatching.append(field_name)
                discrepancies.append(
                    f"Field '{field_name}' differs: "
                    f"event='{event_val}' vs reference='{ref_val}'"
                )

        # Calculate score as ratio of matching fields
        if compared == 0:
            score = 0.0
        else:
            score = len(matching) / compared

        return ContentValidationResult(
            content_match_score=score,
            matching_fields=matching,
            mismatching_fields=mismatching,
            discrepancies=discrepancies,
        )
