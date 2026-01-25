"""CircuitBreaker - Trip on repeated failures with disk persistence.

Per ADR-023: Circuit Breaker must persist state to disk to survive Orchestrator
restarts. Without this, a crash after 2 failures would reset the counter,
missing the pattern when the 3rd failure occurs after restart.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_STATE_FILE = ".claude/circuit_state.json"
DEFAULT_FAILURE_WINDOW_HOURS = 1
DEFAULT_FAILURE_THRESHOLD = 3
DEFAULT_CONSECUTIVE_THRESHOLD = 5


@dataclass
class FailureRecord:
    """Single failure event."""
    task_id: str
    timestamp: datetime
    error_type: str

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "timestamp": self.timestamp.isoformat(),
            "error_type": self.error_type,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FailureRecord":
        return cls(
            task_id=data["task_id"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            error_type=data["error_type"],
        )


@dataclass
class CircuitState:
    """Circuit breaker state with failure tracking."""
    failures_by_type: dict[str, list[FailureRecord]] = field(default_factory=dict)
    consecutive_failures: int = 0
    last_failure: Optional[datetime] = None
    paused: bool = False
    pause_reason: Optional[str] = None
    pause_started_at: Optional[datetime] = None

    def add_failure(self, error_type: str, task_id: str, timestamp: datetime) -> None:
        """Track a new failure."""
        record = FailureRecord(task_id=task_id, timestamp=timestamp, error_type=error_type)

        if error_type not in self.failures_by_type:
            self.failures_by_type[error_type] = []
        self.failures_by_type[error_type].append(record)

        self.consecutive_failures += 1
        self.last_failure = timestamp

    def record_success(self) -> None:
        """Record a successful task - resets consecutive counter."""
        self.consecutive_failures = 0

    def prune(self, window: timedelta) -> "CircuitState":
        """Remove failures outside the time window."""
        cutoff = datetime.now() - window

        pruned_by_type = {}
        for error_type, failures in self.failures_by_type.items():
            recent = [f for f in failures if f.timestamp > cutoff]
            if recent:
                pruned_by_type[error_type] = recent

        self.failures_by_type = pruned_by_type
        return self

    def to_dict(self) -> dict:
        """Serialize to JSON-compatible dict."""
        return {
            "failures_by_type": {
                error_type: [f.to_dict() for f in failures]
                for error_type, failures in self.failures_by_type.items()
            },
            "consecutive_failures": self.consecutive_failures,
            "last_failure": self.last_failure.isoformat() if self.last_failure else None,
            "paused": self.paused,
            "pause_reason": self.pause_reason,
            "pause_started_at": self.pause_started_at.isoformat() if self.pause_started_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CircuitState":
        """Deserialize from dict."""
        failures_by_type = {}
        for error_type, failures in data.get("failures_by_type", {}).items():
            failures_by_type[error_type] = [
                FailureRecord.from_dict(f) for f in failures
            ]

        last_failure = None
        if data.get("last_failure"):
            last_failure = datetime.fromisoformat(data["last_failure"])

        pause_started = None
        if data.get("pause_started_at"):
            pause_started = datetime.fromisoformat(data["pause_started_at"])

        return cls(
            failures_by_type=failures_by_type,
            consecutive_failures=data.get("consecutive_failures", 0),
            last_failure=last_failure,
            paused=data.get("paused", False),
            pause_reason=data.get("pause_reason"),
            pause_started_at=pause_started,
        )


class CircuitBreaker:
    """Pause execution on repeated failures. State persists to disk.

    Per ADR-023:
    - Triggers pause when same error type occurs 3+ times in 1 hour
    - Triggers pause when 5+ consecutive task failures (any type)
    - Resume via explicit acknowledgment or auto-resume after 4 hours
    """

    def __init__(
        self,
        state_file: str = DEFAULT_STATE_FILE,
        failure_window_hours: float = DEFAULT_FAILURE_WINDOW_HOURS,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        consecutive_threshold: int = DEFAULT_CONSECUTIVE_THRESHOLD,
        auto_resume_hours: float = 4.0,
    ):
        self.state_file = Path(state_file)
        self.failure_window = timedelta(hours=failure_window_hours)
        self.failure_threshold = failure_threshold
        self.consecutive_threshold = consecutive_threshold
        self.auto_resume_hours = auto_resume_hours
        self.state = self._load_state()

    def _load_state(self) -> CircuitState:
        """Load state from disk, or initialize fresh."""
        if self.state_file.exists():
            try:
                data = json.loads(self.state_file.read_text())
                state = CircuitState.from_dict(data)
                # Prune failures outside window
                state.prune(self.failure_window)
                return state
            except Exception as e:
                logger.warning(f"Circuit state corrupt, resetting: {e}")
        return CircuitState()

    def _save_state(self) -> None:
        """Persist state to disk after every change."""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.state.to_dict(), indent=2))

    def record_failure(self, error_type: str, task_id: str) -> None:
        """Track failure by type. Persists immediately."""
        self.state.add_failure(error_type, task_id, datetime.now())
        self._save_state()
        logger.info(f"Circuit breaker: recorded failure for {task_id} ({error_type})")

    def record_success(self, task_id: str) -> None:
        """Track success - resets consecutive counter. Persists immediately."""
        self.state.record_success()
        self._save_state()
        logger.debug(f"Circuit breaker: recorded success for {task_id}")

    def should_pause(self) -> tuple[bool, Optional[str]]:
        """Check if threshold exceeded. Returns (pause, reason).

        Also checks for auto-resume if paused for too long.
        """
        # Check auto-resume first
        if self.state.paused and self.state.pause_started_at:
            elapsed = datetime.now() - self.state.pause_started_at
            if elapsed > timedelta(hours=self.auto_resume_hours):
                logger.info(f"Circuit breaker: auto-resuming after {self.auto_resume_hours}h")
                self.state.paused = False
                self.state.pause_reason = None
                self.state.pause_started_at = None
                self._save_state()

        # If already paused, return current state
        if self.state.paused:
            return True, self.state.pause_reason

        # Prune old failures first
        self.state.prune(self.failure_window)

        # Check thresholds - same error type
        for error_type, failures in self.state.failures_by_type.items():
            if len(failures) >= self.failure_threshold:
                reason = f"{error_type} ({len(failures)}x in last hour)"
                self._trigger_pause(reason)
                return True, reason

        # Check consecutive failures (any type)
        if self.state.consecutive_failures >= self.consecutive_threshold:
            reason = f"{self.state.consecutive_failures} consecutive failures"
            self._trigger_pause(reason)
            return True, reason

        return False, None

    def _trigger_pause(self, reason: str) -> None:
        """Internal: mark circuit as paused."""
        self.state.paused = True
        self.state.pause_reason = reason
        self.state.pause_started_at = datetime.now()
        self._save_state()
        logger.warning(f"Circuit breaker TRIPPED: {reason}")

    def acknowledge(self) -> None:
        """HD acknowledges, resume execution. Clears state."""
        self.state = CircuitState()
        self._save_state()
        logger.info("Circuit breaker: acknowledged, state cleared")

    def reset(self) -> None:
        """Alias for acknowledge - resume execution."""
        self.acknowledge()

    def trip(self, reason: str) -> None:
        """Manually trip the circuit breaker."""
        self._trigger_pause(f"Manual: {reason}")

    def get_status(self) -> dict:
        """Get current circuit breaker status."""
        total_failures = sum(
            len(failures) for failures in self.state.failures_by_type.items()
        )

        return {
            "paused": self.state.paused,
            "pause_reason": self.state.pause_reason,
            "pause_started_at": self.state.pause_started_at.isoformat() if self.state.pause_started_at else None,
            "consecutive_failures": self.state.consecutive_failures,
            "failure_types": list(self.state.failures_by_type.keys()),
            "total_failures_in_window": total_failures,
            "threshold_same_type": self.failure_threshold,
            "threshold_consecutive": self.consecutive_threshold,
        }

    def get_failure_summary(self) -> str:
        """Get human-readable failure summary."""
        if not self.state.failures_by_type:
            return "No failures recorded"

        lines = ["Failures in last hour:"]
        for error_type, failures in self.state.failures_by_type.items():
            task_ids = [f.task_id for f in failures[-5:]]  # Last 5
            lines.append(f"  {error_type}: {len(failures)}x (tasks: {', '.join(task_ids)})")

        if self.state.consecutive_failures > 0:
            lines.append(f"Consecutive failures: {self.state.consecutive_failures}")

        return "\n".join(lines)
