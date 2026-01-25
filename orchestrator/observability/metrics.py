"""Metrics collection module for H-Claude Orchestrator observability.

Collects and aggregates execution metrics including:
- Task duration and stage timings
- Retry counts
- Model call counts
- Task outcomes

Persists to .claude/metrics.json for cross-session analysis.

See ADR-008 for architectural decisions.
"""

from __future__ import annotations

import fcntl
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ISO format for datetime serialization
DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def _serialize_datetime(dt: datetime) -> str:
    """Serialize datetime to ISO format string."""
    return dt.strftime(DATETIME_FORMAT)


def _deserialize_datetime(s: str) -> datetime:
    """Deserialize ISO format string to datetime."""
    # Handle both with and without microseconds
    try:
        return datetime.strptime(s, DATETIME_FORMAT)
    except ValueError:
        # Fallback for timestamps without microseconds
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


@dataclass
class TaskMetrics:
    """Metrics for a single task execution.

    Attributes:
        task_id: Unique identifier for the task.
        start_time: When the task started.
        end_time: When the task completed (None if in progress).
        stage_durations: Time spent in each stage (seconds).
        green_retries: Number of retries during TDD green phase.
        model_calls: Count of calls to each model (flash, pro, opus).
        model_latencies: Latency samples per model in milliseconds.
        final_status: Outcome status (complete, blocked, etc.).
        blocked_stage: Stage where task blocked (if applicable).
        blocked_reason: Reason for blocking (if applicable).
    """

    task_id: str
    start_time: datetime
    end_time: Optional[datetime] = None

    # Stage timings (seconds)
    # e.g., {"worktree": 4.2, "tdd_red": 22.1, "tdd_green": 48.3, ...}
    stage_durations: dict[str, float] = field(default_factory=dict)

    # Counters
    green_retries: int = 0
    model_calls: dict[str, int] = field(default_factory=dict)
    # e.g., {"flash": 3, "pro": 1, "opus": 0}

    # Latency tracking (milliseconds)
    # e.g., {"flash": [45.2, 38.1, 52.3], "pro": [125.6]}
    model_latencies: dict[str, list[float]] = field(default_factory=dict)

    # Outcome
    final_status: str = ""
    blocked_stage: Optional[str] = None
    blocked_reason: Optional[str] = None
    reality_verified: Optional[bool] = None

    @property
    def total_duration(self) -> float:
        """Total task duration in seconds.

        Returns current elapsed time if task is still in progress.
        """
        if self.end_time is None:
            return (datetime.now() - self.start_time).total_seconds()
        return (self.end_time - self.start_time).total_seconds()

    def to_dict(self) -> dict:
        """Convert to JSON-serializable dictionary."""
        return {
            "task_id": self.task_id,
            "start_time": _serialize_datetime(self.start_time),
            "end_time": _serialize_datetime(self.end_time) if self.end_time else None,
            "stage_durations": self.stage_durations,
            "green_retries": self.green_retries,
            "model_calls": self.model_calls,
            "model_latencies": self.model_latencies,
            "final_status": self.final_status,
            "blocked_stage": self.blocked_stage,
            "blocked_reason": self.blocked_reason,
            "reality_verified": self.reality_verified,
            "total_duration": self.total_duration,
        }

    @classmethod
    def from_dict(cls, data: dict) -> TaskMetrics:
        """Create TaskMetrics from dictionary."""
        return cls(
            task_id=data["task_id"],
            start_time=_deserialize_datetime(data["start_time"]),
            end_time=_deserialize_datetime(data["end_time"]) if data.get("end_time") else None,
            stage_durations=data.get("stage_durations", {}),
            green_retries=data.get("green_retries", 0),
            model_calls=data.get("model_calls", {}),
            model_latencies=data.get("model_latencies", {}),
            final_status=data.get("final_status", ""),
            blocked_stage=data.get("blocked_stage"),
            blocked_reason=data.get("blocked_reason"),
            reality_verified=data.get("reality_verified"),
        )


