"""
Summary manager for headless factory execution per ADR-013.

Writes execution summaries to .claude/summary.json with all required fields.
"""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .specs import (
    ExecutionSummary,
    ExecutionStatus,
    NextAction,
    TaskCounts,
    TestResults,
    ExecutionError,
    SUMMARY_FILE_PATH,
)


def generate_execution_id() -> str:
    """Generate unique execution ID: exec_YYYYMMDD_HHMMSS."""
    now = datetime.now(timezone.utc)
    return f"exec_{now.strftime('%Y%m%d_%H%M%S')}"


def iso_timestamp() -> str:
    """Return current time as ISO 8601 timestamp."""
    return datetime.now(timezone.utc).isoformat()


class SummaryManager:
    """Manages execution summary output per ADR-013 spec."""

    def __init__(self, summary_file: Optional[str] = None):
        self.summary_file = Path(summary_file or SUMMARY_FILE_PATH)
        self._execution_id: Optional[str] = None
        self._started_at: Optional[str] = None
        self._warnings: List[str] = []

    def start_execution(self, execution_id: Optional[str] = None) -> str:
        """Mark execution start, return execution_id."""
        self._execution_id = execution_id or generate_execution_id()
        self._started_at = iso_timestamp()
        self._warnings = []
        return self._execution_id

    @property
    def execution_id(self) -> str:
        """Get current execution ID, generating if needed."""
        if not self._execution_id:
            self._execution_id = generate_execution_id()
        return self._execution_id

    @property
    def started_at(self) -> str:
        """Get execution start time, using now if not set."""
        if not self._started_at:
            self._started_at = iso_timestamp()
        return self._started_at

    def add_warning(self, warning: str) -> None:
        """Add a warning to be included in summary."""
        self._warnings.append(warning)

    def write_summary(
        self,
        status: ExecutionStatus = ExecutionStatus.SUCCESS,
        duration_secs: float = 0.0,
        tasks_total: int = 0,
        tasks_completed: int = 0,
        tasks_failed: int = 0,
        tasks_skipped: int = 0,
        changed_files: Optional[List[str]] = None,
        tests_passed: int = 0,
        tests_failed: int = 0,
        coverage_pct: float = 0.0,
        error: Optional[ExecutionError] = None,
        next_action: Optional[NextAction] = None,
    ) -> ExecutionSummary:
        """Write execution summary to file per ADR-013 spec."""
        completed_at = iso_timestamp()

        # Determine next_action based on status if not provided
        if next_action is None:
            if status == ExecutionStatus.SUCCESS:
                next_action = NextAction.CONTINUE
            elif status == ExecutionStatus.PARTIAL:
                next_action = NextAction.REVIEW_NEEDED
            else:
                next_action = NextAction.BLOCKED

        summary = ExecutionSummary(
            execution_id=self.execution_id,
            status=status,
            started_at=self.started_at,
            completed_at=completed_at,
            duration_secs=duration_secs,
            tasks=TaskCounts(
                total=tasks_total,
                completed=tasks_completed,
                failed=tasks_failed,
                skipped=tasks_skipped,
            ),
            changed_files=changed_files or [],
            test_results=TestResults(
                passed=tests_passed,
                failed=tests_failed,
                coverage_pct=coverage_pct,
            ),
            error=error,
            next_action=next_action,
            warnings=self._warnings.copy(),
        )

        self.summary_file.parent.mkdir(parents=True, exist_ok=True)
        self.summary_file.write_text(
            json.dumps(summary.to_dict(), indent=2), encoding="utf-8"
        )

        return summary

    def read_summary(self) -> Optional[Dict[str, Any]]:
        """Read existing summary from file."""
        if not self.summary_file.exists():
            return None
        return json.loads(self.summary_file.read_text(encoding="utf-8"))