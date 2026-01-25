"""Comprehensive tests for orchestrator/pytest_runner.py and orchestrator/validate_test.py.

Tests cover:
- PytestRunner: test execution, result parsing, timeout handling
- TestStatus enum: status values and mapping
- PytestResult dataclass: field validation
- TestValidator: AST analysis for test quality
- ValidationResult: validation status and messages
- Failure detection: passing, failing, error, timeout cases
- Trivial assertion detection
- Empty test detection
- Import verification
- Failure reason classification
"""

import ast
import subprocess
import tempfile
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from orchestrator.pytest_runner import (
    TestStatus,
    PytestResult,
    PytestRunner,
)
from orchestrator.validate_test import (
    ValidationResult,
    TestValidator,
    validate,
)


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def runner():
    """Default PytestRunner instance."""
    return PytestRunner()


@pytest.fixture
def runner_short_timeout():
    """PytestRunner with short timeout."""
    return PytestRunner(default_timeout=5)


@pytest.fixture
def temp_test_file():
    """Create a temporary test file that passes."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
def test_passes():
    assert True
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_failing_test():
    """Create a temporary test file that fails."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
def test_fails():
    assert False, "Expected failure"
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_error_test():
    """Create a temporary test file with syntax error."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
def test_error(
    # Missing closing paren
    assert True
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_timeout_test():
    """Create a test file that will timeout."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
import time
def test_hangs():
    time.sleep(60)
    assert True
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_trivial_test():
    """Create a test file with trivial assertions."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
def test_trivial_true():
    assert True

def test_trivial_comparison():
    assert 1 == 1

def test_trivial_string():
    assert "a" == "a"
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_empty_test():
    """Create a test file with empty tests."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
def test_only_pass():
    pass

def test_only_docstring():
    '''This test does nothing.'''

def test_no_assert():
    x = 1
    y = 2
    z = x + y
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_valid_test():
    """Create a valid test file with meaningful assertions."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
def test_valid():
    result = 1 + 1
    assert result == 2

def test_valid_with_variable():
    x = "hello"
    assert len(x) == 5
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_import_test():
    """Create a test file with imports."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
import os
from pathlib import Path
from mymodule import something

def test_with_import():
    assert os.getcwd()
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_pytest_raises_test():
    """Create a test file using pytest.raises."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
import pytest

def test_raises_exception():
    with pytest.raises(ValueError):
        raise ValueError("test")
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_async_test():
    """Create a test file with async tests."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
import pytest

@pytest.mark.asyncio
async def test_async_valid():
    result = await async_helper()
    assert result == True

async def async_helper():
    return True
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


@pytest.fixture
def temp_skipped_test():
    """Create a test file with skipped tests."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("""
import pytest

@pytest.mark.skip(reason="skipped for testing")
def test_skipped():
    assert True

def test_passes():
    assert True
