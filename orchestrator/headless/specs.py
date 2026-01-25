"""
Headless Factory specifications per ADR-013.

Defines the summary.json schema and lock file protocol for file-driven execution.
"""
from typing import Final, Dict, Any, List, Optional
from dataclasses import dataclass, field
from enum import Enum


class ExecutionStatus(str, Enum):
    """Valid execution status values for summary.json."""
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"
    TIMEOUT = "TIMEOUT"


class NextAction(str, Enum):
    """Valid next_action values for summary.json."""
    CONTINUE = "CONTINUE"
    REVIEW_NEEDED = "REVIEW_NEEDED"
    BLOCKED = "BLOCKED"


@dataclass
class TaskCounts:
    """Task execution counts."""
    total: int = 0
    completed: int = 0
    failed: int = 0
    skipped: int = 0


@dataclass
class TestResults:
    """Test execution results."""
    passed: int = 0
    failed: int = 0
    coverage_pct: float = 0.0


@dataclass
class ExecutionError:
    """Error details for failed executions."""
    task_id: str
    stage: str
    message: str
    details: Optional[str] = None


@dataclass
class ExecutionSummary:
    """Complete execution summary per ADR-013 spec."""
    execution_id: str
    status: ExecutionStatus
    started_at: str  # ISO timestamp
    completed_at: str  # ISO timestamp
    duration_secs: float
    tasks: TaskCounts
    changed_files: List[str] = field(default_factory=list)
    test_results: TestResults = field(default_factory=TestResults)
    error: Optional[ExecutionError] = None
    next_action: NextAction = NextAction.CONTINUE
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        result = {
            "execution_id": self.execution_id,
            "status": self.status.value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_secs": self.duration_secs,
            "tasks": {
                "total": self.tasks.total,
                "completed": self.tasks.completed,
                "failed": self.tasks.failed,
                "skipped": self.tasks.skipped,
            },
            "changed_files": self.changed_files,
            "test_results": {
                "passed": self.test_results.passed,
                "failed": self.test_results.failed,
                "coverage_pct": self.test_results.coverage_pct,
            },
            "error": None,
            "next_action": self.next_action.value,
        }
        if self.error:
            result["error"] = {
                "task_id": self.error.task_id,
                "stage": self.error.stage,
                "message": self.error.message,
                "details": self.error.details,
            }
        if self.warnings:
            result["warnings"] = self.warnings
        return result


@dataclass
class LockFileContent:
    """Lock file content per ADR-013 spec."""
    execution_id: str
    started_at: str  # ISO timestamp
    task_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "execution_id": self.execution_id,
            "started_at": self.started_at,
            "task_id": self.task_id,
        }


# JSON Schema for validation (optional, matches dataclass above)
SUMMARY_JSON_SCHEMA: Final[Dict[str, Any]] = {
    "type": "object",
    "properties": {
        "execution_id": {"type": "string"},
        "status": {"type": "string", "enum": ["SUCCESS", "FAILED", "PARTIAL", "TIMEOUT"]},
        "started_at": {"type": "string", "format": "date-time"},
        "completed_at": {"type": "string", "format": "date-time"},
        "duration_secs": {"type": "number"},
        "tasks": {
            "type": "object",
            "properties": {
                "total": {"type": "integer"},
                "completed": {"type": "integer"},
                "failed": {"type": "integer"},
                "skipped": {"type": "integer"},
            },
            "required": ["total", "completed", "failed", "skipped"],
        },
        "changed_files": {"type": "array", "items": {"type": "string"}},
        "test_results": {
            "type": "object",
            "properties": {
                "passed": {"type": "integer"},
                "failed": {"type": "integer"},
                "coverage_pct": {"type": "number"},
            },
            "required": ["passed", "failed", "coverage_pct"],
        },
        "error": {
            "type": ["object", "null"],
            "properties": {
                "task_id": {"type": "string"},
                "stage": {"type": "string"},
                "message": {"type": "string"},
                "details": {"type": ["string", "null"]},
            },
        },
        "next_action": {"type": "string", "enum": ["CONTINUE", "REVIEW_NEEDED", "BLOCKED"]},
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "execution_id", "status", "started_at", "completed_at",
        "duration_secs", "tasks", "changed_files", "test_results", "next_action"
    ],
}

LOCK_JSON_SCHEMA: Final[Dict[str, Any]] = {
    "type": "object",
    "properties": {
        "execution_id": {"type": "string"},
        "started_at": {"type": "string", "format": "date-time"},
        "task_id": {"type": ["string", "null"]},
    },
    "required": ["execution_id", "started_at"],
}

# Constants
LOCK_FILE_PATH: Final[str] = ".claude/northstar.lock"
SUMMARY_FILE_PATH: Final[str] = ".claude/summary.json"
DEFAULT_LOCK_STALE_MINS: Final[int] = 120
DEFAULT_HARD_TIMEOUT_MINS: Final[int] = 60
DEFAULT_STAGE_TIMEOUT_MINS: Final[int] = 15