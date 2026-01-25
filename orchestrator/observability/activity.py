"""Activity tracking for agent work visibility.

Provides real-time activity feed via SSE.
Uses existing EventEmitter for broadcast.
"""

import uuid
from collections import deque
from dataclasses import dataclass, asdict, field
from datetime import datetime
from typing import Optional, List

from .events import EventEmitter, EventType


@dataclass
class ActivityEvent:
    """A tracked activity from orchestrator agents."""

    id: str
    request_id: str
    execution_id: Optional[str] = None
    task_id: Optional[str] = None

    model: str = ""
    agent_role: str = ""
    phase: str = ""

    started_at: str = ""
    ended_at: Optional[str] = None
    duration_ms: Optional[int] = None

    status: str = "running"  # running, success, failed
    result_summary: Optional[str] = None
    error: Optional[str] = None

    target_file: Optional[str] = None
    doc_links: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to dict for JSON serialization."""
        return asdict(self)


class ActivityTracker:
    """Tracks agent activity and emits events."""

    def __init__(self, max_history: int = 100):
        self._history: deque[ActivityEvent] = deque(maxlen=max_history)
        self._active: dict[str, ActivityEvent] = {}
        self._emitter = EventEmitter()

    def start(
        self,
        request_id: str,
        model: str,
        agent_role: str,
        phase: str,
        execution_id: Optional[str] = None,
        task_id: Optional[str] = None,
        target_file: Optional[str] = None,
        doc_links: Optional[List[str]] = None,
    ) -> str:
        """Start tracking an activity. Returns activity ID."""
        activity_id = f"act_{uuid.uuid4().hex[:8]}"
        event = ActivityEvent(
            id=activity_id,
            request_id=request_id,
            execution_id=execution_id,
            task_id=task_id,
            model=model,
            agent_role=agent_role,
            phase=phase,
            started_at=datetime.now().isoformat(),
            target_file=target_file,
            doc_links=doc_links or [],
        )

        self._active[activity_id] = event
        self._emit("activity_start", event)

        return activity_id

    def complete(
        self,
        activity_id: str,
        success: bool = True,
        result_summary: Optional[str] = None,
        error: Optional[str] = None,
    ) -> Optional[ActivityEvent]:
        """Complete an activity. Returns the completed event or None."""
        if activity_id not in self._active:
            return None

        event = self._active.pop(activity_id)
        event.ended_at = datetime.now().isoformat()
        event.status = "success" if success else "failed"
        event.result_summary = result_summary[:200] if result_summary else None
        event.error = error[:500] if error else None

        # Calculate duration
        try:
            start = datetime.fromisoformat(event.started_at)
            end = datetime.fromisoformat(event.ended_at)
            event.duration_ms = int((end - start).total_seconds() * 1000)
        except (ValueError, TypeError):
            event.duration_ms = None

        self._history.append(event)
        self._emit("activity_complete", event)

        return event

    def get_active(self) -> List[ActivityEvent]:
        """Get currently active activities."""
        return list(self._active.values())

    def get_history(self, limit: int = 50) -> List[ActivityEvent]:
        """Get recent activity history."""
        return list(self._history)[-limit:]

    def get_by_id(self, activity_id: str) -> Optional[ActivityEvent]:
        """Get activity by ID (active or completed)."""
        if activity_id in self._active:
            return self._active[activity_id]
        for event in self._history:
            if event.id == activity_id:
                return event
        return None

    def _emit(self, event_type: str, event: ActivityEvent) -> None:
        """Emit activity event via SSE."""
        try:
            etype = EventType.EXECUTION_START if event_type == "activity_start" else EventType.EXECUTION_END
            self._emitter.emit(etype, payload=event.to_dict())
        except Exception:
            pass  # Don't crash on emit failures


# Singleton
_tracker: Optional[ActivityTracker] = None


def get_activity_tracker() -> ActivityTracker:
    """Get global activity tracker."""
    global _tracker
    if _tracker is None:
        _tracker = ActivityTracker()
    return _tracker


def reset_activity_tracker() -> None:
    """Reset singleton (for testing)."""
    global _tracker
    _tracker = None