""")
        f.flush()
        yield f.name
    Path(f.name).unlink(missing_ok=True)


# =============================================================================
# TestStatus Enum Tests
# =============================================================================


class TestTestStatus:
    """Tests for TestStatus enum."""

    def test_status_passed_value(self):
        """PASSED has string value 'passed'."""
        assert TestStatus.PASSED.value == "passed"

    def test_status_failed_value(self):
        """FAILED has string value 'failed'."""
        assert TestStatus.FAILED.value == "failed"

    def test_status_error_value(self):
        """ERROR has string value 'error'."""
        assert TestStatus.ERROR.value == "error"

    def test_status_timeout_value(self):
        """TIMEOUT has string value 'timeout'."""
        assert TestStatus.TIMEOUT.value == "timeout"

    def test_status_is_str_enum(self):
        """TestStatus inherits from str for serialization."""
        assert isinstance(TestStatus.PASSED, str)
        # Value is "passed", but str() gives "TestStatus.PASSED"
        assert TestStatus.PASSED.value == "passed"

    def test_all_statuses_defined(self):
        """All expected statuses are defined."""
        statuses = {s.value for s in TestStatus}
        assert statuses == {"passed", "failed", "error", "timeout", "skipped"}

    def test_status_equality(self):
        """Status can be compared to strings."""
        assert TestStatus.PASSED == "passed"
        assert TestStatus.FAILED == "failed"


# =============================================================================
# PytestResult Dataclass Tests
# =============================================================================


class TestPytestResult:
    """Tests for PytestResult dataclass."""

    def test_result_creation(self):
        """PytestResult can be created with required fields."""
        result = PytestResult(
            status=TestStatus.PASSED,
            exit_code=0,
            stdout="test output",
            stderr="",
            test_path="/path/to/test.py",
        )
        assert result.status == TestStatus.PASSED
        assert result.exit_code == 0
        assert result.stdout == "test output"
        assert result.stderr == ""
        assert result.test_path == "/path/to/test.py"

    def test_result_failed_status(self):
        """PytestResult correctly stores failed status."""
        result = PytestResult(
            status=TestStatus.FAILED,
            exit_code=1,
            stdout="FAILED test_example",
            stderr="",
            test_path="test.py",
        )
        assert result.status == TestStatus.FAILED
        assert result.exit_code == 1

    def test_result_error_status(self):
        """PytestResult correctly stores error status."""
        result = PytestResult(
            status=TestStatus.ERROR,
            exit_code=2,
            stdout="",
            stderr="SyntaxError",
            test_path="test.py",
        )
        assert result.status == TestStatus.ERROR
        assert result.exit_code == 2

    def test_result_timeout_status(self):
        """PytestResult correctly stores timeout status."""
        result = PytestResult(
            status=TestStatus.TIMEOUT,
            exit_code=-1,
            stdout="",
            stderr="Test execution timed out",
            test_path="test.py",
        )
        assert result.status == TestStatus.TIMEOUT
        assert result.exit_code == -1

    def test_result_empty_output(self):
        """PytestResult handles empty stdout/stderr."""
        result = PytestResult(
            status=TestStatus.PASSED,
            exit_code=0,
            stdout="",
            stderr="",
            test_path="test.py",
        )
        assert result.stdout == ""
        assert result.stderr == ""


# =============================================================================
# PytestRunner Initialization Tests
# =============================================================================


class TestPytestRunnerInit:
    """Tests for PytestRunner initialization."""

    def test_default_timeout(self):
        """Default timeout is 10 seconds."""
        runner = PytestRunner()
        assert runner.default_timeout == 10

    def test_custom_timeout(self):
        """Custom timeout is respected."""
        runner = PytestRunner(default_timeout=120)
        assert runner.default_timeout == 120

    def test_zero_timeout(self):
        """Zero timeout is accepted (will immediately timeout)."""
        runner = PytestRunner(default_timeout=0)
        assert runner.default_timeout == 0

    def test_negative_timeout(self):
        """Negative timeout is accepted (stored, behavior undefined)."""
        runner = PytestRunner(default_timeout=-1)
        assert runner.default_timeout == -1


# =============================================================================
# PytestRunner.run() - File Not Found Tests
# =============================================================================


class TestPytestRunnerFileNotFound:
    """Tests for PytestRunner handling missing files."""

    def test_missing_file_returns_error(self, runner):
        """Missing test file returns ERROR status."""
        result = runner.run("/nonexistent/path/test_fake.py")
        assert result.status == TestStatus.ERROR
        assert result.exit_code == 2

    def test_missing_file_error_message(self, runner):
        """Missing file includes path in error message."""
        test_path = "/nonexistent/path/test_fake.py"
        result = runner.run(test_path)
        assert test_path in result.stderr

    def test_missing_file_stdout_empty(self, runner):
        """Missing file has empty stdout."""
        result = runner.run("/nonexistent/path/test_fake.py")
        assert result.stdout == ""

    def test_missing_file_preserves_path(self, runner):
        """Missing file result includes original path."""
        test_path = "/some/path/test.py"
        result = runner.run(test_path)
        assert result.test_path == test_path


# =============================================================================
# PytestRunner.run() - Mocked Subprocess Tests
# =============================================================================


class TestPytestRunnerMockedExecution:
    """Tests for PytestRunner with mocked subprocess."""

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_passing_test_returns_passed(self, mock_run, runner, temp_test_file):
        """Passing test returns PASSED status."""
        mock_run.return_value = MagicMock(
            returncode=0, stdout="1 passed", stderr=""
        )
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.PASSED
        assert result.exit_code == 0

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_failing_test_returns_failed(self, mock_run, runner, temp_test_file):
        """Failing test returns FAILED status."""
        mock_run.return_value = MagicMock(
            returncode=1, stdout="1 failed", stderr=""
        )
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.FAILED
        assert result.exit_code == 1

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_error_exit_code_returns_error(self, mock_run, runner, temp_test_file):
        """Exit code 2+ returns ERROR status."""
        mock_run.return_value = MagicMock(
            returncode=2, stdout="", stderr="Internal error"
        )
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.ERROR
        assert result.exit_code == 2

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_exit_code_3_returns_error(self, mock_run, runner, temp_test_file):
        """Exit code 3 (internal error) returns ERROR status."""
        mock_run.return_value = MagicMock(
            returncode=3, stdout="", stderr=""
        )
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.ERROR
        assert result.exit_code == 3

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_exit_code_4_returns_error(self, mock_run, runner, temp_test_file):
        """Exit code 4 (usage error) returns ERROR status."""
        mock_run.return_value = MagicMock(
            returncode=4, stdout="", stderr=""
        )
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.ERROR
        assert result.exit_code == 4

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_exit_code_5_returns_error(self, mock_run, runner, temp_test_file):
        """Exit code 5 (no tests collected) returns ERROR status."""
        mock_run.return_value = MagicMock(
            returncode=5, stdout="no tests ran", stderr=""
        )
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.ERROR
        assert result.exit_code == 5

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_stdout_captured(self, mock_run, runner, temp_test_file):
        """Stdout is captured in result."""
        expected_stdout = "PASSED test_example"
        mock_run.return_value = MagicMock(
            returncode=0, stdout=expected_stdout, stderr=""
        )
        result = runner.run(temp_test_file)
        assert result.stdout == expected_stdout

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_stderr_captured(self, mock_run, runner, temp_test_file):
        """Stderr is captured in result."""
        expected_stderr = "Warning: deprecation"
        mock_run.return_value = MagicMock(
            returncode=0, stdout="", stderr=expected_stderr
        )
        result = runner.run(temp_test_file)
        assert result.stderr == expected_stderr

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_timeout_raises_returns_timeout_status(
        self, mock_run, runner, temp_test_file
    ):
        """TimeoutExpired exception returns TIMEOUT status."""
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="pytest", timeout=60)
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.TIMEOUT
        assert result.exit_code == -1

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_timeout_stderr_message(self, mock_run, runner, temp_test_file):
        """Timeout includes message in stderr."""
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="pytest", timeout=30)
        result = runner.run(temp_test_file, timeout=30)
        assert "timed out" in result.stderr.lower()
        assert "30" in result.stderr

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_unexpected_exception_returns_error(
        self, mock_run, runner, temp_test_file
    ):
        """Unexpected exception returns ERROR status."""
        mock_run.side_effect = RuntimeError("Unexpected error")
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.ERROR
        assert result.exit_code == -1
        assert "Unexpected error" in result.stderr

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_custom_timeout_passed_to_subprocess(
        self, mock_run, runner, temp_test_file
    ):
        """Custom timeout is passed to subprocess.run()."""
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        runner.run(temp_test_file, timeout=120)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs["timeout"] == 120

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_default_timeout_used_when_none(self, mock_run, runner, temp_test_file):
        """Default timeout used when timeout param is None."""
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        runner.run(temp_test_file, timeout=None)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs["timeout"] == runner.default_timeout

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_working_dir_respected(self, mock_run, runner, temp_test_file):
        """Working directory is passed to subprocess."""
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        runner.run(temp_test_file, working_dir="/custom/dir")
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs["cwd"] == "/custom/dir"

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_default_working_dir_is_test_parent(
        self, mock_run, runner, temp_test_file
    ):
        """Default working dir is test file's parent directory."""
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        runner.run(temp_test_file)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args[1]
        expected_cwd = str(Path(temp_test_file).parent)
        assert call_kwargs["cwd"] == expected_cwd

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_pytest_command_structure(self, mock_run, runner, temp_test_file):
        """Pytest command has correct structure."""
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        runner.run(temp_test_file)
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "python3"
        assert cmd[1] == "-m"
        assert cmd[2] == "pytest"
        assert temp_test_file in cmd[3]
        assert "-v" in cmd
        assert "--tb=short" in cmd
        assert "-s" in cmd


