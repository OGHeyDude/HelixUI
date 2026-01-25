"""Tests for the observability events module (SSE streaming).

Tests the event emitter infrastructure for live execution UI updates.
"""

import asyncio
import pytest
from unittest.mock import patch
from datetime import datetime

from orchestrator.observability.events import (
    EventType,
    ExecutionEvent,
    EventEmitter,
    emit,
    get_recent_events,
    emit_execution_start,
    emit_execution_end,
    emit_stage_start,
    emit_stage_end,
    emit_tdd_retry,
    emit_error,
    emit_queue_update,
)


class TestExecutionEvent:
    """Tests for ExecutionEvent dataclass."""

    def test_event_creation(self):
        """Event should be created with required fields."""
        event = ExecutionEvent(
            event_type="stage_start",
            data={"status": "running"},
            task_id="T-001",
            stage="tdd",
        )
        assert event.event_type == "stage_start"
        assert event.data == {"status": "running"}
        assert event.task_id == "T-001"
        assert event.stage == "tdd"
        assert event.timestamp is not None

    def test_event_to_sse(self):
        """Event should serialize to SSE format."""
        event = ExecutionEvent(
            event_type="stage_end",
            data={"status": "success"},
            task_id="T-002",
        )
        sse = event.to_sse()
        assert '"type": "stage_end"' in sse
        assert '"status": "success"' in sse
        assert '"task_id": "T-002"' in sse

    def test_event_to_dict(self):
        """Event should convert to dictionary."""
        event = ExecutionEvent(
            event_type="error",
            data={"error": "Something failed"},
            task_id="T-003",
            stage="qa",
        )
        d = event.to_dict()
        assert d["type"] == "error"
        assert d["data"]["error"] == "Something failed"
        assert d["task_id"] == "T-003"
        assert d["stage"] == "qa"


class TestEventEmitter:
    """Tests for EventEmitter class."""

    def setup_method(self):
        """Reset emitter before each test."""
        EventEmitter.reset_instance()

    def test_singleton_instance(self):
        """Emitter should be singleton."""
        emitter1 = EventEmitter.get_instance()
        emitter2 = EventEmitter.get_instance()
        assert emitter1 is emitter2

    def test_emit_stores_in_buffer(self):
        """Emitted events should be stored in buffer."""
        emitter = EventEmitter.get_instance()
        emitter.emit("test_event", {"key": "value"})

        events = emitter.get_recent_events(10)
        assert len(events) == 1
        assert events[0].event_type == "test_event"
        assert events[0].data == {"key": "value"}

    def test_buffer_respects_limit(self):
        """Buffer should respect size limit."""
        emitter = EventEmitter(buffer_size=3)

        for i in range(5):
            emitter.emit("event", {"index": i})

        events = emitter.get_recent_events(10)
        assert len(events) == 3
        # Should have last 3 events
        assert events[0].data["index"] == 2
        assert events[1].data["index"] == 3
        assert events[2].data["index"] == 4

    def test_emit_with_task_id(self):
        """Emit should accept task_id."""
        emitter = EventEmitter.get_instance()
        emitter.emit("stage_start", {"status": "running"}, task_id="T-001")

        events = emitter.get_recent_events(1)
        assert events[0].task_id == "T-001"

    def test_emit_with_stage(self):
        """Emit should accept stage."""
        emitter = EventEmitter.get_instance()
        emitter.emit("stage_end", {"status": "success"}, stage="tdd")

        events = emitter.get_recent_events(1)
        assert events[0].stage == "tdd"

    def test_emit_with_event_type_enum(self):
        """Emit should accept EventType enum."""
        emitter = EventEmitter.get_instance()
        emitter.emit(EventType.EXECUTION_START, {"task": "T-001"})

        events = emitter.get_recent_events(1)
        assert events[0].event_type == "execution_start"


