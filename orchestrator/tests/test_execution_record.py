"""Tests for ExecutionRecord class (BMad Feature 2: Dev Agent Record).

Tests cover:
- ExecutionRecord creation and field population
- Serialization to/from dict (JSON-compatible)
- Integration with TaskModel
- QueueManager execution record updates
- Backward compatibility with legacy queue.json
"""

import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Generator

import pytest

from orchestrator.models import ExecutionRecord, TaskModel, QueueModel, TaskStatus
from orchestrator.queue_manager import QueueManager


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
def sample_execution_record() -> ExecutionRecord:
    """Create a sample execution record for testing."""
    return ExecutionRecord(
        model="HC-Flash",
        started_at=datetime(2026, 1, 17, 10, 0, 0),
        completed_at=datetime(2026, 1, 17, 10, 5, 30),
        files_touched=["src/main.py", "tests/test_main.py"],
        debug_refs=["worktree/task_001", "log/task_001.log"],
        notes="Completed successfully",
        retry_count=0,
        worktree_path="/tmp/worktree/task_001",
    )


# =============================================================================
# EXECUTION RECORD BASIC TESTS
# =============================================================================


class TestExecutionRecordBasic:
    """Test basic ExecutionRecord functionality."""

    def test_create_minimal_record(self) -> None:
        """Create execution record with minimal required fields."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        assert record.model == "HC-Flash"
        assert record.started_at is not None
        assert record.completed_at is None
        assert record.files_touched == []
        assert record.debug_refs == []
        assert record.notes == ""
        assert record.retry_count == 0
        assert record.worktree_path is None

    def test_create_full_record(self, sample_execution_record: ExecutionRecord) -> None:
        """Create execution record with all fields populated."""
        record = sample_execution_record
        assert record.model == "HC-Flash"
        assert record.started_at == datetime(2026, 1, 17, 10, 0, 0)
        assert record.completed_at == datetime(2026, 1, 17, 10, 5, 30)
        assert record.files_touched == ["src/main.py", "tests/test_main.py"]
        assert record.debug_refs == ["worktree/task_001", "log/task_001.log"]
        assert record.notes == "Completed successfully"
        assert record.retry_count == 0
        assert record.worktree_path == "/tmp/worktree/task_001"

    def test_add_file_deduplicates(self) -> None:
        """Adding same file twice only stores it once."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        record.add_file("src/main.py")
        record.add_file("src/main.py")
        assert record.files_touched == ["src/main.py"]

    def test_add_debug_ref_deduplicates(self) -> None:
        """Adding same debug ref twice only stores it once."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        record.add_debug_ref("log/task.log")
        record.add_debug_ref("log/task.log")
        assert record.debug_refs == ["log/task.log"]

    def test_mark_complete_sets_timestamp(self) -> None:
        """mark_complete sets completed_at timestamp."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        assert record.completed_at is None
        record.mark_complete()
        assert record.completed_at is not None

    def test_mark_complete_with_notes(self) -> None:
        """mark_complete appends notes."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        record.mark_complete(notes="First run complete")
        assert "First run complete" in record.notes

    def test_mark_complete_appends_notes(self) -> None:
        """mark_complete appends to existing notes."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
            notes="Started run",
        )
        record.mark_complete(notes="Completed successfully")
        assert "Started run" in record.notes
        assert "Completed successfully" in record.notes

    def test_duration_seconds(self) -> None:
        """duration_seconds calculates correctly."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
            completed_at=datetime(2026, 1, 17, 10, 5, 30),
        )
        assert record.duration_seconds == 330.0  # 5 minutes 30 seconds

    def test_duration_seconds_none_when_not_complete(self) -> None:
        """duration_seconds returns None when not complete."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        assert record.duration_seconds is None

    def test_is_complete_property(self) -> None:
        """is_complete property works correctly."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        assert record.is_complete is False
        record.mark_complete()
        assert record.is_complete is True


# =============================================================================
# SERIALIZATION TESTS
# =============================================================================


class TestExecutionRecordSerialization:
    """Test ExecutionRecord serialization to/from dict."""

    def test_to_dict_minimal(self) -> None:
        """to_dict works with minimal record."""
        started = datetime(2026, 1, 17, 10, 0, 0)
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=started,
        )
        data = record.to_dict()
        assert data["model"] == "HC-Flash"
        assert data["started_at"] == "2026-01-17T10:00:00"
        assert data["completed_at"] is None
        assert data["files_touched"] == []
        assert data["debug_refs"] == []
        assert data["notes"] == ""
        assert data["retry_count"] == 0
        assert data["worktree_path"] is None

    def test_to_dict_full(self, sample_execution_record: ExecutionRecord) -> None:
        """to_dict works with full record."""
        data = sample_execution_record.to_dict()
        assert data["model"] == "HC-Flash"
        assert data["started_at"] == "2026-01-17T10:00:00"
        assert data["completed_at"] == "2026-01-17T10:05:30"
        assert data["files_touched"] == ["src/main.py", "tests/test_main.py"]
        assert data["debug_refs"] == ["worktree/task_001", "log/task_001.log"]
        assert data["notes"] == "Completed successfully"
        assert data["retry_count"] == 0
        assert data["worktree_path"] == "/tmp/worktree/task_001"

    def test_from_dict_minimal(self) -> None:
        """from_dict works with minimal data."""
        data = {
            "model": "HC-Pro",
            "started_at": "2026-01-17T10:00:00",
        }
        record = ExecutionRecord.from_dict(data)
        assert record.model == "HC-Pro"
        assert record.started_at == datetime(2026, 1, 17, 10, 0, 0)
        assert record.completed_at is None
        assert record.files_touched == []

    def test_from_dict_full(self) -> None:
        """from_dict works with all fields."""
        data = {
            "model": "HC-Flash",
            "started_at": "2026-01-17T10:00:00",
            "completed_at": "2026-01-17T10:05:30",
            "files_touched": ["src/main.py"],
            "debug_refs": ["log/task.log"],
            "notes": "Test notes",
            "retry_count": 2,
            "worktree_path": "/tmp/worktree",
        }
        record = ExecutionRecord.from_dict(data)
        assert record.model == "HC-Flash"
        assert record.started_at == datetime(2026, 1, 17, 10, 0, 0)
        assert record.completed_at == datetime(2026, 1, 17, 10, 5, 30)
        assert record.files_touched == ["src/main.py"]
        assert record.debug_refs == ["log/task.log"]
        assert record.notes == "Test notes"
        assert record.retry_count == 2
        assert record.worktree_path == "/tmp/worktree"

    def test_roundtrip_serialization(
        self, sample_execution_record: ExecutionRecord
    ) -> None:
        """Record survives roundtrip to/from dict."""
        data = sample_execution_record.to_dict()
        restored = ExecutionRecord.from_dict(data)
        assert restored.model == sample_execution_record.model
        assert restored.started_at == sample_execution_record.started_at
        assert restored.completed_at == sample_execution_record.completed_at
        assert restored.files_touched == sample_execution_record.files_touched
        assert restored.debug_refs == sample_execution_record.debug_refs
        assert restored.notes == sample_execution_record.notes
        assert restored.retry_count == sample_execution_record.retry_count
        assert restored.worktree_path == sample_execution_record.worktree_path

    def test_json_serialization(self, sample_execution_record: ExecutionRecord) -> None:
        """Record serializes to valid JSON."""
        data = sample_execution_record.to_dict()
        json_str = json.dumps(data)
        parsed = json.loads(json_str)
        restored = ExecutionRecord.from_dict(parsed)
        assert restored.model == sample_execution_record.model

    def test_from_dict_handles_missing_started_at(self) -> None:
        """from_dict handles missing started_at gracefully."""
        data = {"model": "HC-Flash"}
        record = ExecutionRecord.from_dict(data)
        assert record.model == "HC-Flash"
        assert record.started_at is not None  # Should default to now

    def test_from_dict_handles_missing_model(self) -> None:
        """from_dict handles missing model gracefully."""
        data = {"started_at": "2026-01-17T10:00:00"}
        record = ExecutionRecord.from_dict(data)
        assert record.model == "unknown"


# =============================================================================
# TASK MODEL INTEGRATION TESTS
# =============================================================================


class TestTaskModelIntegration:
    """Test ExecutionRecord integration with TaskModel."""

    def test_task_model_with_execution_record(self) -> None:
        """TaskModel can store execution_record as dict."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
        )
        task = TaskModel(
            id="task_001",
            status=TaskStatus.IN_PROGRESS,
            priority=1,
            description="Test task",
            northstar_goal="Test goal",
            execution_record=record.to_dict(),
        )
        assert task.execution_record is not None
        assert task.execution_record["model"] == "HC-Flash"

    def test_task_model_get_execution_record(self) -> None:
        """TaskModel.get_execution_record parses dict to object."""
        task = TaskModel(
            id="task_001",
            status=TaskStatus.IN_PROGRESS,
            priority=1,
            description="Test task",
            northstar_goal="Test goal",
            execution_record={
                "model": "HC-Pro",
                "started_at": "2026-01-17T10:00:00",
                "files_touched": ["src/main.py"],
            },
        )
        record = task.get_execution_record()
        assert record is not None
        assert record.model == "HC-Pro"
        assert record.files_touched == ["src/main.py"]

    def test_task_model_get_execution_record_returns_none(self) -> None:
        """TaskModel.get_execution_record returns None when not set."""
        task = TaskModel(
            id="task_001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test task",
            northstar_goal="Test goal",
        )
        assert task.get_execution_record() is None

    def test_task_model_set_execution_record(self) -> None:
        """TaskModel.set_execution_record stores record as dict."""
        task = TaskModel(
            id="task_001",
            status=TaskStatus.IN_PROGRESS,
            priority=1,
            description="Test task",
            northstar_goal="Test goal",
        )
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
        )
        task.set_execution_record(record)
        assert task.execution_record is not None
        assert task.execution_record["model"] == "HC-Flash"

    def test_task_model_backward_compatible_without_execution_record(self) -> None:
        """TaskModel works without execution_record (backward compatible)."""
        task = TaskModel(
            id="task_001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test task",
            northstar_goal="Test goal",
        )
        assert task.execution_record is None
        # Should not raise
        assert task.get_execution_record() is None