# =============================================================================
# PytestRunner.run() - Integration Tests (Real pytest)
# =============================================================================


class TestPytestRunnerIntegration:
    """Integration tests using real pytest execution."""

    def test_real_passing_test(self, runner, temp_test_file):
        """Real passing test returns PASSED."""
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.PASSED
        assert result.exit_code == 0
        assert "passed" in result.stdout.lower()

    def test_real_failing_test(self, runner, temp_failing_test):
        """Real failing test returns FAILED."""
        result = runner.run(temp_failing_test)
        assert result.status == TestStatus.FAILED
        assert result.exit_code == 1
        assert "failed" in result.stdout.lower()

    def test_real_error_test(self, runner, temp_error_test):
        """Real test with syntax error returns ERROR."""
        result = runner.run(temp_error_test)
        assert result.status == TestStatus.ERROR
        # Exit code 4 is typical for collection errors
        assert result.exit_code >= 2

    def test_real_timeout_handling(self, runner_short_timeout, temp_timeout_test):
        """Real timeout test returns TIMEOUT (short timeout for CI)."""
        result = runner_short_timeout.run(temp_timeout_test, timeout=1)
        assert result.status == TestStatus.TIMEOUT
        assert result.exit_code == -1

    def test_real_skipped_test_passes(self, runner, temp_skipped_test):
        """Skipped tests count as passed overall."""
        result = runner.run(temp_skipped_test)
        assert result.status == TestStatus.PASSED
        assert "skipped" in result.stdout.lower()


