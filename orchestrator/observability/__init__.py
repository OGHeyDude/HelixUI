"""Observability module for H-Claude Orchestrator.

Provides metrics collection, health checks, monitoring, and reporting
for the execution pipeline.

Components:
- health: System health checks (hc doctor)
- watchdog: Stuck task detection and resource monitoring
- metrics: Task duration, stage timing, execution metrics
- reporter: Report generation (hc report)
- activity: Activity tracking for agent work visibility
- (Future) monitor: Live dashboard (hc monitor)

See ADR-008 for architectural decisions.
"""

from orchestrator.observability.health import (
    CheckResult,
    HealthReport,
    HealthChecker,
)
from orchestrator.observability.watchdog import Alert, Watchdog
from orchestrator.observability.metrics import (
    TaskMetrics,
    MetricsSummary,
    MetricsCollector,
    LatencyStats,
)
from orchestrator.observability.reporter import (
    ExecutionReport,
    Reporter,
)
from orchestrator.observability.events import (
    EventType,
    ExecutionEvent,
    EventEmitter,
    emit,
    emit_async,
    subscribe,
    subscribe_sync,
    get_recent_events,
    emit_execution_start,
    emit_execution_end,
    emit_stage_start,
    emit_stage_end,
    emit_stage_progress,
    emit_tdd_retry,
    emit_error,
    emit_queue_update,
)
from orchestrator.observability.activity import (
    ActivityEvent,
    ActivityTracker,
    get_activity_tracker,
    reset_activity_tracker,
)

__all__ = [
    # Health checks (hc doctor)
    "CheckResult",
    "HealthReport",
    "HealthChecker",
    # Watchdog
    "Alert",
    "Watchdog",
    # Metrics
    "TaskMetrics",
    "MetricsSummary",
    "MetricsCollector",
    "LatencyStats",
    # Reporter
    "ExecutionReport",
    "Reporter",
    # Events (SSE streaming)
    "EventType",
    "ExecutionEvent",
    "EventEmitter",
    "emit",
    "emit_async",
    "subscribe",
    "subscribe_sync",
    "get_recent_events",
    "emit_execution_start",
    "emit_execution_end",
    "emit_stage_start",
    "emit_stage_end",
    "emit_stage_progress",
    "emit_tdd_retry",
    "emit_error",
    "emit_queue_update",
    # Activity tracking
    "ActivityEvent",
    "ActivityTracker",
    "get_activity_tracker",
    "reset_activity_tracker",
]
