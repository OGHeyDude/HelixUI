"""Comprehensive tests for disk_check.py and logging_config.py.

These tests verify:
1. Disk space checking with various thresholds and edge cases
2. DiskSpaceError exception behavior and attributes
3. JSON and Text log formatters produce correct output
4. Logger configuration respects environment variables
5. Error conditions and boundary values

Run with: pytest orchestrator/tests/test_disk_logging.py -v
"""

import io
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Generator, NamedTuple
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.disk_check import DiskSpaceError, check_disk_space
from orchestrator.logging_config import JsonFormatter, TextFormatter, setup_logging


# =============================================================================
# Fixtures
# =============================================================================


class DiskUsage(NamedTuple):
    """Mock disk usage stats matching shutil.disk_usage return type."""
    total: int
    used: int
    free: int


@pytest.fixture
def mock_disk_usage():
    """Factory fixture to create mock disk usage with specific percentages."""
    def _create_usage(used_percent: float, total_bytes: int = 100_000_000_000) -> DiskUsage:
        """Create DiskUsage with exact percentage.

        Args:
            used_percent: Disk usage percentage (0-100).
            total_bytes: Total disk size in bytes (default 100GB).
        """
        used_bytes = int(total_bytes * (used_percent / 100))
        free_bytes = total_bytes - used_bytes
        return DiskUsage(total=total_bytes, used=used_bytes, free=free_bytes)
    return _create_usage


@pytest.fixture
def clean_logger() -> Generator[None, None, None]:
    """Ensure logger is clean before and after each test."""
    logger = logging.getLogger("orchestrator")
    logger.handlers.clear()
    logger.setLevel(logging.NOTSET)
    yield
    logger.handlers.clear()
    logger.setLevel(logging.NOTSET)


@pytest.fixture
def clean_env() -> Generator[None, None, None]:
    """Save and restore LOG_FORMAT and LOG_LEVEL env vars."""
    original_format = os.environ.get("LOG_FORMAT")
    original_level = os.environ.get("LOG_LEVEL")
    yield
    # Restore or remove
    if original_format is None:
        os.environ.pop("LOG_FORMAT", None)
    else:
        os.environ["LOG_FORMAT"] = original_format
    if original_level is None:
        os.environ.pop("LOG_LEVEL", None)
    else:
        os.environ["LOG_LEVEL"] = original_level


@pytest.fixture
def log_stream() -> io.StringIO:
    """Create a fresh StringIO stream for capturing log output."""
    return io.StringIO()


# =============================================================================
# DiskSpaceError Tests
# =============================================================================


class TestDiskSpaceError:
    """Test suite for DiskSpaceError exception class."""

    def test_exception_stores_current_usage(self):
        """DiskSpaceError must store the current_usage attribute correctly."""
        error = DiskSpaceError(current_usage=85.5, threshold=80.0)
        assert error.current_usage == 85.5

    def test_exception_stores_threshold(self):
        """DiskSpaceError must store the threshold attribute correctly."""
        error = DiskSpaceError(current_usage=90.0, threshold=75.0)
        assert error.threshold == 75.0

    def test_exception_message_contains_usage(self):
        """Error message must include the current usage percentage."""
        error = DiskSpaceError(current_usage=85.5, threshold=80.0)
        assert "85.5%" in str(error)

    def test_exception_message_contains_threshold(self):
        """Error message must include the threshold percentage."""
        error = DiskSpaceError(current_usage=85.5, threshold=80.0)
        assert "80.0%" in str(error)

    def test_exception_message_includes_action_hint(self):
        """Error message should guide user to free up disk space."""
        error = DiskSpaceError(current_usage=90.0, threshold=80.0)
        assert "free up disk space" in str(error).lower()

    def test_exception_is_base_exception(self):
        """DiskSpaceError must be catchable as base Exception."""
        error = DiskSpaceError(current_usage=90.0, threshold=80.0)
        assert isinstance(error, Exception)

    @pytest.mark.parametrize("usage,threshold", [
        (0.0, 0.0),
        (100.0, 100.0),
        (99.99, 99.98),
        (50.123456, 50.0),
    ])
    def test_exception_handles_edge_values(self, usage: float, threshold: float):
        """DiskSpaceError should handle boundary and edge values."""
        error = DiskSpaceError(current_usage=usage, threshold=threshold)
        assert error.current_usage == usage
        assert error.threshold == threshold

    def test_exception_formatting_precision(self):
        """Error message should format percentages with one decimal place."""
        error = DiskSpaceError(current_usage=85.5678, threshold=80.1234)
        message = str(error)
        # Should be formatted to 1 decimal place
        assert "85.6%" in message
        assert "80.1%" in message