# =============================================================================
# ValidationResult Dataclass Tests
# =============================================================================


class TestValidationResult:
    """Tests for ValidationResult dataclass."""

    def test_valid_result_creation(self):
        """Valid result has valid=True and no errors."""
        result = ValidationResult(valid=True)
        assert result.valid is True
        assert result.errors == []
        assert result.warnings == []

    def test_invalid_result_with_errors(self):
        """Invalid result has valid=False and errors list."""
        result = ValidationResult(valid=False, errors=["error 1", "error 2"])
        assert result.valid is False
        assert len(result.errors) == 2

    def test_valid_with_warnings(self):
        """Valid result can have warnings."""
        result = ValidationResult(valid=True, warnings=["warning"])
        assert result.valid is True
        assert len(result.warnings) == 1

    def test_default_empty_lists(self):
        """Default errors and warnings are empty lists."""
        result = ValidationResult(valid=True)
        assert result.errors == []
        assert result.warnings == []
        # Verify they're independent instances
        result.errors.append("test")
        result2 = ValidationResult(valid=True)
        assert result2.errors == []


# =============================================================================
# TestValidator Initialization Tests
# =============================================================================


class TestTestValidatorInit:
    """Tests for TestValidator initialization."""

    def test_init_with_path_only(self):
        """Validator initializes with just test path."""
        validator = TestValidator("test.py")
        assert validator.test_path == "test.py"
        assert validator.target_module is None

    def test_init_with_target_module(self):
        """Validator initializes with target module."""
        validator = TestValidator("test.py", target_module="mymodule")
        assert validator.target_module == "mymodule"

    def test_ast_initially_none(self):
        """AST is not parsed until needed."""
        validator = TestValidator("test.py")
        assert validator._ast is None


# =============================================================================
# TestValidator - Trivial Assertion Detection Tests
# =============================================================================


class TestTrivialAssertionDetection:
    """Tests for detecting trivial assertions."""

    def test_assert_true_is_trivial(self, temp_trivial_test):
        """assert True is detected as trivial."""
        validator = TestValidator(temp_trivial_test)
        trivial = validator.check_trivial_assertions()
        assert any("assert True" in t for t in trivial)

    def test_literal_comparison_is_trivial(self, temp_trivial_test):
        """assert 1 == 1 is detected as trivial."""
        validator = TestValidator(temp_trivial_test)
        trivial = validator.check_trivial_assertions()
        assert any("literal comparison" in t for t in trivial)

    def test_string_literal_comparison_is_trivial(self, temp_trivial_test):
        """assert "a" == "a" is detected as trivial."""
        validator = TestValidator(temp_trivial_test)
        trivial = validator.check_trivial_assertions()
        # Should have at least 3 trivial assertions
        assert len(trivial) >= 3

    def test_valid_assertion_not_trivial(self, temp_valid_test):
        """Variable assertions are not trivial."""
        validator = TestValidator(temp_valid_test)
        trivial = validator.check_trivial_assertions()
        assert len(trivial) == 0

    def test_assert_false_not_trivial(self):
        """assert False is NOT trivial (valid force-failure pattern)."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
def test_force_fail():
    assert False, "Not implemented yet"
""")
            f.flush()
            validator = TestValidator(f.name)
            trivial = validator.check_trivial_assertions()
            assert len(trivial) == 0
            Path(f.name).unlink()

    def test_trivial_includes_line_number(self, temp_trivial_test):
        """Trivial assertion reports include line numbers."""
        validator = TestValidator(temp_trivial_test)
        trivial = validator.check_trivial_assertions()
        assert all("line" in t for t in trivial)