# =============================================================================
# QUEUE MANAGER TESTS
# =============================================================================


class TestQueueManagerExecutionRecord:
    """Test QueueManager execution record operations."""

    def test_save_and_load_with_execution_record(
        self, temp_queue_file: Path
    ) -> None:
        """Queue with execution_record saves and loads correctly."""
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
            files_touched=["src/main.py"],
        )
        queue = QueueModel(
            tasks=[
                TaskModel(
                    id="task_001",
                    status=TaskStatus.COMPLETE,
                    priority=1,
                    description="Test task",
                    northstar_goal="Test goal",
                    execution_record=record.to_dict(),
                )
            ]
        )

        manager = QueueManager(str(temp_queue_file))
        manager.save(queue)
        reloaded = manager.load()

        assert len(reloaded.tasks) == 1
        task = reloaded.tasks[0]
        assert task.execution_record is not None
        restored_record = task.get_execution_record()
        assert restored_record is not None
        assert restored_record.model == "HC-Flash"
        assert restored_record.files_touched == ["src/main.py"]

    def test_update_execution_record(self, temp_queue_file: Path) -> None:
        """update_execution_record updates record in queue file."""
        # Create queue without execution record
        data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "in_progress",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))

        # Update with execution record
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
        )
        manager.update_execution_record("task_001", record)

        # Verify
        queue = manager.load()
        task = queue.tasks[0]
        assert task.execution_record is not None
        restored = task.get_execution_record()
        assert restored is not None
        assert restored.model == "HC-Flash"

    def test_update_execution_record_with_dict(self, temp_queue_file: Path) -> None:
        """update_execution_record accepts dict directly."""
        data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "in_progress",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        manager.update_execution_record(
            "task_001",
            {
                "model": "HC-Pro",
                "started_at": "2026-01-17T10:00:00",
            },
        )

        queue = manager.load()
        task = queue.tasks[0]
        assert task.execution_record["model"] == "HC-Pro"

    def test_update_execution_record_nonexistent_task(
        self, temp_queue_file: Path
    ) -> None:
        """update_execution_record raises KeyError for nonexistent task."""
        data = {"tasks": []}
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime.now(),
        )
        with pytest.raises(KeyError, match="Task not found"):
            manager.update_execution_record("nonexistent", record)

    def test_update_task_complete_with_record(self, temp_queue_file: Path) -> None:
        """update_task_complete_with_record updates status and record atomically."""
        data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "in_progress",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
        )
        record.mark_complete()
        manager.update_task_complete_with_record(
            "task_001", TaskStatus.COMPLETE, record
        )

        queue = manager.load()
        task = queue.tasks[0]
        assert task.status == TaskStatus.COMPLETE
        assert task.execution_record is not None
        assert task.get_execution_record().is_complete is True

    def test_update_task_complete_with_record_and_error(
        self, temp_queue_file: Path
    ) -> None:
        """update_task_complete_with_record handles blocked tasks."""
        data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "in_progress",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(data, f)

        manager = QueueManager(str(temp_queue_file))
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
        )
        record.mark_complete(notes="TDD failed")
        manager.update_task_complete_with_record(
            "task_001",
            TaskStatus.BLOCKED,
            record,
            error="Test failed",
            blocked_stage="tdd",
        )

        queue = manager.load()
        task = queue.tasks[0]
        assert task.status == TaskStatus.BLOCKED
        assert task.error == "Test failed"
        assert task.blocked_stage == "tdd"
        assert task.execution_record is not None


