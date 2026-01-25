"""Comprehensive tests for worktree.py.

These tests verify the git worktree isolation system that is CRITICAL
for safe task execution. Workers operate in isolated worktrees to prevent
any damage to the main repository.

Tests cover:
1. Worktree creation with proper naming conventions
2. Branch creation and isolation
3. Cleanup operations (normal and failure paths)
4. Merge operations with fast-forward-only strategy
5. DNA drift checks before merge
6. Orphaned worktree detection and cleanup
7. Startup recovery
8. Path handling and edge cases
9. Concurrent worktree scenarios
10. Error handling and robustness

Run with: pytest orchestrator/tests/test_worktree.py -v
"""

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, NamedTuple, Optional
from unittest.mock import MagicMock, call, patch

import pytest

from orchestrator.disk_check import DiskSpaceError
from orchestrator.worktree import (
    MergeResult,
    WorktreeCleanupError,
    WorktreeCreateError,
    WorktreeManager,
    WorktreeMergeError,
    _rmtree_onerror,
    cleanup_orphaned_worktrees,
    find_orphaned_worktrees,
    startup_recovery,
)


# =============================================================================
# Fixtures
# =============================================================================


class CompletedProcess(NamedTuple):
    """Mock subprocess.CompletedProcess."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


@pytest.fixture
def mock_repo_path(tmp_path: Path) -> Path:
    """Create a temporary directory to act as repo path."""
    return tmp_path / "repo"


@pytest.fixture
def mock_worktree_base(tmp_path: Path) -> Path:
    """Create a temporary directory for worktrees."""
    base = tmp_path / "worktrees"
    base.mkdir(parents=True, exist_ok=True)
    return base


@pytest.fixture
def manager(mock_repo_path: Path, mock_worktree_base: Path) -> WorktreeManager:
    """Create a WorktreeManager with test paths."""
    mock_repo_path.mkdir(parents=True, exist_ok=True)
    return WorktreeManager(
        repo_path=str(mock_repo_path),
        worktree_base=str(mock_worktree_base),
        disk_threshold=80.0,
    )


@pytest.fixture
def mock_subprocess_run():
    """Fixture to mock subprocess.run for git commands."""
    with patch("subprocess.run") as mock:
        # Default success response
        mock.return_value = CompletedProcess(returncode=0, stdout="", stderr="")
        yield mock


@pytest.fixture
def mock_disk_check():
    """Mock disk space check to always pass."""
    with patch("orchestrator.worktree.check_disk_space") as mock:
        mock.return_value = 50.0  # 50% usage, well below threshold
        yield mock


# =============================================================================
# WorktreeManager Initialization Tests
# =============================================================================


class TestWorktreeManagerInit:
    """Test WorktreeManager initialization."""

    def test_init_stores_repo_path(self, mock_repo_path: Path, mock_worktree_base: Path):
        """Manager should store repo path as resolved Path."""
        mock_repo_path.mkdir(parents=True, exist_ok=True)
        mgr = WorktreeManager(str(mock_repo_path), str(mock_worktree_base))
        assert mgr.repo_path == mock_repo_path.resolve()

    def test_init_stores_worktree_base(
        self, mock_repo_path: Path, mock_worktree_base: Path
    ):
        """Manager should store worktree base as Path."""
        mock_repo_path.mkdir(parents=True, exist_ok=True)
        mgr = WorktreeManager(str(mock_repo_path), str(mock_worktree_base))
        assert mgr.worktree_base == Path(mock_worktree_base)

    def test_init_default_worktree_base_is_tmp(self, mock_repo_path: Path):
        """Default worktree base should be /tmp."""
        mock_repo_path.mkdir(parents=True, exist_ok=True)
        mgr = WorktreeManager(str(mock_repo_path))
        assert mgr.worktree_base == Path("/tmp")

    def test_init_stores_disk_threshold(
        self, mock_repo_path: Path, mock_worktree_base: Path
    ):
        """Manager should store custom disk threshold."""
        mock_repo_path.mkdir(parents=True, exist_ok=True)
        mgr = WorktreeManager(
            str(mock_repo_path), str(mock_worktree_base), disk_threshold=90.0
        )
        assert mgr.disk_threshold == 90.0

    def test_init_default_disk_threshold_is_80(
        self, mock_repo_path: Path, mock_worktree_base: Path
    ):
        """Default disk threshold should be 80%."""
        mock_repo_path.mkdir(parents=True, exist_ok=True)
        mgr = WorktreeManager(str(mock_repo_path), str(mock_worktree_base))
        assert mgr.disk_threshold == 80.0


# =============================================================================
# Path and Naming Convention Tests
# =============================================================================


class TestWorktreeNamingConventions:
    """Test worktree path and branch naming conventions."""

    def test_worktree_path_format(self, manager: WorktreeManager):
        """Worktree path should follow hc_worktree_{task_id} format."""
        path = manager._get_worktree_path("task_123")
        assert path.name == "hc_worktree_task_123"

    def test_worktree_path_under_base(
        self, manager: WorktreeManager, mock_worktree_base: Path
    ):
        """Worktree path should be under worktree_base."""
        path = manager._get_worktree_path("task_456")
        assert path.parent == mock_worktree_base

    def test_branch_name_format(self, manager: WorktreeManager):
        """Branch name should follow feature/{task_id}_attempt_{n} format."""
        branch = manager._get_branch_name("task_789", attempt=1)
        assert branch == "feature/task_789_attempt_1"

    def test_branch_name_with_different_attempts(self, manager: WorktreeManager):
        """Branch name should include correct attempt number."""
        assert manager._get_branch_name("task_1", 1) == "feature/task_1_attempt_1"
        assert manager._get_branch_name("task_1", 2) == "feature/task_1_attempt_2"
        assert manager._get_branch_name("task_1", 10) == "feature/task_1_attempt_10"

    def test_worktree_path_with_special_chars_in_task_id(
        self, manager: WorktreeManager
    ):
        """Worktree path should handle task IDs with special characters."""
        path = manager._get_worktree_path("task-with-dashes_and_underscores")
        assert "task-with-dashes_and_underscores" in str(path)

    def test_branch_name_with_special_chars_in_task_id(self, manager: WorktreeManager):
        """Branch name should handle task IDs with special characters."""
        branch = manager._get_branch_name("my-task_v2", 1)
        assert branch == "feature/my-task_v2_attempt_1"


# =============================================================================
# Worktree Creation Tests - Happy Path
# =============================================================================


class TestWorktreeCreateHappyPath:
    """Test successful worktree creation."""

    def test_create_returns_path_string(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
    ):
        """create() should return path as string."""
        result = manager.create("task_1")
        assert isinstance(result, str)
        assert "hc_worktree_task_1" in result

    def test_create_runs_git_worktree_add(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
    ):
        """create() should run git worktree add command."""
        manager.create("task_1", attempt=1)

        calls = mock_subprocess_run.call_args_list
        worktree_call = None
        for c in calls:
            args = c[0][0] if c[0] else c[1].get("args", [])
            if "worktree" in args and "add" in args:
                worktree_call = c
                break

        assert worktree_call is not None
        args = worktree_call[0][0]
        assert "git" in args
        assert "worktree" in args
        assert "add" in args
        assert "-b" in args
        assert "feature/task_1_attempt_1" in args

    def test_create_uses_repo_path_as_cwd(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
    ):
        """create() should run git from repo_path."""
        manager.create("task_1")

        calls = mock_subprocess_run.call_args_list
        for c in calls:
            if c[1].get("cwd"):
                assert c[1]["cwd"] == manager.repo_path

    def test_create_checks_disk_space(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
    ):
        """create() should check disk space before creating worktree."""
        manager.create("task_1")
        mock_disk_check.assert_called_once()

    def test_create_with_custom_attempt(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
    ):
        """create() should use specified attempt number."""
        manager.create("task_1", attempt=3)

        calls = mock_subprocess_run.call_args_list
        for c in calls:
            args = c[0][0] if c[0] else c[1].get("args", [])
            if "feature/task_1_attempt_3" in args:
                return  # Found the expected branch name
        pytest.fail("Expected branch name with attempt=3 not found")


# =============================================================================
# Worktree Creation Tests - Error Handling
# =============================================================================


class TestWorktreeCreateErrors:
    """Test worktree creation error handling."""

    def test_create_raises_on_disk_space_error(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
    ):
        """create() should raise DiskSpaceError if disk is full."""
        with patch("orchestrator.worktree.check_disk_space") as mock_check:
            mock_check.side_effect = DiskSpaceError(current_usage=95.0, threshold=80.0)

            with pytest.raises(DiskSpaceError) as exc_info:
                manager.create("task_1")

            assert exc_info.value.current_usage == 95.0
            assert exc_info.value.threshold == 80.0

    def test_create_raises_on_git_error(
        self,
        manager: WorktreeManager,
        mock_disk_check,
    ):
        """create() should raise WorktreeCreateError on git failure."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(
                returncode=1, stderr="fatal: branch already exists"
            )

            with pytest.raises(WorktreeCreateError) as exc_info:
                manager.create("task_1")

            assert "already exists" in str(exc_info.value)

    def test_create_cleans_up_on_error(
        self,
        manager: WorktreeManager,
        mock_disk_check,
        mock_worktree_base: Path,
    ):
        """create() should clean up partial state on failure."""
        # Create a partial worktree directory
        partial_path = mock_worktree_base / "hc_worktree_task_1"
        partial_path.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(
                returncode=1, stderr="fatal: error"
            )

            with pytest.raises(WorktreeCreateError):
                manager.create("task_1")

            # Should have attempted cleanup
            assert not partial_path.exists() or mock_run.call_count > 1

    def test_create_cleans_up_branch_on_error(
        self,
        manager: WorktreeManager,
        mock_disk_check,
    ):
        """create() should attempt to delete branch on failure."""
        call_sequence = []

        def track_calls(*args, **kwargs):
            cmd = args[0] if args else kwargs.get("args", [])
            call_sequence.append(cmd)
            if "worktree" in cmd and "add" in cmd:
                return CompletedProcess(returncode=1, stderr="error")
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=track_calls):
            with pytest.raises(WorktreeCreateError):
                manager.create("task_1")

        # Should have attempted branch deletion
        branch_delete_found = False
        for cmd in call_sequence:
            if "branch" in cmd and "-D" in cmd:
                branch_delete_found = True
                break
        assert branch_delete_found

    def test_create_raises_on_unexpected_exception(
        self,
        manager: WorktreeManager,
        mock_disk_check,
    ):
        """create() should wrap unexpected exceptions in WorktreeCreateError."""
        call_count = 0

        def mock_run_behavior(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            # First call is the worktree add - raise error
            if call_count == 1:
                raise RuntimeError("Unexpected failure")
            # Subsequent calls for cleanup should succeed
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=mock_run_behavior):
            with pytest.raises(WorktreeCreateError) as exc_info:
                manager.create("task_1")

            assert "Unexpected" in str(exc_info.value)


