"""Tests for NORTHSTAR file locking per ADR-013.

BOS-003: Verifies lock file creation and concurrent modification prevention.
"""

import json
from pathlib import Path

import pytest

from orchestrator.headless.locking import NorthstarLock, LockAlreadyExistsError


class TestNorthstarLock:
    """Test NorthstarLock class."""

    @pytest.fixture
    def tmp_lock_file(self, tmp_path):
        """Create a temporary lock file path."""
        return tmp_path / ".claude" / "northstar.lock"

    def test_acquire_creates_lock_file(self, tmp_lock_file):
        """acquire() should create the lock file."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_test_001")
        assert tmp_lock_file.exists()
        lock.release()

    def test_lock_file_contains_json(self, tmp_lock_file):
        """Lock file should contain valid JSON with required fields."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_test_002", task_id="BOS-001")

        content = json.loads(tmp_lock_file.read_text())
        assert content["execution_id"] == "exec_test_002"
        assert content["task_id"] == "BOS-001"
        assert "started_at" in content

        lock.release()

    def test_release_removes_lock_file(self, tmp_lock_file):
        """release() should remove the lock file."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_test_003")
        assert tmp_lock_file.exists()

        lock.release()
        assert not tmp_lock_file.exists()

    def test_release_is_idempotent(self, tmp_lock_file):
        """release() should be safe to call multiple times."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_test_004")
        lock.release()
        lock.release()  # Should not raise
        assert not tmp_lock_file.exists()

    def test_acquire_raises_if_already_locked(self, tmp_lock_file):
        """acquire() should raise if lock already exists."""
        lock1 = NorthstarLock(tmp_lock_file)
        lock2 = NorthstarLock(tmp_lock_file)

        lock1.acquire("exec_001")
        with pytest.raises(LockAlreadyExistsError):
            lock2.acquire("exec_002")

        lock1.release()

    def test_context_manager_releases_on_exit(self, tmp_lock_file):
        """Context manager should release lock on exit."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_ctx_001")

        with lock:
            assert tmp_lock_file.exists()

        assert not tmp_lock_file.exists()

    def test_update_task_updates_lock_file(self, tmp_lock_file):
        """update_task() should update the task_id in lock file."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_update_001")
        lock.update_task("BOS-005")

        content = json.loads(tmp_lock_file.read_text())
        assert content["task_id"] == "BOS-005"

        lock.release()

    def test_is_locked_returns_true_when_locked(self, tmp_lock_file):
        """is_locked() should return True when lock exists."""
        lock = NorthstarLock(tmp_lock_file)
        assert not lock.is_locked()

        lock.acquire("exec_check_001")
        assert lock.is_locked()

        lock.release()
        assert not lock.is_locked()

    def test_get_lock_info_returns_content(self, tmp_lock_file):
        """get_lock_info() should return lock file content."""
        lock = NorthstarLock(tmp_lock_file)
        lock.acquire("exec_info_001", task_id="BOS-010")

        info = lock.get_lock_info()
        assert info["execution_id"] == "exec_info_001"
        assert info["task_id"] == "BOS-010"

        lock.release()

    def test_get_lock_info_returns_none_when_unlocked(self, tmp_lock_file):
        """get_lock_info() should return None when no lock exists."""
        lock = NorthstarLock(tmp_lock_file)
        assert lock.get_lock_info() is None


class TestConcurrentAccess:
    """Test concurrent access prevention."""

    @pytest.fixture
    def tmp_lock_file(self, tmp_path):
        """Create a temporary lock file path."""
        return tmp_path / ".claude" / "northstar.lock"

    def test_second_lock_cannot_acquire(self, tmp_lock_file):
        """Second lock instance cannot acquire while first holds it."""
        lock1 = NorthstarLock(tmp_lock_file)
        lock2 = NorthstarLock(tmp_lock_file)

        lock1.acquire("first_exec")

        with pytest.raises(LockAlreadyExistsError) as exc_info:
            lock2.acquire("second_exec")

        assert "first_exec" in str(exc_info.value)
        lock1.release()

    def test_can_acquire_after_release(self, tmp_lock_file):
        """Can acquire lock after previous holder releases."""
        lock1 = NorthstarLock(tmp_lock_file)
        lock2 = NorthstarLock(tmp_lock_file)

        lock1.acquire("exec_001")
        lock1.release()

        # Should succeed now
        result = lock2.acquire("exec_002")
        assert result.execution_id == "exec_002"
        lock2.release()
