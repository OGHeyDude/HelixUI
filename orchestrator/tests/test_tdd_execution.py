"""Comprehensive tests for tdd_cycle.py and execution.py.

These tests verify the CORE pipeline modules:
- TDD Cycle state machine (Red/Green/Refactor flow)
- TDD Cycle Executor (actual code generation with agents)
- Full Cycle Runner (worktree + TDD + merge integration)
- Execution Pipeline (7-stage: worktree→tdd→qa→dna→merge→memory→cleanup)
- Execution Loop (queue processing)

CRITICAL: These modules form the backbone of the orchestrator.
Test failures here indicate fundamental pipeline breakage.

Run with: pytest orchestrator/tests/test_tdd_execution.py -v
"""

import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, NamedTuple, Optional
from unittest.mock import MagicMock, call, patch, PropertyMock

import pytest

from orchestrator.tdd_cycle import (
    CycleResult,
    CycleState,
    DispatchError,
    GreenResult,
    InvalidTestError,
    InvalidTransitionError,
    MaxRetriesExceeded,
    NeedsRetryError,
    RedResult,
    RefactorResult,
    TDDCycle,
    TDDCycleExecutor,
    TDDFullCycleRunner,
)
from orchestrator.execution import (
    ExecutionContext,
    ExecutionResult,
    StageError,
    TaskPipeline,
    execution_loop,
    stage_cleanup,
    stage_create_worktree,
    stage_dna_check,
    stage_merge,
    stage_qa_review,
    stage_run_tdd,
    stage_update_memory,
)
from orchestrator.models import TaskModel, TaskStatus, QueueModel
from orchestrator.runners.base import TestResult, TestStatus
from orchestrator.runners.pytest_runner import PytestRunner

# Alias for backward compatibility in tests
PytestResult = TestResult


# =============================================================================
# Common Test Fixtures
# =============================================================================


class MockDispatchResult:
    """Mock for dispatcher.DispatchResult."""

    def __init__(self, success: bool, response: str = "", error: Optional[str] = None):
        self.success = success
        self.response = response
        self.error = error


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
        self.passed_count = 0
        self.failed_count = 1 if status == TestStatus.FAILED else 0
        self.skipped_count = 0
        self.duration_ms = 100

    def get_collection_error_message(self):
        """Return collection error message for ERROR status."""
        if self.status == TestStatus.ERROR:
            return self.error_message or "Unknown collection error"
        return None


@pytest.fixture
def mock_dispatcher() -> MagicMock:
    """Create a mock ModelDispatcher."""
    dispatcher = MagicMock()
    dispatcher.send_request.return_value = MockDispatchResult(
        success=True,
        response='```python\ndef test_example():\n    assert False\n```',
    )
    return dispatcher


@pytest.fixture
def mock_pytest_runner() -> MagicMock:
    """Create a mock PytestRunner."""
    runner = MagicMock()
    mock_result = MockPytestResult(
        status=TestStatus.FAILED,
        exit_code=1,
        stdout="FAILED test_example",
        stderr="",
    )
    # Configure both run and run_tests for compatibility
    runner.run.return_value = mock_result
    runner.run_tests.return_value = mock_result
    return runner


@pytest.fixture
def mock_worktree_manager() -> MagicMock:
    """Create a mock WorktreeManager."""
    manager = MagicMock()
    manager.create.return_value = "/tmp/hc_worktree_test_task"
    manager.cleanup.return_value = None
    manager.merge.return_value = MagicMock(success=True, message="Merged")
    return manager


@pytest.fixture
def temp_working_dir(tmp_path: Path) -> Path:
    """Create a temporary working directory."""
    work_dir = tmp_path / "worktree"
    work_dir.mkdir()
    return work_dir


@pytest.fixture
def sample_task() -> TaskModel:
    """Create a sample task for testing."""
    return TaskModel(
        id="task_001",
        status=TaskStatus.OPEN,
        priority=1,
        description="Implement add function that adds two numbers",
        northstar_goal="Core arithmetic operations",
        files=["add.py"],
    )


@pytest.fixture
def sample_queue(sample_task: TaskModel) -> QueueModel:
    """Create a sample queue with one task."""
    return QueueModel(tasks=[sample_task])


@pytest.fixture
def mock_artifact_verification():
    """Patch artifact verification for pipeline tests.

    This fixture patches verification functions to return success,
    allowing pipeline tests to focus on their specific functionality
    without needing to create actual artifact files.
    """
    # Patch both the old and new verification functions
    with patch("orchestrator.execution.stage_verify_artifacts") as mock_old_verify:
        with patch("orchestrator.execution.stage_verify") as mock_new_verify:
            mock_old_verify.return_value = ([], None)  # (empty results list, no error)
            mock_new_verify.return_value = (True, None, None)  # (success, error, rejection)
            yield mock_old_verify


# =============================================================================
# TDDCycle State Machine Tests
# =============================================================================


class TestTDDCycleInit:
    """Test TDDCycle initialization."""

    def test_initial_state_is_init(self):
        """New cycle should start in INIT state."""
        cycle = TDDCycle()
        assert cycle.state == CycleState.INIT

    def test_initial_history_contains_init(self):
        """Initial history should contain INIT state."""
        cycle = TDDCycle()
        assert cycle.get_history() == [CycleState.INIT]

    def test_initial_result_has_no_phase_results(self):
        """Initial result should have no phase results."""
        cycle = TDDCycle()
        result = cycle.get_result()
        assert result.red_result is None
        assert result.green_result is None
        assert result.refactor_result is None
        assert result.retry_count == 0
        assert result.failure_reason is None


class TestTDDCycleRedPhase:
    """Test RED phase transitions."""

    def test_start_red_from_init(self):
        """Should transition from INIT to RED."""
        cycle = TDDCycle()
        cycle.start_red()
        assert cycle.state == CycleState.RED

    def test_start_red_records_history(self):
        """start_red should record transition in history."""
        cycle = TDDCycle()
        cycle.start_red()
        assert cycle.get_history() == [CycleState.INIT, CycleState.RED]

    def test_start_red_from_non_init_raises(self):
        """start_red should raise if not in INIT state."""
        cycle = TDDCycle()
        cycle.start_red()  # Now in RED

        with pytest.raises(InvalidTransitionError) as exc_info:
            cycle.start_red()

        # Error message mentions allowed states
        assert "init" in str(exc_info.value).lower()

    def test_complete_red_with_failing_test(self):
        """complete_red should transition to GREEN when test fails."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        assert cycle.state == CycleState.GREEN

    def test_complete_red_with_passing_test_raises(self):
        """complete_red should raise InvalidTestError when test passes."""
        cycle = TDDCycle()
        cycle.start_red()

        with pytest.raises(InvalidTestError) as exc_info:
            cycle.complete_red(test_failed=False)

        assert "doesn't test anything" in str(exc_info.value)

    def test_complete_red_from_wrong_state_raises(self):
        """complete_red should raise if not in RED state."""
        cycle = TDDCycle()

        with pytest.raises(InvalidTransitionError):
            cycle.complete_red(test_failed=True)


class TestTDDCycleGreenPhase:
    """Test GREEN phase transitions."""

    def test_complete_green_with_passing_test(self):
        """complete_green should transition to REFACTOR when test passes."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        assert cycle.state == CycleState.REFACTOR

    def test_complete_green_with_failing_test_raises(self):
        """complete_green should raise NeedsRetryError when test fails."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)

        with pytest.raises(NeedsRetryError) as exc_info:
            cycle.complete_green(test_passed=False)

        assert "implementation incomplete" in str(exc_info.value)

    def test_complete_green_from_wrong_state_raises(self):
        """complete_green should raise if not in GREEN state."""
        cycle = TDDCycle()
        cycle.start_red()

        with pytest.raises(InvalidTransitionError):
            cycle.complete_green(test_passed=True)

    def test_green_phase_records_history(self):
        """GREEN phase should record transitions."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)

        assert CycleState.GREEN in cycle.get_history()
        assert CycleState.REFACTOR in cycle.get_history()


