"""
NORTHSTAR file locking per ADR-013.

Implements lock file protocol with JSON content and stale lock recovery.
"""
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Type, Union

from .specs import LockFileContent, LOCK_FILE_PATH, DEFAULT_LOCK_STALE_MINS


class LockAlreadyExistsError(Exception):
    """Raised when the lock file already exists and is not stale."""
    pass


class NorthstarLock:
    """Context manager for file-based locking with JSON content per ADR-013.

    Lock file format per ADR-013:
    {
        "execution_id": "exec_20260115_143022",
        "started_at": "2026-01-15T14:30:22Z",
        "task_id": "BOS-001"  // optional
    }
    """

    def __init__(
        self,
        lock_path: Optional[str | Path] = None,
        lock_stale_mins: int = DEFAULT_LOCK_STALE_MINS,
        on_stale_cleared: Optional[Callable[[str], None]] = None,
    ):
        if lock_path is None:
            self.lock_path = Path(LOCK_FILE_PATH)
        elif isinstance(lock_path, str):
            self.lock_path = Path(lock_path)
        else:
            self.lock_path = lock_path
        self.lock_stale_mins = lock_stale_mins
        self.on_stale_cleared = on_stale_cleared
        self._lock_content: Optional[LockFileContent] = None
        self._stale_warning: Optional[str] = None

    def _read_lock_content(self) -> Optional[Dict[str, Any]]:
        """Read and parse lock file content."""
        if not self.lock_path.exists():
            return None
        try:
            return json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def _clear_if_stale(self) -> bool:
        """Clear the lock if it has exceeded the stale threshold.

        Returns True if a stale lock was cleared.
        """
        if not self.lock_path.exists():
            return False

        mtime = self.lock_path.stat().st_mtime
        age_mins = (time.time() - mtime) / 60

        if age_mins > self.lock_stale_mins:
            # Read content for logging before clearing
            old_content = self._read_lock_content()
            old_exec_id = old_content.get("execution_id", "unknown") if old_content else "unknown"
            old_started = old_content.get("started_at", "unknown") if old_content else "unknown"

            warning_msg = (
                f"Found stale lock from {old_started} (execution: {old_exec_id}), "
                f"age: {age_mins:.1f} min > threshold: {self.lock_stale_mins} min. Forcing cleanup."
            )
            logging.warning(warning_msg)
            self._stale_warning = warning_msg

            # Notify callback if provided
            if self.on_stale_cleared:
                self.on_stale_cleared(warning_msg)

            self.release()
            return True

        return False

    def acquire(
        self,
        execution_id: str,
        task_id: Optional[str] = None,
    ) -> LockFileContent:
        """Acquire the lock with JSON content per ADR-013.

        Args:
            execution_id: Unique execution identifier
            task_id: Optional current task ID

        Returns:
            LockFileContent that was written

        Raises:
            LockAlreadyExistsError: If lock exists and is not stale
        """
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._clear_if_stale()

        # Check if lock still exists after stale check
        if self.lock_path.exists():
            existing = self._read_lock_content()
            raise LockAlreadyExistsError(
                f"Lock already held by execution {existing.get('execution_id', 'unknown')} "
                f"since {existing.get('started_at', 'unknown')}"
            )

        # Create lock content
        self._lock_content = LockFileContent(
            execution_id=execution_id,
            started_at=datetime.now(timezone.utc).isoformat(),
            task_id=task_id,
        )

        # Write atomically using exclusive create
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, json.dumps(self._lock_content.to_dict(), indent=2).encode("utf-8"))
            finally:
                os.close(fd)
        except FileExistsError:
            raise LockAlreadyExistsError("Lock file created by another process")

        return self._lock_content

    def update_task(self, task_id: str) -> None:
        """Update the current task_id in the lock file."""
        if not self._lock_content:
            raise RuntimeError("Cannot update task - lock not acquired")

        self._lock_content.task_id = task_id
        self.lock_path.write_text(
            json.dumps(self._lock_content.to_dict(), indent=2),
            encoding="utf-8"
        )

    def release(self) -> None:
        """Idempotent release of the lock."""
        self.lock_path.unlink(missing_ok=True)
        self._lock_content = None

    @property
    def stale_warning(self) -> Optional[str]:
        """Get warning message if a stale lock was cleared."""
        return self._stale_warning

    def is_locked(self) -> bool:
        """Check if lock file exists."""
        return self.lock_path.exists()

    def get_lock_info(self) -> Optional[Dict[str, Any]]:
        """Get information about current lock, if any."""
        return self._read_lock_content()

    def __enter__(self) -> "NorthstarLock":
        # Note: caller must call acquire() with execution_id before using as context manager
        # This is for backwards compatibility - prefer explicit acquire()
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[object],
    ) -> None:
        self.release()