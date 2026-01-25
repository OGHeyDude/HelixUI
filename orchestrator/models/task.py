"""ExecutionRecord model for BMad-inspired execution audit trail.

This module provides the ExecutionRecord dataclass that captures metadata
about task execution for audit, debugging, and analytics purposes.

Feature 2 of BMad Adaptations: Dev Agent Record (P1)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class ExecutionRecord:
    """Audit trail for task execution.

    Captures metadata about how a task was executed, including which model
    was used, timing information, files modified, and debug references.

    This enables:
    - Post-mortem debugging of failed tasks
    - Analytics on model performance and execution patterns
    - Audit trail for compliance and reproducibility

    Attributes:
        model: The proxy/model used for execution (e.g., "HC-Flash", "HC-Pro").
        started_at: Timestamp when task execution began.
        completed_at: Timestamp when task execution finished (None if still running).
        files_touched: List of file paths that were created or modified.
        debug_refs: List of references for debugging (log paths, commit hashes, etc.).
        notes: Free-form notes about the execution (errors, warnings, etc.).
        retry_count: Number of retry attempts made during execution.
        worktree_path: Path to the worktree used for execution (if applicable).

    Example:
        >>> record = ExecutionRecord(
        ...     model="HC-Flash",
        ...     started_at=datetime.now(),
        ... )
        >>> record.files_touched.append("src/feature.py")
        >>> record.completed_at = datetime.now()
    """

    model: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    files_touched: list[str] = field(default_factory=list)
    debug_refs: list[str] = field(default_factory=list)
    notes: str = ""
    retry_count: int = 0
    worktree_path: Optional[str] = None
    witness_artifacts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert ExecutionRecord to a dictionary for JSON serialization.

        Returns:
            Dictionary representation suitable for JSON encoding.
        """
        return {
            "model": self.model,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "files_touched": self.files_touched,
            "debug_refs": self.debug_refs,
            "notes": self.notes,
            "retry_count": self.retry_count,
            "worktree_path": self.worktree_path,
            "witness_artifacts": self.witness_artifacts,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExecutionRecord":
        """Create ExecutionRecord from a dictionary.

        Handles ISO format datetime parsing and missing fields gracefully.

        Args:
            data: Dictionary with execution record fields.

        Returns:
            ExecutionRecord instance.

        Example:
            >>> data = {
            ...     "model": "HC-Flash",
            ...     "started_at": "2026-01-17T10:00:00",
            ...     "files_touched": ["src/main.py"]
            ... }
            >>> record = ExecutionRecord.from_dict(data)
        """
        started_at = data.get("started_at")
        if isinstance(started_at, str):
            started_at = datetime.fromisoformat(started_at)
        elif started_at is None:
            started_at = datetime.now()

        completed_at = data.get("completed_at")
        if isinstance(completed_at, str):
            completed_at = datetime.fromisoformat(completed_at)

        return cls(
            model=data.get("model", "unknown"),
            started_at=started_at,
            completed_at=completed_at,
            files_touched=data.get("files_touched", []),
            debug_refs=data.get("debug_refs", []),
            notes=data.get("notes", ""),
            retry_count=data.get("retry_count", 0),
            worktree_path=data.get("worktree_path"),
            witness_artifacts=data.get("witness_artifacts", []),
        )

    def add_file(self, file_path: str) -> None:
        """Add a file to the files_touched list if not already present.

        Args:
            file_path: Path to the file that was touched.
        """
        if file_path not in self.files_touched:
            self.files_touched.append(file_path)

    def add_debug_ref(self, ref: str) -> None:
        """Add a debug reference.

        Args:
            ref: Debug reference (e.g., log path, commit hash, worktree path).
        """
        if ref not in self.debug_refs:
            self.debug_refs.append(ref)

    def mark_complete(self, notes: str = "") -> None:
        """Mark the execution as complete with optional notes.

        Args:
            notes: Optional notes about the completion.
        """
        self.completed_at = datetime.now()
        if notes:
            self.notes = f"{self.notes}\n{notes}".strip() if self.notes else notes

    @property
    def duration_seconds(self) -> Optional[float]:
        """Calculate execution duration in seconds.

        Returns:
            Duration in seconds if both timestamps are set, None otherwise.
        """
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

    @property
    def is_complete(self) -> bool:
        """Check if execution has completed.

        Returns:
            True if completed_at is set.
        """
        return self.completed_at is not None