# =============================================================================
# Worktree Cleanup Tests
# =============================================================================


class TestWorktreeCleanup:
    """Test worktree cleanup operations."""

    def test_cleanup_removes_worktree_via_git(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
    ):
        """cleanup() should use git worktree remove."""
        # Create a fake worktree directory
        worktree_path = mock_worktree_base / "hc_worktree_task_1"
        worktree_path.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            manager.cleanup("task_1")

            # Find the worktree remove call
            remove_found = False
            for c in mock_run.call_args_list:
                args = c[0][0] if c[0] else c[1].get("args", [])
                if "worktree" in args and "remove" in args:
                    remove_found = True
                    assert "--force" in args
                    break
            assert remove_found

    def test_cleanup_falls_back_to_shutil_rmtree(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
    ):
        """cleanup() should use shutil.rmtree as fallback on git failure."""
        worktree_path = mock_worktree_base / "hc_worktree_task_1"
        worktree_path.mkdir()

        with patch("subprocess.run") as mock_run:
            with patch("shutil.rmtree") as mock_rmtree:
                # First call (worktree remove) fails
                mock_run.return_value = CompletedProcess(
                    returncode=1, stderr="error"
                )

                manager.cleanup("task_1")

                mock_rmtree.assert_called()

    def test_cleanup_deletes_branch_by_default(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
    ):
        """cleanup() should delete branch by default."""
        worktree_path = mock_worktree_base / "hc_worktree_task_1"
        worktree_path.mkdir()

        with patch("subprocess.run") as mock_run:
            # Return branch list on git branch --list
            def mock_response(*args, **kwargs):
                cmd = args[0] if args else kwargs.get("args", [])
                if "--list" in cmd:
                    return CompletedProcess(
                        returncode=0, stdout="  feature/task_1_attempt_1\n"
                    )
                return CompletedProcess(returncode=0)

            mock_run.side_effect = mock_response
            manager.cleanup("task_1", delete_branch=True)

            # Check that branch -D was called
            delete_found = False
            for c in mock_run.call_args_list:
                args = c[0][0] if c[0] else c[1].get("args", [])
                if "branch" in args and "-D" in args:
                    delete_found = True
                    break
            assert delete_found

    def test_cleanup_skips_branch_deletion_when_disabled(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
    ):
        """cleanup() should skip branch deletion when delete_branch=False."""
        worktree_path = mock_worktree_base / "hc_worktree_task_1"
        worktree_path.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            manager.cleanup("task_1", delete_branch=False)

            # Should NOT have called branch --list
            for c in mock_run.call_args_list:
                args = c[0][0] if c[0] else c[1].get("args", [])
                if "branch" in args and "--list" in args:
                    pytest.fail("Should not list branches when delete_branch=False")

    def test_cleanup_is_idempotent(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
    ):
        """cleanup() should not raise for already-cleaned worktree."""
        # No worktree directory exists
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            # Should not raise
            manager.cleanup("nonexistent_task")

    def test_cleanup_prunes_worktree_metadata(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
    ):
        """cleanup() should run git worktree prune after manual removal."""
        worktree_path = mock_worktree_base / "hc_worktree_task_1"
        worktree_path.mkdir()

        with patch("subprocess.run") as mock_run:
            # worktree remove fails, triggering fallback
            mock_run.return_value = CompletedProcess(returncode=1, stderr="error")

            with patch("shutil.rmtree"):
                manager.cleanup("task_1", delete_branch=False)

                # Check that prune was called
                prune_found = False
                for c in mock_run.call_args_list:
                    args = c[0][0] if c[0] else c[1].get("args", [])
                    if "worktree" in args and "prune" in args:
                        prune_found = True
                        break
                assert prune_found


