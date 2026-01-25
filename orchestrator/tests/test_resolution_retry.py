"""Integration tests for escalation resolution retry flow (ADR-026).

Tests REAL resolution detection and task retry behavior.
NO MOCKS - uses actual filesystem, real JSON files, real queue operations.

Coverage:
- Resolution resets blocked tasks to open
- EscalationWriter.resolve() writes RESOLUTIONS.json
- Resolution not found cases
- Spec gardening (spec_updated tracking)
"""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.daemon.service import DaemonService
from orchestrator.daemon.resolution_watcher import Resolution
from orchestrator.hd.escalation_writer import EscalationWriter


class TestResolutionRetryFlow:
    """Integration tests for resolution retry flow (ADR-026)."""

    @pytest.fixture
    def temp_workspace(self):
        """Create temporary workspace with .claude directory structure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = Path(tmpdir)

            # Create .claude directory structure
            claude_dir = workspace / ".claude"
            claude_dir.mkdir()
            pm_dir = claude_dir / "PM"
            pm_dir.mkdir()

            # Create empty NORTHSTAR.md (required for DaemonService)
            ssot_dir = pm_dir / "SSoT"
            ssot_dir.mkdir()
            northstar = ssot_dir / "NORTHSTAR.md"
            northstar.write_text("# NORTHSTAR\n\n---\n")

            yield workspace

    @pytest.fixture
    def queue_path(self, temp_workspace):
        """Create queue.json path."""
        return temp_workspace / ".claude" / "queue.json"

    @pytest.fixture
    def escalation_path(self, temp_workspace):
        """Create ESCALATION.md path."""
        return temp_workspace / ".claude" / "PM" / "ESCALATION.md"

    @pytest.fixture
    def resolutions_path(self, temp_workspace):
        """Create RESOLUTIONS.json path."""
        return temp_workspace / ".claude" / "PM" / "RESOLUTIONS.json"

    @pytest.fixture
    def daemon_service(self, temp_workspace):
        """Create DaemonService with temp workspace."""
        northstar_path = temp_workspace / ".claude" / "PM" / "SSoT" / "NORTHSTAR.md"
        resolutions_path = temp_workspace / ".claude" / "PM" / "RESOLUTIONS.json"

        return DaemonService(
            pid_file=str(temp_workspace / ".claude" / "daemon.pid"),
            state_file=str(temp_workspace / ".claude" / "daemon-state.json"),
            northstar_path=str(northstar_path),
            resolutions_path=str(resolutions_path),
            poll_interval=1.0,
        )

    def test_resolution_resets_blocked_task(
        self, daemon_service, queue_path, resolutions_path, temp_workspace
    ):
        """Verify _handle_resolution resets blocked task to open status."""
        import os

        # Create queue.json with a blocked task
        queue_data = {
            "tasks": [
                {
                    "id": "T-001",
                    "description": "Implement feature X",
                    "status": "blocked",
                    "escalation_id": "abc123ef",
                },
                {
                    "id": "T-002",
                    "description": "Other task",
                    "status": "open",
                },
            ]
        }
        queue_path.write_text(json.dumps(queue_data, indent=2))

        # Create resolution
        resolution = Resolution(
            esc_id="abc123ef",
            task_id="T-001",
            resolution="Use approach A with validation",
            resolved_by="user",
            resolved_at="2026-01-23T10:30:00Z",
            retry_requested=True,
            spec_updated=None,
        )

        # Call _handle_resolution from temp workspace directory
        original_cwd = os.getcwd()
        try:
            os.chdir(temp_workspace)
            daemon_service._handle_resolution(resolution)
        finally:
            os.chdir(original_cwd)

        # Read queue.json back
        queue_data_after = json.loads(queue_path.read_text())
        tasks_after = queue_data_after["tasks"]

        # Verify T-001 was reset to open
        task_t001 = next(t for t in tasks_after if t["id"] == "T-001")
        assert task_t001["status"] == "open"
        assert task_t001["resolution_esc_id"] == "abc123ef"
        assert task_t001["resolution"] == "Use approach A with validation"

        # Verify T-002 was not changed
        task_t002 = next(t for t in tasks_after if t["id"] == "T-002")
        assert task_t002["status"] == "open"
        assert "resolution_esc_id" not in task_t002

    def test_resolution_with_spec_updated(
        self, daemon_service, queue_path, escalation_path, temp_workspace
    ):
        """Verify resolution tracks spec_updated field (spec gardening)."""
        import os

        # Create queue.json with blocked task
        queue_data = {
            "tasks": [
                {
                    "id": "T-100",
                    "description": "Add validation",
                    "status": "blocked",
                    "escalation_id": "xyz789ab",
                }
            ]
        }
        queue_path.write_text(json.dumps(queue_data, indent=2))

        # Create resolution with spec_updated
        resolution = Resolution(
            esc_id="xyz789ab",
            task_id="T-100",
            resolution="Validation should use regex pattern /^[A-Z]/",
            resolved_by="hd",
            resolved_at="2026-01-23T10:35:00Z",
            retry_requested=True,
            spec_updated="ADRs/ADR-003-validation.md",
        )

        # Call _handle_resolution from temp workspace directory
        original_cwd = os.getcwd()
        try:
            os.chdir(temp_workspace)
            daemon_service._handle_resolution(resolution)
        finally:
            os.chdir(original_cwd)

        # Read queue.json back
        queue_data_after = json.loads(queue_path.read_text())
        task = queue_data_after["tasks"][0]

        # Verify spec_updated was tracked
        assert task["status"] == "open"
        assert task["spec_updated"] == "ADRs/ADR-003-validation.md"
        assert task["resolution"] == "Validation should use regex pattern /^[A-Z]/"

    def test_resolution_not_found_task_id(
        self, daemon_service, queue_path, caplog, capfd
    ):
        """Verify _handle_resolution handles non-existent task gracefully."""
        # Create queue.json with different task
        queue_data = {
            "tasks": [
                {
                    "id": "T-999",
                    "description": "Unrelated task",
                    "status": "open",
                }
            ]
        }
        queue_path.write_text(json.dumps(queue_data, indent=2))

        # Create resolution for non-existent task
        resolution = Resolution(
            esc_id="notfound",
            task_id="T-NONEXISTENT",
            resolution="Some answer",
            resolved_by="user",
            resolved_at="2026-01-23T10:40:00Z",
            retry_requested=True,
            spec_updated=None,
        )

        # Call _handle_resolution - should not crash
        daemon_service._handle_resolution(resolution)

        # Verify warning was logged (check both caplog and stderr for robustness)
        captured = capfd.readouterr()
        in_caplog = any(
            "Task T-NONEXISTENT not found or not blocked" in rec.message
            for rec in caplog.records
        )
        in_stderr = "Task T-NONEXISTENT not found or not blocked" in captured.err
        assert in_caplog or in_stderr, "Warning not logged to caplog or stderr"

        # Verify queue.json was not modified
        queue_data_after = json.loads(queue_path.read_text())
        assert queue_data_after == queue_data

    def test_resolution_not_found_queue_file(
        self, daemon_service, caplog, temp_workspace, capfd
    ):
        """Verify _handle_resolution handles missing queue.json gracefully."""
        import os

        # Don't create queue.json

        # Create resolution
        resolution = Resolution(
            esc_id="noqueue",
            task_id="T-001",
            resolution="Answer",
            resolved_by="user",
            resolved_at="2026-01-23T10:45:00Z",
            retry_requested=True,
            spec_updated=None,
        )

        # Call _handle_resolution from temp workspace directory - should not crash
        original_cwd = os.getcwd()
        try:
            os.chdir(temp_workspace)
            daemon_service._handle_resolution(resolution)
        finally:
            os.chdir(original_cwd)

        # Verify warning was logged (check both caplog and stderr for robustness)
        captured = capfd.readouterr()
        in_caplog = any(
            "queue.json not found" in rec.message
            for rec in caplog.records
        )
        in_stderr = "queue.json not found" in captured.err
        assert in_caplog or in_stderr, "Warning not logged to caplog or stderr"

    def test_escalation_writer_resolve_writes_resolutions_json(
        self, escalation_path, resolutions_path
    ):
        """Verify EscalationWriter.resolve() creates RESOLUTIONS.json."""
        # Create escalation
        writer = EscalationWriter(str(escalation_path))
        esc_id = writer.escalate(
            category="DECISION",
            task_id="T-200",
            title="Choose auth method",
            what="How should we handle authentication?",
            context=["User wants secure login", "OAuth vs JWT"],
            options=[
                ("A", "OAuth 2.0 with PKCE"),
                ("B", "JWT with refresh tokens"),
            ],
            awaiting="User decision",
        )

        # Resolve the escalation
        result = writer.resolve(
            esc_id=esc_id,
            resolution="Use OAuth 2.0 with PKCE flow",
            resolved_by="user",
            spec_updated=None,
        )

        assert result is True

        # Verify RESOLUTIONS.json was created
        assert resolutions_path.exists()
        resolutions_data = json.loads(resolutions_path.read_text())

        # Verify resolution record structure
        assert esc_id in resolutions_data
        resolution_record = resolutions_data[esc_id]
        assert resolution_record["esc_id"] == esc_id
        assert resolution_record["task_id"] == "T-200"
        assert resolution_record["resolution"] == "Use OAuth 2.0 with PKCE flow"
        assert resolution_record["resolved_by"] == "user"
        assert "resolved_at" in resolution_record
        assert resolution_record["retry_requested"] is True

    def test_escalation_writer_resolve_with_spec_updated(
        self, escalation_path, resolutions_path, temp_workspace
    ):
        """Verify resolve() tracks spec_updated and validates path exists."""
        # Create spec file
        ssot_dir = temp_workspace / ".claude" / "PM" / "SSoT"
        adrs_dir = ssot_dir / "ADRs"
        adrs_dir.mkdir(parents=True, exist_ok=True)
        spec_file = adrs_dir / "ADR-005-auth.md"
        spec_file.write_text("# ADR-005: Authentication\n")

        # Create escalation
        writer = EscalationWriter(str(escalation_path))
        esc_id = writer.escalate(
            category="DECISION",
            task_id="T-300",
            title="Auth decision",
            what="Choose auth approach",
            context=["Need spec update"],
        )

        # Resolve with spec_updated (using absolute path)
        result = writer.resolve(
            esc_id=esc_id,
            resolution="OAuth with spec updated",
            resolved_by="hd",
            spec_updated=str(spec_file),
        )

        assert result is True

        # Verify spec_updated is in RESOLUTIONS.json
        resolutions_data = json.loads(resolutions_path.read_text())
        resolution_record = resolutions_data[esc_id]
        assert resolution_record["spec_updated"] == str(spec_file)

    def test_escalation_writer_resolve_spec_updated_validation(
        self, escalation_path
    ):
        """Verify resolve() raises error if spec_updated path doesn't exist."""
        # Create escalation
        writer = EscalationWriter(str(escalation_path))
        esc_id = writer.escalate(
            category="DECISION",
            task_id="T-400",
            title="Decision",
            what="What",
            context=["Context"],
        )

        # Try to resolve with non-existent spec_updated path
        with pytest.raises(ValueError, match="spec_updated path does not exist"):
            writer.resolve(
                esc_id=esc_id,
                resolution="Answer",
                resolved_by="hd",
                spec_updated="ADRs/ADR-NONEXISTENT.md",
            )

    def test_escalation_writer_resolve_not_found(self, escalation_path):
        """Verify resolve() returns False for non-existent escalation."""
        writer = EscalationWriter(str(escalation_path))

        # Try to resolve non-existent escalation
        result = writer.resolve(
            esc_id="notfound",
            resolution="Answer",
            resolved_by="user",
        )

        assert result is False

    def test_resolution_task_not_blocked(
        self, daemon_service, queue_path, caplog, capfd
    ):
        """Verify _handle_resolution only resets tasks with status 'blocked'."""
        # Create queue.json with task in 'open' status (not blocked)
        queue_data = {
            "tasks": [
                {
                    "id": "T-500",
                    "description": "Task already open",
                    "status": "open",
                    "escalation_id": "notblocked",
                }
            ]
        }
        queue_path.write_text(json.dumps(queue_data, indent=2))

        # Create resolution
        resolution = Resolution(
            esc_id="notblocked",
            task_id="T-500",
            resolution="Answer",
            resolved_by="user",
            resolved_at="2026-01-23T11:00:00Z",
            retry_requested=True,
            spec_updated=None,
        )

        # Call _handle_resolution
        daemon_service._handle_resolution(resolution)

        # Verify warning was logged (check both caplog and stderr for robustness)
        captured = capfd.readouterr()
        in_caplog = any(
            "Task T-500 not found or not blocked" in rec.message
            for rec in caplog.records
        )
        in_stderr = "Task T-500 not found or not blocked" in captured.err
        assert in_caplog or in_stderr, "Warning not logged to caplog or stderr"

        # Verify task status did not change
        queue_data_after = json.loads(queue_path.read_text())
        task = queue_data_after["tasks"][0]
        assert task["status"] == "open"
        assert "resolution_esc_id" not in task

    def test_resolution_atomic_write_preserves_other_tasks(
        self, daemon_service, queue_path, temp_workspace
    ):
        """Verify resolution write preserves other tasks in queue.json."""
        import os

        # Create queue.json with multiple tasks
        queue_data = {
            "tasks": [
                {
                    "id": "T-600",
                    "description": "Blocked task",
                    "status": "blocked",
                    "escalation_id": "atomic123",
                },
                {
                    "id": "T-601",
                    "description": "Open task",
                    "status": "open",
                },
                {
                    "id": "T-602",
                    "description": "Complete task",
                    "status": "complete",
                },
            ]
        }
        queue_path.write_text(json.dumps(queue_data, indent=2))

        # Create resolution for T-600
        resolution = Resolution(
            esc_id="atomic123",
            task_id="T-600",
            resolution="Resolved",
            resolved_by="user",
            resolved_at="2026-01-23T11:05:00Z",
            retry_requested=True,
            spec_updated=None,
        )

        # Call _handle_resolution from temp workspace directory
        original_cwd = os.getcwd()
        try:
            os.chdir(temp_workspace)
            daemon_service._handle_resolution(resolution)
        finally:
            os.chdir(original_cwd)

        # Read queue.json back
        queue_data_after = json.loads(queue_path.read_text())
        tasks_after = queue_data_after["tasks"]

        # Verify T-600 was reset
        task_t600 = next(t for t in tasks_after if t["id"] == "T-600")
        assert task_t600["status"] == "open"

        # Verify other tasks were preserved
        task_t601 = next(t for t in tasks_after if t["id"] == "T-601")
        assert task_t601["status"] == "open"
        task_t602 = next(t for t in tasks_after if t["id"] == "T-602")
        assert task_t602["status"] == "complete"

        # Verify all tasks still present
        assert len(tasks_after) == 3

    def test_multiple_resolutions_in_resolutions_json(
        self, escalation_path, resolutions_path
    ):
        """Verify multiple resolutions can accumulate in RESOLUTIONS.json."""
        writer = EscalationWriter(str(escalation_path))

        # Create and resolve first escalation
        esc_id_1 = writer.escalate(
            category="DECISION",
            task_id="T-700",
            title="Decision 1",
            what="What 1",
            context=["Context 1"],
        )
        writer.resolve(esc_id=esc_id_1, resolution="Answer 1", resolved_by="user")

        # Create and resolve second escalation
        esc_id_2 = writer.escalate(
            category="SECRET",
            task_id="T-701",
            title="Need API key",
            what="What 2",
            context=["Context 2"],
        )
        writer.resolve(esc_id=esc_id_2, resolution="sk-12345", resolved_by="user")

        # Verify both resolutions are in RESOLUTIONS.json
        resolutions_data = json.loads(resolutions_path.read_text())
        assert esc_id_1 in resolutions_data
        assert esc_id_2 in resolutions_data
        assert resolutions_data[esc_id_1]["task_id"] == "T-700"
        assert resolutions_data[esc_id_2]["task_id"] == "T-701"
        assert resolutions_data[esc_id_1]["resolution"] == "Answer 1"
        assert resolutions_data[esc_id_2]["resolution"] == "sk-12345"
