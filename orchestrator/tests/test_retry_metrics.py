import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path
from orchestrator.tdd_cycle import (
    TDDFullCycleRunner,
    TDDCycleExecutor,
    RedResult,
    GreenResult,
    NeedsRetryError,
    MaxRetriesExceeded
)
from orchestrator.retry_policy import RetryPolicy
from orchestrator.pytest_runner import TestStatus

class MockDispatcher:
    """Mock for ModelDispatcher with updated signature per dispatcher.py."""

    def __init__(self):
        self.success = True
        self.response = "```python\nprint('hello')\n```"
        self.error = None

    def send_request(self, task_type: str, prompt_vars: dict, task_id: str = None):
        """Mock send_request with current signature from ModelDispatcher."""
        return MagicMock(success=self.success, response=self.response, error=self.error)

class MockPytestResult:
    """Mock for PytestResult/TestResult."""

    def __init__(
        self,
        status: TestStatus,
        exit_code: int = 0,
        stdout: str = "",
        stderr: str = "",
        error_message: str = None,
    ):
        self.status = status
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.error_message = error_message
        self.passed_count = 0 if status != TestStatus.PASSED else 1
        self.failed_count = 1 if status == TestStatus.FAILED else 0
        self.skipped_count = 0
        self.duration_ms = 100

    def get_collection_error_message(self):
        """Return collection error message for ERROR status."""
        if self.status == TestStatus.ERROR:
            return self.error_message or "Unknown collection error"
        return None

@pytest.fixture
def mock_worktree(tmp_path):
    manager = MagicMock()
    manager.create.return_value = str(tmp_path)
    return manager

@pytest.fixture
def mock_dispatcher():
    return MockDispatcher()

def test_retry_count_incremented_on_failure(mock_worktree, mock_dispatcher, tmp_path):
    """Test that retry_count is incremented when NeedsRetryError occurs."""
    pytest_runner = MagicMock()
    # First call (execute_red) -> FAILED (valid RED)
    # Second call (execute_green attempt 1) -> FAILED (NeedsRetry)
    # Third call (execute_green attempt 2) -> PASSED (Success)
    pytest_runner.run_tests.side_effect = [
        MockPytestResult(status=TestStatus.FAILED, stdout="FAILED test_example", stderr=""),
        MockPytestResult(status=TestStatus.FAILED, stdout="FAILED test_example", stderr=""),
        MockPytestResult(status=TestStatus.PASSED, stdout="PASSED test_example", stderr=""),
    ]

    # Mock validate_test to always return valid
    with patch("orchestrator.validate_test.validate") as mock_validate:
        mock_validate.return_value = MagicMock(valid=True)

        runner = TDDFullCycleRunner(
            worktree_manager=mock_worktree,
            dispatcher=mock_dispatcher,
            pytest_runner=pytest_runner,
            retry_policy=RetryPolicy(max_attempts=3, base_delay=0)
        )

        runner.start_cycle("test-task", "desc", "target.py")
        runner.run_red_phase()

        # This should perform 1 retry
        runner.run_green_phase()

        result = runner.finish_cycle(skip_refactor=True)

        # EXPECTATION: retry_count should be 1
        assert result.retry_count == 1

def test_retry_count_zero_on_first_success(mock_worktree, mock_dispatcher, tmp_path):
    """Test that retry_count is 0 when green phase passes immediately."""
    pytest_runner = MagicMock()
    pytest_runner.run_tests.side_effect = [
        MockPytestResult(status=TestStatus.FAILED, stdout="FAILED test_example", stderr=""),
        MockPytestResult(status=TestStatus.PASSED, stdout="PASSED test_example", stderr=""),
    ]

    with patch("orchestrator.validate_test.validate") as mock_validate:
        mock_validate.return_value = MagicMock(valid=True)

        runner = TDDFullCycleRunner(
            worktree_manager=mock_worktree,
            dispatcher=mock_dispatcher,
            pytest_runner=pytest_runner,
            retry_policy=RetryPolicy(max_attempts=3, base_delay=0)
        )

        runner.start_cycle("test-task", "desc", "target.py")
        runner.run_red_phase()
        runner.run_green_phase()

        result = runner.finish_cycle(skip_refactor=True)
        assert result.retry_count == 0

def test_retry_count_reflects_actual_retries(mock_worktree, mock_dispatcher, tmp_path):
    """Test that retry_count reflects multiple retries."""
    pytest_runner = MagicMock()
    # Red, Green (Fail), Green (Fail), Green (Pass)
    pytest_runner.run_tests.side_effect = [
        MockPytestResult(status=TestStatus.FAILED, stdout="FAILED test_example", stderr=""),
        MockPytestResult(status=TestStatus.FAILED, stdout="FAILED test_example", stderr=""),
        MockPytestResult(status=TestStatus.FAILED, stdout="FAILED test_example", stderr=""),
        MockPytestResult(status=TestStatus.PASSED, stdout="PASSED test_example", stderr=""),
    ]

    with patch("orchestrator.validate_test.validate") as mock_validate:
        mock_validate.return_value = MagicMock(valid=True)

        runner = TDDFullCycleRunner(
            worktree_manager=mock_worktree,
            dispatcher=mock_dispatcher,
            pytest_runner=pytest_runner,
            retry_policy=RetryPolicy(max_attempts=5, base_delay=0)
        )

        runner.start_cycle("test-task", "desc", "target.py")
        runner.run_red_phase()
        runner.run_green_phase()

        result = runner.finish_cycle(skip_refactor=True)
        assert result.retry_count == 2