"""Event emitter for live execution streaming per ADR-008.

Provides real-time execution events via Server-Sent Events (SSE).
Events are broadcast to all connected clients for live dashboard updates.

Event Types:
- execution_start: Pipeline started for a task
- execution_end: Pipeline completed (success or failure)
- stage_start: Individual stage began
- stage_end: Individual stage completed
- stage_progress: Progress update within a stage
- error: Error occurred during execution
- heartbeat: Keep-alive for SSE connections

Usage:
    from orchestrator.observability.events import emit, subscribe

    # Emit from pipeline stages
    emit("stage_start", {"task_id": "T-001", "stage": "tdd"})

    # Subscribe in API endpoint
    async for event in subscribe():
        yield event
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, AsyncIterator, Callable, Optional
from queue import Queue, Empty
from collections import deque

logger = logging.getLogger(__name__)


class EventType(str, Enum):
    """Event types for execution streaming."""

    # Execution lifecycle
    EXECUTION_START = "execution_start"
    EXECUTION_END = "execution_end"

    # Stage lifecycle
    STAGE_START = "stage_start"
    STAGE_END = "stage_end"
    STAGE_PROGRESS = "stage_progress"

    # TDD-specific
    TDD_CYCLE_START = "tdd_cycle_start"
    TDD_CYCLE_END = "tdd_cycle_end"
    TDD_RETRY = "tdd_retry"

    # QA-specific
    QA_REVIEW_START = "qa_review_start"
    QA_REVIEW_END = "qa_review_end"

    # Errors and alerts
    ERROR = "error"
    WARNING = "warning"
    ESCALATION = "escalation"

    # System
    HEARTBEAT = "heartbeat"
    DAEMON_STATUS = "daemon_status"
    QUEUE_UPDATE = "queue_update"


@dataclass
class ExecutionEvent:
    """A single execution event."""

    event_type: str
    data: dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    task_id: Optional[str] = None
    stage: Optional[str] = None

    def to_sse(self) -> str:
        """Format for Server-Sent Events."""
        payload = {
            "type": self.event_type,
            "timestamp": self.timestamp,
            "data": self.data,
        }
        if self.task_id:
            payload["task_id"] = self.task_id
        if self.stage:
            payload["stage"] = self.stage
        return json.dumps(payload)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        result = {
            "type": self.event_type,
            "timestamp": self.timestamp,
            "data": self.data,
        }
        if self.task_id:
            result["task_id"] = self.task_id
        if self.stage:
            result["stage"] = self.stage
        return result


class EventEmitter:
    """Thread-safe event emitter with SSE broadcasting.

    Supports both sync and async event emission.
    Maintains a buffer of recent events for new subscribers.
    """

    _instance: Optional["EventEmitter"] = None
    _lock = threading.Lock()

    def __init__(self, buffer_size: int = 100):
        self._subscribers: list[asyncio.Queue] = []
        self._sync_subscribers: list[Queue] = []
        self._buffer: deque[ExecutionEvent] = deque(maxlen=buffer_size)
        self._lock = threading.Lock()
        self._async_lock: Optional[asyncio.Lock] = None
        self._running = True

    @classmethod
    def get_instance(cls) -> "EventEmitter":
        """Get singleton instance."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = EventEmitter()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton (for testing)."""
        with cls._lock:
            if cls._instance is not None:
                cls._instance.shutdown()
            cls._instance = None

    def _get_async_lock(self) -> asyncio.Lock:
        """Get or create async lock (must be called from async context)."""
        if self._async_lock is None:
            self._async_lock = asyncio.Lock()
        return self._async_lock

    def emit(
        self,
        event_type: str | EventType,
        data: dict[str, Any],
        task_id: Optional[str] = None,
        stage: Optional[str] = None,
    ) -> None:
        """Emit an event synchronously (thread-safe).

        Args:
            event_type: Type of event (from EventType enum or string)
            data: Event payload data
            task_id: Optional task ID this event relates to
            stage: Optional pipeline stage name
        """
        if isinstance(event_type, EventType):
            event_type = event_type.value

        event = ExecutionEvent(
            event_type=event_type,
            data=data,
            task_id=task_id,
            stage=stage,
        )

        with self._lock:
            # Add to buffer
            self._buffer.append(event)

            # Broadcast to sync subscribers
            dead_subscribers = []
            for q in self._sync_subscribers:
                try:
                    q.put_nowait(event)
                except Exception:
                    dead_subscribers.append(q)

            # Clean up dead sync subscribers
            for q in dead_subscribers:
                self._sync_subscribers.remove(q)

        # Broadcast to async subscribers (fire-and-forget)
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except Exception:
                pass

        logger.debug(f"Event emitted: {event_type} task={task_id} stage={stage}")

    async def emit_async(
        self,
        event_type: str | EventType,
        data: dict[str, Any],
        task_id: Optional[str] = None,
        stage: Optional[str] = None,
    ) -> None:
        """Emit an event asynchronously.

        Args:
            event_type: Type of event (from EventType enum or string)
            data: Event payload data
            task_id: Optional task ID this event relates to
            stage: Optional pipeline stage name
        """
        if isinstance(event_type, EventType):
            event_type = event_type.value

        event = ExecutionEvent(
            event_type=event_type,
            data=data,
            task_id=task_id,
            stage=stage,
        )

        async with self._get_async_lock():
            self._buffer.append(event)

        # Broadcast to all async subscribers
        for q in list(self._subscribers):
            try:
                await q.put(event)
            except Exception:
                pass

        logger.debug(f"Event emitted (async): {event_type} task={task_id} stage={stage}")

    async def subscribe(
        self,
        include_buffer: bool = True,
    ) -> AsyncIterator[ExecutionEvent]:
        """Subscribe to events (async generator).

        Args:
            include_buffer: If True, yield buffered events first

        Yields:
            ExecutionEvent instances as they occur
        """
        queue: asyncio.Queue[ExecutionEvent] = asyncio.Queue()
        self._subscribers.append(queue)

        try:
            # Yield buffered events first
            if include_buffer:
                for event in list(self._buffer):
                    yield event

            # Yield new events as they arrive
            while self._running:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield event
                except asyncio.TimeoutError:
                    # Send heartbeat on timeout
                    yield ExecutionEvent(
                        event_type=EventType.HEARTBEAT.value,
                        data={"status": "alive"},
                    )
        finally:
            if queue in self._subscribers:
                self._subscribers.remove(queue)

    def subscribe_sync(self, include_buffer: bool = True) -> "SyncSubscription":
        """Subscribe to events synchronously.

        Args:
            include_buffer: If True, include buffered events

        Returns:
            SyncSubscription that can be iterated
        """
        queue: Queue[ExecutionEvent] = Queue()

        with self._lock:
            self._sync_subscribers.append(queue)

            # Add buffered events
            if include_buffer:
                for event in self._buffer:
                    queue.put_nowait(event)

        return SyncSubscription(queue, self)

    def get_recent_events(self, limit: int = 50) -> list[ExecutionEvent]:
        """Get recent events from buffer.

        Args:
            limit: Maximum number of events to return

        Returns:
            List of recent events (newest last)
        """
        with self._lock:
            events = list(self._buffer)
            return events[-limit:]

    def shutdown(self) -> None:
        """Shutdown the emitter."""
        self._running = False

        # Clear all queues
        with self._lock:
            for q in self._sync_subscribers:
                try:
                    while not q.empty():
                        q.get_nowait()
                except Exception:
                    pass
            self._sync_subscribers.clear()

        for q in self._subscribers:
            try:
                q.put_nowait(None)  # Signal end
            except Exception:
                pass
        self._subscribers.clear()