# =============================================================================
# TestValidator - Empty Test Detection Tests
# =============================================================================


class TestEmptyTestDetection:
    """Tests for detecting empty tests."""

    def test_pass_only_is_empty(self, temp_empty_test):
        """Test with only pass is detected as empty."""
        validator = TestValidator(temp_empty_test)
        empty = validator.check_empty_tests()
        assert any("test_only_pass" in e for e in empty)

    def test_docstring_only_is_empty(self, temp_empty_test):
        """Test with only docstring is detected as empty."""
        validator = TestValidator(temp_empty_test)
        empty = validator.check_empty_tests()
        assert any("test_only_docstring" in e for e in empty)

    def test_no_assert_is_empty(self, temp_empty_test):
        """Test without assertions is detected as empty."""
        validator = TestValidator(temp_empty_test)
        empty = validator.check_empty_tests()
        assert any("test_no_assert" in e for e in empty)

    def test_valid_test_not_empty(self, temp_valid_test):
        """Valid test with assertion is not empty."""
        validator = TestValidator(temp_valid_test)
        empty = validator.check_empty_tests()
        assert len(empty) == 0

    def test_pytest_raises_not_empty(self, temp_pytest_raises_test):
        """Test using pytest.raises is not empty."""
        validator = TestValidator(temp_pytest_raises_test)
        empty = validator.check_empty_tests()
        assert len(empty) == 0

    def test_empty_report_includes_reason(self, temp_empty_test):
        """Empty test report includes reason."""
        validator = TestValidator(temp_empty_test)
        empty = validator.check_empty_tests()
        assert any("pass/docstring" in e or "no assert" in e for e in empty)


# =============================================================================
# TestValidator - Import Check Tests
# =============================================================================


class TestImportChecks:
    """Tests for import verification."""

    def test_no_target_module_always_valid(self, temp_valid_test):
        """No target module specified = import check passes."""
        validator = TestValidator(temp_valid_test, target_module=None)
        imports = validator.check_imports()
        assert imports["has_import"] is True

    def test_direct_import_detected(self):
        """Direct import (import X) is detected."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
import mymodule

def test_something():
    assert True
""")
            f.flush()
            validator = TestValidator(f.name, target_module="mymodule")
            imports = validator.check_imports()
            assert imports["has_import"] is True
            assert imports["style"] == "import"
            Path(f.name).unlink()

    def test_from_import_detected(self):
        """From import (from X import Y) is detected."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
from mymodule import something

def test_something():
    assert True
""")
            f.flush()
            validator = TestValidator(f.name, target_module="mymodule")
            imports = validator.check_imports()
            assert imports["has_import"] is True
            assert imports["style"] == "from"
            Path(f.name).unlink()

    def test_missing_import_detected(self, temp_valid_test):
        """Missing import is detected."""
        validator = TestValidator(temp_valid_test, target_module="nonexistent")
        imports = validator.check_imports()
        assert imports["has_import"] is False
        assert "not imported" in imports["reason"]

    def test_py_extension_stripped(self):
        """Target module .py extension is stripped."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
import mymodule

def test_something():
    assert True
""")
            f.flush()
            validator = TestValidator(f.name, target_module="mymodule.py")
            imports = validator.check_imports()
            assert imports["has_import"] is True
            Path(f.name).unlink()


# =============================================================================
# TestValidator - Failure Reason Classification Tests
# =============================================================================


