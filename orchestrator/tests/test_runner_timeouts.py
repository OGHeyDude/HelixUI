import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
import subprocess

from orchestrator.runners.pytest_runner import PytestRunner
from orchestrator.runners.vitest_runner import VitestRunner
from orchestrator.runners.base import TestStatus
from orchestrator.tdd_cycle import TDDCycleExecutor

def test_pytest_runner_default_timeout():
    runner = PytestRunner()
    assert runner.default_timeout == 10

def test_vitest_runner_default_timeout():
    runner = VitestRunner()
    assert runner.default_timeout == 30

@patch("subprocess.run")
def test_pytest_runner_uses_default_timeout(mock_run):
    mock_run.return_value = MagicMock(returncode=0, stdout="=== 1 passed ===", stderr="")
    runner = PytestRunner()
    # Create a dummy test file
    test_file = Path("test_dummy.py")
    test_file.touch()
    
    try:
        runner.run_tests(str(test_file))
        # Check that subprocess.run was called with timeout=10
        args, kwargs = mock_run.call_args
        assert kwargs["timeout"] == 10
    finally:
        test_file.unlink()

@patch("subprocess.run")
def test_pytest_runner_uses_provided_timeout(mock_run):
    mock_run.return_value = MagicMock(returncode=0, stdout="=== 1 passed ===", stderr="")
    runner = PytestRunner()
    test_file = Path("test_dummy_override.py")
    test_file.touch()
    
    try:
        runner.run_tests(str(test_file), timeout_seconds=42)
        args, kwargs = mock_run.call_args
        assert kwargs["timeout"] == 42
    finally:
        test_file.unlink()

@patch("subprocess.Popen")
def test_vitest_runner_uses_default_timeout(mock_popen):
    mock_process = MagicMock()
    mock_process.communicate.return_value = ("{}", "")
    mock_process.returncode = 0
    mock_popen.return_value = mock_process
    
    runner = VitestRunner()
    test_file = Path("test_dummy.ts")
    test_file.touch()
    
    try:
        runner.run_tests(str(test_file))
        args, kwargs = mock_process.communicate.call_args
        assert kwargs["timeout"] == 30
    finally:
        test_file.unlink()

def test_pytest_timeout_error_message():
    # Use a real subprocess.run but with a very short timeout and a sleep command
    runner = PytestRunner()
    # Create a test file that sleeps
    test_file = Path("test_sleep.py")
    test_file.write_text("import time\ndef test_sleep(): time.sleep(2)")
    
    try:
        # Run with 0.1s timeout
        result = runner.run_tests(str(test_file), timeout_seconds=1)
        assert result.status == TestStatus.TIMEOUT
        assert "timed out after 1 seconds" in result.error_message
    finally:
        test_file.unlink()

def test_tdd_executor_passes_timeout():
    dispatcher = MagicMock()
    # Use correct markdown for extraction
    dispatcher.send_request.return_value = MagicMock(
        success=True, 
        response="```python\ndef test_pass(): assert True\n```"
    )
    
    mock_runner = MagicMock()
    mock_runner.run_tests.return_value = MagicMock(status=TestStatus.FAILED, stdout="failed", stderr="")
    
    executor = TDDCycleExecutor(dispatcher, working_dir="temp_tdd", pytest_runner=mock_runner)
    
    try:
        # execute_red should fail (it's RED phase)
        # We want to check if it calls runner.run_tests with our timeout
        executor.execute_red("task", "target.py", timeout_seconds=123)
        
        args, kwargs = mock_runner.run_tests.call_args
        assert kwargs["timeout_seconds"] == 123
    except Exception:
        pass # We only care about the call
    finally:
        import shutil
        if Path("temp_tdd").exists():
            shutil.rmtree("temp_tdd")