# =============================================================================
# check_disk_space Tests - Happy Path
# =============================================================================


class TestCheckDiskSpaceHappyPath:
    """Test check_disk_space under normal conditions."""

    def test_returns_usage_percent_below_threshold(self, mock_disk_usage):
        """Should return usage percentage when below threshold."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(50.0)):
            result = check_disk_space("/")
            assert result == 50.0

    def test_returns_float_type(self, mock_disk_usage):
        """Return value must be a float."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(30.0)):
            result = check_disk_space("/")
            assert isinstance(result, float)

    def test_exact_threshold_does_not_raise(self, mock_disk_usage):
        """Usage exactly at threshold should NOT raise (boundary: >threshold fails)."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(80.0)):
            # 80.0% usage with 80.0% threshold should pass (not greater than)
            result = check_disk_space("/", threshold=80.0)
            assert result == 80.0

    def test_default_threshold_is_80(self, mock_disk_usage):
        """Default threshold should be 80%."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(79.9)):
            result = check_disk_space("/")  # No threshold argument
            assert result == pytest.approx(79.9, rel=0.01)

    def test_custom_threshold_respected(self, mock_disk_usage):
        """Custom threshold should be used instead of default."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(90.0)):
            # 90% usage with 95% threshold should pass
            result = check_disk_space("/", threshold=95.0)
            assert result == 90.0

    @pytest.mark.parametrize("usage_percent", [0.0, 10.0, 25.0, 50.0, 75.0, 79.9])
    def test_various_safe_usage_levels(self, mock_disk_usage, usage_percent: float):
        """Various usage levels below threshold should all pass."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(usage_percent)):
            result = check_disk_space("/", threshold=80.0)
            assert result == pytest.approx(usage_percent, rel=0.01)


# =============================================================================
# check_disk_space Tests - Error Conditions
# =============================================================================