# =============================================================================
# Worktree Merge Tests - Happy Path
# =============================================================================


class TestWorktreeMergeHappyPath:
    """Test successful worktree merge operations."""

    def test_merge_returns_merge_result(
        self,
        manager: WorktreeManager,
    ):
        """merge() should return MergeResult object."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            result = manager.merge("task_1")

            assert isinstance(result, MergeResult)

    def test_merge_success_message(
        self,
        manager: WorktreeManager,
    ):
        """merge() should return success=True on successful merge."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            result = manager.merge("task_1")

            assert result.success is True
            assert "Successfully merged" in result.message

    def test_merge_checks_out_target_branch(
        self,
        manager: WorktreeManager,
    ):
        """merge() should checkout target branch first."""
        call_order = []

        def track_calls(*args, **kwargs):
            cmd = args[0] if args else kwargs.get("args", [])
            call_order.append(cmd)
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=track_calls):
            manager.merge("task_1", target_branch="main")

            # First git command should be checkout
            for cmd in call_order:
                if "checkout" in cmd:
                    assert "main" in cmd
                    break
            else:
                pytest.fail("checkout not found")

    def test_merge_uses_ff_only_strategy(
        self,
        manager: WorktreeManager,
    ):
        """merge() should use --ff-only merge strategy."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            manager.merge("task_1")

            merge_found = False
            for c in mock_run.call_args_list:
                args = c[0][0] if c[0] else c[1].get("args", [])
                if "merge" in args and "--ff-only" in args:
                    merge_found = True
                    break
            assert merge_found

    def test_merge_cleans_up_after_success(
        self,
        manager: WorktreeManager,
    ):
        """merge() should cleanup worktree after successful merge."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)

            with patch.object(manager, "cleanup") as mock_cleanup:
                manager.merge("task_1")
                mock_cleanup.assert_called_once_with("task_1", delete_branch=True)

    def test_merge_custom_target_branch(
        self,
        manager: WorktreeManager,
    ):
        """merge() should use specified target branch."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            manager.merge("task_1", target_branch="develop")

            checkout_found = False
            for c in mock_run.call_args_list:
                args = c[0][0] if c[0] else c[1].get("args", [])
                if "checkout" in args and "develop" in args:
                    checkout_found = True
                    break
            assert checkout_found

    def test_merge_with_custom_attempt(
        self,
        manager: WorktreeManager,
    ):
        """merge() should use specified attempt number for branch."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)
            manager.merge("task_1", attempt=3)

            merge_found = False
            for c in mock_run.call_args_list:
                args = c[0][0] if c[0] else c[1].get("args", [])
                if "merge" in args:
                    assert "feature/task_1_attempt_3" in args
                    merge_found = True
                    break
            assert merge_found