@dataclass
class LatencyStats:
    """Latency statistics for a model.

    Attributes:
        avg_ms: Average latency in milliseconds.
        p95_ms: 95th percentile latency in milliseconds.
        min_ms: Minimum latency in milliseconds.
        max_ms: Maximum latency in milliseconds.
        sample_count: Number of latency samples.
    """

    avg_ms: float
    p95_ms: float
    min_ms: float
    max_ms: float
    sample_count: int

    def to_dict(self) -> dict:
        """Convert to JSON-serializable dictionary."""
        return {
            "avg_ms": round(self.avg_ms, 2),
            "p95_ms": round(self.p95_ms, 2),
            "min_ms": round(self.min_ms, 2),
            "max_ms": round(self.max_ms, 2),
            "sample_count": self.sample_count,
        }


@dataclass
class MetricsSummary:
    """Aggregate statistics from execution.

    Attributes:
        total_tasks: Total number of tasks processed.
        completed_tasks: Number of tasks completed successfully.
        blocked_tasks: Number of tasks that blocked.
        avg_task_duration: Average task duration in seconds.
        avg_stage_durations: Average duration per stage.
        total_retries: Total retry attempts across all tasks.
        model_call_counts: Aggregate model call counts.
        model_latency_stats: Latency statistics per model.
    """

    total_tasks: int
    completed_tasks: int
    blocked_tasks: int
    avg_task_duration: float
    avg_stage_durations: dict[str, float]
    total_retries: int
    model_call_counts: dict[str, int]
    model_latency_stats: dict[str, LatencyStats] = field(default_factory=dict)
    reality_metric: float = 0.0

    def to_dict(self) -> dict:
        """Convert to JSON-serializable dictionary."""
        return {
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "blocked_tasks": self.blocked_tasks,
            "avg_task_duration": round(self.avg_task_duration, 2),
            "avg_stage_durations": {
                k: round(v, 2) for k, v in self.avg_stage_durations.items()
            },
            "total_retries": self.total_retries,
            "model_call_counts": self.model_call_counts,
            "reality_metric": round(self.reality_metric, 2),
            "model_latency_stats": {
                k: v.to_dict() for k, v in self.model_latency_stats.items()
            },
        }