class TestCheckDiskSpaceErrors:
    """Test check_disk_space error handling."""

    def test_raises_disk_space_error_over_threshold(self, mock_disk_usage):
        """Should raise DiskSpaceError when usage exceeds threshold."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(85.0)):
            with pytest.raises(DiskSpaceError):
                check_disk_space("/", threshold=80.0)

    def test_raised_error_contains_correct_usage(self, mock_disk_usage):
        """Raised DiskSpaceError should contain correct current usage."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(95.0)):
            with pytest.raises(DiskSpaceError) as exc_info:
                check_disk_space("/", threshold=80.0)
            assert exc_info.value.current_usage == 95.0

    def test_raised_error_contains_correct_threshold(self, mock_disk_usage):
        """Raised DiskSpaceError should contain correct threshold."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(95.0)):
            with pytest.raises(DiskSpaceError) as exc_info:
                check_disk_space("/", threshold=70.0)
            assert exc_info.value.threshold == 70.0

    def test_raises_oserror_for_invalid_path(self):
        """Should raise OSError for non-existent paths."""
        with pytest.raises(OSError):
            check_disk_space("/nonexistent/path/that/should/not/exist/12345")

    def test_barely_over_threshold_raises(self, mock_disk_usage):
        """Should raise even when barely over threshold (80.01 > 80.0)."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(80.01)):
            with pytest.raises(DiskSpaceError):
                check_disk_space("/", threshold=80.0)

    @pytest.mark.parametrize("usage,threshold", [
        (81.0, 80.0),
        (90.0, 80.0),
        (99.9, 80.0),
        (100.0, 99.0),
        (50.0, 49.0),
    ])
    def test_various_over_threshold_cases(self, mock_disk_usage, usage: float, threshold: float):
        """Various over-threshold scenarios should all raise."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(usage)):
            with pytest.raises(DiskSpaceError) as exc_info:
                check_disk_space("/", threshold=threshold)
            assert exc_info.value.current_usage == pytest.approx(usage, rel=0.01)
            assert exc_info.value.threshold == threshold


# =============================================================================
# check_disk_space Tests - Edge Cases and Boundaries
# =============================================================================


class TestCheckDiskSpaceEdgeCases:
    """Test check_disk_space boundary conditions."""

    def test_zero_percent_usage(self, mock_disk_usage):
        """Zero disk usage should pass."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(0.0)):
            result = check_disk_space("/")
            assert result == 0.0

    def test_100_percent_usage_raises(self, mock_disk_usage):
        """100% disk usage should raise DiskSpaceError."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(100.0)):
            with pytest.raises(DiskSpaceError):
                check_disk_space("/", threshold=80.0)

    def test_threshold_zero_always_fails(self, mock_disk_usage):
        """Zero threshold should fail for any non-zero usage."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(0.1)):
            with pytest.raises(DiskSpaceError):
                check_disk_space("/", threshold=0.0)

    def test_threshold_100_only_fails_at_100(self, mock_disk_usage):
        """Threshold of 100 should only fail at exactly 100.01+ (impossible)."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(99.99)):
            result = check_disk_space("/", threshold=100.0)
            assert result == pytest.approx(99.99, rel=0.01)

    def test_very_small_disk(self, mock_disk_usage):
        """Should handle very small disk sizes correctly."""
        usage = DiskUsage(total=1_000_000, used=500_000, free=500_000)  # 1MB disk, 50% used
        with patch("shutil.disk_usage", return_value=usage):
            result = check_disk_space("/")
            assert result == 50.0

    def test_very_large_disk(self, mock_disk_usage):
        """Should handle very large disk sizes correctly."""
        total = 10_000_000_000_000_000  # 10 PB
        used = int(total * 0.5)
        usage = DiskUsage(total=total, used=used, free=total - used)
        with patch("shutil.disk_usage", return_value=usage):
            result = check_disk_space("/")
            assert result == pytest.approx(50.0, rel=0.01)

    def test_fractional_percentage(self, mock_disk_usage):
        """Should calculate fractional percentages accurately."""
        # 33.33% usage
        total = 300_000_000_000
        used = 100_000_000_000
        usage = DiskUsage(total=total, used=used, free=total - used)
        with patch("shutil.disk_usage", return_value=usage):
            result = check_disk_space("/")
            assert result == pytest.approx(33.333, rel=0.01)

    def test_path_is_passed_to_shutil(self, mock_disk_usage):
        """Verify the path argument is passed to shutil.disk_usage."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(50.0)) as mock:
            check_disk_space("/custom/path")
            mock.assert_called_once_with("/custom/path")


# =============================================================================
# JsonFormatter Tests
# =============================================================================