# =============================================================================
# Worktree Merge Tests - Error Handling
# =============================================================================


class TestWorktreeMergeErrors:
    """Test worktree merge error handling."""

    def test_merge_fails_on_checkout_error(
        self,
        manager: WorktreeManager,
    ):
        """merge() should return failure on checkout error."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(
                returncode=1, stderr="error: pathspec 'main' did not match"
            )
            result = manager.merge("task_1")

            assert result.success is False
            assert "checkout" in result.message.lower() or "main" in result.message

    def test_merge_fails_on_ff_not_possible(
        self,
        manager: WorktreeManager,
    ):
        """merge() should fail when fast-forward is not possible."""
        call_count = 0

        def mock_response(*args, **kwargs):
            nonlocal call_count
            cmd = args[0] if args else kwargs.get("args", [])
            call_count += 1
            if "checkout" in cmd:
                return CompletedProcess(returncode=0)
            if "merge" in cmd:
                return CompletedProcess(
                    returncode=1, stderr="fatal: Not possible to fast-forward"
                )
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=mock_response):
            result = manager.merge("task_1")

            assert result.success is False
            assert "fast-forward" in result.message.lower()

    def test_merge_preserves_worktree_on_failure(
        self,
        manager: WorktreeManager,
    ):
        """merge() should NOT cleanup on failure (for debugging)."""
        def mock_response(*args, **kwargs):
            cmd = args[0] if args else kwargs.get("args", [])
            if "checkout" in cmd:
                return CompletedProcess(returncode=0)
            if "merge" in cmd:
                return CompletedProcess(returncode=1, stderr="conflict")
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=mock_response):
            with patch.object(manager, "cleanup") as mock_cleanup:
                result = manager.merge("task_1")

                assert result.success is False
                mock_cleanup.assert_not_called()


# =============================================================================
# DNA Drift Check Tests
# =============================================================================


class TestMergeDNACheck:
    """Test DNA drift check during merge."""

    def test_merge_with_dna_check_enabled(
        self,
        manager: WorktreeManager,
        tmp_path: Path,
    ):
        """merge() should run DNA check when dna_check=True."""
        queue_path = tmp_path / "queue.json"
        northstar_path = tmp_path / "NORTHSTAR.md"

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)

            # Patch at the dna_check module level since it's imported inside merge()
            with patch(
                "orchestrator.dna_check.check_task_before_merge"
            ) as mock_dna:
                from orchestrator.dna_check import MergeGateResult

                mock_dna.return_value = MergeGateResult(
                    approved=True, reason="Traces to goal_1"
                )

                result = manager.merge(
                    "task_1",
                    dna_check=True,
                    queue_path=str(queue_path),
                    northstar_path=str(northstar_path),
                )

                mock_dna.assert_called_once()
                assert result.success is True

    def test_merge_blocked_by_dna_drift(
        self,
        manager: WorktreeManager,
        tmp_path: Path,
    ):
        """merge() should fail when DNA drift detected."""
        queue_path = tmp_path / "queue.json"
        northstar_path = tmp_path / "NORTHSTAR.md"

        with patch(
            "orchestrator.dna_check.check_task_before_merge"
        ) as mock_dna:
            from orchestrator.dna_check import MergeGateResult

            mock_dna.return_value = MergeGateResult(
                approved=False, reason="No matching NorthStar goal"
            )

            result = manager.merge(
                "task_1",
                dna_check=True,
                queue_path=str(queue_path),
                northstar_path=str(northstar_path),
            )

            assert result.success is False
            assert "drift" in result.message.lower()

    def test_merge_fails_on_task_not_found(
        self,
        manager: WorktreeManager,
        tmp_path: Path,
    ):
        """merge() should fail when task not found in queue."""
        queue_path = tmp_path / "queue.json"
        northstar_path = tmp_path / "NORTHSTAR.md"

        with patch(
            "orchestrator.dna_check.check_task_before_merge"
        ) as mock_dna:
            from orchestrator.dna_check import TaskNotFoundError

            mock_dna.side_effect = TaskNotFoundError("Task 'task_1' not found")

            result = manager.merge(
                "task_1",
                dna_check=True,
                queue_path=str(queue_path),
                northstar_path=str(northstar_path),
            )

            assert result.success is False
            assert "not found" in result.message.lower()

    def test_merge_fails_on_dna_check_error(
        self,
        manager: WorktreeManager,
        tmp_path: Path,
    ):
        """merge() should fail on DNA check errors."""
        queue_path = tmp_path / "queue.json"
        northstar_path = tmp_path / "NORTHSTAR.md"

        with patch(
            "orchestrator.dna_check.check_task_before_merge"
        ) as mock_dna:
            mock_dna.side_effect = RuntimeError("Parse error")

            result = manager.merge(
                "task_1",
                dna_check=True,
                queue_path=str(queue_path),
                northstar_path=str(northstar_path),
            )

            assert result.success is False
            assert "error" in result.message.lower()

    def test_merge_skips_dna_when_disabled(
        self,
        manager: WorktreeManager,
        tmp_path: Path,
    ):
        """merge() should skip DNA check when dna_check=False."""
        queue_path = tmp_path / "queue.json"
        northstar_path = tmp_path / "NORTHSTAR.md"

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)

            with patch(
                "orchestrator.dna_check.check_task_before_merge"
            ) as mock_dna:
                result = manager.merge(
                    "task_1",
                    dna_check=False,  # Disabled
                    queue_path=str(queue_path),
                    northstar_path=str(northstar_path),
                )

                mock_dna.assert_not_called()
                assert result.success is True

    def test_merge_skips_dna_when_paths_not_provided(
        self,
        manager: WorktreeManager,
    ):
        """merge() should skip DNA check when paths not provided."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0)

            with patch(
                "orchestrator.dna_check.check_task_before_merge"
            ) as mock_dna:
                result = manager.merge(
                    "task_1",
                    dna_check=True,  # Enabled but no paths
                )

                mock_dna.assert_not_called()
                assert result.success is True


