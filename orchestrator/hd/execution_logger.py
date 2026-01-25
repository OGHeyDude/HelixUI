"""Execution logger utility for internal process details.

This module provides the ExecutionLogger class for machine-to-machine
process logging. Human-actionable items go to escalation_writer.py.

Per ADR-022: Two-channel architecture separates:
- HC-LOG/execution.log: Internal process details (this module)
- ESCALATION.md: Human-actionable items (escalation_writer.py)
"""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional, Any


# Log rotation settings
MAX_LOG_SIZE_BYTES = 10 * 1024 * 1024  # 10MB
MAX_ROTATED_FILES = 3


class ExecutionLogger:
    """Logger for HC-LOG/execution.log - internal process details.

    Writes structured JSON lines for machine queryability.
    Supports log rotation to prevent unbounded growth.
    """

    DEFAULT_PATH = ".claude/PM/HC-LOG/execution.log"

    def __init__(
        self,
        log_path: Optional[str] = None,
        max_size_bytes: int = MAX_LOG_SIZE_BYTES,
        max_rotated_files: int = MAX_ROTATED_FILES,
    ) -> None:
        """Initialize the ExecutionLogger.

        Args:
            log_path: Path to execution.log. Defaults to .claude/PM/HC-LOG/execution.log
            max_size_bytes: Maximum log file size before rotation (default 10MB)
            max_rotated_files: Number of rotated files to keep (default 3)
        """
        self.log_path = Path(log_path or self.DEFAULT_PATH)
        self.max_size_bytes = max_size_bytes
        self.max_rotated_files = max_rotated_files

    def log(
        self,
        level: Literal["DEBUG", "INFO", "WARN", "ERROR"],
        event: str,
        task_id: Optional[str] = None,
        stage: Optional[str] = None,
        attempt: Optional[int] = None,
        reason: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        """Append JSON line to execution log.

        Args:
            level: Log level (DEBUG, INFO, WARN, ERROR)
            event: Event type (e.g., "retry", "stage_start", "stage_end")
            task_id: Optional task identifier
            stage: Optional pipeline stage name
            attempt: Optional retry attempt number
            reason: Optional reason for event (e.g., "test_failed")
            details: Optional additional details as dict
        """
        # Build log entry
        entry = {
            "ts": datetime.now().isoformat(),
            "level": level,
            "event": event,
        }

        # Add optional fields only if provided
        if task_id is not None:
            entry["task"] = task_id
        if stage is not None:
            entry["stage"] = stage
        if attempt is not None:
            entry["attempt"] = attempt
        if reason is not None:
            entry["reason"] = reason
        if details is not None:
            entry["details"] = details

        # Ensure parent directory exists
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

        # Check for rotation before writing
        self._rotate_if_needed()

        # Append JSON line
        with open(self.log_path, 'a') as f:
            f.write(json.dumps(entry) + "\n")

    def _rotate_if_needed(self) -> None:
        """Rotate log file if it exceeds max size."""
        if not self.log_path.exists():
            return

        try:
            current_size = self.log_path.stat().st_size
        except OSError:
            return

        if current_size < self.max_size_bytes:
            return

        # Rotate: .log -> .log.1 -> .log.2 -> .log.3 (delete)
        for i in range(self.max_rotated_files, 0, -1):
            old_path = self.log_path.with_suffix(f".log.{i}")
            if i == self.max_rotated_files:
                # Delete oldest
                old_path.unlink(missing_ok=True)
            else:
                # Rename to next number
                new_path = self.log_path.with_suffix(f".log.{i + 1}")
                if old_path.exists():
                    shutil.move(str(old_path), str(new_path))

        # Move current to .1
        rotated_path = self.log_path.with_suffix(".log.1")
        shutil.move(str(self.log_path), str(rotated_path))

    # Convenience methods for common events

    def stage_start(self, task_id: str, stage: str) -> None:
        """Log stage start event."""
        self.log("INFO", "stage_start", task_id=task_id, stage=stage)

    def stage_end(self, task_id: str, stage: str, success: bool = True) -> None:
        """Log stage end event."""
        self.log(
            "INFO" if success else "WARN",
            "stage_end",
            task_id=task_id,
            stage=stage,
            details={"success": success}
        )

    def retry(
        self,
        task_id: str,
        stage: str,
        attempt: int,
        reason: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log retry attempt."""
        self.log(
            "WARN",
            "retry",
            task_id=task_id,
            stage=stage,
            attempt=attempt,
            reason=reason,
            details=details,
        )

    def self_heal(
        self,
        task_id: str,
        action: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log self-healing action."""
        self.log(
            "INFO",
            "self_heal",
            task_id=task_id,
            details={"action": action, **(details or {})}
        )

    def queue_event(
        self,
        event: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log queue-related event (validation, pruning, etc)."""
        self.log("INFO", f"queue_{event}", details=details)

    def proxy_event(
        self,
        task_id: str,
        proxy: str,
        event: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log proxy-related event (timeout, retry, etc)."""
        self.log(
            "WARN" if event in ("timeout", "error") else "INFO",
            f"proxy_{event}",
            task_id=task_id,
            details={"proxy": proxy, **(details or {})}
        )

    def merge_event(
        self,
        task_id: str,
        event: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log merge-related event (conflict, rebase, etc)."""
        level = "WARN" if event in ("conflict", "rebase_failed") else "INFO"
        self.log(level, f"merge_{event}", task_id=task_id, details=details)

    def learning_event(
        self,
        event: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log learning loop event (promotion, rollback, etc)."""
        self.log("INFO", f"learning_{event}", details=details)

    def task_blocked(
        self,
        task_id: str,
        stage: str,
        reason: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log task blocked event (for internal tracking, not escalation)."""
        self.log(
            "ERROR",
            "task_blocked",
            task_id=task_id,
            stage=stage,
            reason=reason,
            details=details,
        )

    def verification_event(
        self,
        task_id: str,
        event: str,
        details: Optional[dict] = None,
    ) -> None:
        """Log verification stage event."""
        self.log("INFO", f"verification_{event}", task_id=task_id, details=details)


def get_execution_logger(log_path: Optional[str] = None) -> ExecutionLogger:
    """Module-level function to get an ExecutionLogger instance.

    Args:
        log_path: Optional path to execution.log

    Returns:
        ExecutionLogger instance
    """
    return ExecutionLogger(log_path)
