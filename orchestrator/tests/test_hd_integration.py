"""Tests for HD Interface integration with execution pipeline.

These tests verify the HD Interface layer:
- check_for_changes(): Drift detection at startup
- on_task_complete(): Checkbox update and INBOX logging
- InboxWriter: Message logging
- Integration with execution_loop

Run with: pytest orchestrator/tests/test_hd_integration.py -v
"""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.hd import (
    check_for_changes,
    on_task_complete,
    InboxWriter,
    compute_hash,
    atomic_checkbox_update,
)


class TestInboxWriter:
    """Tests for InboxWriter class."""

    def test_inbox_writer_creates_file(self, tmp_path: Path) -> None:
        """InboxWriter creates INBOX.md on first write."""
        inbox_path = tmp_path / "INBOX.md"
        assert not inbox_path.exists()

        writer = InboxWriter(str(inbox_path))
        writer.log("COMPLETE", "Task done", "Details here")

        assert inbox_path.exists()
        content = inbox_path.read_text()
        assert "COMPLETE" in content
        assert "Task done" in content

    def test_inbox_writer_appends_messages(self, tmp_path: Path) -> None:
        """InboxWriter appends messages without overwriting."""
        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))

        writer.log("COMPLETE", "First task", "First details")
        writer.log("ERROR", "Second task", "Second details")

        content = inbox_path.read_text()
        assert "First task" in content
        assert "Second task" in content
        assert "COMPLETE" in content
        assert "ERROR" in content

    def test_inbox_writer_formats_correctly(self, tmp_path: Path) -> None:
        """InboxWriter formats messages with category headers."""
        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))

        writer.log("CHANGED", "ADR content changed", "Needs review")

        content = inbox_path.read_text()
        assert "[CHANGED]" in content
        assert "ADR content changed" in content


class TestCheckForChanges:
    """Tests for drift detection at startup."""

    def test_detects_changed_source_file(self, tmp_path: Path) -> None:
        """check_for_changes detects when source file hash changed."""
        # Create source file
        source_file = tmp_path / "ADR-001.md"
        source_file.write_text("# Original content")
        original_hash = compute_hash(str(source_file))

        # Modify the file
        source_file.write_text("# Changed content")

        # Create task with old hash
        tasks = [{
            "id": "TASK-001",
            "source_file": str(source_file),
            "source_hash": original_hash,
            "status": "open",
        }]

        inbox_writer = MagicMock()
        affected = check_for_changes(tasks, str(tmp_path / "NORTHSTAR.md"), inbox_writer)

        assert "TASK-001" in affected

    def test_ignores_unchanged_files(self, tmp_path: Path) -> None:
        """check_for_changes ignores files that haven't changed."""
        # Create source file
        source_file = tmp_path / "ADR-001.md"
        source_file.write_text("# Stable content")
        current_hash = compute_hash(str(source_file))

        tasks = [{
            "id": "TASK-001",
            "source_file": str(source_file),
            "source_hash": current_hash,
            "status": "open",
        }]

        inbox_writer = MagicMock()
        affected = check_for_changes(tasks, str(tmp_path / "NORTHSTAR.md"), inbox_writer)

        assert affected == []

    def test_skips_completed_tasks(self, tmp_path: Path) -> None:
        """check_for_changes skips tasks that are already complete."""
        source_file = tmp_path / "ADR-001.md"
        source_file.write_text("# Content")
        old_hash = "invalid_hash_different"

        tasks = [{
            "id": "TASK-001",
            "source_file": str(source_file),
            "source_hash": old_hash,
            "status": "complete",
        }]

        inbox_writer = MagicMock()
        affected = check_for_changes(tasks, str(tmp_path / "NORTHSTAR.md"), inbox_writer)

        assert affected == []

    def test_skips_tasks_without_source_file(self, tmp_path: Path) -> None:
        """check_for_changes skips tasks without source_file."""
        tasks = [{
            "id": "TASK-001",
            "source_file": None,
            "source_hash": None,
            "status": "open",
        }]

        inbox_writer = MagicMock()
        affected = check_for_changes(tasks, str(tmp_path / "NORTHSTAR.md"), inbox_writer)

        assert affected == []