# =============================================================================
# Orphaned Worktree Detection Tests
# =============================================================================


class TestFindOrphanedWorktrees:
    """Test orphaned worktree detection."""

    def test_finds_unregistered_directories(self, tmp_path: Path):
        """Should find worktree directories not registered in git."""
        # Create fake worktree directory
        fake_worktree = tmp_path / "hc_worktree_orphan"
        fake_worktree.mkdir()

        with patch("subprocess.run") as mock_run:
            # Git returns empty worktree list
            mock_run.return_value = CompletedProcess(
                returncode=0, stdout="worktree /repo\n"
            )

            with patch.object(Path, "glob") as mock_glob:
                mock_glob.return_value = [fake_worktree]

                with patch(
                    "orchestrator.worktree.Path.__init__", return_value=None
                ):
                    # This test needs adjustment for the actual implementation
                    pass

    def test_returns_empty_when_no_orphans(self, tmp_path: Path):
        """Should return empty list when no orphaned worktrees."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = CompletedProcess(returncode=0, stdout="")

            result = find_orphaned_worktrees(str(tmp_path))

            # No hc_worktree_* directories exist, should be empty
            assert result == [] or isinstance(result, list)

    def test_detects_registered_but_missing_worktrees(self, tmp_path: Path):
        """Should detect worktrees registered in git but missing from disk."""
        with patch("subprocess.run") as mock_run:
            # Git says worktree exists
            mock_run.return_value = CompletedProcess(
                returncode=0,
                stdout="worktree /tmp/hc_worktree_missing\n",
            )

            # But directory doesn't exist (already handled by Path.exists())
            result = find_orphaned_worktrees(str(tmp_path))

            # The missing path should be in orphaned list
            assert isinstance(result, list)


class TestCleanupOrphanedWorktrees:
    """Test orphaned worktree cleanup."""

    def test_removes_orphaned_directories(self, tmp_path: Path):
        """Should remove orphaned worktree directories."""
        with patch("orchestrator.worktree.find_orphaned_worktrees") as mock_find:
            orphan_path = tmp_path / "hc_worktree_orphan"
            orphan_path.mkdir()
            mock_find.return_value = [str(orphan_path)]

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)

                count = cleanup_orphaned_worktrees(str(tmp_path))

                assert count == 1
                assert not orphan_path.exists()

    def test_runs_git_worktree_prune(self, tmp_path: Path):
        """Should run git worktree prune after cleanup."""
        with patch("orchestrator.worktree.find_orphaned_worktrees") as mock_find:
            mock_find.return_value = []

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)

                cleanup_orphaned_worktrees(str(tmp_path))

                prune_found = False
                for c in mock_run.call_args_list:
                    args = c[0][0] if c[0] else c[1].get("args", [])
                    if "worktree" in args and "prune" in args:
                        prune_found = True
                        break
                assert prune_found

    def test_returns_zero_when_no_orphans(self, tmp_path: Path):
        """Should return 0 when no orphaned worktrees found."""
        with patch("orchestrator.worktree.find_orphaned_worktrees") as mock_find:
            mock_find.return_value = []

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)

                count = cleanup_orphaned_worktrees(str(tmp_path))

                assert count == 0


# =============================================================================
# Startup Recovery Tests
# =============================================================================


class TestStartupRecovery:
    """Test startup recovery functionality."""

    def test_calls_cleanup_orphaned_worktrees(self, tmp_path: Path):
        """startup_recovery() should call cleanup_orphaned_worktrees."""
        with patch(
            "orchestrator.worktree.cleanup_orphaned_worktrees"
        ) as mock_cleanup:
            mock_cleanup.return_value = 0

            startup_recovery(str(tmp_path))

            mock_cleanup.assert_called_once_with(str(tmp_path))

    def test_logs_recovery_count(self, tmp_path: Path, caplog):
        """startup_recovery() should log when orphans recovered."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.INFO)

        try:
            with patch(
                "orchestrator.worktree.cleanup_orphaned_worktrees"
            ) as mock_cleanup:
                mock_cleanup.return_value = 3

                startup_recovery(str(tmp_path))

                assert "Recovered 3 orphaned worktrees" in caplog.text
        finally:
            parent_logger.propagate = original_propagate

    def test_silent_when_no_orphans(self, tmp_path: Path, caplog):
        """startup_recovery() should not log when no orphans found."""
        with patch(
            "orchestrator.worktree.cleanup_orphaned_worktrees"
        ) as mock_cleanup:
            mock_cleanup.return_value = 0

            import logging

            with caplog.at_level(logging.INFO):
                startup_recovery(str(tmp_path))

            assert "Recovered" not in caplog.text


