"""Tests for QueueManager multi-project support (BF-001).

Tests cover:
- Instance-based QueueManager with project_root attribute
- QueueManagerRegistry for managing multiple instances
- Thread safety of the registry
- Isolation between project instances
- Backward compatibility with existing usage patterns
"""

import json
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Generator

import pytest

from orchestrator.queue_manager import QueueManager, QueueManagerRegistry
from orchestrator.models import QueueModel, TaskModel, TaskStatus


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def temp_project() -> Generator[Path, None, None]:
    """Create a temporary project directory with queue file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        queue_file = claude_dir / "queue.json"
        queue_file.write_text(json.dumps({"tasks": []}))
        yield project_root


@pytest.fixture
def temp_projects() -> Generator[list[Path], None, None]:
    """Create multiple temporary project directories."""
    projects = []
    tmpdirs = []
    for i in range(3):
        tmpdir = tempfile.mkdtemp()
        tmpdirs.append(tmpdir)
        project_root = Path(tmpdir)
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        queue_file = claude_dir / "queue.json"
        queue_file.write_text(json.dumps({
            "tasks": [{
                "id": f"task_{i}",
                "status": "open",
                "priority": 1,
                "description": f"Task from project {i}",
                "northstar_goal": "Test goal",
            }]
        }))
        projects.append(project_root)
    yield projects
    # Cleanup
    import shutil
    for tmpdir in tmpdirs:
        shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.fixture(autouse=True)
def clear_registry():
    """Clear the registry before and after each test."""
    QueueManagerRegistry.clear()
    yield
    QueueManagerRegistry.clear()


# =============================================================================
# QUEUE MANAGER INSTANCE-BASED TESTS
# =============================================================================


class TestQueueManagerInstanceBased:
    """Test that QueueManager is properly instance-based."""

    def test_queue_manager_is_instance_based(self, temp_project: Path) -> None:
        """Each QueueManager instance has its own state."""
        queue_file1 = temp_project / ".claude" / "queue.json"
        queue_file2 = temp_project / ".claude" / "queue2.json"
        queue_file2.write_text(json.dumps({"tasks": []}))

        manager1 = QueueManager(str(queue_file1))
        manager2 = QueueManager(str(queue_file2))

        # Instances should have different queue paths
        assert manager1.queue_path != manager2.queue_path
        assert str(manager1.queue_path).endswith("queue.json")
        assert str(manager2.queue_path).endswith("queue2.json")

    def test_multiple_instances_isolated(self, temp_projects: list[Path]) -> None:
        """Multiple QueueManager instances for different projects are isolated."""
        managers = []
        for project in temp_projects:
            queue_file = project / ".claude" / "queue.json"
            manager = QueueManager(str(queue_file), project_root=str(project))
            managers.append(manager)

        # Each manager should have its own project root
        assert len(set(str(m.project_root) for m in managers)) == len(managers)

        # Loading from one manager shouldn't affect others
        queue1 = managers[0].load()
        queue2 = managers[1].load()

        assert queue1.tasks[0].id != queue2.tasks[0].id

    def test_project_root_attribute(self, temp_project: Path) -> None:
        """QueueManager has project_root attribute for context."""
        queue_file = temp_project / ".claude" / "queue.json"

        # Explicit project root
        manager = QueueManager(
            str(queue_file),
            project_root=str(temp_project),
        )
        assert manager.project_root == temp_project.resolve()

    def test_project_root_default_derivation(self, temp_project: Path) -> None:
        """QueueManager derives project_root from queue_path when not provided."""
        queue_file = temp_project / ".claude" / "queue.json"

        manager = QueueManager(str(queue_file))
        # Should derive from queue file's parent directory
        assert manager.project_root == queue_file.parent.resolve()

    def test_backward_compatibility(self, temp_project: Path) -> None:
        """Existing code patterns still work without changes."""
        queue_file = temp_project / ".claude" / "queue.json"
        queue_file.write_text(json.dumps({
            "tasks": [{
                "id": "task_001",
                "status": "open",
                "priority": 1,
                "description": "Test task",
                "northstar_goal": "Test goal",
            }]
        }))

        # Original usage pattern (single string arg)
        manager = QueueManager(str(queue_file))

        # All existing methods should still work
        queue = manager.load()
        assert len(queue.tasks) == 1

        manager.update_task_status("task_001", TaskStatus.IN_PROGRESS)
        queue = manager.load()
        assert queue.tasks[0].status == TaskStatus.IN_PROGRESS


# =============================================================================
# QUEUE MANAGER REGISTRY TESTS
# =============================================================================


class TestQueueManagerRegistry:
    """Test QueueManagerRegistry for multi-project management."""

    def test_get_instance_creates_manager(self, temp_project: Path) -> None:
        """Registry creates QueueManager instance for new project."""
        manager = QueueManagerRegistry.get_instance(str(temp_project))

        assert manager is not None
        assert isinstance(manager, QueueManager)
        assert manager.project_root == temp_project.resolve()

    def test_get_instance_returns_same_instance(self, temp_project: Path) -> None:
        """Registry returns same instance for same project."""
        manager1 = QueueManagerRegistry.get_instance(str(temp_project))
        manager2 = QueueManagerRegistry.get_instance(str(temp_project))

        assert manager1 is manager2

    def test_get_instance_different_projects(self, temp_projects: list[Path]) -> None:
        """Registry returns different instances for different projects."""
        managers = [
            QueueManagerRegistry.get_instance(str(project))
            for project in temp_projects
        ]

        # All managers should be different instances
        assert len(set(id(m) for m in managers)) == len(managers)

    def test_has_instance(self, temp_project: Path) -> None:
        """has_instance correctly reports instance existence."""
        assert not QueueManagerRegistry.has_instance(str(temp_project))

        QueueManagerRegistry.get_instance(str(temp_project))

        assert QueueManagerRegistry.has_instance(str(temp_project))

    def test_remove_instance(self, temp_project: Path) -> None:
        """remove_instance removes cached instance."""
        QueueManagerRegistry.get_instance(str(temp_project))
        assert QueueManagerRegistry.has_instance(str(temp_project))

        result = QueueManagerRegistry.remove_instance(str(temp_project))

        assert result is True
        assert not QueueManagerRegistry.has_instance(str(temp_project))

    def test_remove_nonexistent_instance(self, temp_project: Path) -> None:
        """remove_instance returns False for nonexistent project."""
        result = QueueManagerRegistry.remove_instance(str(temp_project))
        assert result is False

    def test_clear(self, temp_projects: list[Path]) -> None:
        """clear removes all instances."""
        for project in temp_projects:
            QueueManagerRegistry.get_instance(str(project))

        assert QueueManagerRegistry.instance_count() == 3

        count = QueueManagerRegistry.clear()

        assert count == 3
        assert QueueManagerRegistry.instance_count() == 0

    def test_list_projects(self, temp_projects: list[Path]) -> None:
        """list_projects returns all registered project roots."""
        for project in temp_projects:
            QueueManagerRegistry.get_instance(str(project))

        projects = QueueManagerRegistry.list_projects()

        assert len(projects) == 3
        resolved_projects = [str(p.resolve()) for p in temp_projects]
        for project in projects:
            assert project in resolved_projects

    def test_instance_count(self, temp_projects: list[Path]) -> None:
        """instance_count returns correct count."""
        assert QueueManagerRegistry.instance_count() == 0

        for i, project in enumerate(temp_projects):
            QueueManagerRegistry.get_instance(str(project))
            assert QueueManagerRegistry.instance_count() == i + 1

    def test_custom_queue_path(self, temp_project: Path) -> None:
        """Registry accepts custom queue path."""
        custom_queue = temp_project / "custom" / "queue.json"
        custom_queue.parent.mkdir(parents=True)
        custom_queue.write_text(json.dumps({"tasks": []}))

        manager = QueueManagerRegistry.get_instance(
            str(temp_project),
            queue_path=str(custom_queue),
        )

        assert manager.queue_path == custom_queue

    def test_path_normalization(self, temp_project: Path) -> None:
        """Registry normalizes paths to prevent duplicates."""
        # Different path representations of same project
        path1 = str(temp_project)
        path2 = str(temp_project) + "/"
        path3 = str(temp_project / ".." / temp_project.name)

        manager1 = QueueManagerRegistry.get_instance(path1)
        manager2 = QueueManagerRegistry.get_instance(path2)
        manager3 = QueueManagerRegistry.get_instance(path3)

        # All should be the same instance
        assert manager1 is manager2
        assert manager2 is manager3
        assert QueueManagerRegistry.instance_count() == 1


# =============================================================================
# THREAD SAFETY TESTS
# =============================================================================


class TestThreadSafety:
    """Test thread safety of QueueManagerRegistry."""

    def test_concurrent_get_instance(self, temp_project: Path) -> None:
        """Concurrent get_instance calls return same instance."""
        results = []
        errors = []

        def get_manager():
            try:
                manager = QueueManagerRegistry.get_instance(str(temp_project))
                results.append(id(manager))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=get_manager) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        # All threads should get the same instance
        assert len(set(results)) == 1
        assert QueueManagerRegistry.instance_count() == 1

    def test_concurrent_different_projects(self, temp_projects: list[Path]) -> None:
        """Concurrent access to different projects is safe."""
        results = {}
        errors = []
        lock = threading.Lock()

        def get_manager(project: Path):
            try:
                manager = QueueManagerRegistry.get_instance(str(project))
                with lock:
                    results[str(project.resolve())] = id(manager)
            except Exception as e:
                errors.append(e)

        threads = []
        for project in temp_projects:
            for _ in range(5):  # Multiple threads per project
                threads.append(threading.Thread(target=get_manager, args=(project,)))

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        # Should have exactly 3 distinct instances (one per project)
        assert len(set(results.values())) == 3

    def test_concurrent_clear_and_get(self, temp_project: Path) -> None:
        """Concurrent clear and get_instance operations are safe."""
        errors = []

        def getter():
            for _ in range(10):
                try:
                    QueueManagerRegistry.get_instance(str(temp_project))
                except Exception as e:
                    errors.append(("get", e))

        def clearer():
            for _ in range(10):
                try:
                    QueueManagerRegistry.clear()
                except Exception as e:
                    errors.append(("clear", e))

        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = []
            futures.extend([executor.submit(getter) for _ in range(2)])
            futures.extend([executor.submit(clearer) for _ in range(2)])

            for f in as_completed(futures):
                f.result()  # Raise any exceptions

        # Should complete without errors
        assert len(errors) == 0


# =============================================================================
# ISOLATION TESTS
# =============================================================================


class TestProjectIsolation:
    """Test that projects are properly isolated."""

    def test_task_updates_isolated(self, temp_projects: list[Path]) -> None:
        """Task updates in one project don't affect others."""
        managers = [
            QueueManagerRegistry.get_instance(str(project))
            for project in temp_projects
        ]

        # Update task in first project
        managers[0].update_task_status("task_0", TaskStatus.COMPLETE)

        # Verify isolation
        queue0 = managers[0].load()
        queue1 = managers[1].load()
        queue2 = managers[2].load()

        assert queue0.tasks[0].status == TaskStatus.COMPLETE
        assert queue1.tasks[0].status == TaskStatus.OPEN
        assert queue2.tasks[0].status == TaskStatus.OPEN

    def test_save_isolated(self, temp_projects: list[Path]) -> None:
        """Saving in one project doesn't affect others."""
        managers = [
            QueueManagerRegistry.get_instance(str(project))
            for project in temp_projects
        ]

        # Add task to first project
        queue = managers[0].load()
        queue.tasks.append(TaskModel(
            id="new_task",
            status=TaskStatus.OPEN,
            priority=1,
            description="New task",
            northstar_goal="Test goal",
        ))
        managers[0].save(queue)

        # Verify isolation
        queue0 = managers[0].load()
        queue1 = managers[1].load()
        queue2 = managers[2].load()

        assert len(queue0.tasks) == 2
        assert len(queue1.tasks) == 1
        assert len(queue2.tasks) == 1


