"""Tests for content validation logic in DataValidator.

Verifies that validate_content() correctly compares field values
between events and calculates content match scores.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

try:
    from hermes.plugins.research_engine.models import (
        EventCategory,
        ResearchEvent,
    )
    from hermes.plugins.research_engine.validation import (
        ContentValidationResult,
        DataValidator,
    )

    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

pytestmark = pytest.mark.skipif(not HAS_DEPS, reason="Runtime dependencies not installed")


class TestContentValidation:
    """Tests for the validate_content method of DataValidator."""

    def setup_method(self):
        """Set up test fixtures."""
        self.validator = DataValidator()
        self.base_event = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Bitcoin listed on Exchange",
            description="Bitcoin has been listed for trading",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="exchange_official",
        )

    def test_validate_content_exact_match(self):
        """Events with identical fields should score 1.0 and be validated."""
        reference = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Bitcoin listed on Exchange",
            description="Bitcoin has been listed for trading",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="rss",
        )

        result = self.validator.validate_content(self.base_event, [reference])

        assert result.content_match_score == 1.0
        assert result.is_validated is True
        assert result.needs_review is False
        assert len(result.mismatching_fields) == 0

    def test_validate_content_no_references(self):
        """With no reference events, should mark as needs_review."""
        result = self.validator.validate_content(self.base_event, [])

        assert result.content_match_score == 0.0
        assert result.needs_review is True
        assert len(result.discrepancies) > 0

    def test_validate_content_partial_match(self):
        """Partial match should calculate correct score."""
        reference = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Different title for Bitcoin listing",
            description="Bitcoin has been listed for trading",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="rss",
        )

        result = self.validator.validate_content(self.base_event, [reference])

        # token_symbol and description and event_date match, title does not
        # 3 out of 4 fields match = 0.75
        assert result.content_match_score == 0.75
        assert result.is_validated is False
        assert result.needs_review is False
        assert "title" in result.mismatching_fields

    def test_validate_content_low_score_needs_review(self):
        """Score < 0.5 should mark as needs_review with discrepancies."""
        reference = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="ETH",
            title="Ethereum listed on Exchange",
            description="Ethereum has been listed for trading",
            event_date=datetime(2024, 2, 20, tzinfo=UTC),
            source="rss",
        )

        result = self.validator.validate_content(self.base_event, [reference])

        # All 4 fields differ
        assert result.content_match_score < 0.5
        assert result.needs_review is True
        assert result.is_validated is False
        assert len(result.discrepancies) > 0

    def test_validate_content_high_score_validated(self):
        """Score >= 0.8 should mark as validated."""
        reference = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Bitcoin listed on Exchange",
            description="Bitcoin has been listed for trading",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="web_scrape",
        )

        result = self.validator.validate_content(self.base_event, [reference])

        assert result.content_match_score >= 0.8
        assert result.is_validated is True

    def test_validate_content_best_match_selected(self):
        """Should select the best matching reference event."""
        poor_ref = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="ETH",
            title="Wrong title",
            description="Wrong description",
            event_date=datetime(2024, 6, 1, tzinfo=UTC),
            source="social",
        )
        good_ref = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Bitcoin listed on Exchange",
            description="Bitcoin has been listed for trading",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="rss",
        )

        result = self.validator.validate_content(
            self.base_event, [poor_ref, good_ref]
        )

        assert result.content_match_score == 1.0
        assert result.is_validated is True

    def test_validate_content_none_fields_skipped(self):
        """Fields with None values should be skipped in comparison."""
        event_no_desc = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Bitcoin listed on Exchange",
            description=None,
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="exchange_official",
        )
        reference = ResearchEvent(
            event_type=EventCategory.LISTING,
            token_symbol="BTC",
            title="Bitcoin listed on Exchange",
            description="Some description",
            event_date=datetime(2024, 1, 15, tzinfo=UTC),
            source="rss",
        )

        result = self.validator.validate_content(event_no_desc, [reference])

        # Only title, event_date, token_symbol compared (description skipped)
        # All 3 match = 1.0
        assert result.content_match_score == 1.0
        assert result.is_validated is True

    def test_content_validation_result_dataclass(self):
        """ContentValidationResult should be a proper dataclass."""
        result = ContentValidationResult(
            content_match_score=0.85,
            matching_fields=["title", "token_symbol"],
            mismatching_fields=["description"],
            discrepancies=["Field 'description' differs"],
            is_validated=True,
            needs_review=False,
        )
        assert result.content_match_score == 0.85
        assert len(result.matching_fields) == 2
        assert len(result.mismatching_fields) == 1
        assert result.is_validated is True
