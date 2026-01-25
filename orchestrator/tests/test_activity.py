"""Tests for activity tracking."""

import pytest
import time

from orchestrator.observability.activity import (
    ActivityEvent,
    ActivityTracker,
    get_activity_tracker,
    reset_activity_tracker,
)


class TestActivityEvent:
    def test_to_dict(self):
        event = ActivityEvent(
            id="act_123",
            request_id="req_456",
            model="flash",
            agent_role="tdd_worker",
            phase="tdd_green",
            started_at="2026-01-19T12:00:00",
        )
        d = event.to_dict()
        assert d["id"] == "act_123"
        assert d["model"] == "flash"
        assert d["status"] == "running"


class TestActivityTracker:
    @pytest.fixture
    def tracker(self):
        return ActivityTracker(max_history=10)

    def test_start_activity(self, tracker):
        aid = tracker.start(
            request_id="req_123",
            model="flash",
            agent_role="tdd_worker",
            phase="tdd_green",
        )
        assert aid.startswith("act_")
        assert len(tracker.get_active()) == 1

    def test_complete_activity(self, tracker):
        aid = tracker.start(
            request_id="req_123",
            model="flash",
            agent_role="tdd_worker",
            phase="tdd_green",
        )

        event = tracker.complete(aid, success=True, result_summary="Done")

        assert event is not None
        assert event.status == "success"
        assert event.duration_ms is not None
        assert len(tracker.get_active()) == 0
        assert len(tracker.get_history()) == 1

    def test_complete_unknown_activity(self, tracker):
        result = tracker.complete("unknown_id")
        assert result is None

    def test_history_limit(self, tracker):
        # Create more events than max_history
        for i in range(15):
            aid = tracker.start(
                request_id=f"req_{i}",
                model="flash",
                agent_role="test",
                phase="test",
            )
            tracker.complete(aid)

        # Should only keep last 10
        assert len(tracker.get_history()) == 10

    def test_get_by_id_active(self, tracker):
        aid = tracker.start(
            request_id="req_123",
            model="flash",
            agent_role="test",
            phase="test",
        )
        event = tracker.get_by_id(aid)
        assert event is not None
        assert event.id == aid

    def test_get_by_id_completed(self, tracker):
        aid = tracker.start(
            request_id="req_123",
            model="flash",
            agent_role="test",
            phase="test",
        )
        tracker.complete(aid)
        event = tracker.get_by_id(aid)
        assert event is not None
        assert event.status == "success"


class TestSingleton:
    def test_get_activity_tracker(self):
        reset_activity_tracker()
        t1 = get_activity_tracker()
        t2 = get_activity_tracker()
        assert t1 is t2
        reset_activity_tracker()