class TestJsonFormatter:
    """Test suite for JsonFormatter log formatter."""

    @pytest.fixture
    def json_formatter(self) -> JsonFormatter:
        """Create a fresh JsonFormatter instance."""
        return JsonFormatter()

    @pytest.fixture
    def log_record(self) -> logging.LogRecord:
        """Create a basic log record for testing."""
        return logging.LogRecord(
            name="test-logger",
            level=logging.INFO,
            pathname="test_module.py",
            lineno=42,
            msg="Test message",
            args=(),
            exc_info=None,
        )

    def test_output_is_valid_json(self, json_formatter, log_record):
        """Formatted output must be valid JSON."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)  # Should not raise
        assert isinstance(parsed, dict)

    def test_contains_timestamp(self, json_formatter, log_record):
        """Output must contain a timestamp field."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)
        assert "timestamp" in parsed
        # Verify it's a valid ISO format timestamp
        datetime.fromisoformat(parsed["timestamp"])

    def test_timestamp_is_utc(self, json_formatter, log_record):
        """Timestamp must be in UTC timezone."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)
        ts = parsed["timestamp"]
        # ISO format with timezone should end with +00:00 or Z
        assert ts.endswith("+00:00") or ts.endswith("Z")

    def test_contains_level(self, json_formatter, log_record):
        """Output must contain log level."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)
        assert parsed["level"] == "INFO"

    def test_contains_module(self, json_formatter, log_record):
        """Output must contain module name."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)
        assert "module" in parsed

    def test_contains_message(self, json_formatter, log_record):
        """Output must contain the log message."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)
        assert parsed["message"] == "Test message"

    def test_message_with_args(self, json_formatter):
        """Message formatting with arguments should work."""
        record = logging.LogRecord(
            name="test-logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Value is %s and %d",
            args=("hello", 42),
            exc_info=None,
        )
        output = json_formatter.format(record)
        parsed = json.loads(output)
        assert parsed["message"] == "Value is hello and 42"

    def test_exception_info_included(self, json_formatter):
        """Exception info should be included when present."""
        try:
            raise ValueError("Test error")
        except ValueError:
            import sys
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test-logger",
            level=logging.ERROR,
            pathname="test.py",
            lineno=1,
            msg="Error occurred",
            args=(),
            exc_info=exc_info,
        )
        output = json_formatter.format(record)
        parsed = json.loads(output)
        assert "exception" in parsed
        assert "ValueError" in parsed["exception"]
        assert "Test error" in parsed["exception"]

    def test_no_exception_field_when_no_exception(self, json_formatter, log_record):
        """Exception field should not be present when there's no exception."""
        output = json_formatter.format(log_record)
        parsed = json.loads(output)
        assert "exception" not in parsed

    @pytest.mark.parametrize("level,level_name", [
        (logging.DEBUG, "DEBUG"),
        (logging.INFO, "INFO"),
        (logging.WARNING, "WARNING"),
        (logging.ERROR, "ERROR"),
        (logging.CRITICAL, "CRITICAL"),
    ])
    def test_all_log_levels_formatted_correctly(self, json_formatter, level: int, level_name: str):
        """All standard log levels should be formatted correctly."""
        record = logging.LogRecord(
            name="test-logger",
            level=level,
            pathname="test.py",
            lineno=1,
            msg="Test",
            args=(),
            exc_info=None,
        )
        output = json_formatter.format(record)
        parsed = json.loads(output)
        assert parsed["level"] == level_name

    def test_special_characters_in_message(self, json_formatter):
        """Special characters in message should be properly escaped."""
        record = logging.LogRecord(
            name="test-logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg='Message with "quotes" and \n newlines and \t tabs',
            args=(),
            exc_info=None,
        )
        output = json_formatter.format(record)
        # Should be valid JSON despite special characters
        parsed = json.loads(output)
        assert '"quotes"' in parsed["message"]

    def test_unicode_in_message(self, json_formatter):
        """Unicode characters in message should work."""
        record = logging.LogRecord(
            name="test-logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Unicode: 日本語 émojis 🚀 symbols ∑∏∫",
            args=(),
            exc_info=None,
        )
        output = json_formatter.format(record)
        parsed = json.loads(output)
        assert "日本語" in parsed["message"]
        assert "🚀" in parsed["message"]


# =============================================================================
# TextFormatter Tests
# =============================================================================