class TestModuleFunctions:
    """Tests for module-level convenience functions."""

    def setup_method(self):
        """Reset emitter before each test."""
        EventEmitter.reset_instance()

    def test_emit_function(self):
        """Module emit function should work."""
        emit("test", {"data": 1})
        events = get_recent_events(1)
        assert len(events) == 1
        assert events[0].data == {"data": 1}

    def test_emit_execution_start(self):
        """emit_execution_start should create correct event."""
        emit_execution_start("T-001", "Test task description")
        events = get_recent_events(1)
        assert events[0].event_type == "execution_start"
        assert events[0].task_id == "T-001"
        assert "description" in events[0].data

    def test_emit_execution_end(self):
        """emit_execution_end should create correct event."""
        emit_execution_end("T-002", "complete", duration=10.5)
        events = get_recent_events(1)
        assert events[0].event_type == "execution_end"
        assert events[0].task_id == "T-002"
        assert events[0].data["status"] == "complete"
        assert events[0].data["duration_seconds"] == 10.5

    def test_emit_execution_end_with_error(self):
        """emit_execution_end should include error if provided."""
        emit_execution_end("T-003", "blocked", error="TDD failed")
        events = get_recent_events(1)
        assert events[0].data["error"] == "TDD failed"

    def test_emit_stage_start(self):
        """emit_stage_start should create correct event."""
        emit_stage_start("T-001", "tdd")
        events = get_recent_events(1)
        assert events[0].event_type == "stage_start"
        assert events[0].task_id == "T-001"
        assert events[0].stage == "tdd"

    def test_emit_stage_end(self):
        """emit_stage_end should create correct event."""
        emit_stage_end("T-001", "tdd", "success", duration=5.2)
        events = get_recent_events(1)
        assert events[0].event_type == "stage_end"
        assert events[0].data["status"] == "success"
        assert events[0].data["duration_seconds"] == 5.2

    def test_emit_tdd_retry(self):
        """emit_tdd_retry should create correct event."""
        emit_tdd_retry("T-001", retry_count=2, max_retries=5, error="Test failed")
        events = get_recent_events(1)
        assert events[0].event_type == "tdd_retry"
        assert events[0].data["retry"] == 2
        assert events[0].data["max_retries"] == 5

    def test_emit_error(self):
        """emit_error should create correct event."""
        emit_error("T-001", "qa", "Review failed", recoverable=False)
        events = get_recent_events(1)
        assert events[0].event_type == "error"
        assert events[0].data["error"] == "Review failed"
        assert events[0].data["recoverable"] is False

    def test_emit_queue_update(self):
        """emit_queue_update should create correct event."""
        emit_queue_update(total=10, open=5, in_progress=2, completed=2, blocked=1)
        events = get_recent_events(1)
        assert events[0].event_type == "queue_update"
        assert events[0].data["total"] == 10
        assert events[0].data["open"] == 5


class TestAsyncSubscription:
    """Tests for async event subscription."""

    def setup_method(self):
        """Reset emitter before each test."""
        EventEmitter.reset_instance()

    @pytest.mark.asyncio
    async def test_subscribe_receives_events(self):
        """Subscriber should receive emitted events."""
        emitter = EventEmitter.get_instance()
        received = []

        async def collect_events():
            async for event in emitter.subscribe(include_buffer=False):
                received.append(event)
                if len(received) >= 2:
                    break

        # Start collector
        task = asyncio.create_task(collect_events())

        # Give task time to start
        await asyncio.sleep(0.1)

        # Emit events
        emitter.emit("event1", {"n": 1})
        emitter.emit("event2", {"n": 2})

        # Wait for collection
        await asyncio.wait_for(task, timeout=2.0)

        assert len(received) == 2
        assert received[0].data["n"] == 1
        assert received[1].data["n"] == 2

    @pytest.mark.asyncio
    async def test_subscribe_includes_buffer(self):
        """Subscriber should receive buffered events when include_buffer=True."""
        emitter = EventEmitter.get_instance()

        # Pre-emit events
        emitter.emit("pre1", {"n": 1})
        emitter.emit("pre2", {"n": 2})

        received = []
        async for event in emitter.subscribe(include_buffer=True):
            received.append(event)
            if len(received) >= 2:
                break

        assert len(received) == 2
        assert received[0].data["n"] == 1
        assert received[1].data["n"] == 2


class TestSyncSubscription:
    """Tests for synchronous event subscription."""

    def setup_method(self):
        """Reset emitter before each test."""
        EventEmitter.reset_instance()

    def test_sync_subscribe_receives_buffered(self):
        """Sync subscriber should receive buffered events."""
        emitter = EventEmitter.get_instance()

        # Pre-emit events
        emitter.emit("pre1", {"n": 1})
        emitter.emit("pre2", {"n": 2})

        subscription = emitter.subscribe_sync(include_buffer=True)

        # Get buffered events
        event1 = next(subscription)
        event2 = next(subscription)

        assert event1.data["n"] == 1
        assert event2.data["n"] == 2

        subscription.close()

    def test_sync_subscribe_close(self):
        """Sync subscription should be closeable."""
        emitter = EventEmitter.get_instance()
        subscription = emitter.subscribe_sync()
        subscription.close()

        # After close, iteration should stop
        with pytest.raises(StopIteration):
            next(subscription)
