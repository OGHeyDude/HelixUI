import json
import subprocess
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

from orchestrator.runners.vitest_runner import VitestRunner
from orchestrator.runners.base import TestStatus

@pytest.fixture
def runner():
    return VitestRunner()

def test_vitest_runner_name(runner):
    assert runner.name == "vitest"

def test_vitest_runner_supported_extensions(runner):
    assert ".ts" in runner.supported_extensions
    assert ".tsx" in runner.supported_extensions
    assert ".js" in runner.supported_extensions
    assert ".jsx" in runner.supported_extensions

@patch("orchestrator.runners.vitest_runner.subprocess.Popen")
def test_vitest_runner_run_tests_success(mock_popen, runner):
    # Mock successful vitest run
    mock_process = MagicMock()
    mock_process.communicate.return_value = (
        json.dumps({
            "numTotalTests": 1,
            "numPassedTests": 1,
            "numFailedTests": 0,
            "numPendingTests": 0,
            "numTodoTests": 0,
            "success": True,
            "testResults": []
        }),
        ""
    )
    mock_process.returncode = 0
    mock_popen.return_value = mock_process

    result = runner.run_tests("test.ts")

    assert result.status == TestStatus.PASSED
    assert result.passed_count == 1
    assert result.failed_count == 0
    assert result.exit_code == 0

@patch("orchestrator.runners.vitest_runner.subprocess.Popen")
def test_vitest_runner_run_tests_failure(mock_popen, runner):
    # Mock failing vitest run
    mock_process = MagicMock()
    mock_process.communicate.return_value = (
        json.dumps({
            "numTotalTests": 1,
            "numPassedTests": 0,
            "numFailedTests": 1,
            "numPendingTests": 0,
            "numTodoTests": 0,
            "success": False,
            "testResults": [
                {
                    "status": "failed",
                    "assertionResults": [{"status": "failed", "failureMessages": ["Expected failure"]}]
                }
            ]
        }),
        "Some error output"
    )
    mock_process.returncode = 1
    mock_popen.return_value = mock_process

    result = runner.run_tests("test.ts")

    assert result.status == TestStatus.FAILED
    assert result.passed_count == 0
    assert result.failed_count == 1
    assert result.exit_code == 1

@patch("orchestrator.runners.vitest_runner.subprocess.Popen")
def test_vitest_runner_run_tests_timeout(mock_popen, runner):
    # Mock timeout: first call raises TimeoutExpired, second call returns partial output
    mock_process = MagicMock()
    mock_process.communicate.side_effect = [
        subprocess.TimeoutExpired(cmd="vitest", timeout=1),
        ("partial output", "partial error")
    ]
    mock_popen.return_value = mock_process

    # Mock os.killpg and related functions
    with patch("orchestrator.runners.vitest_runner.os.killpg"), \
         patch("orchestrator.runners.vitest_runner.os.getpgid"), \
         patch("orchestrator.runners.vitest_runner.os.setsid"):
        result = runner.run_tests("test.ts", timeout_seconds=1)

    assert result.status == TestStatus.TIMEOUT
    assert result.exit_code == -1
    assert result.stdout == "partial output"
    assert result.stderr == "partial error"

@patch("orchestrator.runners.vitest_runner.subprocess.Popen")
def test_vitest_runner_collection_error(mock_popen, runner):
    # Mock vitest collection error (e.g. syntax error in test file)
    mock_process = MagicMock()
    mock_process.communicate.return_value = (
        json.dumps({
            "numTotalTests": 0,
            "numPassedTests": 0,
            "numFailedTests": 0,
            "success": False,
            "testResults": [
                {"message": "SyntaxError: Unexpected token", "status": "failed"}
            ]
        }),
        "SyntaxError: Unexpected token"
    )
    mock_process.returncode = 1
    mock_popen.return_value = mock_process

    result = runner.run_tests("test.ts")

    assert result.status == TestStatus.ERROR
    assert "SyntaxError" in result.error_message

def test_vitest_runner_parse_noise(runner):
    # Test parsing when there's noise around JSON
    noise_output = """
    > my-project@1.0.0 test
    > vitest run test.ts --reporter=json

    {"numTotalTests": 1, "numPassedTests": 1, "success": true}
    
    Done in 1s.
    """
    result = runner.parse_results(noise_output)
    assert result.status == TestStatus.PASSED
    assert result.passed_count == 1

def test_vitest_runner_parse_invalid_json(runner):
    # Test parsing when output is not JSON
    result = runner.parse_results("Not a JSON")
    assert result.status == TestStatus.FAILED
    assert "Could not parse" in result.error_message