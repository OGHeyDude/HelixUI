"""Tests for dispatcher activity tracking integration."""

import pytest
from unittest.mock import patch, MagicMock

from orchestrator.dispatcher import ModelDispatcher, DispatchResult
from orchestrator.observability.activity import reset_activity_tracker, get_activity_tracker
from orchestrator.session import reset_session_manager


class TestDispatcherTracking:
    """Tests for session and activity tracking in dispatcher."""

    @pytest.fixture
    def dispatcher(self):
        """Create dispatcher with health checks disabled."""
        return ModelDispatcher(check_health=False)

    @pytest.fixture(autouse=True)
    def reset_trackers(self):
        """Reset singletons before and after each test."""
        reset_activity_tracker()
        reset_session_manager()
        yield
        reset_activity_tracker()
        reset_session_manager()

    def test_tracking_started_on_request(self, dispatcher):
        """Test that activity tracking is started when sending a request."""
        tracker = get_activity_tracker()

        # Mock _execute_request to avoid network calls
        mock_result = DispatchResult(
            success=True,
            response="test response",
            latency_ms=100,
            model_used="flash",
            error=None,
        )
        with patch.object(dispatcher, '_execute_request', return_value=mock_result):
            dispatcher.send_request(
                task_type="tdd_worker",
                prompt_vars={"phase": "tdd_green", "target_file": "test.py"},
                task_id="T-001",
            )

        # Check that activity was tracked
        history = tracker.get_history()
        assert len(history) >= 1
        last = history[-1]
        assert last.agent_role == "tdd_worker"
        assert last.status == "success"
        assert last.phase == "tdd_green"
        assert last.target_file == "test.py"

    def test_tracking_records_failure(self, dispatcher):
        """Test that failed requests are tracked with error details."""
        tracker = get_activity_tracker()

        # Mock _execute_request to return failure
        mock_result = DispatchResult(
            success=False,
            response="",
            latency_ms=100,
            model_used="flash",
            error="Connection timeout",
        )
        with patch.object(dispatcher, '_execute_request', return_value=mock_result):
            dispatcher.send_request(
                task_type="tdd_worker",
                prompt_vars={"phase": "tdd_red"},
                task_id="T-002",
            )

        # Check that failure was recorded
        history = tracker.get_history()
        assert len(history) >= 1
        last = history[-1]
        assert last.status == "failed"
        assert last.error == "Connection timeout"

    def test_model_mapping(self, dispatcher):
        """Test that correct model is recorded for different task types."""
        tracker = get_activity_tracker()

        mock_result = DispatchResult(
            success=True, response="ok", latency_ms=50, model_used="pro", error=None
        )

        with patch.object(dispatcher, '_execute_request', return_value=mock_result):
            dispatcher.send_request(
                task_type="qa_review",
                prompt_vars={"phase": "qa"},
            )

        history = tracker.get_history()
        last = history[-1]
        assert last.model == "pro"
        assert last.agent_role == "qa_review"

    def test_request_id_generated(self, dispatcher):
        """Test that each request gets a unique request_id."""
        tracker = get_activity_tracker()

        mock_result = DispatchResult(
            success=True, response="ok", latency_ms=50, model_used="flash", error=None
        )

        with patch.object(dispatcher, '_execute_request', return_value=mock_result):
            dispatcher.send_request(
                task_type="tdd_worker",
                prompt_vars={"phase": "tdd_green"},
            )
            dispatcher.send_request(
                task_type="tdd_worker",
                prompt_vars={"phase": "tdd_refactor"},
            )

        history = tracker.get_history()
        assert len(history) >= 2

        # Request IDs should be unique
        request_ids = [h.request_id for h in history[-2:]]
        assert len(set(request_ids)) == 2
        assert all(rid.startswith("req_") for rid in request_ids)

    def test_tracking_error_does_not_break_request(self, dispatcher):
        """Test that tracking errors don't break the actual request."""
        mock_result = DispatchResult(
            success=True, response="ok", latency_ms=50, model_used="flash", error=None
        )

        # Make tracker.start raise an exception
        with patch.object(dispatcher, '_execute_request', return_value=mock_result):
            with patch('orchestrator.dispatcher.get_activity_tracker') as mock_tracker:
                mock_tracker.return_value.start.side_effect = Exception("Tracker error")

                # Should not raise
                result = dispatcher.send_request(
                    task_type="tdd_worker",
                    prompt_vars={"phase": "test"},
                )

                assert result.success is True
                assert result.response == "ok"

    def test_get_model_for_task_helper(self, dispatcher):
        """Test the _get_model_for_task helper method."""
        assert dispatcher._get_model_for_task("tdd_worker") == "flash"
        assert dispatcher._get_model_for_task("qa_review") == "pro"
        assert dispatcher._get_model_for_task("strategic_filter") == "opus"
        assert dispatcher._get_model_for_task("memory_update") == "opus"
        assert dispatcher._get_model_for_task("ticket_validation") == "flash"
        # Unknown defaults to flash
        assert dispatcher._get_model_for_task("unknown_type") == "flash"