class TestOnTaskComplete:
    """Tests for task completion handling."""

    def test_skips_adr_sourced_tasks(self, tmp_path: Path) -> None:
        """on_task_complete skips checkbox update for ADR-sourced tasks (multi-task phases)."""
        # Create NORTHSTAR with unchecked item
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Phase → [ADR-001](ADRs/ADR-001.md)
""")

        # Create the referenced file
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()
        (adr_dir / "ADR-001.md").write_text("# ADR")

        task = {
            "id": "TASK-001",
            "source_file": "ADRs/ADR-001.md",
        }

        inbox_writer = MagicMock()
        result = on_task_complete(task, str(northstar), inbox_writer)

        # Returns True (not a failure) but checkbox should NOT be updated
        assert result is True
        content = northstar.read_text()
        assert "[ ]" in content  # Checkbox remains unchecked for ADR-sourced tasks
        assert "[x]" not in content

    def test_updates_checkbox_for_userstory(self, tmp_path: Path) -> None:
        """on_task_complete updates NORTHSTAR checkbox for UserStory-sourced tasks."""
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Feature → [US-001](UserStories/US-001.md)
""")

        # Create the referenced file
        us_dir = tmp_path / "UserStories"
        us_dir.mkdir()
        (us_dir / "US-001.md").write_text("# User Story")

        task = {
            "id": "TASK-001",
            "source_file": "UserStories/US-001.md",
        }

        inbox_writer = MagicMock()
        result = on_task_complete(task, str(northstar), inbox_writer)

        assert result is True
        content = northstar.read_text()
        assert "[x]" in content  # Checkbox IS updated for UserStories

    def test_logs_completion_to_inbox(self, tmp_path: Path) -> None:
        """on_task_complete logs to INBOX.md."""
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Feature → [ADR-001](ADRs/ADR-001.md)
""")

        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()
        (adr_dir / "ADR-001.md").write_text("# ADR")

        task = {
            "id": "TASK-001",
            "source_file": "ADRs/ADR-001.md",
        }

        inbox_writer = MagicMock()
        on_task_complete(task, str(northstar), inbox_writer)

        inbox_writer.log.assert_called()
        call_args = inbox_writer.log.call_args
        assert call_args[0][0] == "COMPLETE"

    def test_returns_false_without_source_file(self, tmp_path: Path) -> None:
        """on_task_complete returns False if no source_file."""
        task = {
            "id": "TASK-001",
            "source_file": None,
        }

        result = on_task_complete(task, str(tmp_path / "NORTHSTAR.md"), None)
        assert result is False


class TestExecutionLoopHDIntegration:
    """Tests for HD integration in execution_loop."""

    def test_execution_loop_initializes_inbox_writer(self, tmp_path: Path) -> None:
        """execution_loop initializes InboxWriter with inbox_path."""
        from orchestrator.execution import execution_loop
        from orchestrator.queue_manager import QueueManager

        # Create minimal queue
        queue_file = tmp_path / "queue.json"
        queue_file.write_text('{"tasks": []}')

        config = {
            "inbox_path": str(tmp_path / "INBOX.md"),
            "northstar_path": str(tmp_path / "NORTHSTAR.md"),
        }

        # Run loop (will exit immediately with empty queue)
        results = execution_loop(str(queue_file), config)

        assert results == []

    def test_execution_loop_calls_check_for_changes(self, tmp_path: Path) -> None:
        """execution_loop calls check_for_changes at startup."""
        from orchestrator.execution import execution_loop

        # Create queue with task
        queue_file = tmp_path / "queue.json"
        queue_file.write_text('{"tasks": []}')

        # Create NORTHSTAR
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("# NORTHSTAR\n## Goals\n- Goal 1")

        config = {
            "inbox_path": str(tmp_path / "INBOX.md"),
            "northstar_path": str(northstar),
        }

        with patch('orchestrator.execution.check_for_changes') as mock_check:
            mock_check.return_value = []
            results = execution_loop(str(queue_file), config)

        mock_check.assert_called_once()


class TestCascadeDependencyReset:
    """Tests for cascade dependency reset behavior (POL-TEST-001)."""

    def test_multi_level_cascade_reset(self, tmp_path: Path) -> None:
        """When A changes, B→C chain gets reset to pending_parent."""
        from orchestrator.hd import reset_task_with_cascade

        # Create chain: A → B → C (C depends on B, B depends on A)
        tasks = [
            {"id": "A", "status": "open", "dependencies": []},
            {"id": "B", "status": "open", "dependencies": ["A"]},
            {"id": "C", "status": "open", "dependencies": ["B"]},
        ]

        inbox_writer = MagicMock()
        affected = reset_task_with_cascade("A", tasks, inbox_writer)

        # A should be pending_replan, B and C should be pending_parent
        assert "A" in affected
        assert "B" in affected
        assert "C" in affected

        task_map = {t["id"]: t for t in tasks}
        assert task_map["A"]["status"] == "pending_replan"
        assert task_map["B"]["status"] == "pending_parent"
        assert task_map["C"]["status"] == "pending_parent"

    def test_cascade_does_not_affect_unrelated_tasks(self, tmp_path: Path) -> None:
        """Cascade reset does not affect tasks without dependency chain."""
        from orchestrator.hd import reset_task_with_cascade

        tasks = [
            {"id": "A", "status": "open", "dependencies": []},
            {"id": "B", "status": "open", "dependencies": ["A"]},
            {"id": "C", "status": "open", "dependencies": []},  # Independent
        ]

        inbox_writer = MagicMock()
        affected = reset_task_with_cascade("A", tasks, inbox_writer)

        assert "A" in affected
        assert "B" in affected
        assert "C" not in affected

        task_map = {t["id"]: t for t in tasks}
        assert task_map["C"]["status"] == "open"


class TestPendingReplanSelectorSkip:
    """Tests for task selector skipping pending_replan tasks (POL-TEST-003)."""

    def test_selector_skips_pending_replan(self, tmp_path: Path) -> None:
        """Task selector skips tasks with status pending_replan."""
        from orchestrator.task_selector import TaskSelector
        from orchestrator.models import QueueModel

        queue = QueueModel(tasks=[
            {"id": "T1", "status": "pending_replan", "priority": 1,
             "description": "Needs replan", "northstar_goal": "Goal"},
            {"id": "T2", "status": "open", "priority": 2,
             "description": "Ready", "northstar_goal": "Goal"},
        ])

        selector = TaskSelector()
        next_task = selector.get_next_task(queue)

        assert next_task is not None
        assert next_task.id == "T2"

    def test_selector_skips_pending_parent(self, tmp_path: Path) -> None:
        """Task selector skips tasks with status pending_parent."""
        from orchestrator.task_selector import TaskSelector
        from orchestrator.models import QueueModel

        queue = QueueModel(tasks=[
            {"id": "T1", "status": "pending_parent", "priority": 1,
             "description": "Waiting", "northstar_goal": "Goal"},
            {"id": "T2", "status": "open", "priority": 2,
             "description": "Ready", "northstar_goal": "Goal"},
        ])

        selector = TaskSelector()
        next_task = selector.get_next_task(queue)

        assert next_task is not None
        assert next_task.id == "T2"

    def test_selector_returns_none_when_all_pending(self, tmp_path: Path) -> None:
        """Task selector returns None when all tasks are pending_replan."""
        from orchestrator.task_selector import TaskSelector
        from orchestrator.models import QueueModel

        queue = QueueModel(tasks=[
            {"id": "T1", "status": "pending_replan", "priority": 1,
             "description": "Needs replan", "northstar_goal": "Goal"},
            {"id": "T2", "status": "pending_parent", "priority": 2,
             "description": "Waiting", "northstar_goal": "Goal"},
        ])

        selector = TaskSelector()
        next_task = selector.get_next_task(queue)

        assert next_task is None


class TestFullLifecycleIntegration:
    """Full lifecycle integration tests (POL-TEST-002)."""

    def test_adr_to_inbox_to_checkbox_flow(self, tmp_path: Path) -> None:
        """Complete flow: ADR creation → task completion → INBOX → phase complete → checkbox."""
        from orchestrator.hd import on_phase_complete

        # Step 1: Create ADR
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()
        adr_file = adr_dir / "ADR-001.md"
        adr_file.write_text("""# ADR-001: Test Feature

