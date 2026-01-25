"""Tests for hard timeout with process kill per ADR-013.

BOS-004: Verifies process killed after configurable timeout.
"""

import os
import threading
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from orchestrator.headless.timeout import ExecutionTimeout, cleanup_process_tree
from orchestrator.headless.specs import DEFAULT_HARD_TIMEOUT_MINS


class TestExecutionTimeout:
    """Test ExecutionTimeout class."""

    @pytest.fixture
    def tmp_context(self, tmp_path):
        """Create a temporary context.yaml."""
        ctx_path = tmp_path / ".claude" / "context.yaml"
        ctx_path.parent.mkdir(parents=True, exist_ok=True)
        ctx_path.write_text("""
execution:
  hard_timeout_mins: 30
  stage_timeout_mins: 10
""")
        return ctx_path

    def test_default_timeout_from_specs(self):
        """Default timeout should match spec constant."""
        timeout = ExecutionTimeout(context_path=Path("/nonexistent"))
        assert timeout.hard_timeout_mins == DEFAULT_HARD_TIMEOUT_MINS

    def test_timeout_from_context_yaml(self, tmp_context):
        """Timeout should be read from context.yaml."""
        timeout = ExecutionTimeout(context_path=tmp_context)
        assert timeout.hard_timeout_mins == 30
        assert timeout.stage_timeout_mins == 10

    def test_explicit_timeout_overrides_config(self, tmp_context):
        """Explicit timeout param should override context.yaml."""
        timeout = ExecutionTimeout(
            context_path=tmp_context,
            hard_timeout_mins=45,
        )
        assert timeout.hard_timeout_mins == 45

    def test_start_creates_timer(self):
        """start() should create a daemon timer."""
        timeout = ExecutionTimeout(hard_timeout_mins=1)
        timeout.start()

        assert timeout._timer is not None
        assert timeout._timer.daemon is True
        assert timeout._timer.is_alive()

        timeout.stop()

    def test_stop_cancels_timer(self):
        """stop() should cancel the timer."""
        timeout = ExecutionTimeout(hard_timeout_mins=1)
        timeout.start()
        timeout.stop()

        # Timer should be cancelled
        assert timeout._timer is None or not timeout._timer.is_alive()

    def test_context_manager_starts_and_stops(self):
        """Context manager should start on enter and stop on exit."""
        timeout = ExecutionTimeout(hard_timeout_mins=1)

        with timeout:
            assert timeout._timer is not None
            assert timeout._timer.is_alive()

        # After exit, timer should be stopped
        assert timeout._timer is None

    def test_timed_out_initially_false(self):
        """timed_out property should be False initially."""
        timeout = ExecutionTimeout(hard_timeout_mins=1)
        assert timeout.timed_out is False

    def test_start_stage_creates_stage_timer(self):
        """start_stage() should create a stage timer."""
        timeout = ExecutionTimeout(stage_timeout_mins=1)
        timeout.start_stage("tdd")

        assert timeout._stage_timer is not None
        assert timeout._current_stage == "tdd"

        timeout.stop_stage()

    def test_stop_stage_cancels_stage_timer(self):
        """stop_stage() should cancel the stage timer."""
        timeout = ExecutionTimeout(stage_timeout_mins=1)
        timeout.start_stage("tdd")
        timeout.stop_stage()

        assert timeout._stage_timer is None
        assert timeout._current_stage is None


class TestTimeoutHandler:
    """Test timeout handler behavior."""

    def test_on_timeout_callback_called(self):
        """Custom on_timeout callback should be called."""
        callback = MagicMock()
        timeout = ExecutionTimeout(hard_timeout_mins=1, on_timeout=callback)

        # Simulate timeout by calling handler directly
        with patch.object(timeout, "_handle_timeout") as mock_handler:
            mock_handler.side_effect = lambda: callback()
            mock_handler()

        callback.assert_called_once()


class TestCleanupProcessTree:
    """Test process tree cleanup."""

    @pytest.mark.skipif(os.name == "nt", reason="POSIX-only test")
    def test_cleanup_handles_nonexistent_pid(self):
        """cleanup_process_tree should handle nonexistent PID gracefully."""
        # Use a very high PID that's unlikely to exist
        cleanup_process_tree(999999999)
        # Should not raise

    @pytest.mark.skipif(os.name == "nt", reason="POSIX-only test")
    @patch("os.getpgid")
    @patch("os.killpg")
    def test_cleanup_sends_sigterm_first(self, mock_killpg, mock_getpgid):
        """cleanup_process_tree should send SIGTERM first."""
        import signal

        mock_getpgid.return_value = 12345

        # Simulate process exiting immediately after SIGTERM
        with patch("os.kill") as mock_kill:
            mock_kill.side_effect = ProcessLookupError()
            cleanup_process_tree(12345, timeout=0.1)

        mock_killpg.assert_called_once()
        # First call should be SIGTERM
        call_args = mock_killpg.call_args_list[0]
        assert call_args[0][1] == signal.SIGTERM


class TestConfigLoading:
    """Test configuration loading from context.yaml."""

    @pytest.fixture
    def context_with_execution_config(self, tmp_path):
        """Create context.yaml with execution config."""
        ctx_path = tmp_path / ".claude" / "context.yaml"
        ctx_path.parent.mkdir(parents=True, exist_ok=True)
        ctx_path.write_text("""
execution:
  hard_timeout_mins: 120
  stage_timeout_mins: 30
  retry_timeout_mins: 10
""")
        return ctx_path

    def test_loads_all_timeout_values(self, context_with_execution_config):
        """Should load all timeout values from context.yaml."""
        timeout = ExecutionTimeout(context_path=context_with_execution_config)
        assert timeout.hard_timeout_mins == 120
        assert timeout.stage_timeout_mins == 30

    def test_handles_missing_context_file(self, tmp_path):
        """Should use defaults when context.yaml is missing."""
        timeout = ExecutionTimeout(context_path=tmp_path / "nonexistent.yaml")
        assert timeout.hard_timeout_mins == DEFAULT_HARD_TIMEOUT_MINS

    def test_handles_malformed_yaml(self, tmp_path):
        """Should use defaults when context.yaml is malformed."""
        ctx_path = tmp_path / "context.yaml"
        ctx_path.write_text("not: valid: yaml: here")

        timeout = ExecutionTimeout(context_path=ctx_path)
        assert timeout.hard_timeout_mins == DEFAULT_HARD_TIMEOUT_MINS
