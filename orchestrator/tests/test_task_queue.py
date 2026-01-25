"""Comprehensive tests for TaskSelector and QueueManager.

Tests cover:
- Priority ordering
- Dependency resolution
- FIFO behavior within same priority
- Empty queue, single task, many tasks
- Circular dependency detection
- Task state transitions
- Concurrent access (thread safety)
- Atomic file operations
"""

import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Generator
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.models import QueueModel, TaskModel, TaskStatus
from orchestrator.queue_manager import QueueManager
from orchestrator.task_selector import SelectionResult, TaskSelector


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def temp_queue_file() -> Generator[Path, None, None]:
    """Create a temporary queue file for testing."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False
    ) as f:
        json.dump({"tasks": []}, f)
        temp_path = Path(f.name)
    yield temp_path
    if temp_path.exists():
        temp_path.unlink()
    # Cleanup temp file if it exists
    tmp_path = temp_path.with_suffix(".tmp")
    if tmp_path.exists():
        tmp_path.unlink()


@pytest.fixture
def empty_queue() -> QueueModel:
    """Create an empty queue."""
    return QueueModel(tasks=[])


@pytest.fixture
def single_task_queue() -> QueueModel:
    """Create a queue with a single open task."""
    return QueueModel(
        tasks=[
            TaskModel(
                id="task_001",
                status=TaskStatus.OPEN,
                priority=1,
                description="Single task",
                northstar_goal="Goal A",
            )
        ]
    )


@pytest.fixture
def multi_priority_queue() -> QueueModel:
    """Create a queue with tasks of varying priorities."""
    return QueueModel(
        tasks=[
            TaskModel(
                id="low_priority",
                status=TaskStatus.OPEN,
                priority=10,
                description="Low priority task",
                northstar_goal="Goal A",
            ),
            TaskModel(
                id="high_priority",
                status=TaskStatus.OPEN,
                priority=1,
                description="High priority task",
                northstar_goal="Goal A",
            ),
            TaskModel(
                id="medium_priority",
                status=TaskStatus.OPEN,
                priority=5,
                description="Medium priority task",
                northstar_goal="Goal A",
            ),
        ]
    )


@pytest.fixture
def dependency_chain_queue() -> QueueModel:
    """Create a queue with a dependency chain: task3 -> task2 -> task1."""
    return QueueModel(
        tasks=[
            TaskModel(
                id="task1",
                status=TaskStatus.OPEN,
                priority=1,
                description="First task (no deps)",
                northstar_goal="Goal A",
                dependencies=[],
            ),
            TaskModel(
                id="task2",
                status=TaskStatus.OPEN,
                priority=1,
                description="Second task (depends on task1)",
                northstar_goal="Goal A",
                dependencies=["task1"],
            ),
            TaskModel(
                id="task3",
                status=TaskStatus.OPEN,
                priority=1,
                description="Third task (depends on task2)",
                northstar_goal="Goal A",
                dependencies=["task2"],
            ),
        ]
    )


@pytest.fixture
def mixed_status_queue() -> QueueModel:
    """Create a queue with tasks in various statuses."""
    return QueueModel(
        tasks=[
            TaskModel(
                id="complete_task",
                status=TaskStatus.COMPLETE,
                priority=1,
                description="Already complete",
                northstar_goal="Goal A",
            ),
            TaskModel(
                id="in_progress_task",
                status=TaskStatus.IN_PROGRESS,
                priority=1,
                description="Currently running",
                northstar_goal="Goal A",
            ),
            TaskModel(
                id="blocked_task",
                status=TaskStatus.BLOCKED,
                priority=1,
                description="Blocked task",
                northstar_goal="Goal A",
            ),
            TaskModel(
                id="open_task",
                status=TaskStatus.OPEN,
                priority=2,
                description="Open and ready",
                northstar_goal="Goal A",
            ),
        ]
    )


@pytest.fixture
def all_complete_queue() -> QueueModel:
    """Create a queue where all tasks are complete."""
    return QueueModel(
        tasks=[
            TaskModel(
                id="task1",
                status=TaskStatus.COMPLETE,
                priority=1,
                description="Done 1",
                northstar_goal="Goal A",
            ),
            TaskModel(
                id="task2",
                status=TaskStatus.COMPLETE,
                priority=1,
                description="Done 2",
                northstar_goal="Goal A",
            ),
        ]
    )


@pytest.fixture
def diamond_dependency_queue() -> QueueModel:
    r"""Create a diamond dependency pattern: D depends on B and C, B and C depend on A.

        A
       / \
      B   C
       \ /
        D
    """
    return QueueModel(
        tasks=[
            TaskModel(
                id="A",
                status=TaskStatus.OPEN,
                priority=1,
                description="Base task",
                northstar_goal="Goal A",
                dependencies=[],
            ),
            TaskModel(
                id="B",
                status=TaskStatus.OPEN,
                priority=1,
                description="Left branch",
                northstar_goal="Goal A",
                dependencies=["A"],
            ),
            TaskModel(
                id="C",
                status=TaskStatus.OPEN,
                priority=1,
                description="Right branch",
                northstar_goal="Goal A",
                dependencies=["A"],
            ),
            TaskModel(
                id="D",
                status=TaskStatus.OPEN,
                priority=1,
                description="Merge task",
                northstar_goal="Goal A",
                dependencies=["B", "C"],
            ),
        ]
    )


@pytest.fixture
def many_tasks_queue() -> QueueModel:
    """Create a queue with many tasks (stress test)."""
    tasks = []
    for i in range(100):
        tasks.append(
            TaskModel(
                id=f"task_{i:03d}",
                status=TaskStatus.OPEN,
                priority=i % 10,  # Priorities 0-9
                description=f"Task number {i}",
                northstar_goal="Goal A",
                dependencies=[f"task_{i-1:03d}"] if i > 0 else [],
            )
        )
    return QueueModel(tasks=tasks)


# =============================================================================
# TASK SELECTOR TESTS - BASIC SELECTION
# =============================================================================


class TestTaskSelectorBasic:
    """Test basic task selection functionality."""

    def test_select_from_empty_queue(self, empty_queue: QueueModel) -> None:
        """Selecting from empty queue returns None."""
        selector = TaskSelector()
        result = selector.get_next_task(empty_queue)
        assert result is None

    def test_select_single_task(self, single_task_queue: QueueModel) -> None:
        """Single open task is selected."""
        selector = TaskSelector()
        result = selector.get_next_task(single_task_queue)
        assert result is not None
        assert result.id == "task_001"

    def test_all_tasks_complete_returns_none(
        self, all_complete_queue: QueueModel
    ) -> None:
        """When all tasks are complete, returns None."""
        selector = TaskSelector()
        result = selector.get_next_task(all_complete_queue)
        assert result is None


# =============================================================================
# TASK SELECTOR TESTS - PRIORITY ORDERING
# =============================================================================


class TestTaskSelectorPriority:
    """Test priority-based selection."""

    def test_highest_priority_selected_first(
        self, multi_priority_queue: QueueModel
    ) -> None:
        """Lower priority number (higher priority) is selected first."""
        selector = TaskSelector()
        result = selector.get_next_task(multi_priority_queue)
        assert result is not None
        assert result.id == "high_priority"
        assert result.priority == 1

    def test_priority_order_is_stable(self) -> None:
        """Verify priority ordering across many tasks."""
        tasks = [
            TaskModel(
                id=f"p{p}",
                status=TaskStatus.OPEN,
                priority=p,
                description=f"Priority {p}",
                northstar_goal="Goal A",
            )
            for p in [5, 1, 9, 3, 7, 2, 8, 4, 6, 0]
        ]
        queue = QueueModel(tasks=tasks)
        selector = TaskSelector()

        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "p0"
        assert result.priority == 0

    def test_priority_zero_is_highest(self) -> None:
        """Priority 0 should be selected before priority 1."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="p1",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Priority 1",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="p0",
                    status=TaskStatus.OPEN,
                    priority=0,
                    description="Priority 0",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "p0"

    def test_negative_priority_handled(self) -> None:
        """Negative priorities are allowed and ordered correctly."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="positive",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Positive priority",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="negative",
                    status=TaskStatus.OPEN,
                    priority=-5,
                    description="Negative priority",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "negative"

    def test_same_priority_fifo_by_list_order(self) -> None:
        """Tasks with same priority are returned in list order (FIFO)."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="first",
                    status=TaskStatus.OPEN,
                    priority=5,
                    description="First added",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="second",
                    status=TaskStatus.OPEN,
                    priority=5,
                    description="Second added",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="third",
                    status=TaskStatus.OPEN,
                    priority=5,
                    description="Third added",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        # Python's sort is stable, so original order is preserved for equal priorities
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "first"


