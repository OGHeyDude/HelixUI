import pytest
import os
from pathlib import Path
from unittest.mock import MagicMock
from orchestrator.utils import check_file_size
from orchestrator.tdd_cycle import TDDCycleExecutor, FileTooLargeError, RedResult, GreenResult

def test_check_file_size_limits(tmp_path):
    # Small file
    small_file = tmp_path / "small.py"
    small_file.write_text("print('hello')")
    ok, msg = check_file_size(small_file, warn_kb=50, error_kb=100)
    assert ok is True
    assert msg is None

    # Warning size (60 KB)
    warn_file = tmp_path / "warn.py"
    warn_file.write_text("X" * (60 * 1024))
    ok, msg = check_file_size(warn_file, warn_kb=50, error_kb=100)
    assert ok is True
    assert "Warning" in msg
    assert "60.0KB" in msg

    # Error size (110 KB)
    error_file = tmp_path / "error.py"
    error_file.write_text("X" * (110 * 1024))
    ok, msg = check_file_size(error_file, warn_kb=50, error_kb=100)
    assert ok is False
    assert "too large" in msg
    assert "110.0KB" in msg
    assert "Please split it" in msg

def test_check_file_size_oserror_returns_false(tmp_path):
    """Verify that OSError during file size check returns False, not True."""
    from unittest.mock import patch

    test_file = tmp_path / "test.py"
    test_file.write_text("print('hello')")

    # Mock stat() on the specific Path object via utils module's Path
    with patch("orchestrator.utils.Path") as MockPath:
        mock_path = MockPath.return_value
        mock_path.exists.return_value = True
        mock_path.stat.side_effect = OSError("Permission denied")

        ok, msg = check_file_size(test_file)
        assert ok is False, "OSError should return False, not True"
        assert "File size check failed" in msg
        assert "Permission denied" in msg


def test_executor_checks_file_size(tmp_path):
    dispatcher = MagicMock()
    executor = TDDCycleExecutor(dispatcher, str(tmp_path))
    
    # Create a large target file
    large_file = tmp_path / "large_impl.py"
    large_file.write_text("X" * (110 * 1024))
    
    # execute_red should fail if target file is too large
    with pytest.raises(FileTooLargeError) as excinfo:
        executor.execute_red("task", "large_impl.py")
    assert "too large" in str(excinfo.value)
    
    # execute_green should fail if test file is too large
    small_test = tmp_path / "test_small.py"
    small_test.write_text("def test_small(): pass")
    
    large_test = tmp_path / "test_large.py"
    large_test.write_text("X" * (110 * 1024))
    
    red_result_large_test = RedResult(test_path=str(large_test), test_output="", test_failed=True)
    with pytest.raises(FileTooLargeError) as excinfo:
        executor.execute_green(red_result_large_test, "small_impl.py")
    assert "too large" in str(excinfo.value)

    # execute_refactor should fail if impl file is too large
    green_result_large_impl = GreenResult(impl_path=str(large_file), test_output="", test_passed=True)
    with pytest.raises(FileTooLargeError) as excinfo:
        executor.execute_refactor(green_result_large_impl, str(small_test))
    assert "too large" in str(excinfo.value)

def test_executor_logs_warning(tmp_path, caplog):
    import logging
    # Enable propagation on parent logger so caplog can capture from child loggers
    parent_logger = logging.getLogger("orchestrator")
    original_propagate = parent_logger.propagate
    parent_logger.propagate = True

    caplog.set_level(logging.WARNING)

    try:
        dispatcher = MagicMock()
        # Mock successful dispatch for execute_red
        dispatcher.send_request.return_value.success = True
        dispatcher.send_request.return_value.response = "```python\ndef test_x(): pass\n```"

        executor = TDDCycleExecutor(dispatcher, str(tmp_path))

        # Create a warning-size target file
        warn_file = tmp_path / "warn_impl.py"
        warn_file.write_text("X" * (60 * 1024))

        # This should trigger a warning log but not fail
        try:
            executor.execute_red("task", "warn_impl.py")
        except Exception:
            # We might fail later due to other mocks, but we check if warning was logged
            pass

        assert any("Warning: File" in record.message for record in caplog.records)
        assert any("60.0KB" in record.message for record in caplog.records)
    finally:
        parent_logger.propagate = original_propagate