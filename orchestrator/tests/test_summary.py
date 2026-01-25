"""Tests for summary.json output per ADR-013.

BOS-002: Verifies summary.json is written after each execution.
"""

import json
from pathlib import Path

import pytest

from orchestrator.headless.summary import (
    SummaryManager,
    generate_execution_id,
    iso_timestamp,
)
from orchestrator.headless.specs import ExecutionStatus, NextAction


class TestGenerateExecutionId:
    """Test execution ID generation."""

    def test_format_matches_spec(self):
        """Execution ID should match exec_YYYYMMDD_HHMMSS format."""
        exec_id = generate_execution_id()
        assert exec_id.startswith("exec_")
        # Format: exec_20260115_143022
        parts = exec_id.split("_")
        assert len(parts) == 3
        assert len(parts[1]) == 8  # YYYYMMDD
        assert len(parts[2]) == 6  # HHMMSS

    def test_unique_ids(self):
        """Sequential calls should produce different IDs (or same if fast)."""
        id1 = generate_execution_id()
        id2 = generate_execution_id()
        # They might be the same if called within the same second
        assert id1.startswith("exec_")
        assert id2.startswith("exec_")


class TestIsoTimestamp:
    """Test ISO timestamp generation."""

    def test_format_is_iso8601(self):
        """Timestamp should be valid ISO 8601."""
        ts = iso_timestamp()
        # Should contain T separator and timezone
        assert "T" in ts
        # Should end with Z or +00:00
        assert ts.endswith("+00:00") or ts.endswith("Z")


class TestSummaryManager:
    """Test SummaryManager class."""

    @pytest.fixture
    def tmp_summary_file(self, tmp_path):
        """Create a temporary summary file path."""
        return tmp_path / ".claude" / "summary.json"

    def test_start_execution_returns_id(self, tmp_summary_file):
        """start_execution should return execution ID."""
        manager = SummaryManager(str(tmp_summary_file))
        exec_id = manager.start_execution()
        assert exec_id.startswith("exec_")

    def test_start_execution_with_custom_id(self, tmp_summary_file):
        """start_execution should accept custom ID."""
        manager = SummaryManager(str(tmp_summary_file))
        exec_id = manager.start_execution("custom_exec_123")
        assert exec_id == "custom_exec_123"

    def test_write_summary_creates_file(self, tmp_summary_file):
        """write_summary should create the summary file."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution()
        manager.write_summary()
        assert tmp_summary_file.exists()

    def test_write_summary_contains_required_fields(self, tmp_summary_file):
        """Summary should contain all required fields per ADR-013."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution("test_exec_001")
        manager.write_summary(
            status=ExecutionStatus.SUCCESS,
            duration_secs=42.5,
            tasks_total=10,
            tasks_completed=8,
            tasks_failed=2,
            tests_passed=50,
            tests_failed=3,
        )

        content = json.loads(tmp_summary_file.read_text())

        assert content["execution_id"] == "test_exec_001"
        assert content["status"] == "SUCCESS"
        assert content["duration_secs"] == 42.5
        assert content["tasks"]["total"] == 10
        assert content["tasks"]["completed"] == 8
        assert content["tasks"]["failed"] == 2
        assert content["test_results"]["passed"] == 50
        assert content["test_results"]["failed"] == 3
        assert "started_at" in content
        assert "completed_at" in content
        assert "next_action" in content

    def test_write_summary_success_next_action(self, tmp_summary_file):
        """SUCCESS status should default to CONTINUE next_action."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution()
        manager.write_summary(status=ExecutionStatus.SUCCESS)

        content = json.loads(tmp_summary_file.read_text())
        assert content["next_action"] == "CONTINUE"

    def test_write_summary_partial_next_action(self, tmp_summary_file):
        """PARTIAL status should default to REVIEW_NEEDED."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution()
        manager.write_summary(status=ExecutionStatus.PARTIAL)

        content = json.loads(tmp_summary_file.read_text())
        assert content["next_action"] == "REVIEW_NEEDED"

    def test_write_summary_failed_next_action(self, tmp_summary_file):
        """FAILED status should default to BLOCKED."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution()
        manager.write_summary(status=ExecutionStatus.FAILED)

        content = json.loads(tmp_summary_file.read_text())
        assert content["next_action"] == "BLOCKED"

    def test_add_warning_included_in_summary(self, tmp_summary_file):
        """Warnings should be included in summary."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution()
        manager.add_warning("Stale lock cleared")
        manager.add_warning("High memory usage detected")
        manager.write_summary()

        content = json.loads(tmp_summary_file.read_text())
        assert len(content["warnings"]) == 2
        assert "Stale lock cleared" in content["warnings"]

    def test_read_summary_returns_content(self, tmp_summary_file):
        """read_summary should return written content."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution("read_test_001")
        manager.write_summary()

        result = manager.read_summary()
        assert result["execution_id"] == "read_test_001"

    def test_read_summary_nonexistent_file(self, tmp_summary_file):
        """read_summary should return None for nonexistent file."""
        manager = SummaryManager(str(tmp_summary_file))
        assert manager.read_summary() is None

    def test_changed_files_included(self, tmp_summary_file):
        """changed_files should be included in summary."""
        manager = SummaryManager(str(tmp_summary_file))
        manager.start_execution()
        manager.write_summary(
            changed_files=["src/main.py", "tests/test_main.py"]
        )

        content = json.loads(tmp_summary_file.read_text())
        assert content["changed_files"] == ["src/main.py", "tests/test_main.py"]
