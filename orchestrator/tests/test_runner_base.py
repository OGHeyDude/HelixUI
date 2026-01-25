import pytest
from abc import ABC
from orchestrator.runners.base import TestRunner, TestResult, TestStatus


def test_test_status_enum_values():
    """Verify TestStatus enum values."""
    assert TestStatus.PASSED.value == "passed"
    assert TestStatus.FAILED.value == "failed"
    assert TestStatus.ERROR.value == "error"
    assert TestStatus.TIMEOUT.value == "timeout"
    assert TestStatus.SKIPPED.value == "skipped"


def test_test_result_dataclass():
    """Verify TestResult dataclass initialization and methods."""
    result = TestResult(
        status=TestStatus.PASSED,
        stdout="all good",
        stderr="",
        exit_code=0,
        passed_count=5,
        duration_ms=100
    )
    assert result.status == TestStatus.PASSED
    assert result.stdout == "all good"
    assert result.passed_count == 5
    assert result.get_collection_error_message() is None

    error_result = TestResult(
        status=TestStatus.ERROR,
        stdout="",
        stderr="import error",
        exit_code=1,
        error_message="ImportError: module not found"
    )
    assert error_result.status == TestStatus.ERROR
    assert error_result.get_collection_error_message() == "ImportError: module not found"
    
    unspecified_error = TestResult(
        status=TestStatus.ERROR,
        stdout="",
        stderr="generic error",
        exit_code=1
    )
    assert unspecified_error.get_collection_error_message() == "Unknown collection error"


def test_test_runner_is_abstract():
    """Verify TestRunner is an abstract base class."""
    assert issubclass(TestRunner, ABC)


def test_cannot_instantiate_abstract_runner():
    """Verify TestRunner cannot be instantiated directly."""
    with pytest.raises(TypeError) as excinfo:
        TestRunner()
    assert "Can't instantiate abstract class TestRunner" in str(excinfo.value)


class MockRunner(TestRunner):
    """Concrete implementation for testing ABC property."""
    def run_tests(self, test_path, working_dir=None, timeout_seconds=30):
        return TestResult(TestStatus.PASSED, "ok", "", 0)
    
    def parse_results(self, raw_output):
        return TestResult(TestStatus.PASSED, "ok", "", 0)
    
    @property
    def supported_extensions(self):
        return [".py"]
    
    @property
    def name(self):
        return "mock"

    @property
    def default_timeout(self):
        return 10


def test_concrete_runner_instantiation():
    """Verify a concrete implementation can be instantiated."""
    runner = MockRunner()
    assert runner.name == "mock"
    assert runner.supported_extensions == [".py"]
    result = runner.run_tests("test.py")
    assert result.status == TestStatus.PASSED