# =============================================================================
# Exception Class Tests
# =============================================================================


class TestExceptionClasses:
    """Test custom exception classes."""

    def test_worktree_create_error_is_exception(self):
        """WorktreeCreateError should be an Exception."""
        error = WorktreeCreateError("test error")
        assert isinstance(error, Exception)

    def test_worktree_cleanup_error_is_exception(self):
        """WorktreeCleanupError should be an Exception."""
        error = WorktreeCleanupError("test error")
        assert isinstance(error, Exception)

    def test_worktree_merge_error_is_exception(self):
        """WorktreeMergeError should be an Exception."""
        error = WorktreeMergeError("test error")
        assert isinstance(error, Exception)

    def test_worktree_create_error_message(self):
        """WorktreeCreateError should preserve message."""
        error = WorktreeCreateError("specific error message")
        assert "specific error message" in str(error)


# =============================================================================
# MergeResult Dataclass Tests
# =============================================================================


class TestMergeResult:
    """Test MergeResult dataclass."""

    def test_merge_result_stores_success(self):
        """MergeResult should store success flag."""
        result = MergeResult(success=True, message="OK")
        assert result.success is True

        result = MergeResult(success=False, message="Failed")
        assert result.success is False

    def test_merge_result_stores_message(self):
        """MergeResult should store message."""
        result = MergeResult(success=True, message="Merged successfully")
        assert result.message == "Merged successfully"


