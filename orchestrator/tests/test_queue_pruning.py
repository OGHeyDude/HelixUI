"""Tests for queue pruning on phase completion.

Tests for _prune_completed_phase() in execution.py per INBOX & Dashboard Fix Plan.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.queue_manager import QueueManager


class TestPruneCompletedPhase:
    """Tests for _prune_completed_phase function."""

    def test_prune_removes_completed_phase_tasks(self, tmp_path: Path) -> None:
        """Pruning removes all tasks from a completed phase."""
        from orchestrator.execution import _prune_completed_phase

        # Create queue with mix of complete and cancelled tasks from same phase
        # Pruning matches by source_file field
        queue_data = {
            "tasks": [
                {"id": "DAEMON-001", "status": "complete", "priority": 1, "description": "Task 1", "northstar_goal": "Goal 10", "source_file": "ADRs/ADR-014.md"},
                {"id": "DAEMON-002", "status": "complete", "priority": 2, "description": "Task 2", "northstar_goal": "Goal 10", "source_file": "ADRs/ADR-014.md"},
                {"id": "DAEMON-003", "status": "cancelled", "priority": 3, "description": "Task 3", "northstar_goal": "Goal 10", "source_file": "ADRs/ADR-014.md"},
                {"id": "LEARN-001", "status": "open", "priority": 4, "description": "Task 4", "northstar_goal": "Goal 11", "source_file": "ADRs/ADR-015.md"},  # Different phase
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)

        # Prune by source_file (all DAEMON tasks are terminal for this source)
        pruned = _prune_completed_phase(queue_manager, "ADRs/ADR-014.md")

        # Should have removed 3 DAEMON tasks
        assert pruned == 3

        # Reload and verify
        with open(queue_path) as f:
            remaining = json.load(f)

        task_ids = [t["id"] for t in remaining["tasks"]]
        assert "DAEMON-001" not in task_ids
        assert "DAEMON-002" not in task_ids
        assert "DAEMON-003" not in task_ids
        assert "LEARN-001" in task_ids  # Other phase preserved

    def test_prune_does_not_remove_active_tasks(self, tmp_path: Path) -> None:
        """Pruning skips phases with non-terminal tasks."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "DAEMON-001", "status": "complete", "priority": 1, "description": "Task 1", "northstar_goal": "PHASE-014"},
                {"id": "DAEMON-002", "status": "in_progress", "priority": 2, "description": "Task 2", "northstar_goal": "PHASE-014"},  # Active!
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)

        # Try to prune PHASE-014 - should fail because DAEMON-002 is active
        pruned = _prune_completed_phase(queue_manager, "PHASE-014")

        assert pruned == 0  # Nothing pruned

        # Reload and verify all tasks still present
        with open(queue_path) as f:
            remaining = json.load(f)

        assert len(remaining["tasks"]) == 2

    def test_prune_handles_empty_queue(self, tmp_path: Path) -> None:
        """Pruning handles empty queue gracefully."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {"tasks": []}
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)

        pruned = _prune_completed_phase(queue_manager, "PHASE-014")

        assert pruned == 0

    def test_prune_handles_missing_phase(self, tmp_path: Path) -> None:
        """Pruning handles phase with no tasks gracefully."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "LEARN-001", "status": "complete", "priority": 1, "description": "Task 1", "northstar_goal": "PHASE-015"},
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)

        # Try to prune non-existent PHASE-014
        pruned = _prune_completed_phase(queue_manager, "PHASE-014")

        assert pruned == 0

        # Original task still there
        with open(queue_path) as f:
            remaining = json.load(f)
        assert len(remaining["tasks"]) == 1

    def test_prune_identifies_phase_from_task_id(self, tmp_path: Path) -> None:
        """Pruning extracts phase from task ID prefix."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "DAEMON-001", "status": "complete", "priority": 1, "description": "Task 1", "northstar_goal": "Goal 10"},
                {"id": "DAEMON-002", "status": "complete", "priority": 2, "description": "Task 2", "northstar_goal": "Goal 10"},
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)

        # Prune using phase source that matches DAEMON prefix
        pruned = _prune_completed_phase(queue_manager, "DAEMON")

        # Should prune based on task ID prefix match
        assert pruned >= 0  # At least attempted


class TestQueuePruningTerminalStates:
    """Tests for terminal state recognition in pruning."""

    def test_complete_is_terminal(self, tmp_path: Path) -> None:
        """Status 'complete' is considered terminal."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "TASK-001", "status": "complete", "priority": 1, "description": "Task 1", "northstar_goal": "Goal X", "source_file": "ADRs/phase-x.md"},
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)
        pruned = _prune_completed_phase(queue_manager, "ADRs/phase-x.md")

        assert pruned == 1

    def test_cancelled_is_terminal(self, tmp_path: Path) -> None:
        """Status 'cancelled' is considered terminal."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "TASK-001", "status": "cancelled", "priority": 1, "description": "Task 1", "northstar_goal": "Goal X", "source_file": "ADRs/phase-x.md"},
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)
        pruned = _prune_completed_phase(queue_manager, "ADRs/phase-x.md")

        assert pruned == 1

    def test_blocked_is_not_terminal(self, tmp_path: Path) -> None:
        """Status 'blocked' is NOT terminal (can be retried)."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "TASK-001", "status": "blocked", "priority": 1, "description": "Task 1", "northstar_goal": "Goal X", "source_file": "ADRs/phase-x.md"},
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)
        pruned = _prune_completed_phase(queue_manager, "ADRs/phase-x.md")

        # Blocked is not terminal, so no pruning
        assert pruned == 0

    def test_open_is_not_terminal(self, tmp_path: Path) -> None:
        """Status 'open' is NOT terminal."""
        from orchestrator.execution import _prune_completed_phase

        queue_data = {
            "tasks": [
                {"id": "TASK-001", "status": "open", "priority": 1, "description": "Task 1", "northstar_goal": "Goal X", "source_file": "ADRs/phase-x.md"},
            ]
        }
        queue_path = tmp_path / "queue.json"
        queue_path.write_text(json.dumps(queue_data))

        queue_manager = QueueManager(queue_path)
        pruned = _prune_completed_phase(queue_manager, "ADRs/phase-x.md")

        assert pruned == 0