class TestFailureReasonClassification:
    """Tests for classifying test failure reasons."""

    def test_syntax_error_detected(self):
        """SyntaxError in output is classified correctly."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason("SyntaxError: invalid syntax")
        assert result["type"] == "syntax_error"
        assert result["expected"] is False

    def test_module_not_found_error(self):
        """ModuleNotFoundError is classified as import_error."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason(
            "ModuleNotFoundError: No module named 'foo'"
        )
        assert result["type"] == "import_error"
        assert result["expected"] is True

    def test_import_error_classified(self):
        """ImportError is classified correctly."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason("ImportError: cannot import")
        assert result["type"] == "import_error"
        assert result["expected"] is True

    def test_target_module_import_error(self):
        """Import error for target module is expected."""
        validator = TestValidator("test.py", target_module="mymodule")
        result = validator.check_failure_reason(
            "ModuleNotFoundError: No module named 'mymodule'"
        )
        assert result["type"] == "import_error"
        assert result["expected"] is True
        assert "mymodule" in result["reason"]

    def test_assertion_error_expected(self):
        """AssertionError is expected in RED phase."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason("AssertionError: values differ")
        assert result["type"] == "assertion_error"
        assert result["expected"] is True

    def test_collection_error_syntax(self):
        """Collection error is classified as syntax error."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason("Error collecting test_file.py")
        assert result["type"] == "syntax_error"
        assert result["expected"] is False

    def test_unknown_failure_type(self):
        """Unknown failure type defaults to expected."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason("Some random error message")
        assert result["type"] == "unknown"
        assert result["expected"] is True

    def test_case_insensitive_detection(self):
        """Detection is case insensitive."""
        validator = TestValidator("test.py")
        result = validator.check_failure_reason("SYNTAXERROR: invalid")
        assert result["type"] == "syntax_error"


# =============================================================================
# TestValidator - Async Test Detection Tests
# =============================================================================


class TestAsyncTestDetection:
    """Tests for async test function detection."""

    def test_async_test_detected(self, temp_async_test):
        """Async test functions are detected."""
        validator = TestValidator(temp_async_test)
        funcs = validator._get_test_functions()
        assert len(funcs) == 1
        assert funcs[0].name == "test_async_valid"

    def test_async_test_with_assert_not_empty(self, temp_async_test):
        """Async test with assert is not empty."""
        validator = TestValidator(temp_async_test)
        empty = validator.check_empty_tests()
        assert len(empty) == 0


# =============================================================================
# TestValidator.validate() - Full Validation Tests
# =============================================================================


class TestValidatorValidate:
    """Tests for full validation method."""

    def test_valid_test_passes(self, temp_valid_test):
        """Valid test file passes validation."""
        validator = TestValidator(temp_valid_test)
        result = validator.validate()
        assert result.valid is True
        assert len(result.errors) == 0

    def test_trivial_test_fails(self, temp_trivial_test):
        """Trivial test fails validation."""
        validator = TestValidator(temp_trivial_test)
        result = validator.validate()
        assert result.valid is False
        assert any("Trivial assertion" in e for e in result.errors)

    def test_empty_test_fails(self, temp_empty_test):
        """Empty test fails validation."""
        validator = TestValidator(temp_empty_test)
        result = validator.validate()
        assert result.valid is False
        assert any("Empty test" in e for e in result.errors)

    def test_missing_import_is_warning(self, temp_valid_test):
        """Missing import generates warning, not error."""
        validator = TestValidator(temp_valid_test, target_module="nonexistent")
        result = validator.validate()
        # Valid because missing import is warning-only
        assert result.valid is True
        assert len(result.warnings) > 0


# =============================================================================
# validate() Module-Level Function Tests
# =============================================================================


class TestValidateFunction:
    """Tests for module-level validate() function."""

    def test_validate_valid_file(self, temp_valid_test):
        """validate() returns valid for good test file."""
        result = validate(temp_valid_test)
        assert result.valid is True

    def test_validate_invalid_file(self, temp_trivial_test):
        """validate() returns invalid for bad test file."""
        result = validate(temp_trivial_test)
        assert result.valid is False

    def test_validate_with_target_module(self, temp_valid_test):
        """validate() accepts target_module parameter."""
        result = validate(temp_valid_test, target_module="somemoule")
        assert isinstance(result, ValidationResult)


# =============================================================================
# Edge Cases and Boundary Tests
# =============================================================================