# =============================================================================
# BACKWARD COMPATIBILITY TESTS
# =============================================================================


class TestBackwardCompatibility:
    """Test backward compatibility with legacy queue.json format."""

    def test_load_legacy_queue_without_execution_record(
        self, temp_queue_file: Path
    ) -> None:
        """Loading queue without execution_record works."""
        legacy_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "open",
                    "priority": 1,
                    "description": "Legacy task",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(legacy_data, f)

        manager = QueueManager(str(temp_queue_file))
        queue = manager.load()

        assert len(queue.tasks) == 1
        task = queue.tasks[0]
        assert task.execution_record is None
        assert task.get_execution_record() is None

    def test_mixed_queue_with_and_without_execution_record(
        self, temp_queue_file: Path
    ) -> None:
        """Queue with both legacy and new-format tasks loads correctly."""
        mixed_data = {
            "tasks": [
                {
                    "id": "legacy_task",
                    "status": "complete",
                    "priority": 1,
                    "description": "Legacy task without record",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                },
                {
                    "id": "new_task",
                    "status": "complete",
                    "priority": 2,
                    "description": "New task with record",
                    "northstar_goal": "Test goal",
                    "dependencies": [],
                    "execution_record": {
                        "model": "HC-Flash",
                        "started_at": "2026-01-17T10:00:00",
                        "completed_at": "2026-01-17T10:05:00",
                        "files_touched": ["src/feature.py"],
                    },
                },
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(mixed_data, f)

        manager = QueueManager(str(temp_queue_file))
        queue = manager.load()

        assert len(queue.tasks) == 2
        assert queue.tasks[0].execution_record is None
        assert queue.tasks[1].execution_record is not None
        record = queue.tasks[1].get_execution_record()
        assert record.model == "HC-Flash"
        assert record.files_touched == ["src/feature.py"]

    def test_update_legacy_task_preserves_other_fields(
        self, temp_queue_file: Path
    ) -> None:
        """Adding execution_record to legacy task preserves other fields."""
        legacy_data = {
            "tasks": [
                {
                    "id": "other_task",
                    "status": "complete",
                    "priority": 1,
                    "description": "Dependency task",
                    "northstar_goal": "Important goal",
                    "dependencies": [],
                },
                {
                    "id": "task_001",
                    "status": "in_progress",
                    "priority": 5,
                    "description": "Legacy task",
                    "northstar_goal": "Important goal",
                    "dependencies": ["other_task"],
                    "files": ["src/main.py"],
                    "source_file": "/path/to/spec.md",
                    "source_hash": "abc123",
                    "success_definition": "All tests pass",
                }
            ]
        }
        with open(temp_queue_file, "w") as f:
            json.dump(legacy_data, f)

        manager = QueueManager(str(temp_queue_file))
        record = ExecutionRecord(
            model="HC-Flash",
            started_at=datetime(2026, 1, 17, 10, 0, 0),
        )
        manager.update_execution_record("task_001", record)

        queue = manager.load()
        task = next(t for t in queue.tasks if t.id == "task_001")

        # Verify all original fields preserved
        assert task.id == "task_001"
        assert task.status == TaskStatus.IN_PROGRESS
        assert task.priority == 5
        assert task.description == "Legacy task"
        assert task.northstar_goal == "Important goal"
        assert task.dependencies == ["other_task"]
        assert task.files == ["src/main.py"]
        assert task.source_file == "/path/to/spec.md"
        assert task.source_hash == "abc123"
        assert task.success_definition == "All tests pass"
        # And new field added
        assert task.execution_record is not None

def test_execution_record_witness_artifacts():
    """Test that witness_artifacts are correctly handled in ExecutionRecord."""
    record = ExecutionRecord(
        model="HC-Pro",
        started_at=datetime.now(),
    )
    
    # Test default value
    assert record.witness_artifacts == []
    
    # Test adding artifacts
    artifact = {"type": "pytest", "success": True, "output": "all passed"}
    record.witness_artifacts.append(artifact)
    assert len(record.witness_artifacts) == 1
    assert record.witness_artifacts[0] == artifact
    
    # Test to_dict
    data = record.to_dict()
    assert "witness_artifacts" in data
    assert data["witness_artifacts"] == [artifact]
    
    # Test from_dict
    new_record = ExecutionRecord.from_dict(data)
    assert new_record.witness_artifacts == [artifact]
    
    # Test backward compatibility (missing witness_artifacts in data)
    legacy_data = {
        "model": "HC-Flash",
        "started_at": datetime.now().isoformat(),
    }
    legacy_record = ExecutionRecord.from_dict(legacy_data)
    assert legacy_record.witness_artifacts == []
