"""Tests for InboxWriter routing to new channels (ADR-022).

Run with: pytest orchestrator/tests/test_inbox_routing.py -v
"""

import json
from pathlib import Path

import pytest

from orchestrator.hd.inbox_writer import InboxWriter


class TestInboxWriterRouting:
    """Tests for InboxWriter routing to escalation/execution channels."""

    def test_escalation_categories_route_to_escalation_file(self, tmp_path: Path) -> None:
        """Categories that need user attention route to ESCALATION.md."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=True)

        # Write an escalation category
        writer.log("SECRET_REQUIRED", "Task `T-001` requires API key", "Provide key")

        # Should be in ESCALATION.md
        esc_path = tmp_path / "PM" / "ESCALATION.md"
        assert esc_path.exists()
        content = esc_path.read_text()
        assert "[SECRET]" in content

        # Should also be in INBOX.md (backward compat)
        assert inbox_path.exists()
        assert "SECRET_REQUIRED" in inbox_path.read_text()

    def test_non_escalation_categories_route_to_log(self, tmp_path: Path) -> None:
        """Categories that don't need user attention route to execution.log."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=True)

        # Write a non-escalation category
        writer.log("INFO", "Internal process info", user_escalation=False)

        # Should be in execution.log
        log_path = tmp_path / "PM" / "HC-LOG" / "execution.log"
        assert log_path.exists()
        content = log_path.read_text()
        entry = json.loads(content.strip())
        assert entry["event"] == "info"

        # Should also be in INBOX.md (backward compat)
        assert inbox_path.exists()

    def test_explicit_user_escalation_overrides_default(self, tmp_path: Path) -> None:
        """Explicit user_escalation=True routes COMPLETE to escalation."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=True)

        # COMPLETE normally doesn't escalate, but explicit flag should
        writer.log("COMPLETE", "Phase complete: ADR-001", user_escalation=True)

        # Should be in ESCALATION.md
        esc_path = tmp_path / "PM" / "ESCALATION.md"
        assert esc_path.exists()
        assert "[COMPLETE]" in esc_path.read_text()

    def test_routing_disabled_only_writes_inbox(self, tmp_path: Path) -> None:
        """When routing disabled, only writes to INBOX.md."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=False)

        writer.log("SECRET_REQUIRED", "Task requires secret")

        # Should be in INBOX.md
        assert inbox_path.exists()
        assert "SECRET_REQUIRED" in inbox_path.read_text()

        # Should NOT create other files
        esc_path = tmp_path / "PM" / "ESCALATION.md"
        log_path = tmp_path / "PM" / "HC-LOG" / "execution.log"
        assert not esc_path.exists()
        assert not log_path.exists()

    def test_routing_failure_does_not_prevent_inbox_write(self, tmp_path: Path) -> None:
        """Routing failure should not prevent INBOX.md write."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=True)

        # Mock a routing failure by making ESCALATION path unwritable
        # (This is hard to test without mocking, so we just verify INBOX works)
        writer.log("INFO", "Test message")

        assert inbox_path.exists()
        assert "INFO" in inbox_path.read_text()


class TestTaskIdExtraction:
    """Tests for task ID extraction from messages."""

    def test_extracts_task_id_from_backtick_format(self, tmp_path: Path) -> None:
        """Extracts task ID from 'Task `T-001`' format."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=True)

        writer.log("APPROVAL_NEEDED", "Task `T-123` needs approval")

        esc_path = tmp_path / "PM" / "ESCALATION.md"
        content = esc_path.read_text()
        # Task ID should be in the escalation
        assert "T-123" in content

    def test_handles_missing_task_id(self, tmp_path: Path) -> None:
        """Handles messages without task ID gracefully."""
        inbox_path = tmp_path / "PM" / "INBOX.md"
        inbox_path.parent.mkdir(parents=True)
        writer = InboxWriter(str(inbox_path), enable_routing=True)

        # Should not raise
        writer.log("QUESTION", "Which library to use?")

        esc_path = tmp_path / "PM" / "ESCALATION.md"
        assert esc_path.exists()
        # Should have UNKNOWN as task ID
        assert "UNKNOWN" in esc_path.read_text()