# =============================================================================
# EDGE CASES
# =============================================================================


class TestEdgeCases:
    """Test edge cases and error conditions."""

    def test_registry_after_remove_recreates(self, temp_project: Path) -> None:
        """After removing instance, get_instance creates new one."""
        manager1 = QueueManagerRegistry.get_instance(str(temp_project))
        manager1_id = id(manager1)

        QueueManagerRegistry.remove_instance(str(temp_project))

        manager2 = QueueManagerRegistry.get_instance(str(temp_project))
        manager2_id = id(manager2)

        assert manager1_id != manager2_id

    def test_manager_with_symlink_project(self, temp_project: Path) -> None:
        """Registry handles symlinked project paths correctly."""
        import os

        # Create symlink to project
        symlink_path = temp_project.parent / "symlinked_project"
        try:
            os.symlink(temp_project, symlink_path)

            manager1 = QueueManagerRegistry.get_instance(str(temp_project))
            manager2 = QueueManagerRegistry.get_instance(str(symlink_path))

            # Due to path resolution, these should be the same instance
            assert manager1 is manager2
        finally:
            if symlink_path.exists():
                symlink_path.unlink()

    def test_empty_registry_operations(self) -> None:
        """Operations on empty registry don't raise errors."""
        assert QueueManagerRegistry.instance_count() == 0
        assert QueueManagerRegistry.list_projects() == []
        assert QueueManagerRegistry.clear() == 0
        assert QueueManagerRegistry.remove_instance("/nonexistent") is False
