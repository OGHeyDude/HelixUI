"""Tests for EscalationWriter (ADR-022).

Run with: pytest orchestrator/tests/test_escalation_writer.py -v
"""

import re
import tempfile
from pathlib import Path

import pytest

from orchestrator.hd.escalation_writer import EscalationWriter, has_pending_escalations


class TestEscalationWriter:
    """Tests for EscalationWriter class."""

    def test_creates_file_on_first_escalation(self, tmp_path: Path) -> None:
        """EscalationWriter creates ESCALATION.md on first write."""
        esc_path = tmp_path / "ESCALATION.md"
        assert not esc_path.exists()

        writer = EscalationWriter(str(esc_path))
        esc_id = writer.escalate(
            category="DECISION",
            task_id="T-001",
            title="Test escalation",
            what="Something needs attention",
            context=["Context line 1", "Context line 2"],
        )

        assert esc_path.exists()
        content = esc_path.read_text()
        assert "[DECISION]" in content
        assert "T-001" in content
        assert esc_id in content

    def test_generates_unique_escalation_ids(self, tmp_path: Path) -> None:
        """Each escalation gets a unique ID."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))

        ids = []
        for i in range(3):
            esc_id = writer.escalate(
                category="DECISION",
                task_id=f"T-{i:03d}",
                title=f"Escalation {i}",
                what=f"Issue {i}",
                context=[f"Context {i}"],
            )
            ids.append(esc_id)

        assert len(ids) == 3
        assert len(set(ids)) == 3  # All unique

    def test_escalation_includes_all_sections(self, tmp_path: Path) -> None:
        """Escalation includes all specified sections."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))

        writer.escalate(
            category="DECISION",
            task_id="T-001",
            title="Button placement",
            what="Cannot determine where to place logout button",
            context=[
                "Task: Add logout button",
                "QA feedback: Unclear placement",
            ],
            options=[
                ("A", "Place in header"),
                ("B", "Place in sidebar"),
            ],
            awaiting="Your decision (A or B)",
            if_no_response="Task remains blocked",
        )

        content = Path(tmp_path / "ESCALATION.md").read_text()

        assert "**What:**" in content
        assert "**Context:**" in content
        assert "**Options:**" in content
        assert "**Awaiting:**" in content
        assert "**If no response:**" in content

    def test_acknowledge_moves_to_archive(self, tmp_path: Path) -> None:
        """Acknowledging an escalation moves it to archive."""
        esc_path = tmp_path / "ESCALATION.md"
        archive_path = tmp_path / "ESCALATION_ARCHIVE.md"
        writer = EscalationWriter(str(esc_path))

        esc_id = writer.escalate(
            category="COMPLETE",
            task_id="T-001",
            title="Feature done",
            what="Feature X has been delivered",
            context=["All tests pass"],
        )

        # Verify escalation is in main file
        assert esc_id in esc_path.read_text()

        # Acknowledge
        result = writer.acknowledge(esc_id)
        assert result is True

        # Verify moved to archive
        assert esc_id not in esc_path.read_text()
        assert esc_id in archive_path.read_text()
        assert "Acknowledged:" in archive_path.read_text()

    def test_acknowledge_nonexistent_returns_false(self, tmp_path: Path) -> None:
        """Acknowledging non-existent escalation returns False."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))
        writer.escalate(
            category="DECISION",
            task_id="T-001",
            title="Test",
            what="Test",
            context=["Test"],
        )

        result = writer.acknowledge("nonexist")
        assert result is False

    def test_has_pending_returns_true_when_escalations_exist(self, tmp_path: Path) -> None:
        """has_pending returns True when there are unacknowledged escalations."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))

        assert writer.has_pending() is False

        writer.escalate(
            category="DECISION",
            task_id="T-001",
            title="Test",
            what="Test",
            context=["Test"],
        )

        assert writer.has_pending() is True

    def test_get_pending_count(self, tmp_path: Path) -> None:
        """get_pending_count returns correct count."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))

        assert writer.get_pending_count() == 0

        for i in range(3):
            writer.escalate(
                category="DECISION",
                task_id=f"T-{i:03d}",
                title=f"Test {i}",
                what=f"Test {i}",
                context=[f"Context {i}"],
            )

        assert writer.get_pending_count() == 3

    def test_invalid_category_raises_error(self, tmp_path: Path) -> None:
        """Invalid category raises ValueError."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))

        with pytest.raises(ValueError, match="Invalid category"):
            writer.escalate(
                category="INVALID",  # type: ignore
                task_id="T-001",
                title="Test",
                what="Test",
                context=["Test"],
            )

    def test_all_valid_categories(self, tmp_path: Path) -> None:
        """All valid categories can be used."""
        writer = EscalationWriter(str(tmp_path / "ESCALATION.md"))

        categories = ["DECISION", "SECRET", "APPROVAL", "QUESTION", "COMPLETE", "DRIFT"]
        for cat in categories:
            # Should not raise
            writer.escalate(
                category=cat,  # type: ignore
                task_id="T-001",
                title=f"Test {cat}",
                what=f"Test {cat}",
                context=[f"Context for {cat}"],
            )


class TestHasPendingEscalationsFunction:
    """Tests for module-level has_pending_escalations function."""

    def test_returns_false_for_missing_file(self, tmp_path: Path) -> None:
        """Returns False when file doesn't exist."""
        result = has_pending_escalations(str(tmp_path / "ESCALATION.md"))
        assert result is False

    def test_returns_true_when_escalations_exist(self, tmp_path: Path) -> None:
        """Returns True when escalations exist."""
        esc_path = tmp_path / "ESCALATION.md"
        writer = EscalationWriter(str(esc_path))
        writer.escalate(
            category="DECISION",
            task_id="T-001",
            title="Test",
            what="Test",
            context=["Test"],
        )

        result = has_pending_escalations(str(esc_path))
        assert result is True