class TestTextFormatter:
    """Test suite for TextFormatter log formatter."""

    @pytest.fixture
    def text_formatter(self) -> TextFormatter:
        """Create a fresh TextFormatter instance."""
        return TextFormatter()

    @pytest.fixture
    def log_record(self) -> logging.LogRecord:
        """Create a basic log record for testing."""
        return logging.LogRecord(
            name="test-logger",
            level=logging.INFO,
            pathname="test_module.py",
            lineno=42,
            msg="Test message",
            args=(),
            exc_info=None,
        )

    def test_output_is_string(self, text_formatter, log_record):
        """Formatted output must be a string."""
        output = text_formatter.format(log_record)
        assert isinstance(output, str)

    def test_contains_timestamp(self, text_formatter, log_record):
        """Output must contain a timestamp."""
        output = text_formatter.format(log_record)
        # Should match YYYY-MM-DD HH:MM:SS format
        assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", output)

    def test_contains_level(self, text_formatter, log_record):
        """Output must contain log level."""
        output = text_formatter.format(log_record)
        assert "INFO" in output

    def test_contains_module(self, text_formatter, log_record):
        """Output must contain module name."""
        output = text_formatter.format(log_record)
        # Module is derived from pathname
        assert "test_module" in output

    def test_contains_message(self, text_formatter, log_record):
        """Output must contain the log message."""
        output = text_formatter.format(log_record)
        assert "Test message" in output

    def test_uses_pipe_separator(self, text_formatter, log_record):
        """Output should use pipe as separator for readability."""
        output = text_formatter.format(log_record)
        assert " | " in output

    def test_level_is_padded(self, text_formatter):
        """Level field should be padded to consistent width."""
        short_level_record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="test.py",
            lineno=1, msg="msg", args=(), exc_info=None
        )
        long_level_record = logging.LogRecord(
            name="test", level=logging.CRITICAL, pathname="test.py",
            lineno=1, msg="msg", args=(), exc_info=None
        )
        short_output = text_formatter.format(short_level_record)
        long_output = text_formatter.format(long_level_record)
        # Both should have level padded to same width (8 chars)
        assert "INFO    " in short_output  # 4 + 4 spaces
        assert "CRITICAL" in long_output  # exactly 8 chars

    @pytest.mark.parametrize("level,level_name", [
        (logging.DEBUG, "DEBUG"),
        (logging.INFO, "INFO"),
        (logging.WARNING, "WARNING"),
        (logging.ERROR, "ERROR"),
        (logging.CRITICAL, "CRITICAL"),
    ])
    def test_all_log_levels_included(self, text_formatter, level: int, level_name: str):
        """All standard log levels should appear in output."""
        record = logging.LogRecord(
            name="test", level=level, pathname="test.py",
            lineno=1, msg="Test", args=(), exc_info=None
        )
        output = text_formatter.format(record)
        assert level_name in output


# =============================================================================
# setup_logging Tests
# =============================================================================