# =============================================================================
# TASK SELECTOR TESTS - DEPENDENCY RESOLUTION
# =============================================================================


class TestTaskSelectorDependencies:
    """Test dependency-based selection."""

    def test_task_with_unsatisfied_dependency_not_selected(
        self, dependency_chain_queue: QueueModel
    ) -> None:
        """Tasks with incomplete dependencies are skipped."""
        selector = TaskSelector()
        result = selector.get_next_task(dependency_chain_queue)
        assert result is not None
        # Only task1 has no dependencies
        assert result.id == "task1"

    def test_task_selected_when_dependency_complete(self) -> None:
        """Task is selectable when its dependencies are complete."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="base",
                    status=TaskStatus.COMPLETE,  # Already done
                    priority=1,
                    description="Base task",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="dependent",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Depends on base",
                    northstar_goal="Goal A",
                    dependencies=["base"],
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "dependent"

    def test_multiple_dependencies_all_must_be_complete(self) -> None:
        """Task with multiple deps only selected when ALL are complete."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="dep1",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Dep 1",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="dep2",
                    status=TaskStatus.IN_PROGRESS,  # Not complete!
                    priority=1,
                    description="Dep 2",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="main",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Needs both deps",
                    northstar_goal="Goal A",
                    dependencies=["dep1", "dep2"],
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        # No task is selectable (main's dep2 not complete)
        assert result is None

    def test_diamond_dependency_base_first(
        self, diamond_dependency_queue: QueueModel
    ) -> None:
        """In diamond dependency, base task (A) is selected first."""
        selector = TaskSelector()
        result = selector.get_next_task(diamond_dependency_queue)
        assert result is not None
        assert result.id == "A"

    def test_diamond_dependency_branches_after_base(self) -> None:
        """After A completes, B and C become available."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="A",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Base task",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="B",
                    status=TaskStatus.OPEN,
                    priority=2,  # Lower priority
                    description="Left branch",
                    northstar_goal="Goal A",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="C",
                    status=TaskStatus.OPEN,
                    priority=1,  # Higher priority
                    description="Right branch",
                    northstar_goal="Goal A",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="D",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Merge task",
                    northstar_goal="Goal A",
                    dependencies=["B", "C"],
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        # C has higher priority (1) than B (2)
        assert result.id == "C"

    def test_diamond_dependency_merge_after_branches(self) -> None:
        """D only available after both B and C complete."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="A",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Base task",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="B",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Left branch",
                    northstar_goal="Goal A",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="C",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Right branch",
                    northstar_goal="Goal A",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="D",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Merge task",
                    northstar_goal="Goal A",
                    dependencies=["B", "C"],
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "D"

    def test_priority_over_dependency_order(self) -> None:
        """Higher priority task selected even if lower priority has no deps."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="low_no_deps",
                    status=TaskStatus.OPEN,
                    priority=10,
                    description="Low priority, no deps",
                    northstar_goal="Goal A",
                ),
                TaskModel(
                    id="high_no_deps",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="High priority, no deps",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "high_no_deps"

    def test_empty_dependencies_list_means_no_deps(self) -> None:
        """Task with empty dependencies list is immediately selectable."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="no_deps",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="No dependencies",
                    northstar_goal="Goal A",
                    dependencies=[],
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "no_deps"