class SyncSubscription:
    """Synchronous subscription iterator."""

    def __init__(self, queue: Queue, emitter: EventEmitter):
        self._queue = queue
        self._emitter = emitter
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self) -> ExecutionEvent:
        if self._closed:
            raise StopIteration

        try:
            event = self._queue.get(timeout=30.0)
            if event is None:
                raise StopIteration
            return event
        except Empty:
            # Return heartbeat on timeout
            return ExecutionEvent(
                event_type=EventType.HEARTBEAT.value,
                data={"status": "alive"},
            )

    def close(self) -> None:
        """Close the subscription."""
        self._closed = True
        with self._emitter._lock:
            if self._queue in self._emitter._sync_subscribers:
                self._emitter._sync_subscribers.remove(self._queue)


# Module-level convenience functions
_emitter: Optional[EventEmitter] = None


def _get_emitter() -> EventEmitter:
    """Get the global emitter instance."""
    global _emitter
    if _emitter is None:
        _emitter = EventEmitter.get_instance()
    return _emitter


def emit(
    event_type: str | EventType,
    data: dict[str, Any],
    task_id: Optional[str] = None,
    stage: Optional[str] = None,
) -> None:
    """Emit an event (sync, thread-safe).

    Args:
        event_type: Type of event
        data: Event payload
        task_id: Optional task ID
        stage: Optional pipeline stage
    """
    _get_emitter().emit(event_type, data, task_id, stage)