class TestSetupLogging:
    """Test suite for setup_logging function."""

    def test_returns_logger(self, clean_logger, clean_env, log_stream):
        """setup_logging should return a Logger instance."""
        logger = setup_logging(stream=log_stream)
        assert isinstance(logger, logging.Logger)

    def test_logger_name_is_h_conductor(self, clean_logger, clean_env, log_stream):
        """Logger should be named 'orchestrator'."""
        logger = setup_logging(stream=log_stream)
        assert logger.name == "orchestrator"

    def test_default_format_is_text(self, clean_logger, clean_env, log_stream):
        """Default format should be text when LOG_FORMAT not set."""
        os.environ.pop("LOG_FORMAT", None)
        logger = setup_logging(stream=log_stream)
        logger.info("Test message")
        output = log_stream.getvalue()
        # Text format uses pipe separators
        assert " | " in output
        # Should NOT be JSON
        with pytest.raises(json.JSONDecodeError):
            json.loads(output.strip())

    def test_json_format_via_env(self, clean_logger, clean_env, log_stream):
        """LOG_FORMAT=json should produce JSON output."""
        os.environ["LOG_FORMAT"] = "json"
        logger = setup_logging(stream=log_stream)
        logger.info("Test message")
        output = log_stream.getvalue()
        parsed = json.loads(output.strip())
        assert parsed["message"] == "Test message"

    def test_json_format_case_insensitive(self, clean_logger, clean_env, log_stream):
        """LOG_FORMAT should be case-insensitive."""
        os.environ["LOG_FORMAT"] = "JSON"
        logger = setup_logging(stream=log_stream)
        logger.info("Test")
        output = log_stream.getvalue()
        json.loads(output.strip())  # Should be valid JSON

    def test_default_level_is_info(self, clean_logger, clean_env, log_stream):
        """Default log level should be INFO when LOG_LEVEL not set."""
        os.environ.pop("LOG_LEVEL", None)
        logger = setup_logging(stream=log_stream)
        logger.debug("Debug message")  # Should NOT appear
        logger.info("Info message")  # Should appear
        output = log_stream.getvalue()
        assert "Debug message" not in output
        assert "Info message" in output

    @pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
    def test_log_level_via_env(self, clean_logger, clean_env, log_stream, level: str):
        """LOG_LEVEL environment variable should set logger level."""
        os.environ["LOG_LEVEL"] = level
        logger = setup_logging(stream=log_stream)
        assert logger.level == getattr(logging, level)

    def test_log_level_case_insensitive(self, clean_logger, clean_env, log_stream):
        """LOG_LEVEL should be case-insensitive."""
        os.environ["LOG_LEVEL"] = "debug"
        logger = setup_logging(stream=log_stream)
        assert logger.level == logging.DEBUG

    def test_invalid_level_defaults_to_info(self, clean_logger, clean_env, log_stream):
        """Invalid LOG_LEVEL should default to INFO."""
        os.environ["LOG_LEVEL"] = "INVALID_LEVEL"
        logger = setup_logging(stream=log_stream)
        assert logger.level == logging.INFO

    def test_uses_provided_stream(self, clean_logger, clean_env):
        """Logger should write to the provided stream."""
        custom_stream = io.StringIO()
        logger = setup_logging(stream=custom_stream)
        logger.info("Test message")
        assert "Test message" in custom_stream.getvalue()

    def test_default_stream_is_stderr(self, clean_logger, clean_env, caplog):
        """Default stream should be sys.stderr."""
        import logging
        import os
        caplog.set_level(logging.DEBUG, logger="orchestrator")
        # Disable file logging for this test
        os.environ["LOG_FILE_ENABLED"] = "0"
        logger = setup_logging()
        assert len(logger.handlers) == 1
        handler = logger.handlers[0]
        assert handler.stream is __import__("sys").stderr

    def test_clears_existing_handlers(self, clean_logger, clean_env, log_stream, caplog):
        """Repeated calls should not add duplicate handlers."""
        caplog.set_level(logging.DEBUG, logger="orchestrator")
        setup_logging(stream=log_stream)
        setup_logging(stream=log_stream)
        setup_logging(stream=log_stream)
        logger = logging.getLogger("orchestrator")
        assert len(logger.handlers) == 1

    def test_propagate_is_false(self, clean_logger, clean_env, log_stream):
        """Logger propagate should be False to avoid duplicate logs."""
        logger = setup_logging(stream=log_stream)
        assert logger.propagate is False

    def test_debug_level_allows_all_messages(self, clean_logger, clean_env, log_stream):
        """DEBUG level should allow all log levels through."""
        os.environ["LOG_LEVEL"] = "DEBUG"
        logger = setup_logging(stream=log_stream)
        logger.debug("debug")
        logger.info("info")
        logger.warning("warning")
        logger.error("error")
        logger.critical("critical")
        output = log_stream.getvalue()
        assert "debug" in output
        assert "info" in output
        assert "warning" in output
        assert "error" in output
        assert "critical" in output

    def test_error_level_filters_lower(self, clean_logger, clean_env, log_stream):
        """ERROR level should filter out DEBUG, INFO, WARNING."""
        os.environ["LOG_LEVEL"] = "ERROR"
        logger = setup_logging(stream=log_stream)
        logger.debug("debug")
        logger.info("info")
        logger.warning("warning")
        logger.error("error")
        logger.critical("critical")
        output = log_stream.getvalue()
        assert "debug" not in output
        assert "info" not in output
        assert "warning" not in output
        assert "error" in output
        assert "critical" in output


# =============================================================================
# Integration Tests
# =============================================================================