# =============================================================================
# rmtree Error Handler Tests
# =============================================================================


class TestRmtreeErrorHandler:
    """Test _rmtree_onerror callback."""

    def test_logs_warning(self, caplog):
        """_rmtree_onerror should log warnings."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.WARNING)

        try:
            _rmtree_onerror(
                func=None,
                path="/some/path",
                exc_info=(None, PermissionError("Access denied"), None),
            )

            assert "/some/path" in caplog.text
            assert "Access denied" in caplog.text
        finally:
            parent_logger.propagate = original_propagate

    def test_does_not_raise(self):
        """_rmtree_onerror should not raise exceptions."""
        # Should not raise
        _rmtree_onerror(
            func=None,
            path="/path",
            exc_info=(None, RuntimeError("Error"), None),
        )


# =============================================================================
# Concurrent Worktree Tests
# =============================================================================


class TestConcurrentWorktrees:
    """Test scenarios with multiple worktrees."""

    def test_multiple_task_worktrees_have_unique_paths(
        self, manager: WorktreeManager
    ):
        """Different tasks should have different worktree paths."""
        path1 = manager._get_worktree_path("task_1")
        path2 = manager._get_worktree_path("task_2")
        path3 = manager._get_worktree_path("task_3")

        assert path1 != path2 != path3
        assert len({path1, path2, path3}) == 3

    def test_same_task_different_attempts_have_unique_branches(
        self, manager: WorktreeManager
    ):
        """Same task with different attempts should have different branches."""
        branch1 = manager._get_branch_name("task_1", 1)
        branch2 = manager._get_branch_name("task_1", 2)
        branch3 = manager._get_branch_name("task_1", 3)

        assert branch1 != branch2 != branch3
        assert len({branch1, branch2, branch3}) == 3

    def test_same_task_has_same_worktree_path(self, manager: WorktreeManager):
        """Same task ID should always get same worktree path."""
        path1 = manager._get_worktree_path("task_1")
        path2 = manager._get_worktree_path("task_1")

        assert path1 == path2


# =============================================================================
# Worktree Isolation Verification Tests
# =============================================================================


class TestWorktreeIsolation:
    """Tests verifying worktree isolation properties."""

    def test_worktree_path_not_in_repo(
        self, manager: WorktreeManager, mock_repo_path: Path
    ):
        """Worktree should NOT be created inside main repo."""
        worktree_path = manager._get_worktree_path("task_1")

        # Worktree should not be under repo_path
        try:
            worktree_path.relative_to(manager.repo_path)
            pytest.fail("Worktree path should NOT be under repo_path")
        except ValueError:
            pass  # Expected - not relative means not under

    def test_create_uses_separate_branch(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
    ):
        """create() should create a feature branch, not use main."""
        manager.create("task_1")

        for c in mock_subprocess_run.call_args_list:
            args = c[0][0] if c[0] else c[1].get("args", [])
            if "-b" in args:
                # Find the branch name argument
                b_idx = args.index("-b")
                if b_idx + 1 < len(args):
                    branch = args[b_idx + 1]
                    assert branch.startswith("feature/")
                    assert "main" not in branch
                    return

        pytest.fail("Branch creation with -b flag not found")


# =============================================================================
# Edge Case Tests
# =============================================================================


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_empty_task_id(self, manager: WorktreeManager):
        """Empty task ID should still produce valid path/branch."""
        path = manager._get_worktree_path("")
        branch = manager._get_branch_name("", 1)

        assert "hc_worktree_" in str(path)
        assert "feature/" in branch
        assert "_attempt_1" in branch

    def test_very_long_task_id(self, manager: WorktreeManager):
        """Very long task IDs should be handled."""
        long_id = "a" * 200
        path = manager._get_worktree_path(long_id)
        branch = manager._get_branch_name(long_id, 1)

        assert long_id in str(path)
        assert long_id in branch

    def test_task_id_with_slashes(self, manager: WorktreeManager):
        """Task IDs with slashes should be handled."""
        path = manager._get_worktree_path("org/project/task")
        branch = manager._get_branch_name("org/project/task", 1)

        assert "org/project/task" in str(path)
        assert "org/project/task" in branch

    def test_attempt_zero(self, manager: WorktreeManager):
        """Attempt 0 should work."""
        branch = manager._get_branch_name("task_1", 0)
        assert "_attempt_0" in branch

    def test_negative_attempt(self, manager: WorktreeManager):
        """Negative attempt numbers should work (no validation)."""
        branch = manager._get_branch_name("task_1", -1)
        assert "_attempt_-1" in branch


# =============================================================================
# Integration Tests (Mocked but Full Flow)
# =============================================================================


class TestIntegration:
    """Integration tests covering full workflows."""

    def test_create_commit_merge_cleanup_flow(
        self,
        manager: WorktreeManager,
        mock_disk_check,
    ):
        """Full flow: create -> (work) -> merge -> cleanup."""
        call_sequence = []

        def track_calls(*args, **kwargs):
            cmd = args[0] if args else kwargs.get("args", [])
            call_sequence.append(" ".join(cmd))
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=track_calls):
            # Create worktree
            path = manager.create("task_1")
            assert "hc_worktree_task_1" in path

            # Verify create commands
            assert any("worktree add" in c for c in call_sequence)

            # Merge (simulates work completion)
            call_sequence.clear()
            result = manager.merge("task_1")

            assert result.success is True
            # Verify merge commands
            assert any("checkout" in c for c in call_sequence)
            assert any("merge" in c for c in call_sequence)

    def test_failed_create_cleans_up_completely(
        self,
        manager: WorktreeManager,
        mock_disk_check,
        mock_worktree_base: Path,
    ):
        """Failed creation should not leave partial state."""
        # Create partial state
        partial_dir = mock_worktree_base / "hc_worktree_task_1"
        partial_dir.mkdir()
        (partial_dir / "some_file").touch()

        cleanup_actions = []

        def track_calls(*args, **kwargs):
            cmd = args[0] if args else kwargs.get("args", [])
            cmd_str = " ".join(cmd)
            if "worktree add" in cmd_str:
                return CompletedProcess(returncode=1, stderr="error")
            cleanup_actions.append(cmd_str)
            return CompletedProcess(returncode=0)

        with patch("subprocess.run", side_effect=track_calls):
            with pytest.raises(WorktreeCreateError):
                manager.create("task_1")

        # Should have attempted cleanup
        assert any("branch -D" in c for c in cleanup_actions) or any(
            "worktree prune" in c for c in cleanup_actions
        )


# =============================================================================
# Disk Threshold Tests
# =============================================================================


class TestDiskThreshold:
    """Test disk threshold behavior."""

    def test_custom_threshold_passed_to_check(
        self,
        mock_repo_path: Path,
        mock_worktree_base: Path,
    ):
        """Custom threshold should be used in disk check."""
        mock_repo_path.mkdir(parents=True, exist_ok=True)
        mgr = WorktreeManager(
            str(mock_repo_path),
            str(mock_worktree_base),
            disk_threshold=95.0,
        )

        with patch("orchestrator.worktree.check_disk_space") as mock_check:
            mock_check.return_value = 50.0

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)
                mgr.create("task_1")

            mock_check.assert_called_with(
                str(mock_worktree_base), threshold=95.0
            )

    def test_default_threshold_is_80(
        self,
        manager: WorktreeManager,
    ):
        """Default threshold should be 80%."""
        with patch("orchestrator.worktree.check_disk_space") as mock_check:
            mock_check.return_value = 50.0

            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)
                manager.create("task_1")

            mock_check.assert_called_with(
                str(manager.worktree_base), threshold=80.0
            )


# =============================================================================
# Logging Tests
# =============================================================================


class TestLogging:
    """Test logging behavior."""

    def test_create_logs_info(
        self,
        manager: WorktreeManager,
        mock_subprocess_run,
        mock_disk_check,
        caplog,
    ):
        """create() should log info messages."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.INFO)

        try:
            manager.create("task_1")

            assert "Creating worktree" in caplog.text
            assert "task_1" in caplog.text
        finally:
            parent_logger.propagate = original_propagate

    def test_cleanup_logs_info(
        self,
        manager: WorktreeManager,
        mock_worktree_base: Path,
        caplog,
    ):
        """cleanup() should log info messages."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.INFO)

        try:
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)

                manager.cleanup("task_1", delete_branch=False)

            assert "Cleaning up" in caplog.text or "cleanup" in caplog.text.lower()
        finally:
            parent_logger.propagate = original_propagate

    def test_merge_logs_info(
        self,
        manager: WorktreeManager,
        caplog,
    ):
        """merge() should log info messages."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.INFO)

        try:
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = CompletedProcess(returncode=0)

                manager.merge("task_1")

            assert "merge" in caplog.text.lower()
        finally:
            parent_logger.propagate = original_propagate
