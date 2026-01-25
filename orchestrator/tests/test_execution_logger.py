"""Tests for ExecutionLogger (ADR-022).

Run with: pytest orchestrator/tests/test_execution_logger.py -v
"""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.hd.execution_logger import ExecutionLogger, get_execution_logger


class TestExecutionLogger:
    """Tests for ExecutionLogger class."""

    def test_creates_log_file_on_first_write(self, tmp_path: Path) -> None:
        """ExecutionLogger creates log file on first write."""
        log_path = tmp_path / "HC-LOG" / "execution.log"
        assert not log_path.exists()

        logger = ExecutionLogger(str(log_path))
        logger.log("INFO", "test_event", task_id="T-001")

        assert log_path.exists()

    def test_writes_valid_json_lines(self, tmp_path: Path) -> None:
        """Each log entry is a valid JSON line."""
        log_path = tmp_path / "execution.log"
        logger = ExecutionLogger(str(log_path))

        logger.log("INFO", "event1", task_id="T-001")
        logger.log("WARN", "event2", task_id="T-002", reason="test")
        logger.log("ERROR", "event3", details={"key": "value"})

        lines = log_path.read_text().strip().split("\n")
        assert len(lines) == 3

        for line in lines:
            entry = json.loads(line)
            assert "ts" in entry
            assert "level" in entry
            assert "event" in entry

    def test_includes_optional_fields_only_when_provided(self, tmp_path: Path) -> None:
        """Optional fields are only included when provided."""
        log_path = tmp_path / "execution.log"
        logger = ExecutionLogger(str(log_path))

        # Minimal log
        logger.log("INFO", "minimal")

        # Full log
        logger.log(
            "INFO",
            "full",
            task_id="T-001",
            stage="tdd",
            attempt=2,
            reason="test_failed",
            details={"extra": "data"},
        )

        lines = log_path.read_text().strip().split("\n")

        minimal = json.loads(lines[0])
        assert "task" not in minimal
        assert "stage" not in minimal

        full = json.loads(lines[1])
        assert full["task"] == "T-001"
        assert full["stage"] == "tdd"
        assert full["attempt"] == 2
        assert full["reason"] == "test_failed"
        assert full["details"]["extra"] == "data"

    def test_convenience_methods(self, tmp_path: Path) -> None:
        """Convenience methods write correct event types."""
        log_path = tmp_path / "execution.log"
        logger = ExecutionLogger(str(log_path))

        logger.stage_start("T-001", "tdd")
        logger.stage_end("T-001", "tdd", success=True)
        logger.retry("T-001", "tdd", attempt=2, reason="test_failed")
        logger.self_heal("T-001", "simplify")
        logger.queue_event("validation", details={"count": 5})
        logger.proxy_event("T-001", "flash", "timeout")
        logger.merge_event("T-001", "conflict", details={"file": "main.py"})
        logger.learning_event("promotion", details={"pattern": "x"})
        logger.task_blocked("T-001", "qa", "REJECTED")
        logger.verification_event("T-001", "passed")

        lines = log_path.read_text().strip().split("\n")
        assert len(lines) == 10

        events = [json.loads(line)["event"] for line in lines]
        assert "stage_start" in events
        assert "stage_end" in events
        assert "retry" in events
        assert "self_heal" in events
        assert "queue_validation" in events
        assert "proxy_timeout" in events
        assert "merge_conflict" in events
        assert "learning_promotion" in events
        assert "task_blocked" in events
        assert "verification_passed" in events

    def test_log_rotation(self, tmp_path: Path) -> None:
        """Log file rotates when exceeding max size."""
        log_path = tmp_path / "execution.log"

        # Use small max size for testing
        logger = ExecutionLogger(str(log_path), max_size_bytes=500, max_rotated_files=2)

        # Write enough to trigger rotation
        for i in range(50):
            logger.log("INFO", f"event_{i}", details={"data": "x" * 50})

        # Should have rotated
        assert log_path.exists()
        rotated_1 = log_path.with_suffix(".log.1")
        assert rotated_1.exists()

    def test_rotation_keeps_limited_files(self, tmp_path: Path) -> None:
        """Rotation only keeps max_rotated_files."""
        log_path = tmp_path / "execution.log"
        logger = ExecutionLogger(str(log_path), max_size_bytes=200, max_rotated_files=2)

        # Write a lot to force multiple rotations
        for i in range(100):
            logger.log("INFO", f"event_{i}", details={"data": "x" * 100})

        # Should have main + 2 rotated max
        assert log_path.exists()
        assert log_path.with_suffix(".log.1").exists()
        assert log_path.with_suffix(".log.2").exists()
        # Third rotation should have been deleted
        assert not log_path.with_suffix(".log.3").exists()


class TestGetExecutionLoggerFunction:
    """Tests for module-level get_execution_logger function."""

    def test_returns_logger_instance(self, tmp_path: Path) -> None:
        """Returns an ExecutionLogger instance."""
        log_path = str(tmp_path / "execution.log")
        logger = get_execution_logger(log_path)

        assert isinstance(logger, ExecutionLogger)
        assert str(logger.log_path) == log_path


class TestLogLevels:
    """Tests for log level behavior."""

    def test_all_levels_work(self, tmp_path: Path) -> None:
        """All log levels can be used."""
        log_path = tmp_path / "execution.log"
        logger = ExecutionLogger(str(log_path))

        levels = ["DEBUG", "INFO", "WARN", "ERROR"]
        for level in levels:
            logger.log(level, f"test_{level}")  # type: ignore

        lines = log_path.read_text().strip().split("\n")
        assert len(lines) == 4

        for i, line in enumerate(lines):
            entry = json.loads(line)
            assert entry["level"] == levels[i]