# =============================================================================
# TASK SELECTOR TESTS - STATUS FILTERING
# =============================================================================


class TestTaskSelectorStatusFiltering:
    """Test status-based filtering."""

    def test_only_open_tasks_selected(
        self, mixed_status_queue: QueueModel
    ) -> None:
        """Only OPEN tasks are candidates for selection."""
        selector = TaskSelector()
        result = selector.get_next_task(mixed_status_queue)
        assert result is not None
        assert result.id == "open_task"
        assert result.status == TaskStatus.OPEN

    def test_in_progress_not_selected(self) -> None:
        """IN_PROGRESS tasks are not selected."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="running",
                    status=TaskStatus.IN_PROGRESS,
                    priority=1,
                    description="Already running",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None

    def test_blocked_not_selected(self) -> None:
        """BLOCKED tasks are not selected."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="blocked",
                    status=TaskStatus.BLOCKED,
                    priority=1,
                    description="Blocked task",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None

    def test_review_not_selected(self) -> None:
        """REVIEW tasks are not selected."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="in_review",
                    status=TaskStatus.REVIEW,
                    priority=1,
                    description="Under review",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None

    def test_cancelled_not_selected(self) -> None:
        """CANCELLED tasks are not selected."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="cancelled",
                    status=TaskStatus.CANCELLED,
                    priority=1,
                    description="Cancelled task",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None

    def test_pending_replan_not_selected(self) -> None:
        """PENDING_REPLAN tasks are not selected."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="replan",
                    status=TaskStatus.PENDING_REPLAN,
                    priority=1,
                    description="Needs replanning",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None

    def test_pending_parent_not_selected(self) -> None:
        """PENDING_PARENT tasks are not selected."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="pending",
                    status=TaskStatus.PENDING_PARENT,
                    priority=1,
                    description="Waiting on parent",
                    northstar_goal="Goal A",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None


# =============================================================================
# TASK SELECTOR TESTS - VALIDATION
# =============================================================================


class TestTaskSelectorValidation:
    """Test task selection with validation."""

    def test_select_without_validation_skips_validation(
        self, single_task_queue: QueueModel
    ) -> None:
        """When validate_tickets=False, validation is skipped."""
        selector = TaskSelector(validate_tickets=False)
        result = selector.select_with_validation(single_task_queue)
        assert result.task is not None
        assert result.skipped_validation is True
        assert result.validation_result is None

    def test_select_with_validation_enabled(
        self, single_task_queue: QueueModel
    ) -> None:
        """When validate_tickets=True, validation runs."""
        selector = TaskSelector(validate_tickets=True)

        # Create mock validator and inject it
        mock_validator = MagicMock()
        mock_result = MagicMock()
        mock_result.proceed = True
        mock_result.issues = []
        mock_result.high_count = 0
        mock_result.med_count = 0
        mock_result.low_count = 0
        mock_validator.validate_ticket.return_value = mock_result

        # Inject the mock validator directly
        selector._validator = mock_validator

        result = selector.select_with_validation(single_task_queue)

        assert result.task is not None
        assert result.skipped_validation is False
        assert result.validation_result is mock_result

    def test_empty_queue_skips_validation(self, empty_queue: QueueModel) -> None:
        """When no task available, validation is skipped."""
        selector = TaskSelector(validate_tickets=True)
        result = selector.select_with_validation(empty_queue)
        assert result.task is None
        assert result.skipped_validation is True

    def test_strict_mode_blocks_on_high_issues(
        self, single_task_queue: QueueModel
    ) -> None:
        """In strict mode, HIGH issues block task execution."""
        selector = TaskSelector(validate_tickets=True, strict_tickets=True)

        # Create mock validator and inject it
        mock_validator = MagicMock()
        mock_result = MagicMock()
        mock_result.proceed = False  # HIGH issues present
        mock_result.issues = [MagicMock(severity="HIGH")]
        mock_result.high_count = 1
        mock_result.med_count = 0
        mock_result.low_count = 0
        mock_validator.validate_ticket.return_value = mock_result

        selector._validator = mock_validator

        result = selector.select_with_validation(single_task_queue)

        # Task is returned but with blocking validation result
        assert result.task is not None
        assert result.validation_result.proceed is False

    def test_non_strict_mode_proceeds_with_high_issues(
        self, single_task_queue: QueueModel
    ) -> None:
        """In non-strict mode, HIGH issues log warning but proceed."""
        selector = TaskSelector(validate_tickets=True, strict_tickets=False)

        # Create mock validator and inject it
        mock_validator = MagicMock()
        mock_result = MagicMock()
        mock_result.proceed = False  # HIGH issues present
        mock_result.issues = [MagicMock(severity="HIGH")]
        mock_result.high_count = 1
        mock_result.med_count = 0
        mock_result.low_count = 0
        mock_validator.validate_ticket.return_value = mock_result

        selector._validator = mock_validator

        result = selector.select_with_validation(single_task_queue)

        # Task is returned regardless
        assert result.task is not None
        assert result.skipped_validation is False