## Context
Test context.

## Decision
Test decision.

## Consequences
- Good: Works
- Bad: None
""")

        # Step 2: Create NORTHSTAR with activated item
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("""# NORTHSTAR

## Goals
- Build test feature

## Activated Work
- [ ] Test Feature → [ADR-001](ADRs/ADR-001.md)
""")

        # Step 3: Create INBOX
        inbox_path = tmp_path / "INBOX.md"
        inbox_writer = InboxWriter(str(inbox_path))

        # Step 4: Simulate task completion (for ADR-sourced task)
        task = {
            "id": "TASK-001",
            "source_file": "ADRs/ADR-001.md",
        }

        result = on_task_complete(task, str(northstar), inbox_writer)

        # Step 5: Verify ADR-sourced tasks don't update checkbox immediately
        assert result is True
        northstar_content = northstar.read_text()
        assert "[ ]" in northstar_content  # Checkbox NOT checked yet
        assert "[x]" not in northstar_content

        # INBOX should have completion message (but noting phase still pending)
        inbox_content = inbox_path.read_text()
        assert "COMPLETE" in inbox_content

        # Step 6: Simulate phase completion (all tasks in phase done)
        phase_result = on_phase_complete("ADRs/ADR-001.md", str(northstar), inbox_writer)

        # Step 7: Verify checkbox is checked after phase completion
        assert phase_result is True
        northstar_content = northstar.read_text()
        assert "[x]" in northstar_content  # NOW checkbox is checked
        assert "[ ]" not in northstar_content

    def test_drift_detection_to_replan_flow(self, tmp_path: Path) -> None:
        """ADR change triggers drift detection → pending_replan status."""
        # Step 1: Create ADR and compute hash
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()
        adr_file = adr_dir / "ADR-001.md"
        adr_file.write_text("# Original ADR content")
        original_hash = compute_hash(str(adr_file))

        # Step 2: Create task with stored hash
        tasks = [{
            "id": "TASK-001",
            "source_file": str(adr_file),
            "source_hash": original_hash,
            "status": "open",
            "dependencies": [],
        }]

        # Step 3: Modify ADR (simulate drift)
        adr_file.write_text("# Modified ADR content - new requirements")

        # Step 4: Run drift detection
        inbox_writer = MagicMock()
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("# NORTHSTAR")

        affected = check_for_changes(tasks, str(northstar), inbox_writer)

        # Step 5: Verify task marked for replan
        assert "TASK-001" in affected
        assert tasks[0]["status"] == "pending_replan"

        # Step 6: Verify INBOX was notified with REPLAN category
        inbox_writer.log.assert_called()
        call_args = inbox_writer.log.call_args[0]
        assert call_args[0] == "REPLAN"


class TestInboxWriterMsgId:
    """Tests for msg-id generation and archive_message functionality."""

    def test_inbox_writer_generates_msg_id(self, tmp_path: Path) -> None:
        """InboxWriter generates unique msg-id for each message."""
        import re

        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))

        writer.log("COMPLETE", "Task done")

        content = inbox_path.read_text()
        # Verify msg-id format: <!-- msg-id: XXXXXXXX -->
        match = re.search(r'<!-- msg-id: ([a-f0-9]{8})', content)
        assert match is not None, f"No msg-id found in content: {content}"
        assert len(match.group(1)) == 8

    def test_inbox_writer_unique_msg_ids(self, tmp_path: Path) -> None:
        """Each message gets a unique msg-id."""
        import re

        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))

        writer.log("COMPLETE", "First task")
        writer.log("ERROR", "Second task")
        writer.log("INFO", "Third task")

        content = inbox_path.read_text()
        msg_ids = re.findall(r'<!-- msg-id: ([a-f0-9]{8})', content)
        assert len(msg_ids) == 3
        assert len(set(msg_ids)) == 3  # All unique

    def test_archive_message_moves_to_archive(self, tmp_path: Path) -> None:
        """archive_message moves message from INBOX to INBOX_ARCHIVE."""
        import re

        inbox_path = tmp_path / "INBOX.md"
        archive_path = tmp_path / "INBOX_ARCHIVE.md"
        writer = InboxWriter(str(inbox_path))

        # Write a message
        writer.log("ERROR", "Task blocked at deps")
        content = inbox_path.read_text()

        # Extract msg-id
        match = re.search(r'<!-- msg-id: ([a-f0-9]{8})', content)
        assert match is not None
        msg_id = match.group(1)

        # Archive the message
        result = writer.archive_message(msg_id)
        assert result is True

        # Verify message moved
        inbox_content = inbox_path.read_text()
        assert msg_id not in inbox_content

        archive_content = archive_path.read_text()
        assert msg_id in archive_content
        assert "Task blocked at deps" in archive_content

    def test_archive_message_not_found(self, tmp_path: Path) -> None:
        """archive_message returns False for non-existent msg-id."""
        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))
        writer.log("COMPLETE", "Some message")

        result = writer.archive_message("nonexist")
        assert result is False

    def test_archive_message_empty_inbox(self, tmp_path: Path) -> None:
        """archive_message handles empty/missing INBOX gracefully."""
        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))

        # Don't write anything, try to archive
        result = writer.archive_message("12345678")
        assert result is False


class TestInboxWriterReplanCategory:
    """Tests for REPLAN category support."""

    def test_inbox_writer_accepts_replan(self, tmp_path: Path) -> None:
        """InboxWriter accepts REPLAN as valid category."""
        inbox_path = tmp_path / "INBOX.md"
        writer = InboxWriter(str(inbox_path))

        # Should not raise
        writer.log("REPLAN", "Task needs replan due to source change")

        content = inbox_path.read_text()
        assert "[REPLAN]" in content
        assert "Task needs replan" in content