class MetricsCollector:
    """Collect and aggregate execution metrics.

    Persists to .claude/metrics.json for cross-session analysis.

    Example:
        collector = MetricsCollector()
        collector.start_task("TASK-001")
        collector.start_stage("TASK-001", "worktree")
        # ... execute stage ...
        collector.end_stage("TASK-001", "worktree")
        collector.end_task("TASK-001", "complete")

        summary = collector.get_summary()
        print(f"Average duration: {summary.avg_task_duration}s")
    """

    METRICS_FILE = ".claude/metrics.json"
    DEFAULT_MAX_HISTORY = 1000  # Maximum completed tasks to retain
    DEFAULT_SAVE_DEBOUNCE_MS = 500  # Debounce interval for saves
    RETRY_STAGES = frozenset({"green", "tdd_green"})  # Stages that count as retries

    def __init__(
        self,
        metrics_path: Optional[str] = None,
        max_history: Optional[int] = None,
        save_debounce_ms: Optional[int] = None,
        retry_stages: Optional[set[str]] = None,
    ) -> None:
        """Initialize MetricsCollector.

        Args:
            metrics_path: Path to metrics JSON file. Defaults to .claude/metrics.json.
            max_history: Maximum completed tasks to retain. Defaults to 1000.
            save_debounce_ms: Debounce interval for saves in milliseconds. Defaults to 500.
                              Set to 0 to disable debouncing (saves immediately).
            retry_stages: Set of stage names that count for retry tracking.
                          Defaults to {"green", "tdd_green"}.
        """
        self.metrics_path = Path(metrics_path or self.METRICS_FILE)
        self.max_history = max_history if max_history is not None else self.DEFAULT_MAX_HISTORY
        self.save_debounce_ms = save_debounce_ms if save_debounce_ms is not None else self.DEFAULT_SAVE_DEBOUNCE_MS
        self.retry_stages = retry_stages if retry_stages is not None else set(self.RETRY_STAGES)
        self._current_tasks: dict[str, TaskMetrics] = {}
        self._stage_starts: dict[str, datetime] = {}  # "task_id:stage" -> start time
        self._completed: list[TaskMetrics] = []
        # Debounce state
        self._save_pending = False
        self._save_timer: Optional[threading.Timer] = None
        self._save_lock = threading.Lock()
        self._load_existing()

    def _load_existing(self) -> None:
        """Load existing metrics from file.

        Handles missing/corrupt file gracefully.
        """
        if not self.metrics_path.exists():
            logger.debug(f"Metrics file not found: {self.metrics_path}")
            return

        try:
            with open(self.metrics_path, "r") as f:
                data = json.load(f)

            # Load completed tasks from history
            for task_data in data.get("completed_tasks", []):
                try:
                    self._completed.append(TaskMetrics.from_dict(task_data))
                except (KeyError, ValueError) as e:
                    logger.warning(f"Skipping corrupt task metrics: {e}")

            # Load any in-progress tasks (for recovery scenarios)
            for task_data in data.get("in_progress_tasks", []):
                try:
                    metrics = TaskMetrics.from_dict(task_data)
                    self._current_tasks[metrics.task_id] = metrics
                except (KeyError, ValueError) as e:
                    logger.warning(f"Skipping corrupt in-progress metrics: {e}")

            logger.info(f"Loaded {len(self._completed)} historical task metrics")

        except json.JSONDecodeError as e:
            logger.warning(f"Corrupt metrics file, starting fresh: {e}")
        except Exception as e:
            logger.error(f"Failed to load metrics: {e}")

    def _save(self, force: bool = False) -> None:
        """Persist metrics to file with debouncing.

        Uses file locking for concurrent process safety.
        Creates parent directories if needed.

        Args:
            force: If True, bypass debouncing and save immediately.
        """
        if self.save_debounce_ms > 0 and not force:
            self._schedule_save()
            return
        self._do_save()

    def _schedule_save(self) -> None:
        """Schedule a debounced save operation."""
        with self._save_lock:
            self._save_pending = True
            if self._save_timer is not None:
                self._save_timer.cancel()
            self._save_timer = threading.Timer(
                self.save_debounce_ms / 1000.0,
                self._debounced_save_callback,
            )
            self._save_timer.daemon = True
            self._save_timer.start()

    def _debounced_save_callback(self) -> None:
        """Callback for debounced save timer."""
        with self._save_lock:
            self._save_pending = False
            self._save_timer = None
        self._do_save()

    def _do_save(self) -> None:
        """Perform the actual save with file locking."""
        try:
            # Ensure parent directory exists
            self.metrics_path.parent.mkdir(parents=True, exist_ok=True)

            data = {
                "last_updated": _serialize_datetime(datetime.now()),
                "completed_tasks": [m.to_dict() for m in self._completed],
                "in_progress_tasks": [m.to_dict() for m in self._current_tasks.values()],
            }

            # Write with exclusive file lock for concurrent process safety
            with open(self.metrics_path, "w") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    json.dump(data, f, indent=2)
                    f.flush()
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

            logger.debug(f"Saved metrics to {self.metrics_path}")

        except Exception as e:
            logger.error(f"Failed to save metrics: {e}")

    def flush(self) -> None:
        """Force immediate save of any pending metrics.

        Useful before process exit to ensure all data is persisted.
        """
        with self._save_lock:
            if self._save_timer is not None:
                self._save_timer.cancel()
                self._save_timer = None
            if self._save_pending:
                self._save_pending = False
        self._do_save()

    def start_task(self, task_id: str) -> None:
        """Record task start.

        Args:
            task_id: Unique identifier for the task.
        """
        if task_id in self._current_tasks:
            logger.warning(f"Task {task_id} already started, resetting metrics")

        self._current_tasks[task_id] = TaskMetrics(
            task_id=task_id,
            start_time=datetime.now(),
        )
        logger.debug(f"Started metrics for task {task_id}")
        self._save()

    def start_stage(self, task_id: str, stage: str) -> None:
        """Record stage start.

        Args:
            task_id: Task identifier.
            stage: Stage name (e.g., "worktree", "tdd_red", "tdd_green").
        """
        key = f"{task_id}:{stage}"
        self._stage_starts[key] = datetime.now()
        logger.debug(f"Started stage {stage} for task {task_id}")

    def end_stage(self, task_id: str, stage: str) -> None:
        """Record stage end, compute duration.

        Args:
            task_id: Task identifier.
            stage: Stage name.
        """
        key = f"{task_id}:{stage}"
        start_time = self._stage_starts.pop(key, None)

        if start_time is None:
            logger.warning(f"Stage {stage} for task {task_id} was not started")
            return

        duration = (datetime.now() - start_time).total_seconds()

        if task_id in self._current_tasks:
            self._current_tasks[task_id].stage_durations[stage] = duration
            logger.debug(f"Stage {stage} for task {task_id}: {duration:.2f}s")
            self._save()
        else:
            logger.warning(f"Task {task_id} not found when ending stage {stage}")

    def record_retry(self, task_id: str, stage: str) -> None:
        """Increment retry counter.

        Args:
            task_id: Task identifier.
            stage: Stage where retry occurred.
        """
        if task_id in self._current_tasks:
            # Track retries for configured stages (default: green phases)
            stage_lower = stage.lower()
            if any(retry_stage in stage_lower for retry_stage in self.retry_stages):
                self._current_tasks[task_id].green_retries += 1
            logger.debug(f"Recorded retry for task {task_id} at stage {stage}")
            self._save()
        else:
            logger.warning(f"Task {task_id} not found when recording retry")

    def record_model_call(
        self, task_id: str, model: str, latency_ms: float = 0.0
    ) -> None:
        """Record a model call with optional latency.

        Args:
            task_id: Task identifier.
            model: Model name (e.g., "flash", "pro", "opus").
            latency_ms: Request latency in milliseconds (default 0.0).
        """
        if task_id in self._current_tasks:
            metrics = self._current_tasks[task_id]
            # Increment call count
            metrics.model_calls[model] = metrics.model_calls.get(model, 0) + 1
            # Track latency if provided
            if latency_ms > 0:
                if model not in metrics.model_latencies:
                    metrics.model_latencies[model] = []
                metrics.model_latencies[model].append(latency_ms)
            logger.debug(
                f"Recorded {model} call for task {task_id}"
                + (f" (latency: {latency_ms:.1f}ms)" if latency_ms > 0 else "")
            )
            # Don't save on every model call - too frequent
        else:
            logger.warning(f"Task {task_id} not found when recording model call")

    def end_task(
        self,
        task_id: str,
        status: str,
        blocked_stage: Optional[str] = None,
        reality_verified: Optional[bool] = None,
        blocked_reason: Optional[str] = None,
    ) -> None:
        """Record task completion.

        Args:
            task_id: Task identifier.
            status: Final status (e.g., "complete", "blocked").
            blocked_stage: Stage where task blocked (if applicable).
            blocked_reason: Reason for blocking (if applicable).
        """
        if task_id not in self._current_tasks:
            logger.warning(f"Task {task_id} not found when ending")
            return

        metrics = self._current_tasks.pop(task_id)
        metrics.end_time = datetime.now()
        metrics.final_status = status
        metrics.blocked_stage = blocked_stage

        metrics.blocked_reason = blocked_reason
        metrics.reality_verified = reality_verified

        self._completed.append(metrics)
        # Prune history if over limit
        self._prune_history()
        logger.info(
            f"Task {task_id} completed: {status} "
            f"(duration: {metrics.total_duration:.2f}s)"
        )
        self._save(force=True)  # Force immediate save on task completion

    def _prune_history(self) -> None:
        """Prune completed task history if over max_history limit.

        Removes oldest entries first (FIFO).
        """
        if self.max_history <= 0:
            return  # No limit
        overflow = len(self._completed) - self.max_history
        if overflow > 0:
            self._completed = self._completed[overflow:]
            logger.debug(f"Pruned {overflow} old metrics entries (max_history={self.max_history})")

    def get_completed_tasks(self) -> list[TaskMetrics]:
        """Get all completed task metrics.

        Returns:
            List of all completed TaskMetrics (read-only copy).
        """
        return list(self._completed)

    def get_current_task(self) -> Optional[TaskMetrics]:
        """Get currently running task metrics.

        Returns:
            TaskMetrics for the first in-progress task, or None if no tasks running.
        """
        if not self._current_tasks:
            return None
        # Return first (and typically only) in-progress task
        return next(iter(self._current_tasks.values()))

    def get_task_metrics(self, task_id: str) -> Optional[TaskMetrics]:
        """Get metrics for a specific task.

        Args:
            task_id: Task identifier.

        Returns:
            TaskMetrics if found (in current or completed), None otherwise.
        """
        # Check current tasks first
        if task_id in self._current_tasks:
            return self._current_tasks[task_id]

        # Check completed tasks
        for metrics in self._completed:
            if metrics.task_id == task_id:
                return metrics

        return None

    def get_summary(self) -> MetricsSummary:
        """Compute aggregate statistics.

        Returns:
            MetricsSummary with aggregated metrics across all completed tasks.
        """
        if not self._completed:
            return MetricsSummary(
                total_tasks=0,
                completed_tasks=0,
                blocked_tasks=0,
                avg_task_duration=0.0,
                avg_stage_durations={},
                total_retries=0,
                model_call_counts={},
                model_latency_stats={},
                reality_metric=0.0,
            )

        total_tasks = len(self._completed)
        completed_tasks = sum(
            1 for m in self._completed if m.final_status == "complete"
        )
        blocked_tasks = sum(
            1 for m in self._completed if m.final_status == "blocked"
        )

        # Average task duration
        total_duration = sum(m.total_duration for m in self._completed)
        avg_task_duration = total_duration / total_tasks

        # Average stage durations
        stage_totals: dict[str, float] = {}
        stage_counts: dict[str, int] = {}
        for metrics in self._completed:
            for stage, duration in metrics.stage_durations.items():
                stage_totals[stage] = stage_totals.get(stage, 0) + duration
                stage_counts[stage] = stage_counts.get(stage, 0) + 1

        avg_stage_durations = {
            stage: stage_totals[stage] / stage_counts[stage]
            for stage in stage_totals
        }

        # Total retries
        total_retries = sum(m.green_retries for m in self._completed)

        # Aggregate model calls
        model_call_counts: dict[str, int] = {}
        for metrics in self._completed:
            for model, count in metrics.model_calls.items():
                model_call_counts[model] = model_call_counts.get(model, 0) + count

        # Aggregate model latencies and compute statistics
        model_latency_stats = self._compute_latency_stats()
 
        # Reality Metric (Functional Verification Success Rate)
        verified_tasks = [m for m in self._completed if m.reality_verified is not None]
        reality_metric = (sum(1 for m in verified_tasks if m.reality_verified is True) / len(verified_tasks)) * 100 if verified_tasks else 0.0

        return MetricsSummary(
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            blocked_tasks=blocked_tasks,
            avg_task_duration=avg_task_duration,
            avg_stage_durations=avg_stage_durations,
            total_retries=total_retries,
            model_call_counts=model_call_counts,
            model_latency_stats=model_latency_stats,
            reality_metric=reality_metric,
        )

    def _compute_latency_stats(self) -> dict[str, LatencyStats]:
        """Compute latency statistics per model from completed tasks.

        Returns:
            Dictionary mapping model name to LatencyStats.
        """
        # Collect all latency samples per model
        all_latencies: dict[str, list[float]] = {}
        for metrics in self._completed:
            for model, latencies in metrics.model_latencies.items():
                if model not in all_latencies:
                    all_latencies[model] = []
                all_latencies[model].extend(latencies)

        # Compute stats for each model
        stats: dict[str, LatencyStats] = {}
        for model, latencies in all_latencies.items():
            if not latencies:
                continue
            sorted_latencies = sorted(latencies)
            n = len(sorted_latencies)
            # P95 index: for n samples, p95 is at index ceil(0.95 * n) - 1
            p95_idx = min(int(0.95 * n), n - 1)
            stats[model] = LatencyStats(
                avg_ms=sum(sorted_latencies) / n,
                p95_ms=sorted_latencies[p95_idx],
                min_ms=sorted_latencies[0],
                max_ms=sorted_latencies[-1],
                sample_count=n,
            )
        return stats

    def export_json(self) -> dict:
        """Export all metrics as JSON-serializable dict.

        Returns:
            Dictionary containing all metrics data suitable for JSON serialization.
        """
        return {
            "last_updated": _serialize_datetime(datetime.now()),
            "summary": self.get_summary().to_dict(),
            "completed_tasks": [m.to_dict() for m in self._completed],
            "in_progress_tasks": [m.to_dict() for m in self._current_tasks.values()],
        }

    def clear_history(self, before: Optional[datetime] = None) -> int:
        """Clear historical metrics.

        Args:
            before: Optional datetime to clear metrics older than.
                    If None, clears all completed metrics.

        Returns:
            Number of metrics entries cleared.
        """
        if before is None:
            count = len(self._completed)
            self._completed = []
        else:
            original_count = len(self._completed)
            self._completed = [
                m for m in self._completed
                if m.end_time and m.end_time >= before
            ]
            count = original_count - len(self._completed)

        self._save()
        logger.info(f"Cleared {count} historical metrics entries")
        return count

    # DNA Observability Metrics (ADR-008)

    def record_dna_check(
        self,
        task_id: str,
        check_type: str,
        passed: bool,
        duration_secs: float,
        matched_goal: Optional[str] = None,
        drift_reason: Optional[str] = None,
    ) -> None:
        """Record a DNA validation check result.

        Args:
            task_id: Task being validated.
            check_type: Type of check ("lineage", "queue_dna", "merge_gate").
            passed: Whether the check passed.
            duration_secs: Time taken for the check.
            matched_goal: Goal ID matched (if lineage check passed).
            drift_reason: Reason for drift (if check failed).
        """
        dna_entry = {
            "timestamp": _serialize_datetime(datetime.now()),
            "task_id": task_id,
            "check_type": check_type,
            "passed": passed,
            "duration_secs": round(duration_secs, 3),
            "matched_goal": matched_goal,
            "drift_reason": drift_reason,
        }

        # Load existing DNA metrics
        dna_metrics = self._load_dna_metrics()

        # Append new entry
        dna_metrics["checks"].append(dna_entry)

        # Update counters
        dna_metrics["counters"]["total_checks"] += 1
        if passed:
            dna_metrics["counters"]["lineage_validated"] += 1
        else:
            dna_metrics["counters"]["drift_detected"] += 1

        # Track duration stats
        dna_metrics["duration_samples"].append(duration_secs)
        # Keep only last 100 samples for stats
        if len(dna_metrics["duration_samples"]) > 100:
            dna_metrics["duration_samples"] = dna_metrics["duration_samples"][-100:]

        self._save_dna_metrics(dna_metrics)
        logger.debug(f"Recorded DNA check: {check_type} for {task_id} - {'PASS' if passed else 'FAIL'}")

    def _load_dna_metrics(self) -> dict:
        """Load DNA metrics from metrics file."""
        if not self.metrics_path.exists():
            return self._empty_dna_metrics()

        try:
            with open(self.metrics_path, "r") as f:
                data = json.load(f)
            return data.get("dna_metrics", self._empty_dna_metrics())
        except (json.JSONDecodeError, IOError):
            return self._empty_dna_metrics()

    def _empty_dna_metrics(self) -> dict:
        """Return empty DNA metrics structure."""
        return {
            "counters": {
                "total_checks": 0,
                "lineage_validated": 0,
                "drift_detected": 0,
            },
            "checks": [],
            "duration_samples": [],
        }

    def _save_dna_metrics(self, dna_metrics: dict) -> None:
        """Save DNA metrics to metrics file."""
        try:
            self.metrics_path.parent.mkdir(parents=True, exist_ok=True)

            # Load existing file or create new
            if self.metrics_path.exists():
                with open(self.metrics_path, "r") as f:
                    data = json.load(f)
            else:
                data = {}

            # Update DNA metrics section
            data["dna_metrics"] = dna_metrics
            data["last_updated"] = _serialize_datetime(datetime.now())

            # Write with file locking
            with open(self.metrics_path, "w") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    json.dump(data, f, indent=2)
                    f.flush()
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)

        except Exception as e:
            logger.error(f"Failed to save DNA metrics: {e}")

    def get_dna_summary(self) -> dict:
        """Get DNA validation summary statistics.

        Returns:
            Dictionary with DNA check statistics.
        """
        dna_metrics = self._load_dna_metrics()
        counters = dna_metrics["counters"]
        duration_samples = dna_metrics["duration_samples"]

        # Compute duration stats
        if duration_samples:
            avg_duration = sum(duration_samples) / len(duration_samples)
            sorted_samples = sorted(duration_samples)
            p95_idx = min(int(0.95 * len(sorted_samples)), len(sorted_samples) - 1)
            p95_duration = sorted_samples[p95_idx]
        else:
            avg_duration = 0.0
            p95_duration = 0.0

        return {
            "total_checks": counters["total_checks"],
            "lineage_validated": counters["lineage_validated"],
            "drift_detected": counters["drift_detected"],
            "pass_rate": (
                counters["lineage_validated"] / counters["total_checks"] * 100
                if counters["total_checks"] > 0 else 0.0
            ),
            "avg_duration_secs": round(avg_duration, 3),
            "p95_duration_secs": round(p95_duration, 3),
        }