class TestEdgeCases:
    """Edge cases and boundary tests."""

    def test_validator_file_not_found(self):
        """Validator raises on file not found during parse."""
        validator = TestValidator("/nonexistent/test.py")
        with pytest.raises(FileNotFoundError):
            validator.check_trivial_assertions()

    def test_validator_invalid_python(self):
        """Validator raises on invalid Python syntax during parse."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("def broken(\n")  # Invalid syntax
            f.flush()
            validator = TestValidator(f.name)
            with pytest.raises(SyntaxError):
                validator.check_trivial_assertions()
            Path(f.name).unlink()

    def test_runner_with_empty_file(self, runner):
        """Runner handles empty test file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("")  # Empty file
            f.flush()
            result = runner.run(f.name)
            # Empty file = no tests collected = exit code 5
            assert result.status in [TestStatus.ERROR, TestStatus.PASSED]
            Path(f.name).unlink()

    def test_nested_assertion_detected(self):
        """Nested trivial assertion is detected."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
def test_nested():
    if True:
        assert True
""")
            f.flush()
            validator = TestValidator(f.name)
            trivial = validator.check_trivial_assertions()
            assert len(trivial) == 1
            Path(f.name).unlink()

    def test_multiple_comparisons_literal(self):
        """Multiple literal comparisons detected as trivial."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
def test_chained():
    assert 1 == 1 == 1
""")
            f.flush()
            validator = TestValidator(f.name)
            trivial = validator.check_trivial_assertions()
            assert len(trivial) == 1
            Path(f.name).unlink()

    def test_class_based_tests_detected(self):
        """Test methods in classes are detected."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
class TestExample:
    def test_method(self):
        assert True
""")
            f.flush()
            validator = TestValidator(f.name)
            trivial = validator.check_trivial_assertions()
            assert len(trivial) == 1
            Path(f.name).unlink()

    def test_helper_functions_not_flagged(self):
        """Helper functions (not test_*) not flagged as empty."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("""
def helper():
    pass

def test_valid():
    result = helper()
    assert result is None
""")
            f.flush()
            validator = TestValidator(f.name)
            empty = validator.check_empty_tests()
            assert len(empty) == 0
            Path(f.name).unlink()


# =============================================================================
# Output Parsing Verification Tests
# =============================================================================


class TestOutputParsing:
    """Tests verifying correct parsing of pytest output."""

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_parses_passed_count_in_output(self, mock_run, runner, temp_test_file):
        """Stdout containing pass info is captured."""
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="===== 5 passed in 0.23s =====",
            stderr="",
        )
        result = runner.run(temp_test_file)
        assert "5 passed" in result.stdout

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_parses_failed_count_in_output(self, mock_run, runner, temp_test_file):
        """Stdout containing fail info is captured."""
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="===== 2 failed, 3 passed in 0.45s =====",
            stderr="",
        )
        result = runner.run(temp_test_file)
        assert "2 failed" in result.stdout
        assert "3 passed" in result.stdout

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_parses_error_traceback(self, mock_run, runner, temp_test_file):
        """Error traceback in stderr is captured."""
        error_output = """
E       AssertionError: assert 1 == 2
E       +  where 1 = func()
"""
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout=error_output,
            stderr="",
        )
        result = runner.run(temp_test_file)
        assert "AssertionError" in result.stdout

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_multiline_output_preserved(self, mock_run, runner, temp_test_file):
        """Multiline output is preserved."""
        multiline = "line1\nline2\nline3"
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=multiline,
            stderr="",
        )
        result = runner.run(temp_test_file)
        assert result.stdout.count("\n") == 2


# =============================================================================
# Failure Detection Verification Tests
# =============================================================================


class TestFailureDetection:
    """Tests verifying failure detection works correctly."""

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_exit_code_0_is_pass(self, mock_run, runner, temp_test_file):
        """Exit code 0 must be PASSED."""
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.PASSED

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_exit_code_1_is_fail(self, mock_run, runner, temp_test_file):
        """Exit code 1 must be FAILED."""
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="")
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.FAILED

    @patch("orchestrator.runners.pytest_runner.subprocess.run")
    def test_exit_code_2_is_error(self, mock_run, runner, temp_test_file):
        """Exit code 2 must be ERROR."""
        mock_run.return_value = MagicMock(returncode=2, stdout="", stderr="")
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.ERROR

    def test_real_failure_detected(self, runner, temp_failing_test):
        """Real failing test is detected as FAILED."""
        result = runner.run(temp_failing_test)
        assert result.status == TestStatus.FAILED
        # Verify the failure is actually in output
        assert "AssertionError" in result.stdout or "failed" in result.stdout.lower()

    def test_real_pass_detected(self, runner, temp_test_file):
        """Real passing test is detected as PASSED."""
        result = runner.run(temp_test_file)
        assert result.status == TestStatus.PASSED
        assert "passed" in result.stdout.lower()