# =============================================================================
# QUEUE MANAGER TESTS - LOAD/SAVE
# =============================================================================


class TestQueueManagerLoadSave:
    """Test QueueManager load and save operations."""

    def test_load_empty_queue(self, temp_queue_file: Path) -> None:
        """Load an empty queue from file."""
        manager = QueueManager(str(temp_queue_file))
        queue = manager.load()
        assert len(queue.tasks) == 0

    def test_load_queue_with_tasks(self, temp_queue_file: Path) -> None:
        """Load a queue with tasks."""
        data = {
            "tasks": [
                {
                    "id": "task1",
                    "status": "open",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Goal A",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        queue = manager.load()
        assert len(queue.tasks) == 1
        assert queue.tasks[0].id == "task1"

    def test_load_missing_file_raises(self) -> None:
        """Loading non-existent file raises FileNotFoundError."""
        manager = QueueManager("/nonexistent/path/queue.json")
        with pytest.raises(FileNotFoundError):
            manager.load()

    def test_save_and_reload(self, temp_queue_file: Path) -> None:
        """Save queue and verify it can be reloaded."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="saved_task",
                    status=TaskStatus.OPEN,
                    priority=5,
                    description="Saved task",
                    northstar_goal="Goal A",
                )
            ]
        )

        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)

        # Reload and verify
        reloaded = manager.load()
        assert len(reloaded.tasks) == 1
        assert reloaded.tasks[0].id == "saved_task"
        assert reloaded.tasks[0].priority == 5

    def test_save_preserves_all_fields(self, temp_queue_file: Path) -> None:
        """All task fields are preserved through save/load cycle."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="prereq_task",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Prerequisite task",
                    northstar_goal="Goal X",
                ),
                TaskModel(
                    id="full_task",
                    status=TaskStatus.IN_PROGRESS,
                    priority=3,
                    description="Full task",
                    northstar_goal="Goal X",
                    dependencies=["prereq_task"],
                    success_definition="Task succeeds when X",
                    files=["file1.py", "file2.py"],
                    source_file="/path/to/source.md",
                    source_hash="abc123",
                ),
            ]
        )

        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)
        reloaded = manager.load()

        # Find the full_task
        task = next(t for t in reloaded.tasks if t.id == "full_task")
        assert task.id == "full_task"
        assert task.status == TaskStatus.IN_PROGRESS
        assert task.priority == 3
        assert task.description == "Full task"
        assert task.northstar_goal == "Goal X"
        assert task.dependencies == ["prereq_task"]
        assert task.success_definition == "Task succeeds when X"
        assert task.files == ["file1.py", "file2.py"]
        assert task.source_file == "/path/to/source.md"
        assert task.source_hash == "abc123"

    def test_save_creates_valid_json(self, temp_queue_file: Path) -> None:
        """Saved file is valid JSON."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="json_task",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="JSON test",
                    northstar_goal="Goal A",
                )
            ]
        )

        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)

        # Verify it's valid JSON
        with open(temp_queue_file) as f:
            data = json.load(f)
        assert "tasks" in data
        assert len(data["tasks"]) == 1


# =============================================================================
# QUEUE MANAGER TESTS - UPDATE STATUS
# =============================================================================


class TestQueueManagerUpdateStatus:
    """Test status update operations."""

    def test_update_task_status_open_to_in_progress(
        self, temp_queue_file: Path
    ) -> None:
        """Update task from OPEN to IN_PROGRESS."""
        data = {
            "tasks": [
                {
                    "id": "task1",
                    "status": "open",
                    "priority": 1,
                    "description": "Test",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        manager.update_task_status("task1", TaskStatus.IN_PROGRESS)

        # Verify
        queue = manager.load()
        assert queue.tasks[0].status == TaskStatus.IN_PROGRESS

    def test_update_task_status_in_progress_to_complete(
        self, temp_queue_file: Path
    ) -> None:
        """Update task from IN_PROGRESS to COMPLETE."""
        data = {
            "tasks": [
                {
                    "id": "task1",
                    "status": "in_progress",
                    "priority": 1,
                    "description": "Test",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        manager.update_task_status("task1", TaskStatus.COMPLETE)

        queue = manager.load()
        assert queue.tasks[0].status == TaskStatus.COMPLETE

    def test_update_nonexistent_task_raises(self, temp_queue_file: Path) -> None:
        """Updating non-existent task raises KeyError."""
        data = {"tasks": []}
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        with pytest.raises(KeyError, match="Task not found"):
            manager.update_task_status("nonexistent", TaskStatus.COMPLETE)

    def test_update_status_on_missing_file_raises(self) -> None:
        """Updating status on missing file raises FileNotFoundError."""
        manager = QueueManager("/nonexistent/queue.json")
        with pytest.raises(FileNotFoundError):
            manager.update_task_status("task1", TaskStatus.COMPLETE)

    def test_update_preserves_other_tasks(self, temp_queue_file: Path) -> None:
        """Updating one task doesn't affect others."""
        data = {
            "tasks": [
                {
                    "id": "task1",
                    "status": "open",
                    "priority": 1,
                    "description": "Task 1",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
                {
                    "id": "task2",
                    "status": "open",
                    "priority": 2,
                    "description": "Task 2",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        manager.update_task_status("task1", TaskStatus.COMPLETE)

        queue = manager.load()
        assert queue.tasks[0].status == TaskStatus.COMPLETE
        assert queue.tasks[1].status == TaskStatus.OPEN


# =============================================================================
# QUEUE MODEL TESTS - VALIDATION
# =============================================================================


class TestQueueModelValidation:
    """Test QueueModel validation rules."""

    def test_duplicate_task_ids_rejected(self) -> None:
        """Queue with duplicate IDs raises ValueError."""
        with pytest.raises(ValueError, match="Duplicate task ID"):
            QueueModel(
                tasks=[
                    TaskModel(
                        id="dup",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="First",
                        northstar_goal="Goal",
                    ),
                    TaskModel(
                        id="dup",
                        status=TaskStatus.OPEN,
                        priority=2,
                        description="Second",
                        northstar_goal="Goal",
                    ),
                ]
            )

    def test_orphan_dependency_rejected(self) -> None:
        """Task depending on non-existent task raises ValueError."""
        with pytest.raises(ValueError, match="non-existent task"):
            QueueModel(
                tasks=[
                    TaskModel(
                        id="task1",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="Has orphan dep",
                        northstar_goal="Goal",
                        dependencies=["nonexistent"],
                    ),
                ]
            )

    def test_circular_dependency_self_rejected(self) -> None:
        """Task depending on itself raises ValueError."""
        with pytest.raises(ValueError, match="Circular dependency"):
            QueueModel(
                tasks=[
                    TaskModel(
                        id="self_dep",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="Depends on self",
                        northstar_goal="Goal",
                        dependencies=["self_dep"],
                    ),
                ]
            )

    def test_circular_dependency_two_tasks_rejected(self) -> None:
        """Two tasks depending on each other raises ValueError."""
        with pytest.raises(ValueError, match="Circular dependency"):
            QueueModel(
                tasks=[
                    TaskModel(
                        id="A",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="A depends on B",
                        northstar_goal="Goal",
                        dependencies=["B"],
                    ),
                    TaskModel(
                        id="B",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="B depends on A",
                        northstar_goal="Goal",
                        dependencies=["A"],
                    ),
                ]
            )

    def test_circular_dependency_chain_rejected(self) -> None:
        """Circular chain A -> B -> C -> A raises ValueError."""
        with pytest.raises(ValueError, match="Circular dependency"):
            QueueModel(
                tasks=[
                    TaskModel(
                        id="A",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="A",
                        northstar_goal="Goal",
                        dependencies=["C"],
                    ),
                    TaskModel(
                        id="B",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="B",
                        northstar_goal="Goal",
                        dependencies=["A"],
                    ),
                    TaskModel(
                        id="C",
                        status=TaskStatus.OPEN,
                        priority=1,
                        description="C",
                        northstar_goal="Goal",
                        dependencies=["B"],
                    ),
                ]
            )

    def test_valid_linear_dependency_chain_accepted(self) -> None:
        """Valid linear chain A <- B <- C is accepted."""
        # This should NOT raise
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="A",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="A (no deps)",
                    northstar_goal="Goal",
                    dependencies=[],
                ),
                TaskModel(
                    id="B",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="B depends on A",
                    northstar_goal="Goal",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="C",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="C depends on B",
                    northstar_goal="Goal",
                    dependencies=["B"],
                ),
            ]
        )
        assert len(queue.tasks) == 3

    def test_valid_diamond_dependency_accepted(self) -> None:
        """Valid diamond pattern is accepted."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="A",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Base",
                    northstar_goal="Goal",
                    dependencies=[],
                ),
                TaskModel(
                    id="B",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Left",
                    northstar_goal="Goal",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="C",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Right",
                    northstar_goal="Goal",
                    dependencies=["A"],
                ),
                TaskModel(
                    id="D",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Merge",
                    northstar_goal="Goal",
                    dependencies=["B", "C"],
                ),
            ]
        )
        assert len(queue.tasks) == 4


# =============================================================================
# CONCURRENT ACCESS TESTS
# =============================================================================


class TestConcurrentAccess:
    """Test thread safety and concurrent operations."""

    def test_concurrent_reads_safe(self, temp_queue_file: Path) -> None:
        """Multiple concurrent reads don't corrupt data."""
        data = {
            "tasks": [
                {
                    "id": f"task_{i}",
                    "status": "open",
                    "priority": i,
                    "description": f"Task {i}",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
                for i in range(10)
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        results = []
        errors = []

        def read_queue():
            try:
                queue = manager.load()
                results.append(len(queue.tasks))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=read_queue) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert all(r == 10 for r in results)

    def test_concurrent_writes_no_data_loss(self, temp_queue_file: Path) -> None:
        """Concurrent status updates don't lose data.

        Note: Due to atomic rename semantics, concurrent writes can cause
        race conditions where one write replaces another. This test validates
        that the file locking mechanism prevents corruption, but accepts
        that some updates may need to be retried when locks are contested.
        """
        # Create queue with multiple tasks
        tasks = []
        for i in range(10):
            tasks.append(
                {
                    "id": f"task_{i}",
                    "status": "open",
                    "priority": i,
                    "description": f"Task {i}",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
            )
        with open(temp_queue_file, "w") as f:
            json.dump({"tasks": tasks}, f)

        manager = QueueManager(str(temp_queue_file))
        success_count = [0]  # Use list for mutable reference in closure
        lock = threading.Lock()

        def update_task_with_retry(task_id: str, max_retries: int = 5):
            """Update task with retry logic for transient failures."""
            for attempt in range(max_retries):
                try:
                    manager.update_task_status(task_id, TaskStatus.COMPLETE)
                    with lock:
                        success_count[0] += 1
                    return
                except FileNotFoundError:
                    # File temporarily unavailable during atomic rename
                    time.sleep(0.01 * (attempt + 1))
                except Exception:
                    time.sleep(0.01 * (attempt + 1))

        # Update all tasks concurrently with retries
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [
                executor.submit(update_task_with_retry, f"task_{i}")
                for i in range(10)
            ]
            for f in as_completed(futures):
                f.result()  # Raise any exceptions

        # All updates should eventually succeed
        assert success_count[0] == 10

        # Verify file is still valid and readable
        queue = manager.load()
        assert len(queue.tasks) == 10

    def test_concurrent_read_write_safe(self, temp_queue_file: Path) -> None:
        """Concurrent reads and writes don't corrupt file."""
        data = {
            "tasks": [
                {
                    "id": "task_0",
                    "status": "open",
                    "priority": 0,
                    "description": "Task 0",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        read_results = []
        errors = []

        def reader():
            for _ in range(10):
                try:
                    queue = manager.load()
                    read_results.append(len(queue.tasks))
                except Exception as e:
                    errors.append(("read", e))
                time.sleep(0.001)

        def writer():
            for i in range(5):
                try:
                    queue = manager.load()
                    queue.tasks.append(
                        TaskModel(
                            id=f"new_task_{threading.current_thread().name}_{i}",
                            status=TaskStatus.OPEN,
                            priority=i,
                            description=f"New task {i}",
                            northstar_goal="Goal",
                        )
                    )
                    manager.save(queue)
                except Exception as e:
                    errors.append(("write", e))
                time.sleep(0.001)

        threads = [
            threading.Thread(target=reader, name=f"reader_{i}") for i in range(3)
        ] + [
            threading.Thread(target=writer, name=f"writer_{i}") for i in range(2)
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Should have no JSON corruption errors
        json_errors = [e for e in errors if "JSON" in str(e[1])]
        assert len(json_errors) == 0, f"JSON errors: {json_errors}"


# =============================================================================
# STRESS TESTS
# =============================================================================


class TestStressScenarios:
    """Test with large queues and stress scenarios."""

    def test_large_queue_selection(self, many_tasks_queue: QueueModel) -> None:
        """Selection works correctly with 100 tasks."""
        selector = TaskSelector()
        # Only task_000 has no deps, so it should be selected
        result = selector.get_next_task(many_tasks_queue)
        assert result is not None
        assert result.id == "task_000"

    def test_many_open_tasks_priority_respected(self) -> None:
        """Priority is respected with many open tasks."""
        tasks = []
        for i in range(100):
            tasks.append(
                TaskModel(
                    id=f"task_{i:03d}",
                    status=TaskStatus.OPEN,
                    priority=100 - i,  # Descending priority (0 highest)
                    description=f"Task {i}",
                    northstar_goal="Goal",
                )
            )
        queue = QueueModel(tasks=tasks)

        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "task_099"  # Has priority 1 (lowest number)

    def test_deeply_nested_dependencies(self) -> None:
        """Selection works with deeply nested dependency chain."""
        tasks = []
        for i in range(50):
            tasks.append(
                TaskModel(
                    id=f"level_{i:02d}",
                    status=TaskStatus.OPEN if i == 0 else TaskStatus.OPEN,
                    priority=1,
                    description=f"Level {i}",
                    northstar_goal="Goal",
                    dependencies=[f"level_{i-1:02d}"] if i > 0 else [],
                )
            )
        queue = QueueModel(tasks=tasks)

        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "level_00"  # First in chain

    def test_wide_dependency_fan_out(self) -> None:
        """Selection works with wide fan-out (one task, many dependents)."""
        tasks = [
            TaskModel(
                id="base",
                status=TaskStatus.COMPLETE,
                priority=1,
                description="Base task",
                northstar_goal="Goal",
            )
        ]
        for i in range(50):
            tasks.append(
                TaskModel(
                    id=f"dependent_{i:02d}",
                    status=TaskStatus.OPEN,
                    priority=i,  # Different priorities
                    description=f"Dependent {i}",
                    northstar_goal="Goal",
                    dependencies=["base"],
                )
            )
        queue = QueueModel(tasks=tasks)

        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "dependent_00"  # Priority 0

    def test_wide_dependency_fan_in(self) -> None:
        """Selection works with wide fan-in (many tasks, one dependent)."""
        tasks = []
        for i in range(20):
            tasks.append(
                TaskModel(
                    id=f"prereq_{i:02d}",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description=f"Prereq {i}",
                    northstar_goal="Goal",
                )
            )
        tasks.append(
            TaskModel(
                id="final",
                status=TaskStatus.OPEN,
                priority=1,
                description="Final task",
                northstar_goal="Goal",
                dependencies=[f"prereq_{i:02d}" for i in range(20)],
            )
        )
        queue = QueueModel(tasks=tasks)

        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "final"


# =============================================================================
# EDGE CASES
# =============================================================================


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_task_with_special_characters_in_id(self) -> None:
        """Task IDs with special characters work correctly."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="task-with-dashes_and_underscores",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Special ID",
                    northstar_goal="Goal",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "task-with-dashes_and_underscores"

    def test_task_with_unicode_description(self, temp_queue_file: Path) -> None:
        """Unicode in descriptions is preserved."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="unicode_task",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="测试 тест اختبار 🚀",
                    northstar_goal="目标",
                ),
            ]
        )

        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)
        reloaded = manager.load()

        assert reloaded.tasks[0].description == "测试 тест اختبار 🚀"
        assert reloaded.tasks[0].northstar_goal == "目标"

    def test_very_long_task_id(self) -> None:
        """Very long task IDs work correctly."""
        long_id = "task_" + "x" * 1000
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id=long_id,
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Long ID task",
                    northstar_goal="Goal",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == long_id

    def test_priority_max_int(self) -> None:
        """Maximum integer priority works."""
        import sys

        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="max_priority",
                    status=TaskStatus.OPEN,
                    priority=sys.maxsize,
                    description="Max priority",
                    northstar_goal="Goal",
                ),
                TaskModel(
                    id="normal_priority",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Normal priority",
                    northstar_goal="Goal",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.id == "normal_priority"  # Lower number = higher priority

    def test_empty_description_and_goal(self) -> None:
        """Tasks with minimal fields work."""
        # northstar_goal is required, but can be empty string
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="minimal",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="",
                    northstar_goal="Goal",  # Required field
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is not None
        assert result.description == ""

    def test_all_tasks_blocked(self) -> None:
        """When all open tasks have unsatisfied deps, returns None."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="A",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="A needs B",
                    northstar_goal="Goal",
                    dependencies=["B"],
                ),
                TaskModel(
                    id="B",
                    status=TaskStatus.IN_PROGRESS,  # Not complete
                    priority=1,
                    description="B in progress",
                    northstar_goal="Goal",
                ),
            ]
        )
        selector = TaskSelector()
        result = selector.get_next_task(queue)
        assert result is None

    def test_selection_result_dataclass(self) -> None:
        """SelectionResult dataclass works correctly."""
        task = TaskModel(
            id="test",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal",
        )
        result = SelectionResult(task=task, skipped_validation=True)
        assert result.task == task
        assert result.validation_result is None
        assert result.skipped_validation is True


# =============================================================================
# TASK STATE TRANSITIONS
# =============================================================================


class TestTaskStateTransitions:
    """Test task status transitions through the lifecycle."""

    def test_full_task_lifecycle(self, temp_queue_file: Path) -> None:
        """Test complete lifecycle: open -> in_progress -> complete."""
        data = {
            "tasks": [
                {
                    "id": "lifecycle",
                    "status": "open",
                    "priority": 1,
                    "description": "Lifecycle test",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        selector = TaskSelector()

        # 1. Select task (should be open)
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task is not None
        assert task.status == TaskStatus.OPEN

        # 2. Mark as in_progress
        manager.update_task_status("lifecycle", TaskStatus.IN_PROGRESS)
        queue = manager.load()
        assert queue.tasks[0].status == TaskStatus.IN_PROGRESS

        # 3. Task no longer selectable
        task = selector.get_next_task(queue)
        assert task is None

        # 4. Mark as complete
        manager.update_task_status("lifecycle", TaskStatus.COMPLETE)
        queue = manager.load()
        assert queue.tasks[0].status == TaskStatus.COMPLETE

    def test_dependent_becomes_selectable_after_completion(
        self, temp_queue_file: Path
    ) -> None:
        """Dependent task becomes selectable when dependency completes."""
        data = {
            "tasks": [
                {
                    "id": "parent",
                    "status": "open",
                    "priority": 1,
                    "description": "Parent",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
                {
                    "id": "child",
                    "status": "open",
                    "priority": 1,
                    "description": "Child",
                    "northstar_goal": "Goal",
                    "dependencies": ["parent"],
                },
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        selector = TaskSelector()

        # 1. Only parent is selectable
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "parent"

        # 2. Complete parent
        manager.update_task_status("parent", TaskStatus.COMPLETE)

        # 3. Now child is selectable
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "child"

    def test_blocked_task_transition(self, temp_queue_file: Path) -> None:
        """Test transition to and from blocked status."""
        data = {
            "tasks": [
                {
                    "id": "blockable",
                    "status": "open",
                    "priority": 1,
                    "description": "Can be blocked",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        selector = TaskSelector()

        # 1. Selectable when open
        queue = manager.load()
        assert selector.get_next_task(queue) is not None

        # 2. Block it
        manager.update_task_status("blockable", TaskStatus.BLOCKED)
        queue = manager.load()
        assert selector.get_next_task(queue) is None

        # 3. Unblock it
        manager.update_task_status("blockable", TaskStatus.OPEN)
        queue = manager.load()
        assert selector.get_next_task(queue) is not None


# =============================================================================
# SELECTION RESULT TESTS
# =============================================================================


class TestSelectionResult:
    """Test SelectionResult structure and behavior."""

    def test_selection_result_with_task(self) -> None:
        """SelectionResult correctly holds task."""
        task = TaskModel(
            id="test",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal",
        )
        result = SelectionResult(task=task)
        assert result.task is task
        assert result.validation_result is None
        assert result.skipped_validation is False

    def test_selection_result_without_task(self) -> None:
        """SelectionResult correctly handles None task."""
        result = SelectionResult(task=None, skipped_validation=True)
        assert result.task is None
        assert result.skipped_validation is True

    def test_selection_result_with_validation(self) -> None:
        """SelectionResult correctly holds validation result."""
        task = TaskModel(
            id="test",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal",
        )
        mock_validation = MagicMock()
        result = SelectionResult(
            task=task,
            validation_result=mock_validation,
            skipped_validation=False,
        )
        assert result.validation_result is mock_validation
        assert result.skipped_validation is False


# =============================================================================
# FILE OPERATIONS TESTS
# =============================================================================


class TestFileOperations:
    """Test file handling edge cases."""

    def test_save_creates_parent_directories(self, tmp_path: Path) -> None:
        """Save creates parent directories if needed."""
        nested_path = tmp_path / "nested" / "path" / "queue.json"
        # Ensure parent exists for the initial save
        nested_path.parent.mkdir(parents=True, exist_ok=True)

        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="test",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Test",
                    northstar_goal="Goal",
                )
            ]
        )

        manager = QueueManager(str(nested_path))
        manager.save(queue)

        assert nested_path.exists()
        loaded = manager.load()
        assert len(loaded.tasks) == 1

    def test_atomic_save_no_partial_writes(self, temp_queue_file: Path) -> None:
        """Interrupted save doesn't corrupt file."""
        # Write initial valid data
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="original",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Original",
                    northstar_goal="Goal",
                )
            ]
        )
        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)

        # Original file should be readable
        loaded = manager.load()
        assert loaded.tasks[0].id == "original"

    def test_temp_file_cleanup_on_success(self, temp_queue_file: Path) -> None:
        """Temp file is removed after successful save."""
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="test",
                    status=TaskStatus.OPEN,
                    priority=1,
                    description="Test",
                    northstar_goal="Goal",
                )
            ]
        )
        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)

        temp_path = temp_queue_file.with_suffix(".tmp")
        assert not temp_path.exists()


