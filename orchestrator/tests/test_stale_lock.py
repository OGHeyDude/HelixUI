"""Tests for stale lock detection and recovery per ADR-013.

BOS-005: Verifies stale locks are auto-cleared with warning.
"""

import json
import os
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from orchestrator.headless.locking import NorthstarLock, LockAlreadyExistsError
from orchestrator.headless.specs import DEFAULT_LOCK_STALE_MINS


class TestStaleLockDetection:
    """Test stale lock detection and recovery."""

    @pytest.fixture
    def tmp_lock_file(self, tmp_path):
        """Create a temporary lock file path."""
        return tmp_path / ".claude" / "northstar.lock"

    def test_fresh_lock_not_cleared(self, tmp_lock_file):
        """Fresh lock should not be cleared as stale."""
        lock1 = NorthstarLock(tmp_lock_file, lock_stale_mins=1)
        lock2 = NorthstarLock(tmp_lock_file, lock_stale_mins=1)

        lock1.acquire("exec_001")

        # Second lock should fail - lock is not stale
        with pytest.raises(LockAlreadyExistsError):
            lock2.acquire("exec_002")

        lock1.release()

    def test_stale_lock_cleared(self, tmp_lock_file):
        """Stale lock should be cleared automatically."""
        # Create a "stale" lock by manually creating an old file
        tmp_lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_content = {
            "execution_id": "old_exec_001",
            "started_at": "2026-01-01T00:00:00+00:00",
            "task_id": "OLD-TASK",
        }
        tmp_lock_file.write_text(json.dumps(lock_content))

        # Backdate the file modification time
        old_time = time.time() - (3 * 60)  # 3 minutes ago
        os.utime(tmp_lock_file, (old_time, old_time))

        # New lock with 1 minute stale threshold
        lock = NorthstarLock(tmp_lock_file, lock_stale_mins=1)
        result = lock.acquire("new_exec_001")

        assert result.execution_id == "new_exec_001"
        assert lock.stale_warning is not None
        assert "old_exec_001" in lock.stale_warning

        lock.release()

    def test_on_stale_cleared_callback(self, tmp_lock_file):
        """on_stale_cleared callback should be called when clearing stale lock."""
        # Create stale lock
        tmp_lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_content = {
            "execution_id": "stale_exec",
            "started_at": "2026-01-01T00:00:00+00:00",
        }
        tmp_lock_file.write_text(json.dumps(lock_content))
        old_time = time.time() - (5 * 60)  # 5 minutes ago
        os.utime(tmp_lock_file, (old_time, old_time))

        callback = MagicMock()
        lock = NorthstarLock(
            tmp_lock_file,
            lock_stale_mins=1,
            on_stale_cleared=callback,
        )
        lock.acquire("new_exec")

        callback.assert_called_once()
        call_arg = callback.call_args[0][0]
        assert "stale_exec" in call_arg
        assert "stale" in call_arg.lower()

        lock.release()

    def test_stale_warning_property(self, tmp_lock_file):
        """stale_warning should contain details about cleared lock."""
        # Create stale lock
        tmp_lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_content = {
            "execution_id": "warn_exec",
            "started_at": "2026-01-01T12:00:00+00:00",
        }
        tmp_lock_file.write_text(json.dumps(lock_content))
        old_time = time.time() - (10 * 60)  # 10 minutes ago
        os.utime(tmp_lock_file, (old_time, old_time))

        lock = NorthstarLock(tmp_lock_file, lock_stale_mins=5)
        lock.acquire("new_exec")

        warning = lock.stale_warning
        assert warning is not None
        assert "warn_exec" in warning
        assert "stale" in warning.lower() or "Forcing cleanup" in warning

        lock.release()

    def test_borderline_stale_not_cleared(self, tmp_lock_file):
        """Lock under stale threshold should not be cleared."""
        tmp_lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_content = {
            "execution_id": "border_exec",
            "started_at": "2026-01-01T00:00:00+00:00",
        }
        tmp_lock_file.write_text(json.dumps(lock_content))

        # Set time to clearly under threshold (should NOT be stale)
        under_threshold_time = time.time() - (1 * 60)  # 1 minute ago
        os.utime(tmp_lock_file, (under_threshold_time, under_threshold_time))

        # With 5 minute threshold, 1 minute old lock should not be stale
        lock = NorthstarLock(tmp_lock_file, lock_stale_mins=5)

        with pytest.raises(LockAlreadyExistsError):
            lock.acquire("new_exec")


class TestDefaultStaleThreshold:
    """Test default stale threshold from specs."""

    @pytest.fixture
    def tmp_lock_file(self, tmp_path):
        """Create a temporary lock file path."""
        return tmp_path / ".claude" / "northstar.lock"

    def test_default_stale_mins(self, tmp_lock_file):
        """Default stale threshold should match spec constant."""
        lock = NorthstarLock(tmp_lock_file)
        assert lock.lock_stale_mins == DEFAULT_LOCK_STALE_MINS

    def test_custom_stale_mins(self, tmp_lock_file):
        """Should allow custom stale threshold."""
        lock = NorthstarLock(tmp_lock_file, lock_stale_mins=30)
        assert lock.lock_stale_mins == 30


class TestStaleLockEdgeCases:
    """Test edge cases for stale lock handling."""

    @pytest.fixture
    def tmp_lock_file(self, tmp_path):
        """Create a temporary lock file path."""
        return tmp_path / ".claude" / "northstar.lock"

    def test_corrupted_lock_file(self, tmp_lock_file):
        """Should handle corrupted lock file gracefully."""
        tmp_lock_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_lock_file.write_text("not valid json{{{")

        # Backdate to make it stale
        old_time = time.time() - (5 * 60)
        os.utime(tmp_lock_file, (old_time, old_time))

        lock = NorthstarLock(tmp_lock_file, lock_stale_mins=1)
        result = lock.acquire("new_exec")

        assert result.execution_id == "new_exec"
        lock.release()

    def test_empty_lock_file(self, tmp_lock_file):
        """Should handle empty lock file gracefully."""
        tmp_lock_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_lock_file.write_text("")

        # Backdate to make it stale
        old_time = time.time() - (5 * 60)
        os.utime(tmp_lock_file, (old_time, old_time))

        lock = NorthstarLock(tmp_lock_file, lock_stale_mins=1)
        result = lock.acquire("new_exec")

        assert result.execution_id == "new_exec"
        lock.release()
