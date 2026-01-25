"""Queue manager for H-Conductor execution loop.

This module provides the QueueManager class that handles loading,
saving, and updating the queue.json file with atomic writes.

Multi-project Support (BF-001):
- QueueManager is fully instance-based with explicit project_root context
- QueueManagerRegistry provides thread-safe management of multiple instances
- Each project gets its own isolated QueueManager instance
"""

import fcntl
import json
import threading
from pathlib import Path
from typing import Any, Optional

from orchestrator.models import QueueModel, TaskStatus, ExecutionRecord


class QueueManager:
    """Manages queue.json file operations.

    Provides atomic read/write operations with file locking
    to prevent corruption from concurrent access.

    Thread Safety (ADR-011):
    - All write operations are protected by threading.Lock
    - File locking (fcntl) protects against cross-process access
    - Thread locking protects against in-process concurrent access

    This class is fully instance-based for multi-project support.
    Each instance manages a specific queue file and optionally tracks
    its associated project root for isolation.

    Example:
        # Direct instantiation
        manager = QueueManager("/path/to/queue.json")
        queue = manager.load()
        manager.update_task_status("task_001", TaskStatus.IN_PROGRESS)

        # With explicit project context
        manager = QueueManager("/project/queue.json", project_root="/project")

        # Via registry for multi-project scenarios
        manager = QueueManagerRegistry.get_instance("/project")
    """

    def __init__(
        self,
        queue_path: str,
        project_root: Optional[str] = None,
    ) -> None:
        """Initialize QueueManager.

        Args:
            queue_path: Path to queue.json file.
            project_root: Optional project root directory for context isolation.
                         If not provided, derived from queue_path parent directory.
        """
        self.queue_path = Path(queue_path)
        # ADR-011: Thread lock for parallel execution safety
        self._thread_lock = threading.Lock()
        # Project root for context isolation in multi-project scenarios
        if project_root is not None:
            self._project_root = Path(project_root).resolve()
        else:
            # Default: derive from queue path (parent of .claude/queue.json)
            self._project_root = self.queue_path.parent.resolve()

    @property
    def project_root(self) -> Path:
        """Get the project root directory for this manager instance.

        Returns:
            Path to the project root directory.
        """
        return self._project_root

    def load(self) -> QueueModel:
        """Load queue from disk.

        Returns:
            QueueModel parsed from queue.json.

        Raises:
            FileNotFoundError: If queue.json doesn't exist.
            ValueError: If queue.json is invalid.
        """
        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        with open(self.queue_path, "r") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            try:
                data = json.load(f)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

        return QueueModel(**data)

    def save(self, queue: QueueModel) -> None:
        """Save queue to disk atomically.

        Uses temp file + rename for atomic writes (POSIX-safe).
        Lock is held until atomic rename completes.

        Args:
            queue: QueueModel to save.
        """
        # Serialize to JSON
        data = queue.model_dump(mode="json")

        # Write to temp file first
        temp_path = self.queue_path.with_suffix(".tmp")

        with open(temp_path, "w") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                json.dump(data, f, indent=2)
                f.flush()
                # Atomic rename inside lock context
                temp_path.replace(self.queue_path)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def update_task_status(self, task_id: str, status: TaskStatus) -> None:
        """Update a task's status in the queue file.

        Performs atomic read-modify-write operation with lock held throughout.
        Thread-safe via threading.Lock (ADR-011).

        Args:
            task_id: ID of the task to update.
            status: New status value.

        Raises:
            KeyError: If task_id is not found in queue.
        """
        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        # ADR-011: Thread lock + file lock for parallel execution safety
        with self._thread_lock:
            # Single atomic read-modify-write with lock held throughout
            with open(self.queue_path, "r+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    # Read
                    data = json.load(f)

                    # Find and update task
                    task_found = False
                    for task_data in data["tasks"]:
                        if task_data["id"] == task_id:
                            task_data["status"] = status.value
                            task_found = True
                            break

                    if not task_found:
                        raise KeyError(f"Task not found: {task_id}")

                    # Write atomically via temp file + rename (while holding lock)
                    temp_path = self.queue_path.with_suffix(".tmp")
                    with open(temp_path, "w") as tmp_f:
                        json.dump(data, tmp_f, indent=2)

                    # Atomic rename while still holding lock on original file
                    temp_path.replace(self.queue_path)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def update_task_with_error(
        self,
        task_id: str,
        status: TaskStatus,
        error: str | None = None,
        blocked_stage: str | None = None,
    ) -> None:
        """Update a task's status and error information in the queue file.

        This method records why a task was blocked, enabling diagnosis of failures.

        Args:
            task_id: ID of the task to update.
            status: New status value.
            error: Error message explaining the failure.
            blocked_stage: Pipeline stage where the task was blocked.

        Raises:
            KeyError: If task_id is not found in queue.
        """
        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        # ADR-011: Thread lock + file lock for parallel execution safety
        with self._thread_lock:
            # Single atomic read-modify-write with lock held throughout
            with open(self.queue_path, "r+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    # Read
                    data = json.load(f)

                    # Find and update task
                    task_found = False
                    for task_data in data["tasks"]:
                        if task_data["id"] == task_id:
                            task_data["status"] = status.value
                            if error is not None:
                                task_data["error"] = error
                            if blocked_stage is not None:
                                task_data["blocked_stage"] = blocked_stage
                            task_found = True
                            break

                    if not task_found:
                        raise KeyError(f"Task not found: {task_id}")

                    # Write atomically via temp file + rename (while holding lock)
                    temp_path = self.queue_path.with_suffix(".tmp")
                    with open(temp_path, "w") as tmp_f:
                        json.dump(data, tmp_f, indent=2)

                    # Atomic rename while still holding lock on original file
                    temp_path.replace(self.queue_path)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def clear_task_error(self, task_id: str) -> None:
        """Clear error fields when a task is reset to open.

        Thread-safe via threading.Lock (ADR-011).

        Args:
            task_id: ID of the task to clear errors from.

        Raises:
            KeyError: If task_id is not found in queue.
        """
        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        # ADR-011: Thread lock + file lock for parallel execution safety
        with self._thread_lock:
            with open(self.queue_path, "r+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    data = json.load(f)

                    task_found = False
                    for task_data in data["tasks"]:
                        if task_data["id"] == task_id:
                            task_data.pop("error", None)
                            task_data.pop("blocked_stage", None)
                            task_found = True
                            break

                    if not task_found:
                        raise KeyError(f"Task not found: {task_id}")

                    temp_path = self.queue_path.with_suffix(".tmp")
                    with open(temp_path, "w") as tmp_f:
                        json.dump(data, tmp_f, indent=2)
                    temp_path.replace(self.queue_path)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def batch_update_status(self, updates: dict[str, TaskStatus]) -> None:
        """Update multiple tasks' statuses in a single atomic operation.

        Avoids N file writes when updating multiple tasks by batching updates
        into a single read-modify-write operation with lock held throughout.
        Thread-safe via threading.Lock (ADR-011).

        Args:
            updates: Dictionary mapping task_id to new TaskStatus.

        Raises:
            KeyError: If any task_id is not found in queue.
        """
        if not updates:
            return

        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        # ADR-011: Thread lock + file lock for parallel execution safety
        with self._thread_lock:
            # Single atomic read-modify-write with lock held throughout
            with open(self.queue_path, "r+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    # Read
                    data = json.load(f)

                    # Track which tasks were found
                    found_ids: set[str] = set()

                    # Update all matching tasks
                    for task_data in data["tasks"]:
                        task_id = task_data["id"]
                        if task_id in updates:
                            task_data["status"] = updates[task_id].value
                            found_ids.add(task_id)

                    # Check all requested tasks were found
                    missing = set(updates.keys()) - found_ids
                    if missing:
                        raise KeyError(f"Tasks not found: {', '.join(missing)}")

                    # Write atomically via temp file + rename (while holding lock)
                    temp_path = self.queue_path.with_suffix(".tmp")
                    with open(temp_path, "w") as tmp_f:
                        json.dump(data, tmp_f, indent=2)

                    # Atomic rename while still holding lock on original file
                    temp_path.replace(self.queue_path)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def update_execution_record(
        self,
        task_id: str,
        execution_record: ExecutionRecord | dict[str, Any],
    ) -> None:
        """Update a task's execution record in the queue file.

        This method records execution metadata for audit and debugging purposes.
        Thread-safe via threading.Lock (ADR-011).

        Args:
            task_id: ID of the task to update.
            execution_record: ExecutionRecord object or dict with record data.

        Raises:
            KeyError: If task_id is not found in queue.
        """
        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        # Convert ExecutionRecord to dict if needed
        record_dict: dict[str, Any]
        if isinstance(execution_record, ExecutionRecord):
            record_dict = execution_record.to_dict()
        else:
            record_dict = execution_record

        # ADR-011: Thread lock + file lock for parallel execution safety
        with self._thread_lock:
            # Single atomic read-modify-write with lock held throughout
            with open(self.queue_path, "r+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    # Read
                    data = json.load(f)

                    # Find and update task
                    task_found = False
                    for task_data in data["tasks"]:
                        if task_data["id"] == task_id:
                            task_data["execution_record"] = record_dict
                            task_found = True
                            break

                    if not task_found:
                        raise KeyError(f"Task not found: {task_id}")

                    # Write atomically via temp file + rename (while holding lock)
                    temp_path = self.queue_path.with_suffix(".tmp")
                    with open(temp_path, "w") as tmp_f:
                        json.dump(data, tmp_f, indent=2)

                    # Atomic rename while still holding lock on original file
                    temp_path.replace(self.queue_path)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def update_task_complete_with_record(
        self,
        task_id: str,
        status: TaskStatus,
        execution_record: ExecutionRecord | dict[str, Any],
        error: str | None = None,
        blocked_stage: str | None = None,
    ) -> None:
        """Update a task's status and execution record in a single atomic operation.

        Combines status update and execution record update for efficiency.
        Thread-safe via threading.Lock (ADR-011).

        Args:
            task_id: ID of the task to update.
            status: New status value.
            execution_record: ExecutionRecord object or dict with record data.
            error: Optional error message if task is blocked.
            blocked_stage: Optional pipeline stage where task was blocked.

        Raises:
            KeyError: If task_id is not found in queue.
        """
        if not self.queue_path.exists():
            raise FileNotFoundError(f"Queue file not found: {self.queue_path}")

        # Convert ExecutionRecord to dict if needed
        record_dict: dict[str, Any]
        if isinstance(execution_record, ExecutionRecord):
            record_dict = execution_record.to_dict()
        else:
            record_dict = execution_record

        # ADR-011: Thread lock + file lock for parallel execution safety
        with self._thread_lock:
            # Single atomic read-modify-write with lock held throughout
            with open(self.queue_path, "r+") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    # Read
                    data = json.load(f)

                    # Find and update task
                    task_found = False
                    for task_data in data["tasks"]:
                        if task_data["id"] == task_id:
                            task_data["status"] = status.value
                            task_data["execution_record"] = record_dict
                            if error is not None:
                                task_data["error"] = error
                            if blocked_stage is not None:
                                task_data["blocked_stage"] = blocked_stage
                            task_found = True
                            break

                    if not task_found:
                        raise KeyError(f"Task not found: {task_id}")

                    # Write atomically via temp file + rename (while holding lock)
                    temp_path = self.queue_path.with_suffix(".tmp")
                    with open(temp_path, "w") as tmp_f:
                        json.dump(data, tmp_f, indent=2)

                    # Atomic rename while still holding lock on original file
                    temp_path.replace(self.queue_path)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)


class QueueManagerRegistry:
    """Thread-safe registry for managing QueueManager instances across multiple projects.

    This registry provides centralized management of QueueManager instances,
    ensuring each project gets a single, isolated instance. This supports
    multi-project scenarios where the orchestrator may handle multiple
    project queues simultaneously.

    The registry is thread-safe and can be used in concurrent environments.

    Example:
        # Get or create a manager for a project
        manager = QueueManagerRegistry.get_instance("/path/to/project")

        # Check if a project has an active manager
        if QueueManagerRegistry.has_instance("/path/to/project"):
            manager = QueueManagerRegistry.get_instance("/path/to/project")

        # Remove a manager when done
        QueueManagerRegistry.remove_instance("/path/to/project")

        # Clear all managers (e.g., for testing)
        QueueManagerRegistry.clear()
    """

    _instances: dict[str, QueueManager] = {}
    _lock = threading.RLock()  # Reentrant lock for nested calls

    # Default queue file name relative to project root
    DEFAULT_QUEUE_PATH = ".claude/queue.json"

    @classmethod
    def get_instance(
        cls,
        project_root: str,
        queue_path: Optional[str] = None,
    ) -> QueueManager:
        """Get or create a QueueManager instance for a project.

        If an instance already exists for the project, returns it.
        Otherwise, creates a new instance and caches it.

        Args:
            project_root: Path to the project root directory.
            queue_path: Optional explicit path to queue.json.
                       If not provided, uses DEFAULT_QUEUE_PATH relative to project_root.

        Returns:
            QueueManager instance for the project.
        """
        resolved_root = str(Path(project_root).resolve())

        with cls._lock:
            if resolved_root not in cls._instances:
                # Determine queue path
                if queue_path is None:
                    queue_file = Path(resolved_root) / cls.DEFAULT_QUEUE_PATH
                else:
                    queue_file = Path(queue_path)

                cls._instances[resolved_root] = QueueManager(
                    queue_path=str(queue_file),
                    project_root=resolved_root,
                )

            return cls._instances[resolved_root]

    @classmethod
    def has_instance(cls, project_root: str) -> bool:
        """Check if a QueueManager instance exists for a project.

        Args:
            project_root: Path to the project root directory.

        Returns:
            True if an instance exists, False otherwise.
        """
        resolved_root = str(Path(project_root).resolve())
        with cls._lock:
            return resolved_root in cls._instances

    @classmethod
    def remove_instance(cls, project_root: str) -> bool:
        """Remove a QueueManager instance from the registry.

        Args:
            project_root: Path to the project root directory.

        Returns:
            True if an instance was removed, False if none existed.
        """
        resolved_root = str(Path(project_root).resolve())
        with cls._lock:
            if resolved_root in cls._instances:
                del cls._instances[resolved_root]
                return True
            return False

    @classmethod
    def clear(cls) -> int:
        """Remove all QueueManager instances from the registry.

        Useful for testing or shutdown scenarios.

        Returns:
            Number of instances that were removed.
        """
        with cls._lock:
            count = len(cls._instances)
            cls._instances.clear()
            return count

    @classmethod
    def list_projects(cls) -> list[str]:
        """List all project roots with active QueueManager instances.

        Returns:
            List of project root paths.
        """
        with cls._lock:
            return list(cls._instances.keys())

    @classmethod
    def instance_count(cls) -> int:
        """Get the number of active QueueManager instances.

        Returns:
            Number of registered instances.
        """
        with cls._lock:
            return len(cls._instances)