class TestIntegration:
    """Integration tests combining multiple components."""

    def test_disk_check_error_can_be_logged(self, clean_logger, clean_env, log_stream, mock_disk_usage):
        """DiskSpaceError should be loggable with full details."""
        os.environ["LOG_FORMAT"] = "json"
        logger = setup_logging(stream=log_stream)

        with patch("shutil.disk_usage", return_value=mock_disk_usage(95.0)):
            try:
                check_disk_space("/", threshold=80.0)
            except DiskSpaceError as e:
                logger.error("Disk check failed", exc_info=True)

        output = log_stream.getvalue()
        parsed = json.loads(output.strip())
        assert parsed["level"] == "ERROR"
        assert "exception" in parsed
        assert "DiskSpaceError" in parsed["exception"]
        assert "95.0" in parsed["exception"]

    def test_multiple_log_entries_valid_json_lines(self, clean_logger, clean_env, log_stream):
        """Multiple JSON log entries should each be valid JSON."""
        os.environ["LOG_FORMAT"] = "json"
        logger = setup_logging(stream=log_stream)

        logger.info("First message")
        logger.warning("Second message")
        logger.error("Third message")

        output = log_stream.getvalue()
        lines = [line for line in output.strip().split("\n") if line]
        assert len(lines) == 3

        for line in lines:
            parsed = json.loads(line)  # Each line should be valid JSON
            assert "timestamp" in parsed
            assert "message" in parsed

    def test_text_format_human_readable(self, clean_logger, clean_env, log_stream):
        """Text format should be easy to read for humans."""
        os.environ["LOG_FORMAT"] = "text"
        os.environ["LOG_LEVEL"] = "DEBUG"
        logger = setup_logging(stream=log_stream)

        logger.debug("Debugging something")
        logger.info("Normal operation")
        logger.error("Something failed")

        output = log_stream.getvalue()
        lines = output.strip().split("\n")

        # Each line should have consistent structure
        for line in lines:
            parts = line.split(" | ")
            assert len(parts) == 4  # timestamp | level | module | message

    def test_real_disk_check_returns_reasonable_value(self):
        """Actual disk check should return a value between 0 and 100."""
        # This is a real integration test - uses actual filesystem
        result = check_disk_space("/", threshold=99.9)
        assert 0 <= result <= 100
        assert isinstance(result, float)


# =============================================================================
# Regression Tests
# =============================================================================


class TestRegressions:
    """Test cases for potential bugs and edge cases."""

    def test_disk_usage_calculation_not_inverted(self, mock_disk_usage):
        """Verify we calculate used/total, not free/total."""
        # 20% used should return ~20, not ~80
        with patch("shutil.disk_usage", return_value=mock_disk_usage(20.0)):
            result = check_disk_space("/")
            assert 19 < result < 21  # Allow small floating point variance

    def test_threshold_comparison_is_greater_than_not_gte(self, mock_disk_usage):
        """Threshold comparison must be > not >= (80% usage at 80% threshold is OK)."""
        with patch("shutil.disk_usage", return_value=mock_disk_usage(80.0)):
            result = check_disk_space("/", threshold=80.0)
            assert result == 80.0  # Should NOT raise

    def test_logger_setup_idempotent(self, clean_logger, clean_env, log_stream, caplog):
        """Multiple setup_logging calls should not accumulate side effects."""
        caplog.set_level(logging.DEBUG, logger="orchestrator")
        for _ in range(10):
            logger = setup_logging(stream=log_stream)

        assert len(logger.handlers) == 1
        logger.info("UNIQUE_MARKER_XYZ")
        # Should only have one marker in output, not 10 (one per setup_logging call)
        assert log_stream.getvalue().count("UNIQUE_MARKER_XYZ") == 1

    def test_json_formatter_timestamp_not_local_time(self):
        """JSON formatter should use UTC, not local time."""
        formatter = JsonFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="test.py",
            lineno=1, msg="Test", args=(), exc_info=None
        )

        # Capture current UTC time
        before = datetime.now(timezone.utc)
        output = formatter.format(record)
        after = datetime.now(timezone.utc)

        parsed = json.loads(output)
        logged_time = datetime.fromisoformat(parsed["timestamp"])

        # Logged time should be between before and after (in UTC)
        assert before <= logged_time <= after

    def test_empty_log_message(self, clean_logger, clean_env, log_stream):
        """Empty log messages should not cause errors."""
        os.environ["LOG_FORMAT"] = "json"
        logger = setup_logging(stream=log_stream)
        logger.info("")
        output = log_stream.getvalue()
        parsed = json.loads(output.strip())
        assert parsed["message"] == ""

    def test_very_long_log_message(self, clean_logger, clean_env, log_stream):
        """Very long log messages should not cause issues."""
        os.environ["LOG_FORMAT"] = "json"
        logger = setup_logging(stream=log_stream)
        long_message = "x" * 100000
        logger.info(long_message)
        output = log_stream.getvalue()
        parsed = json.loads(output.strip())
        assert len(parsed["message"]) == 100000