class TestTDDCycleRefactorPhase:
    """Test REFACTOR phase transitions."""

    def test_skip_refactor(self):
        """skip_refactor should transition to DONE."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.skip_refactor()
        assert cycle.state == CycleState.DONE

    def test_complete_refactor_with_passing_test(self):
        """complete_refactor should transition to DONE."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.complete_refactor(test_passed=True)
        assert cycle.state == CycleState.DONE

    def test_complete_refactor_with_failing_test_still_goes_to_done(self):
        """complete_refactor with failing test should still transition to DONE."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.complete_refactor(test_passed=False)
        assert cycle.state == CycleState.DONE

    def test_skip_refactor_from_wrong_state_raises(self):
        """skip_refactor should raise if not in REFACTOR state."""
        cycle = TDDCycle()
        cycle.start_red()

        with pytest.raises(InvalidTransitionError):
            cycle.skip_refactor()

    def test_complete_refactor_from_wrong_state_raises(self):
        """complete_refactor should raise if not in REFACTOR state."""
        cycle = TDDCycle()
        cycle.start_red()

        with pytest.raises(InvalidTransitionError):
            cycle.complete_refactor(test_passed=True)


class TestTDDCycleFailure:
    """Test FAILED state transitions."""

    def test_mark_failed_from_red(self):
        """mark_failed should transition to FAILED from RED."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.mark_failed("Dispatch error")
        assert cycle.state == CycleState.FAILED

    def test_mark_failed_from_green(self):
        """mark_failed should transition to FAILED from GREEN."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.mark_failed("Max retries exceeded")
        assert cycle.state == CycleState.FAILED

    def test_mark_failed_from_refactor(self):
        """mark_failed should transition to FAILED from REFACTOR."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.mark_failed("Refactor failed")
        assert cycle.state == CycleState.FAILED

    def test_mark_failed_from_init_raises(self):
        """mark_failed should raise if in INIT state."""
        cycle = TDDCycle()

        with pytest.raises(InvalidTransitionError):
            cycle.mark_failed("Cannot fail from init")

    def test_mark_failed_stores_reason(self):
        """mark_failed should store failure reason."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.mark_failed("Test failure reason")

        result = cycle.get_result()
        assert result.failure_reason == "Test failure reason"


class TestTDDCycleHistory:
    """Test history tracking."""

    def test_full_cycle_history(self):
        """Full successful cycle should have complete history."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.complete_refactor(test_passed=True)

        expected = [
            CycleState.INIT,
            CycleState.RED,
            CycleState.GREEN,
            CycleState.REFACTOR,
            CycleState.DONE,
        ]
        assert cycle.get_history() == expected

    def test_history_is_copy(self):
        """get_history should return a copy."""
        cycle = TDDCycle()
        history = cycle.get_history()
        history.append(CycleState.FAILED)

        assert CycleState.FAILED not in cycle.get_history()


class TestTDDCycleResults:
    """Test result storage and retrieval."""

    def test_set_red_result(self):
        """set_red_result should store result."""
        cycle = TDDCycle()
        red_result = RedResult(
            test_path="/tmp/test_add.py",
            test_output="FAILED",
            test_failed=True,
        )
        cycle.set_red_result(red_result)

        result = cycle.get_result()
        assert result.red_result == red_result

    def test_set_green_result(self):
        """set_green_result should store result."""
        cycle = TDDCycle()
        green_result = GreenResult(
            impl_path="/tmp/add.py",
            test_output="PASSED",
            test_passed=True,
        )
        cycle.set_green_result(green_result)

        result = cycle.get_result()
        assert result.green_result == green_result

    def test_set_refactor_result(self):
        """set_refactor_result should store result."""
        cycle = TDDCycle()
        refactor_result = RefactorResult(
            impl_path="/tmp/add.py",
            test_output="PASSED",
            test_passed=True,
            reverted=False,
        )
        cycle.set_refactor_result(refactor_result)

        result = cycle.get_result()
        assert result.refactor_result == refactor_result

    def test_increment_retry(self):
        """increment_retry should increment and return count."""
        cycle = TDDCycle()

        assert cycle.increment_retry() == 1
        assert cycle.increment_retry() == 2
        assert cycle.increment_retry() == 3

        result = cycle.get_result()
        assert result.retry_count == 3


class TestTDDCycleResultDataclass:
    """Test CycleResult dataclass."""

    def test_cycle_result_defaults(self):
        """CycleResult should have correct defaults."""
        result = CycleResult(state=CycleState.DONE)

        assert result.state == CycleState.DONE
        assert result.red_result is None
        assert result.green_result is None
        assert result.refactor_result is None
        assert result.retry_count == 0
        assert result.failure_reason is None

    def test_cycle_result_with_all_fields(self):
        """CycleResult should store all fields."""
        red = RedResult("/test.py", "output", True)
        green = GreenResult("/impl.py", "output", True)
        refactor = RefactorResult("/impl.py", "output", True, False)

        result = CycleResult(
            state=CycleState.DONE,
            red_result=red,
            green_result=green,
            refactor_result=refactor,
            retry_count=2,
            failure_reason=None,
        )

        assert result.red_result == red
        assert result.green_result == green
        assert result.refactor_result == refactor
        assert result.retry_count == 2


# =============================================================================
# TDDCycleExecutor Tests
# =============================================================================


class TestTDDCycleExecutorInit:
    """Test TDDCycleExecutor initialization."""

    def test_init_creates_working_dir(self, mock_dispatcher: MagicMock, tmp_path: Path):
        """Executor should create working directory if needed."""
        work_dir = tmp_path / "new_dir"
        executor = TDDCycleExecutor(mock_dispatcher, str(work_dir))

        assert work_dir.exists()

    def test_init_stores_dispatcher(self, mock_dispatcher: MagicMock, tmp_path: Path):
        """Executor should store dispatcher."""
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))
        assert executor.dispatcher == mock_dispatcher

    def test_init_allows_none_pytest_runner_for_auto_detection(
        self, mock_dispatcher: MagicMock, tmp_path: Path
    ):
        """Executor allows None pytest_runner for runtime auto-detection."""
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))
        # pytest_runner can be None - runner is auto-detected at runtime
        # based on file extension (.py → pytest, .tsx → vitest)
        assert executor.pytest_runner is None

    def test_init_uses_provided_pytest_runner(
        self, mock_dispatcher: MagicMock, mock_pytest_runner: MagicMock, tmp_path: Path
    ):
        """Executor should use provided PytestRunner."""
        executor = TDDCycleExecutor(
            mock_dispatcher, str(tmp_path), pytest_runner=mock_pytest_runner
        )
        assert executor.pytest_runner == mock_pytest_runner


class TestTDDCycleExecutorCodeExtraction:
    """Test code extraction from model responses."""

    def test_extract_code_from_markdown(
        self, mock_dispatcher: MagicMock, tmp_path: Path
    ):
        """Should extract code from markdown code blocks."""
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))

        response = '''Here's the code:

```python
def add(a, b):
    return a + b
```

This implements the add function.
'''
        code = executor._extract_code(response)
        assert "def add(a, b):" in code
        assert "return a + b" in code

    def test_extract_code_from_multiple_blocks(
        self, mock_dispatcher: MagicMock, tmp_path: Path
    ):
        """Should extract and join multiple code blocks."""
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))

        response = '''```python
import math
```

```python
def sqrt(x):
    return math.sqrt(x)
```
'''
        code = executor._extract_code(response)
        assert "import math" in code
        assert "def sqrt(x):" in code

    def test_extract_code_no_blocks_returns_empty(
        self, mock_dispatcher: MagicMock, tmp_path: Path
    ):
        """Should return empty string if no code blocks found (signals extraction failure).

        Note: This is intentional behavior - when no code blocks are found,
        return empty to signal failure rather than returning potential prose.
        The execute_red/execute_green methods check for empty strings and raise TDDCycleError.
        """
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))

        response = "def add(a, b): return a + b"
        code = executor._extract_code(response)
        assert code == ""  # No code blocks = empty string = extraction failure


class TestTDDCycleExecutorTestFilename:
    """Test test filename derivation."""

    def test_derive_test_filename_simple(
        self, mock_dispatcher: MagicMock, tmp_path: Path
    ):
        """Should derive test_*.py from *.py."""
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))

        assert executor._derive_test_filename("add.py") == "test_add.py"
        assert executor._derive_test_filename("calculator.py") == "test_calculator.py"

    def test_derive_test_filename_with_path(
        self, mock_dispatcher: MagicMock, tmp_path: Path
    ):
        """Should handle filenames with paths - test file goes alongside implementation."""
        executor = TDDCycleExecutor(mock_dispatcher, str(tmp_path))

        # Test file should be in the same directory as implementation (src/test_add.py)
        assert executor._derive_test_filename("src/add.py") == "src/test_add.py"