async def emit_async(
    event_type: str | EventType,
    data: dict[str, Any],
    task_id: Optional[str] = None,
    stage: Optional[str] = None,
) -> None:
    """Emit an event (async).

    Args:
        event_type: Type of event
        data: Event payload
        task_id: Optional task ID
        stage: Optional pipeline stage
    """
    await _get_emitter().emit_async(event_type, data, task_id, stage)


async def subscribe(include_buffer: bool = True) -> AsyncIterator[ExecutionEvent]:
    """Subscribe to events (async generator).

    Args:
        include_buffer: Include recent buffered events

    Yields:
        ExecutionEvent instances
    """
    async for event in _get_emitter().subscribe(include_buffer):
        yield event


def subscribe_sync(include_buffer: bool = True) -> SyncSubscription:
    """Subscribe to events (sync iterator).

    Args:
        include_buffer: Include recent buffered events

    Returns:
        SyncSubscription iterator
    """
    return _get_emitter().subscribe_sync(include_buffer)


def get_recent_events(limit: int = 50) -> list[ExecutionEvent]:
    """Get recent events from buffer.

    Args:
        limit: Max events to return

    Returns:
        List of recent events
    """
    return _get_emitter().get_recent_events(limit)


# Convenience emit functions for common events
def emit_execution_start(task_id: str, task_description: str) -> None:
    """Emit execution start event."""
    emit(
        EventType.EXECUTION_START,
        {"description": task_description, "status": "started"},
        task_id=task_id,
    )


def emit_execution_end(
    task_id: str,
    status: str,
    duration: Optional[float] = None,
    error: Optional[str] = None,
) -> None:
    """Emit execution end event."""
    data = {"status": status}
    if duration is not None:
        data["duration_seconds"] = duration
    if error:
        data["error"] = error
    emit(EventType.EXECUTION_END, data, task_id=task_id)


def emit_stage_start(task_id: str, stage: str) -> None:
    """Emit stage start event."""
    emit(
        EventType.STAGE_START,
        {"status": "running"},
        task_id=task_id,
        stage=stage,
    )


def emit_stage_end(
    task_id: str,
    stage: str,
    status: str,
    duration: Optional[float] = None,
    details: Optional[dict] = None,
) -> None:
    """Emit stage end event."""
    data = {"status": status}
    if duration is not None:
        data["duration_seconds"] = duration
    if details:
        data.update(details)
    emit(EventType.STAGE_END, data, task_id=task_id, stage=stage)


def emit_stage_progress(
    task_id: str,
    stage: str,
    progress: float,
    message: Optional[str] = None,
) -> None:
    """Emit stage progress event.

    Args:
        task_id: Task identifier
        stage: Current stage name
        progress: Progress percentage (0.0 to 1.0)
        message: Optional progress message
    """
    data = {"progress": progress}
    if message:
        data["message"] = message
    emit(EventType.STAGE_PROGRESS, data, task_id=task_id, stage=stage)


def emit_tdd_retry(
    task_id: str,
    retry_count: int,
    max_retries: int,
    error: Optional[str] = None,
) -> None:
    """Emit TDD retry event."""
    emit(
        EventType.TDD_RETRY,
        {
            "retry": retry_count,
            "max_retries": max_retries,
            "error": error,
        },
        task_id=task_id,
        stage="tdd",
    )


def emit_error(
    task_id: Optional[str],
    stage: Optional[str],
    error: str,
    recoverable: bool = True,
) -> None:
    """Emit error event."""
    emit(
        EventType.ERROR,
        {"error": error, "recoverable": recoverable},
        task_id=task_id,
        stage=stage,
    )


def emit_queue_update(
    total: int,
    open: int,
    in_progress: int,
    completed: int,
    blocked: int,
) -> None:
    """Emit queue update event."""
    emit(
        EventType.QUEUE_UPDATE,
        {
            "total": total,
            "open": open,
            "in_progress": in_progress,
            "completed": completed,
            "blocked": blocked,
        },
    )