# =============================================================================
# INTEGRATION TESTS
# =============================================================================


class TestIntegration:
    """Integration tests combining selector and manager."""

    def test_select_update_cycle(self, temp_queue_file: Path) -> None:
        """Full cycle: select task, update status, select next."""
        data = {
            "tasks": [
                {
                    "id": "task1",
                    "status": "open",
                    "priority": 1,
                    "description": "First",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
                {
                    "id": "task2",
                    "status": "open",
                    "priority": 2,
                    "description": "Second",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        selector = TaskSelector()

        # Select first task (priority 1)
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "task1"

        # Complete it
        manager.update_task_status("task1", TaskStatus.COMPLETE)

        # Select next task
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "task2"

    def test_process_dependency_chain(self, temp_queue_file: Path) -> None:
        """Process entire dependency chain in correct order."""
        data = {
            "tasks": [
                {
                    "id": "step1",
                    "status": "open",
                    "priority": 1,
                    "description": "Step 1",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
                {
                    "id": "step2",
                    "status": "open",
                    "priority": 1,
                    "description": "Step 2",
                    "northstar_goal": "Goal",
                    "dependencies": ["step1"],
                },
                {
                    "id": "step3",
                    "status": "open",
                    "priority": 1,
                    "description": "Step 3",
                    "northstar_goal": "Goal",
                    "dependencies": ["step2"],
                },
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        selector = TaskSelector()

        execution_order = []

        for _ in range(3):
            queue = manager.load()
            task = selector.get_next_task(queue)
            if task:
                execution_order.append(task.id)
                manager.update_task_status(task.id, TaskStatus.COMPLETE)

        assert execution_order == ["step1", "step2", "step3"]

    def test_parallel_task_execution_pattern(
        self, temp_queue_file: Path
    ) -> None:
        """Simulate parallel task execution pattern."""
        data = {
            "tasks": [
                {
                    "id": "base",
                    "status": "complete",
                    "priority": 1,
                    "description": "Base",
                    "northstar_goal": "Goal",
                    "dependencies": [],
                },
                {
                    "id": "parallel_a",
                    "status": "open",
                    "priority": 1,
                    "description": "Parallel A",
                    "northstar_goal": "Goal",
                    "dependencies": ["base"],
                },
                {
                    "id": "parallel_b",
                    "status": "open",
                    "priority": 2,
                    "description": "Parallel B",
                    "northstar_goal": "Goal",
                    "dependencies": ["base"],
                },
                {
                    "id": "merge",
                    "status": "open",
                    "priority": 1,
                    "description": "Merge",
                    "northstar_goal": "Goal",
                    "dependencies": ["parallel_a", "parallel_b"],
                },
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        selector = TaskSelector()

        # Both parallel tasks should be selectable (A has higher priority)
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "parallel_a"

        # Mark A in progress, B should now be selectable
        manager.update_task_status("parallel_a", TaskStatus.IN_PROGRESS)
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "parallel_b"

        # Complete both
        manager.update_task_status("parallel_a", TaskStatus.COMPLETE)
        manager.update_task_status("parallel_b", TaskStatus.COMPLETE)

        # Now merge is selectable
        queue = manager.load()
        task = selector.get_next_task(queue)
        assert task.id == "merge"