class TestTDDCycleExecutorRedPhase:
    """Test RED phase execution."""

    def test_execute_red_dispatches_to_model(
        self,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should dispatch to model for test generation."""
        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with patch("orchestrator.validate_test.validate") as mock_validate:
            mock_validate.return_value = MagicMock(valid=True, errors=[])

            executor.execute_red("Test add function", "add.py")

            mock_dispatcher.send_request.assert_called_once()
            call_args = mock_dispatcher.send_request.call_args
            assert call_args[0][0] == "tdd_worker"

    def test_execute_red_writes_test_file(
        self,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should write test file to working dir."""
        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=True,
            response='```python\ndef test_add():\n    assert add(1, 2) == 3\n```',
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with patch("orchestrator.validate_test.validate") as mock_validate:
            mock_validate.return_value = MagicMock(valid=True, errors=[])

            result = executor.execute_red("Test add function", "add.py")

            test_file = temp_working_dir / "test_add.py"
            assert test_file.exists()
            assert "def test_add():" in test_file.read_text()

    def test_execute_red_runs_pytest(
        self,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should run pytest on generated test."""
        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with patch("orchestrator.validate_test.validate") as mock_validate:
            mock_validate.return_value = MagicMock(valid=True, errors=[])

            executor.execute_red("Test add function", "add.py")

            mock_pytest_runner.run_tests.assert_called_once()

    def test_execute_red_raises_on_dispatch_error(
        self,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should raise DispatchError on model failure."""
        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=False, error="Model unavailable"
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with pytest.raises(DispatchError) as exc_info:
            executor.execute_red("Test add function", "add.py")

        assert "Model unavailable" in str(exc_info.value)

    def test_execute_red_raises_on_passing_test(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should raise InvalidTestError if test passes."""
        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with pytest.raises(InvalidTestError) as exc_info:
            executor.execute_red("Test add function", "add.py")

        assert "passed in RED phase" in str(exc_info.value)

    def test_execute_red_validates_test(
        self,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should validate generated test."""
        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with patch("orchestrator.validate_test.validate") as mock_validate:
            mock_validate.return_value = MagicMock(
                valid=False, errors=["Trivial assertion"]
            )

            with pytest.raises(InvalidTestError) as exc_info:
                executor.execute_red("Test add function", "add.py")

            assert "Trivial assertion" in str(exc_info.value)

    def test_execute_red_returns_result(
        self,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_red should return RedResult."""
        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with patch("orchestrator.validate_test.validate") as mock_validate:
            mock_validate.return_value = MagicMock(valid=True, errors=[])

            result = executor.execute_red("Test add function", "add.py")

            assert isinstance(result, RedResult)
            assert result.test_failed is True
            assert "test_add.py" in result.test_path


class TestTDDCycleExecutorGreenPhase:
    """Test GREEN phase execution."""

    def test_execute_green_dispatches_with_test_context(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_green should include test content in dispatch."""
        # Create test file
        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        executor.execute_green(red_result, "add.py")

        call_args = mock_dispatcher.send_request.call_args
        prompt_vars = call_args[0][1]
        assert "test_add()" in prompt_vars["task_description"]
        assert prompt_vars["phase"] == "green"

    def test_execute_green_writes_impl_file(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_green should write implementation file."""
        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=True,
            response='```python\ndef add(a, b):\n    return a + b\n```',
        )

        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        result = executor.execute_green(red_result, "add.py")

        impl_file = temp_working_dir / "add.py"
        assert impl_file.exists()
        assert "def add(a, b):" in impl_file.read_text()

    def test_execute_green_raises_on_failing_test(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_green should raise NeedsRetryError if test still fails."""
        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.FAILED, exit_code=1
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        with pytest.raises(NeedsRetryError) as exc_info:
            executor.execute_green(red_result, "add.py")

        assert "still fails" in str(exc_info.value)

    def test_execute_green_includes_previous_error(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_green should include previous error in retry."""
        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        executor.execute_green(
            red_result, "add.py", previous_error="NameError: add not defined"
        )

        call_args = mock_dispatcher.send_request.call_args
        prompt_vars = call_args[0][1]
        assert prompt_vars["previous_error"] == "NameError: add not defined"

    def test_execute_green_returns_result(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_green should return GreenResult."""
        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        result = executor.execute_green(red_result, "add.py")

        assert isinstance(result, GreenResult)
        assert result.test_passed is True
        assert "add.py" in result.impl_path


class TestTDDCycleExecutorRefactorPhase:
    """Test REFACTOR phase execution."""

    def test_execute_refactor_dispatches_with_impl(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_refactor should dispatch with implementation content."""
        impl_path = temp_working_dir / "add.py"
        impl_path.write_text("def add(a, b): return a + b")

        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add(): assert add(1, 2) == 3")

        green_result = GreenResult(
            impl_path=str(impl_path),
            test_output="PASSED",
            test_passed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        executor.execute_refactor(green_result, str(test_path))

        call_args = mock_dispatcher.send_request.call_args
        prompt_vars = call_args[0][1]
        assert "add(a, b)" in prompt_vars["code"]  # Implementation code is in 'code' field
        assert prompt_vars["phase"] == "refactor"

    def test_execute_refactor_reverts_on_failure(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_refactor should revert changes if tests fail."""
        original_code = "def add(a, b): return a + b"
        impl_path = temp_working_dir / "add.py"
        impl_path.write_text(original_code)

        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add(): assert add(1, 2) == 3")

        green_result = GreenResult(
            impl_path=str(impl_path),
            test_output="PASSED",
            test_passed=True,
        )

        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=True,
            response='```python\ndef add(a, b): return "broken"\n```',
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.FAILED, exit_code=1
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        result = executor.execute_refactor(green_result, str(test_path))

        assert result.reverted is True
        assert impl_path.read_text() == original_code

    def test_execute_refactor_skips_on_dispatch_failure(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_refactor should skip if dispatch fails."""
        impl_path = temp_working_dir / "add.py"
        impl_path.write_text("def add(a, b): return a + b")

        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add(): assert add(1, 2) == 3")

        green_result = GreenResult(
            impl_path=str(impl_path),
            test_output="PASSED",
            test_passed=True,
        )

        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=False, error="Model unavailable"
        )

        mock_pytest_runner = MagicMock()

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        result = executor.execute_refactor(green_result, str(test_path))

        assert result.test_passed is True
        assert "skipped" in result.test_output.lower()

    def test_execute_refactor_returns_result(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """execute_refactor should return RefactorResult."""
        impl_path = temp_working_dir / "add.py"
        impl_path.write_text("def add(a, b): return a + b")

        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add(): assert add(1, 2) == 3")

        green_result = GreenResult(
            impl_path=str(impl_path),
            test_output="PASSED",
            test_passed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        result = executor.execute_refactor(green_result, str(test_path))

        assert isinstance(result, RefactorResult)
        assert result.test_passed is True


class TestTDDCycleExecutorRetryLoop:
    """Test GREEN phase with retry loop."""

    def test_execute_green_with_retry_succeeds_first_try(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """Retry loop should succeed on first attempt."""
        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED, exit_code=0
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        from orchestrator.retry_policy import RetryPolicy
        policy = RetryPolicy(max_attempts=3)

        result = executor.execute_green_with_retry(red_result, "add.py", policy)

        assert result.test_passed is True
        # Note: With escalation ladder, policy is used for config, not state tracking

    def test_execute_green_with_retry_succeeds_after_retries(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """Retry loop should succeed after failed attempts."""
        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        call_count = 0
        def mock_run(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return MockPytestResult(status=TestStatus.FAILED, exit_code=1)
            return MockPytestResult(status=TestStatus.PASSED, exit_code=0)

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.side_effect = mock_run

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        from orchestrator.retry_policy import RetryPolicy
        policy = RetryPolicy(max_attempts=5, base_delay=0)

        result = executor.execute_green_with_retry(red_result, "add.py", policy)

        assert result.test_passed is True
        assert call_count >= 3  # May be more with escalation ladder

    def test_execute_green_with_retry_escalates_to_user_on_failure(
        self,
        mock_dispatcher: MagicMock,
        temp_working_dir: Path,
    ):
        """Retry loop should escalate to user (ASK) after exhausting retries and search."""
        from orchestrator.tdd_cycle import EscalateToUserError

        test_path = temp_working_dir / "test_add.py"
        test_path.write_text("def test_add():\n    assert add(1, 2) == 3")

        red_result = RedResult(
            test_path=str(test_path),
            test_output="FAILED",
            test_failed=True,
        )

        mock_pytest_runner = MagicMock()
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.FAILED, exit_code=1
        )

        executor = TDDCycleExecutor(
            mock_dispatcher, str(temp_working_dir), mock_pytest_runner
        )

        from orchestrator.retry_policy import RetryPolicy
        policy = RetryPolicy(max_attempts=2, base_delay=0)

        # With escalation ladder: RETRY(2) -> SEARCH(1) -> ASK (raises EscalateToUserError)
        with pytest.raises(EscalateToUserError) as exc_info:
            executor.execute_green_with_retry(red_result, "add.py", policy)

        # Error history should contain retry failures + search failure
        assert len(exc_info.value.error_history) >= 2


# =============================================================================
# TDDFullCycleRunner Tests
# =============================================================================


class TestTDDFullCycleRunnerInit:
    """Test TDDFullCycleRunner initialization."""

    def test_init_stores_dependencies(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Runner should store provided dependencies."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        assert runner.worktree_manager == mock_worktree_manager
        assert runner.dispatcher == mock_dispatcher

    def test_init_optional_dependencies(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
    ):
        """Runner should accept optional dependencies."""
        from orchestrator.retry_policy import RetryPolicy
        policy = RetryPolicy(max_attempts=3)

        runner = TDDFullCycleRunner(
            mock_worktree_manager,
            mock_dispatcher,
            pytest_runner=mock_pytest_runner,
            retry_policy=policy,
            queue_path="/queue.json",
            northstar_path="/NORTHSTAR.md",
        )

        assert runner.pytest_runner == mock_pytest_runner
        assert runner.retry_policy == policy
        assert runner.queue_path == "/queue.json"
        assert runner.northstar_path == "/NORTHSTAR.md"


class TestTDDFullCycleRunnerStartCycle:
    """Test start_cycle method."""

    def test_start_cycle_creates_worktree(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """start_cycle should create worktree."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        runner.start_cycle(
            task_id="task_001",
            task_description="Test add function",
            target_file="add.py",
        )

        mock_worktree_manager.create.assert_called_once_with(
            task_id="task_001", attempt=1
        )

    def test_start_cycle_initializes_state_machine(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """start_cycle should initialize TDDCycle in RED state."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        runner.start_cycle(
            task_id="task_001",
            task_description="Test add function",
            target_file="add.py",
        )

        assert runner._cycle is not None
        assert runner._cycle.state == CycleState.RED

    def test_start_cycle_stores_task_info(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """start_cycle should store task information."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        runner.start_cycle(
            task_id="task_001",
            task_description="Test add function",
            target_file="add.py",
        )

        assert runner._task_id == "task_001"
        assert runner._task_description == "Test add function"
        assert runner._target_file == "add.py"


class TestTDDFullCycleRunnerPhases:
    """Test phase execution methods."""

    def test_run_red_phase_without_start_raises(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """run_red_phase should raise if start_cycle not called."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        with pytest.raises(RuntimeError) as exc_info:
            runner.run_red_phase()

        assert "start_cycle" in str(exc_info.value)

    def test_run_green_phase_without_red_raises(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """run_green_phase should raise if run_red_phase not called."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        # Start cycle but don't run red phase
        mock_worktree_manager.create.return_value = "/tmp/worktree"
        runner.start_cycle("task_001", "desc", "add.py")

        # run_red_phase would set _red_result, so this should fail
        with pytest.raises(RuntimeError) as exc_info:
            runner.run_green_phase()

        assert "run_red_phase" in str(exc_info.value)

    def test_finish_cycle_without_green_raises(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """finish_cycle should raise if run_green_phase not called."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        with pytest.raises(RuntimeError) as exc_info:
            runner.finish_cycle()

        assert "run_green_phase" in str(exc_info.value)


class TestTDDFullCycleRunnerAbort:
    """Test abort_cycle method."""

    def test_abort_cycle_cleans_up(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """abort_cycle should cleanup worktree."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        mock_worktree_manager.create.return_value = "/tmp/worktree"
        runner.start_cycle("task_001", "desc", "add.py")

        runner.abort_cycle()

        mock_worktree_manager.cleanup.assert_called_once_with(task_id="task_001")

    def test_abort_cycle_resets_state(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """abort_cycle should reset internal state."""
        runner = TDDFullCycleRunner(mock_worktree_manager, mock_dispatcher)

        mock_worktree_manager.create.return_value = "/tmp/worktree"
        runner.start_cycle("task_001", "desc", "add.py")

        runner.abort_cycle()

        assert runner._cycle is None
        assert runner._executor is None
        assert runner._red_result is None
        assert runner._green_result is None


# =============================================================================
# ExecutionContext Tests
# =============================================================================


class TestExecutionContext:
    """Test ExecutionContext dataclass."""

    def test_context_stores_required_fields(self, sample_task: TaskModel, mock_dispatcher: MagicMock):
        """Context should store required fields."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=None,
            branch_name="feature/task_001",
            dispatcher=mock_dispatcher,
            config={},
        )

        assert ctx.task == sample_task
        assert ctx.branch_name == "feature/task_001"
        assert ctx.dispatcher == mock_dispatcher

    def test_context_optional_fields_default_to_none(
        self, sample_task: TaskModel, mock_dispatcher: MagicMock
    ):
        """Context optional fields should default to None."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=None,
            branch_name="",
            dispatcher=mock_dispatcher,
            config={},
        )

        assert ctx.queue_path is None
        assert ctx.northstar_path is None
        assert ctx.worktree_manager is None
        assert ctx.tdd_runner is None
        assert ctx.qa_agent is None
        assert ctx.memory_agent is None


# =============================================================================
# Pipeline Stage Tests
# =============================================================================


class TestStageCreateWorktree:
    """Test stage_create_worktree function."""

    def test_creates_worktree(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
        mock_worktree_manager: MagicMock,
    ):
        """Should create worktree and return updated context."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=None,
            branch_name="",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=mock_worktree_manager,
        )

        new_ctx, error = stage_create_worktree(ctx)

        assert error is None
        assert new_ctx is not None
        assert new_ctx.worktree_path == Path("/tmp/hc_worktree_test_task")
        mock_worktree_manager.create.assert_called_once()

    def test_returns_error_without_manager(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should return error if no worktree manager."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=None,
            branch_name="",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=None,
        )

        new_ctx, error = stage_create_worktree(ctx)

        assert new_ctx is None
        assert "not configured" in error

    def test_returns_error_on_exception(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
        mock_worktree_manager: MagicMock,
    ):
        """Should return error on exception."""
        mock_worktree_manager.create.side_effect = Exception("Disk full")

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=None,
            branch_name="",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=mock_worktree_manager,
        )

        new_ctx, error = stage_create_worktree(ctx)

        assert new_ctx is None
        assert "Disk full" in error


class TestStageRunTDD:
    """Test stage_run_tdd function."""

    def test_returns_error_without_runner(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should return error if no TDD runner."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            tdd_runner=None,
        )

        result, error = stage_run_tdd(ctx)

        assert result is None
        assert "not configured" in error

    def test_returns_error_without_files(
        self,
        mock_dispatcher: MagicMock,
    ):
        """Should return error if task has no files."""
        task = TaskModel(
            id="task_001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal",
            files=[],  # No files
        )

        mock_tdd_runner = MagicMock()

        ctx = ExecutionContext(
            task=task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            tdd_runner=mock_tdd_runner,
        )

        result, error = stage_run_tdd(ctx)

        assert result is None
        assert "no files specified" in error.lower()

    def test_runs_tdd_cycle(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should run complete TDD cycle."""
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            tdd_runner=mock_tdd_runner,
        )

        result, error = stage_run_tdd(ctx)

        assert error is None
        assert result is not None
        mock_tdd_runner.start_cycle.assert_called_once()
        mock_tdd_runner.run_red_phase.assert_called_once()
        mock_tdd_runner.run_green_phase.assert_called_once()
        mock_tdd_runner.finish_cycle.assert_called_once()

    def test_aborts_on_exception(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should abort cycle on exception."""
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.run_red_phase.side_effect = Exception("Model failed")

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            tdd_runner=mock_tdd_runner,
        )

        result, error = stage_run_tdd(ctx)

        assert result is None
        assert "Model failed" in error
        mock_tdd_runner.abort_cycle.assert_called_once()


class TestStageQAReview:
    """Test stage_qa_review function."""

    def test_skips_with_skip_qa_flag(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should skip if skip_qa=True is explicitly set."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            qa_agent=None,
            skip_qa=True,  # Explicit skip required
        )

        tdd_result = CycleResult(state=CycleState.DONE)

        result, error = stage_qa_review(ctx, tdd_result)

        assert error is None  # Skipped, not error
        assert result is None

    def test_raises_without_qa_agent_and_no_skip_flag(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should raise ConfigurationError if no QA agent and skip_qa=False."""
        from orchestrator.execution import ConfigurationError

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            qa_agent=None,
            skip_qa=False,  # No explicit skip
        )

        tdd_result = CycleResult(state=CycleState.DONE)

        with pytest.raises(ConfigurationError) as exc_info:
            stage_qa_review(ctx, tdd_result)

        assert "QA agent required" in str(exc_info.value)

    def test_returns_error_on_rejection(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should return error on QA rejection."""
        mock_qa = MagicMock()
        mock_qa.review.return_value = MagicMock(
            decision="REJECTED",
            summary="Code quality issues",
        )

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            qa_agent=mock_qa,
        )

        tdd_result = CycleResult(
            state=CycleState.DONE,
            green_result=GreenResult(
                impl_path="/tmp/add.py",
                test_output="PASSED",
                test_passed=True,
            ),
        )

        with patch("builtins.open", MagicMock()):
            with patch.object(Path, "read_text", return_value="code"):
                result, error = stage_qa_review(ctx, tdd_result)

        assert result is not None
        assert "REJECTED" in error


class TestStageDNACheck:
    """Test stage_dna_check function."""

    def test_skips_with_skip_dna_flag(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should skip if skip_dna=True is explicitly set."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            queue_path=None,
            northstar_path=None,
            skip_dna=True,  # Explicit skip required
        )

        result, error = stage_dna_check(ctx)

        assert error is None  # Skipped
        assert result is None

    def test_raises_without_paths_and_no_skip_flag(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should raise ConfigurationError if paths not configured and skip_dna=False."""
        from orchestrator.execution import ConfigurationError

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            queue_path=None,
            northstar_path=None,
            skip_dna=False,  # No explicit skip
        )

        with pytest.raises(ConfigurationError) as exc_info:
            stage_dna_check(ctx)

        assert "queue_path and northstar_path required" in str(exc_info.value)

    def test_returns_error_on_drift(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should return error on DNA drift."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            queue_path="/queue.json",
            northstar_path="/NORTHSTAR.md",
        )

        with patch("orchestrator.dna_check.check_task_before_merge") as mock_check:
            mock_check.return_value = MagicMock(
                approved=False,
                reason="Goal not found in NORTHSTAR",
                lineage_valid=False,  # Triggers "DNA drift detected" message
                integration_valid=True,
            )

            result, error = stage_dna_check(ctx)

        assert result is not None
        assert "drift" in error.lower()


class TestStageMerge:
    """Test stage_merge function."""

    def test_returns_error_without_manager(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should return error if no worktree manager."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=None,
        )

        result, error = stage_merge(ctx)

        assert result is None
        assert "not configured" in error

    def test_returns_error_on_conflict(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
        mock_worktree_manager: MagicMock,
    ):
        """Should return error on merge conflict."""
        mock_worktree_manager.merge.return_value = MagicMock(
            success=False,
            message="Merge conflict",
        )

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=mock_worktree_manager,
        )

        result, error = stage_merge(ctx)

        assert result is not None
        assert "conflict" in error.lower()


class TestStageUpdateMemory:
    """Test stage_update_memory function."""

    def test_skips_without_agent(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Should skip if no memory agent."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            memory_agent=None,
        )

        result, error = stage_update_memory(ctx)

        assert error is None
        assert result is None

    def test_never_returns_error(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """Memory stage should never return error (graceful degradation)."""
        mock_memory = MagicMock()
        mock_memory.update_context.side_effect = Exception("Write failed")

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            memory_agent=mock_memory,
        )

        result, error = stage_update_memory(ctx)

        assert error is None  # Never fails


class TestStageCleanup:
    """Test stage_cleanup function."""

    def test_calls_cleanup(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
        mock_worktree_manager: MagicMock,
    ):
        """Should call worktree cleanup."""
        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=mock_worktree_manager,
        )

        stage_cleanup(ctx)

        mock_worktree_manager.cleanup.assert_called_once_with(
            task_id=sample_task.id, delete_branch=True
        )

    def test_handles_exception_gracefully(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
        mock_worktree_manager: MagicMock,
    ):
        """Should not raise on cleanup error."""
        mock_worktree_manager.cleanup.side_effect = Exception("Cleanup failed")

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            worktree_manager=mock_worktree_manager,
        )

        # Should not raise
        stage_cleanup(ctx)


# =============================================================================
# TaskPipeline Tests
# =============================================================================


class TestTaskPipelineInit:
    """Test TaskPipeline initialization."""

    def test_stores_dependencies(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Pipeline should store dependencies."""
        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
        )

        assert pipeline.worktree_manager == mock_worktree_manager
        assert pipeline.dispatcher == mock_dispatcher

    def test_stores_optional_dependencies(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Pipeline should store optional dependencies."""
        mock_qa = MagicMock()
        mock_memory = MagicMock()

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            qa_agent=mock_qa,
            memory_agent=mock_memory,
            queue_path="/queue.json",
            northstar_path="/NORTHSTAR.md",
            config={"key": "value"},
        )

        assert pipeline.qa_agent == mock_qa
        assert pipeline.memory_agent == mock_memory
        assert pipeline.queue_path == "/queue.json"
        assert pipeline.northstar_path == "/NORTHSTAR.md"
        assert pipeline.config == {"key": "value"}


class TestTaskPipelineExecute:
    """Test TaskPipeline.execute method."""

    def test_execute_returns_result(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """execute should return ExecutionResult."""
        # Mock TDD runner
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        result = pipeline.execute(sample_task)

        assert isinstance(result, ExecutionResult)
        assert result.task_id == sample_task.id

    def test_execute_successful_pipeline(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Successful pipeline should reach cleanup stage."""
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        result = pipeline.execute(sample_task)

        assert result.success is True
        assert result.stage_reached == "cleanup"

    def test_execute_fails_on_worktree_error(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Pipeline should fail if worktree creation fails."""
        mock_worktree_manager.create.side_effect = Exception("Disk full")

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
        )

        result = pipeline.execute(sample_task)

        assert result.success is False
        assert result.stage_reached == "worktree"
        assert "Disk" in result.error

    def test_execute_fails_on_tdd_error(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Pipeline should fail if TDD cycle fails."""
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.run_red_phase.side_effect = Exception("Model error")

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        result = pipeline.execute(sample_task)

        assert result.success is False
        assert result.stage_reached == "tdd"

    def test_execute_fails_on_qa_rejection(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Pipeline should fail if QA rejects."""
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE,
            green_result=GreenResult("/impl.py", "PASSED", True),
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        mock_qa = MagicMock()
        mock_qa.review.return_value = MagicMock(
            decision="REJECTED",
            summary="Quality issues",
        )

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            qa_agent=mock_qa,
        )

        with patch.object(Path, "read_text", return_value="code"):
            result = pipeline.execute(sample_task)

        assert result.success is False
        assert result.stage_reached == "qa"

    def test_execute_always_cleans_up(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Cleanup should always run, even on failure."""
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.run_green_phase.side_effect = Exception("Failed")

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        result = pipeline.execute(sample_task)

        assert result.success is False
        # Cleanup should still be called
        mock_worktree_manager.cleanup.assert_called()


class TestTaskPipelineStageOrder:
    """Test that pipeline stages execute in correct order."""

    def test_stage_order(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Stages should execute in defined order."""
        call_order = []

        # Store the original return value before setting side_effect
        worktree_path = "/tmp/hc_worktree_test_task"

        def tracked_create(*args, **kwargs):
            call_order.append("worktree")
            return worktree_path
        mock_worktree_manager.create.side_effect = tracked_create

        # Mock TDD
        mock_tdd_runner = MagicMock()
        def start_cycle(*args, **kwargs):
            call_order.append("tdd_start")
        def run_red(*args, **kwargs):
            call_order.append("tdd_red")
        def run_green(*args, **kwargs):
            call_order.append("tdd_green")
        def finish_cycle(*args, **kwargs):
            call_order.append("tdd_finish")
            return CycleResult(state=CycleState.DONE)

        mock_tdd_runner.start_cycle.side_effect = start_cycle
        mock_tdd_runner.run_red_phase.side_effect = run_red
        mock_tdd_runner.run_green_phase.side_effect = run_green
        mock_tdd_runner.finish_cycle.side_effect = finish_cycle

        def create_runner(**kwargs):
            return mock_tdd_runner

        # Mock merge
        def tracked_merge(*args, **kwargs):
            call_order.append("merge")
            return MagicMock(success=True, message="OK")
        mock_worktree_manager.merge.side_effect = tracked_merge

        # Mock cleanup
        def tracked_cleanup(*args, **kwargs):
            call_order.append("cleanup")
        mock_worktree_manager.cleanup.side_effect = tracked_cleanup

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        pipeline.execute(sample_task)

        # Note: cleanup is called first to clean up any stale worktrees from previous attempts,
        # then again at the end as the final stage
        expected_order = [
            "cleanup",  # Pre-worktree cleanup (safety measure)
            "worktree",
            "tdd_start", "tdd_red", "tdd_green", "tdd_finish",
            "merge",
            "cleanup",  # Final cleanup
        ]
        assert call_order == expected_order


# =============================================================================
# Execution Loop Tests
# =============================================================================


class TestExecutionLoop:
    """Test execution_loop function."""

    def test_loop_processes_tasks(
        self,
        tmp_path: Path,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Loop should process ready tasks."""
        # Create queue file
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "open",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Goal",
                    "files": ["add.py"],
                }
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=pipeline,
            max_tasks=1,
        )

        assert len(results) == 1
        assert results[0].task_id == "task_001"

    def test_loop_respects_max_tasks(
        self,
        tmp_path: Path,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Loop should stop after max_tasks."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": f"task_{i}",
                    "status": "open",
                    "priority": i,
                    "description": f"Task {i}",
                    "northstar_goal": "Goal",
                    "files": ["add.py"],
                }
                for i in range(5)
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=pipeline,
            max_tasks=2,
        )

        assert len(results) == 2

    def test_loop_stops_when_no_ready_tasks(
        self,
        tmp_path: Path,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Loop should stop when no ready tasks."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "blocked",  # Not ready
                    "priority": 1,
                    "description": "Blocked task",
                    "northstar_goal": "Goal",
                    "files": ["add.py"],
                }
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        pipeline = MagicMock()

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=pipeline,
        )

        assert len(results) == 0
        pipeline.execute.assert_not_called()

    def test_loop_updates_task_status(
        self,
        tmp_path: Path,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Loop should update task status after execution."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "open",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Goal",
                    "files": ["add.py"],
                }
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=pipeline,
            max_tasks=1,
        )

        # Read updated queue
        updated_data = json.loads(queue_file.read_text())
        assert updated_data["tasks"][0]["status"] == "complete"

    def test_loop_marks_failed_as_blocked(
        self,
        tmp_path: Path,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Loop should mark failed tasks as blocked."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "open",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Goal",
                    "files": ["add.py"],
                }
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        # Pipeline that fails
        mock_pipeline = MagicMock()
        mock_pipeline.execute.return_value = ExecutionResult(
            success=False,
            task_id="task_001",
            stage_reached="tdd",
            error="TDD failed",
        )

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=mock_pipeline,
            max_tasks=1,
        )

        updated_data = json.loads(queue_file.read_text())
        assert updated_data["tasks"][0]["status"] == "blocked"


# =============================================================================
# ExecutionResult Tests
# =============================================================================


class TestExecutionResult:
    """Test ExecutionResult dataclass."""

    def test_result_stores_success_fields(self):
        """Result should store success case fields."""
        result = ExecutionResult(
            success=True,
            task_id="task_001",
            stage_reached="cleanup",
        )

        assert result.success is True
        assert result.task_id == "task_001"
        assert result.stage_reached == "cleanup"
        assert result.error is None

    def test_result_stores_failure_fields(self):
        """Result should store failure case fields."""
        result = ExecutionResult(
            success=False,
            task_id="task_001",
            stage_reached="tdd",
            error="Model unavailable",
        )

        assert result.success is False
        assert result.error == "Model unavailable"

    def test_result_stores_phase_results(self):
        """Result should store optional phase results."""
        tdd_result = CycleResult(state=CycleState.DONE)

        result = ExecutionResult(
            success=True,
            task_id="task_001",
            stage_reached="cleanup",
            tdd_result=tdd_result,
        )

        assert result.tdd_result == tdd_result


# =============================================================================
# Exception Classes Tests
# =============================================================================


class TestExceptionClasses:
    """Test custom exception classes."""

    def test_invalid_transition_error(self):
        """InvalidTransitionError should be an Exception."""
        error = InvalidTransitionError("Cannot transition from INIT to DONE")
        assert isinstance(error, Exception)
        assert "INIT" in str(error)

    def test_invalid_test_error(self):
        """InvalidTestError should be an Exception."""
        error = InvalidTestError("Test passes without implementation")
        assert isinstance(error, Exception)

    def test_needs_retry_error(self):
        """NeedsRetryError should be an Exception."""
        error = NeedsRetryError("Implementation incomplete")
        assert isinstance(error, Exception)

    def test_dispatch_error(self):
        """DispatchError should be an Exception."""
        error = DispatchError("Model unavailable")
        assert isinstance(error, Exception)

    def test_max_retries_exceeded(self):
        """MaxRetriesExceeded should store retry info."""
        error = MaxRetriesExceeded(
            retry_count=5,
            error_history=["err1", "err2", "err3", "err4", "err5"],
        )

        assert error.retry_count == 5
        assert len(error.error_history) == 5
        assert "err5" in str(error)  # Last error in message

    def test_stage_error(self):
        """StageError should be an Exception."""
        error = StageError("Worktree creation failed")
        assert isinstance(error, Exception)


# =============================================================================
# Result Dataclass Tests
# =============================================================================


class TestRedResult:
    """Test RedResult dataclass."""

    def test_stores_fields(self):
        """RedResult should store all fields."""
        result = RedResult(
            test_path="/tmp/test_add.py",
            test_output="FAILED - assertion error",
            test_failed=True,
        )

        assert result.test_path == "/tmp/test_add.py"
        assert "FAILED" in result.test_output
        assert result.test_failed is True


class TestGreenResult:
    """Test GreenResult dataclass."""

    def test_stores_fields(self):
        """GreenResult should store all fields."""
        result = GreenResult(
            impl_path="/tmp/add.py",
            test_output="PASSED - 1 test",
            test_passed=True,
        )

        assert result.impl_path == "/tmp/add.py"
        assert "PASSED" in result.test_output
        assert result.test_passed is True


class TestRefactorResult:
    """Test RefactorResult dataclass."""

    def test_stores_fields(self):
        """RefactorResult should store all fields."""
        result = RefactorResult(
            impl_path="/tmp/add.py",
            test_output="PASSED",
            test_passed=True,
            reverted=False,
        )

        assert result.impl_path == "/tmp/add.py"
        assert result.test_passed is True
        assert result.reverted is False

    def test_reverted_default_false(self):
        """RefactorResult.reverted should default to False."""
        result = RefactorResult(
            impl_path="/tmp/add.py",
            test_output="PASSED",
            test_passed=True,
        )

        assert result.reverted is False


# =============================================================================
# Integration Tests
# =============================================================================


class TestFullTDDCycleIntegration:
    """Integration tests for complete TDD cycle."""

    def test_complete_successful_cycle(self):
        """Complete TDD cycle should transition through all states."""
        cycle = TDDCycle()

        # RED
        cycle.start_red()
        assert cycle.state == CycleState.RED

        cycle.set_red_result(RedResult("/test.py", "FAILED", True))
        cycle.complete_red(test_failed=True)
        assert cycle.state == CycleState.GREEN

        # GREEN
        cycle.set_green_result(GreenResult("/impl.py", "PASSED", True))
        cycle.complete_green(test_passed=True)
        assert cycle.state == CycleState.REFACTOR

        # REFACTOR
        cycle.set_refactor_result(RefactorResult("/impl.py", "PASSED", True, False))
        cycle.complete_refactor(test_passed=True)
        assert cycle.state == CycleState.DONE

        # Verify final result
        result = cycle.get_result()
        assert result.state == CycleState.DONE
        assert result.red_result is not None
        assert result.green_result is not None
        assert result.refactor_result is not None

    def test_cycle_with_skip_refactor(self):
        """Cycle can skip refactor and still complete."""
        cycle = TDDCycle()

        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.skip_refactor()

        assert cycle.state == CycleState.DONE

        result = cycle.get_result()
        assert result.refactor_result is None

    def test_cycle_fails_at_red(self):
        """Cycle can fail at RED phase."""
        cycle = TDDCycle()

        cycle.start_red()
        cycle.mark_failed("Dispatch error")

        assert cycle.state == CycleState.FAILED
        assert cycle.get_result().failure_reason == "Dispatch error"

    def test_cycle_fails_at_green(self):
        """Cycle can fail at GREEN phase after retries."""
        cycle = TDDCycle()

        cycle.start_red()
        cycle.complete_red(test_failed=True)

        # Simulate retries
        cycle.increment_retry()
        cycle.increment_retry()
        cycle.increment_retry()

        cycle.mark_failed("Max retries exceeded")

        assert cycle.state == CycleState.FAILED
        assert cycle.get_result().retry_count == 3


class TestPipelineRollback:
    """Test pipeline rollback behavior."""

    def test_failed_merge_preserves_worktree(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Failed merge should preserve worktree for debugging."""
        # Mock successful TDD
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        # Mock failed merge
        mock_worktree_manager.merge.return_value = MagicMock(
            success=False,
            message="Conflict",
        )

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
        )

        result = pipeline.execute(sample_task)

        assert result.success is False
        # Cleanup still runs (cleanup always runs), but merge failed
        assert result.stage_reached == "merge"


class TestCheckpointRecovery:
    """Test checkpoint and recovery scenarios."""

    def test_in_progress_task_detected(self, tmp_path: Path):
        """Queue should detect in_progress tasks."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "in_progress",  # Crashed mid-execution
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Goal",
                    "files": ["add.py"],
                }
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        from orchestrator.queue_manager import QueueManager
        manager = QueueManager(str(queue_file))
        queue = manager.load()

        # Find in_progress tasks
        in_progress = [t for t in queue.tasks if t.status == TaskStatus.IN_PROGRESS]
        assert len(in_progress) == 1
        assert in_progress[0].id == "task_001"


# =============================================================================
# Edge Case Tests
# =============================================================================


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_empty_queue(self, tmp_path: Path):
        """Loop should handle empty queue."""
        queue_file = tmp_path / "queue.json"
        queue_file.write_text('{"tasks": []}')

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=MagicMock(),
        )

        assert len(results) == 0

    def test_all_tasks_complete(self, tmp_path: Path):
        """Loop should handle all-complete queue."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "complete",
                    "priority": 1,
                    "description": "Done task",
                    "northstar_goal": "Goal",
                    "files": [],
                }
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        results = execution_loop(
            queue_path=str(queue_file),
            config={},
            pipeline=MagicMock(),
        )

        assert len(results) == 0

    def test_task_with_unsatisfied_dependencies(self, tmp_path: Path):
        """Task with unmet dependencies should not be selected."""
        queue_file = tmp_path / "queue.json"
        queue_data = {
            "tasks": [
                {
                    "id": "task_001",
                    "status": "open",
                    "priority": 1,
                    "description": "Blocked by task_002",
                    "northstar_goal": "Goal",
                    "files": [],
                    "dependencies": ["task_002"],
                },
                {
                    "id": "task_002",
                    "status": "open",
                    "priority": 2,
                    "description": "Dependency",
                    "northstar_goal": "Goal",
                    "files": [],
                },
            ]
        }
        queue_file.write_text(json.dumps(queue_data))

        from orchestrator.task_selector import TaskSelector
        from orchestrator.queue_manager import QueueManager

        manager = QueueManager(str(queue_file))
        queue = manager.load()
        selector = TaskSelector()

        # Should select task_002 (no dependencies)
        task = selector.get_next_task(queue)
        assert task is not None
        assert task.id == "task_002"

    def test_cycle_state_immutability_after_done(self):
        """DONE state should be terminal."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.complete_red(test_failed=True)
        cycle.complete_green(test_passed=True)
        cycle.skip_refactor()

        assert cycle.state == CycleState.DONE

        # Cannot transition from DONE
        with pytest.raises(InvalidTransitionError):
            cycle.start_red()

    def test_cycle_state_immutability_after_failed(self):
        """FAILED state should be terminal."""
        cycle = TDDCycle()
        cycle.start_red()
        cycle.mark_failed("Error")

        assert cycle.state == CycleState.FAILED

        # Cannot transition from FAILED
        with pytest.raises(InvalidTransitionError):
            cycle.complete_red(test_failed=True)


# =============================================================================
# Logging Tests
# =============================================================================


class TestLogging:
    """Test logging behavior."""

    def test_tdd_cycle_logs_transitions(self, caplog):
        """TDDCycle should log state transitions."""
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.INFO)

        try:
            cycle = TDDCycle()
            cycle.start_red()

            assert "INIT" in caplog.text
            assert "red" in caplog.text.lower()
        finally:
            parent_logger.propagate = original_propagate

    def test_stage_run_tdd_logs_completion(self, caplog, sample_task, mock_dispatcher):
        """stage_run_tdd should log cycle completion."""
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.INFO)

        try:
            mock_tdd_runner = MagicMock()
            mock_tdd_runner.finish_cycle.return_value = CycleResult(
                state=CycleState.DONE
            )

            ctx = ExecutionContext(
                task=sample_task,
                worktree_path=Path("/tmp/worktree"),
                branch_name="feature/task",
                dispatcher=mock_dispatcher,
                config={},
                tdd_runner=mock_tdd_runner,
            )

            stage_run_tdd(ctx)

            assert "complete" in caplog.text.lower()
        finally:
            parent_logger.propagate = original_propagate


# =============================================================================
# Observability Integration Tests (PHASE-012)
# =============================================================================


class TestTaskPipelineObservability:
    """Test TaskPipeline metrics and watchdog integration."""

    def test_pipeline_stores_observability_components(
        self,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Pipeline should store metrics and watchdog."""
        mock_metrics = MagicMock()
        mock_watchdog = MagicMock()

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            metrics=mock_metrics,
            watchdog=mock_watchdog,
        )

        assert pipeline.metrics == mock_metrics
        assert pipeline.watchdog == mock_watchdog

    def test_pipeline_metrics_start_and_end_on_success(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Metrics should record task start and end on success."""
        mock_metrics = MagicMock()
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            metrics=mock_metrics,
        )

        result = pipeline.execute(sample_task)

        assert result.success
        mock_metrics.start_task.assert_called_once_with(sample_task.id)
        # end_task is called with optional kwargs
        mock_metrics.end_task.assert_called_once()
        call_args = mock_metrics.end_task.call_args
        assert call_args[0] == (sample_task.id, "complete")

    def test_pipeline_metrics_records_stages(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Metrics should record each stage start and end."""
        mock_metrics = MagicMock()
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            metrics=mock_metrics,
        )

        pipeline.execute(sample_task)

        # Verify stage tracking calls
        start_calls = [c[0] for c in mock_metrics.start_stage.call_args_list]
        end_calls = [c[0] for c in mock_metrics.end_stage.call_args_list]

        # Should have at least worktree, seed, tdd, memory, cleanup stages
        expected_stages = ["worktree", "seed", "tdd", "memory", "cleanup"]
        for stage in expected_stages:
            assert any(stage in str(c) for c in start_calls), f"Missing start for {stage}"
            assert any(stage in str(c) for c in end_calls), f"Missing end for {stage}"

    def test_pipeline_metrics_records_blocked_on_failure(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Metrics should record blocked status on failure."""
        mock_metrics = MagicMock()
        mock_worktree_manager.create.side_effect = Exception("Worktree error")

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            metrics=mock_metrics,
        )

        result = pipeline.execute(sample_task)

        assert not result.success
        mock_metrics.end_task.assert_called_once()
        call_args = mock_metrics.end_task.call_args
        assert call_args[0][1] == "blocked"
        assert call_args[1]["blocked_stage"] == "worktree"

    def test_pipeline_watchdog_checks_run_after_stages(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Watchdog checks should run after each stage."""
        mock_watchdog = MagicMock()
        mock_watchdog.run_checks.return_value = []
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            watchdog=mock_watchdog,
        )

        pipeline.execute(sample_task)

        # Watchdog should be called multiple times (after each stage)
        assert mock_watchdog.run_checks.call_count >= 3

    def test_pipeline_watchdog_cleared_on_completion(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
    ):
        """Watchdog alerts should be cleared when task completes."""
        mock_watchdog = MagicMock()
        mock_watchdog.run_checks.return_value = []
        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            watchdog=mock_watchdog,
        )

        pipeline.execute(sample_task)

        mock_watchdog.clear_task_alerts.assert_called_once_with(sample_task.id)

    def test_pipeline_metrics_failure_does_not_break_execution(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Metrics failures should not break pipeline execution."""
        mock_metrics = MagicMock()
        mock_metrics.start_task.side_effect = Exception("Metrics error")
        mock_metrics.start_stage.side_effect = Exception("Metrics error")

        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            metrics=mock_metrics,
        )

        # Should not raise despite metrics failures
        result = pipeline.execute(sample_task)
        assert result.success

    def test_pipeline_watchdog_failure_does_not_break_execution(
        self,
        sample_task: TaskModel,
        mock_worktree_manager: MagicMock,
        mock_dispatcher: MagicMock,
        mock_artifact_verification,
    ):
        """Watchdog failures should not break pipeline execution."""
        mock_watchdog = MagicMock()
        mock_watchdog.run_checks.side_effect = Exception("Watchdog error")

        mock_tdd_runner = MagicMock()
        mock_tdd_runner.finish_cycle.return_value = CycleResult(
            state=CycleState.DONE
        )

        def create_runner(**kwargs):
            return mock_tdd_runner

        pipeline = TaskPipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            tdd_runner_factory=create_runner,
            watchdog=mock_watchdog,
        )

        # Should not raise despite watchdog failures
        result = pipeline.execute(sample_task)
        assert result.success

    def test_execution_context_includes_observability(
        self,
        sample_task: TaskModel,
        mock_dispatcher: MagicMock,
    ):
        """ExecutionContext should accept metrics and watchdog."""
        mock_metrics = MagicMock()
        mock_watchdog = MagicMock()

        ctx = ExecutionContext(
            task=sample_task,
            worktree_path=Path("/tmp/worktree"),
            branch_name="feature/task",
            dispatcher=mock_dispatcher,
            config={},
            metrics=mock_metrics,
            watchdog=mock_watchdog,
        )

        assert ctx.metrics == mock_metrics
        assert ctx.watchdog == mock_watchdog


class TestScaffoldPythonPackage:
    """Test TDDCycleExecutor._scaffold_python_package method.

    This method auto-creates __init__.py files for Python packages when
    creating files in directories that don't exist yet. Essential for
    imports to work in TDD cycles.
    """

    def test_scaffold_creates_init_files_for_nested_path(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should create __init__.py files for nested package paths."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        # Target file in nested package: orchestrator/scout/types.py
        executor._scaffold_python_package("orchestrator/scout/types.py")

        # Verify __init__.py created at each level
        assert (tmp_path / "orchestrator" / "__init__.py").exists()
        assert (tmp_path / "orchestrator" / "scout" / "__init__.py").exists()

    def test_scaffold_does_not_overwrite_existing_init(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should not overwrite existing __init__.py with content."""
        # Create existing __init__.py with content
        pkg_dir = tmp_path / "mypackage"
        pkg_dir.mkdir()
        init_file = pkg_dir / "__init__.py"
        init_file.write_text("# Existing content\n__version__ = '1.0.0'\n")

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        executor._scaffold_python_package("mypackage/module.py")

        # Verify original content preserved
        content = init_file.read_text()
        assert "__version__ = '1.0.0'" in content

    def test_scaffold_skips_non_python_files(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should do nothing for non-Python files."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        executor._scaffold_python_package("config/settings.yaml")

        # No __init__.py should be created for non-Python files
        assert not (tmp_path / "config" / "__init__.py").exists()

    def test_scaffold_handles_root_level_file(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should handle files at worktree root (no package needed)."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        # File at root - no package scaffolding needed
        executor._scaffold_python_package("main.py")

        # No directories or init files should be created
        assert not any(p.name == "__init__.py" for p in tmp_path.iterdir())

    def test_scaffold_creates_directories_and_init_files(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should create both directories and __init__.py files."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        # Deep nested path that doesn't exist
        executor._scaffold_python_package("a/b/c/d/module.py")

        # All directories should exist with __init__.py
        assert (tmp_path / "a" / "__init__.py").exists()
        assert (tmp_path / "a" / "b" / "__init__.py").exists()
        assert (tmp_path / "a" / "b" / "c" / "__init__.py").exists()
        assert (tmp_path / "a" / "b" / "c" / "d" / "__init__.py").exists()

    def test_scaffold_idempotent(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Calling scaffold multiple times should be safe."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        # Call scaffold twice
        executor._scaffold_python_package("pkg/module.py")
        executor._scaffold_python_package("pkg/module.py")

        # Should still work, no errors
        assert (tmp_path / "pkg" / "__init__.py").exists()


# =============================================================================
# Wiring Check Enforcement Tests (Execution Gap Enforcement Plan)
# =============================================================================


class TestWiringCheckEnforcement:
    """Test wiring check enforcement in GREEN phase.

    Per the Execution Gap Enforcement Plan:
    - If wiring_check.success = false, task should FAIL even if unit tests pass
    - TDD worker returns JSON metadata with wiring_check field
    - execute_green must parse and enforce this check
    """

    def test_wiring_check_failure_blocks_task(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
    ):
        """Task should fail if wiring_check.success = false even with passing tests."""
        # Configure dispatcher to return passing code with failed wiring check
        response_with_failed_wiring = '''```python
def add(a, b):
    return a + b
```

```json
{
  "phase": "green",
  "test_file": "test_add.py",
  "impl_file": "add.py",
  "test_command": "pytest test_add.py -v",
  "exit_code": 0,
  "test_output": "1 passed",
  "status": "pass",
  "wiring_check": {
    "command": "python -c 'from add import add'",
    "success": false,
    "error": "ModuleNotFoundError: No module named 'add'"
  }
}
```'''
        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=True,
            response=response_with_failed_wiring,
        )

        # Configure pytest to pass (tests pass but wiring fails)
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
        )

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            pytest_runner=mock_pytest_runner,
        )

        # Create test file for RED result
        test_file = tmp_path / "test_add.py"
        test_file.write_text("def test_add(): assert add(2, 3) == 5")

        red_result = RedResult(
            test_path=str(test_file),
            test_output="FAILED",
            test_failed=True,
        )

        # execute_green should raise NeedsRetryError due to wiring check failure
        with pytest.raises(NeedsRetryError) as exc_info:
            executor.execute_green(red_result, "add.py")

        assert "WIRING CHECK FAILED" in str(exc_info.value)
        assert "ModuleNotFoundError" in str(exc_info.value)

    def test_wiring_check_success_allows_completion(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
    ):
        """Task should complete if wiring_check.success = true."""
        response_with_passing_wiring = '''```python
def add(a, b):
    return a + b
```

```json
{
  "phase": "green",
  "test_file": "test_add.py",
  "impl_file": "add.py",
  "test_command": "pytest test_add.py -v",
  "exit_code": 0,
  "test_output": "1 passed",
  "status": "pass",
  "wiring_check": {
    "command": "python -c 'from add import add'",
    "success": true,
    "error": null
  }
}
```'''
        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=True,
            response=response_with_passing_wiring,
        )

        # Configure pytest to pass
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
        )

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            pytest_runner=mock_pytest_runner,
        )

        # Create test file for RED result
        test_file = tmp_path / "test_add.py"
        test_file.write_text("def test_add(): assert add(2, 3) == 5")

        red_result = RedResult(
            test_path=str(test_file),
            test_output="FAILED",
            test_failed=True,
        )

        # Should complete successfully
        result = executor.execute_green(red_result, "add.py")
        assert result.test_passed is True

    def test_no_metadata_allows_completion(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
    ):
        """Task should complete if no TDD metadata is returned (backwards compatible)."""
        response_without_metadata = '''```python
def add(a, b):
    return a + b
```'''
        mock_dispatcher.send_request.return_value = MockDispatchResult(
            success=True,
            response=response_without_metadata,
        )

        # Configure pytest to pass
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
        )

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            pytest_runner=mock_pytest_runner,
        )

        # Create test file for RED result
        test_file = tmp_path / "test_add.py"
        test_file.write_text("def test_add(): assert add(2, 3) == 5")

        red_result = RedResult(
            test_path=str(test_file),
            test_output="FAILED",
            test_failed=True,
        )

        # Should complete successfully (backwards compatible)
        result = executor.execute_green(red_result, "add.py")
        assert result.test_passed is True


class TestParseTDDMetadata:
    """Test _parse_tdd_metadata extraction from TDD worker responses."""

    def test_parse_fenced_json_block(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should extract JSON from fenced code block."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        response = '''Some code here...

```json
{
  "phase": "green",
  "status": "pass",
  "wiring_check": {
    "success": true
  }
}
```'''
        metadata = executor._parse_tdd_metadata(response)
        assert metadata is not None
        assert metadata["phase"] == "green"
        assert metadata["wiring_check"]["success"] is True

    def test_parse_bare_json_at_end(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should extract bare JSON at end of response."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        response = '''Implementation code here...

{
  "phase": "red",
  "status": "fail"
}'''
        metadata = executor._parse_tdd_metadata(response)
        assert metadata is not None
        assert metadata["phase"] == "red"

    def test_no_json_returns_none(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should return None if no JSON found."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        response = '''Just some code without JSON:
def foo():
    pass'''
        metadata = executor._parse_tdd_metadata(response)
        assert metadata is None

    def test_invalid_json_returns_none(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should return None if JSON is malformed."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
        )

        response = '''```json
{
  "phase": "green",
  "status": missing_quotes
}
```'''
        metadata = executor._parse_tdd_metadata(response)
        assert metadata is None


class TestModificationAnchor:
    """Test _get_modification_anchor extraction for WIRE tasks."""

    def test_modification_anchor_extracted_from_dict_context(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should extract modification_anchor from dict-style task context."""
        task = MagicMock()
        task.context = {
            'modification_anchor': {
                'target_file': 'src/app.py',
                'search_text': 'def main():',
                'is_approximate': False,
                'action': 'append_after',
                'content_description': 'Add logging initialization',
            }
        }

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            task=task,
        )

        anchor = executor._get_modification_anchor()
        assert "Modification Anchor (WIRE Task)" in anchor
        assert "src/app.py" in anchor
        assert "def main():" in anchor
        assert "Exact match: True" in anchor  # is_approximate=False means exact=True
        assert "append_after" in anchor

    def test_modification_anchor_empty_without_task(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should return empty string if no task provided."""
        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            task=None,
        )

        anchor = executor._get_modification_anchor()
        assert anchor == ""

    def test_modification_anchor_empty_without_context(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
    ):
        """Should return empty string if task has no context."""
        task = MagicMock()
        task.context = None

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            task=task,
        )

        anchor = executor._get_modification_anchor()
        assert anchor == ""

    def test_modification_anchor_passed_to_green_phase(
        self,
        tmp_path: Path,
        mock_dispatcher: MagicMock,
        mock_pytest_runner: MagicMock,
    ):
        """WIRE tasks should include modification_anchor in prompt_vars."""
        # Track what was passed to send_request
        sent_vars = {}

        def capture_request(template, vars, **kwargs):
            sent_vars.update(vars)
            return MockDispatchResult(
                success=True,
                response='```python\ndef foo(): pass\n```',
            )

        mock_dispatcher.send_request.side_effect = capture_request

        # Configure pytest to pass
        mock_pytest_runner.run_tests.return_value = MockPytestResult(
            status=TestStatus.PASSED,
            exit_code=0,
        )

        task = MagicMock()
        task.context = {
            'modification_anchor': {
                'target_file': 'src/app.py',
                'search_text': 'def main():',
                'is_approximate': False,
                'action': 'append_after',
                'content_description': 'Add logging',
            }
        }
        task.id = "T-001"

        executor = TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            pytest_runner=mock_pytest_runner,
            task=task,
        )

        # Create test file
        test_file = tmp_path / "test_foo.py"
        test_file.write_text("def test_foo(): assert True")

        red_result = RedResult(
            test_path=str(test_file),
            test_output="FAILED",
            test_failed=True,
        )

        executor.execute_green(red_result, "foo.py")

        # Verify modification_anchor was passed
        assert "modification_anchor" in sent_vars
        assert "src/app.py" in sent_vars["modification_anchor"]
