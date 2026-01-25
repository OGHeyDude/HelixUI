"""Git Worktree Manager for isolated task execution.

This module provides the WorktreeManager class which handles creating,
managing, and cleaning up git worktrees for isolated task execution.

The worktree isolation is CRITICAL for safety - it ensures worker agents
cannot damage the main repository during execution.

Worktree naming convention:
- Branch: feature/{task_id}_attempt_{n}
- Path: /tmp/hc_worktree_{task_id}
"""

import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from orchestrator.disk_check import check_disk_space, DiskSpaceError

logger = logging.getLogger(__name__)


def _rmtree_onerror(func, path, exc_info):
    """Logging callback for shutil.rmtree errors.

    Logs the error but allows rmtree to continue (equivalent to ignore_errors=True
    but with observability).

    Args:
        func: The function that raised the exception (e.g., os.remove).
        path: The path that caused the error.
        exc_info: Exception info tuple (type, value, traceback).
    """
    logger.warning(f"rmtree error on {path}: {exc_info[1]}")


class WorktreeCreateError(Exception):
    """Raised when worktree creation fails."""

    pass


class WorktreeCleanupError(Exception):
    """Raised when worktree cleanup fails."""

    pass


class WorktreeMergeError(Exception):
    """Raised when worktree merge fails."""

    pass


@dataclass
class MergeResult:
    """Result of a merge operation.

    Attributes:
        success: Whether the merge succeeded.
        message: Descriptive message about the merge result.
    """

    success: bool
    message: str


class WorktreeManager:
    """Manages git worktrees for isolated task execution.

    Creates worktrees in /tmp for task isolation, handles cleanup,
    and provides merge capabilities with fast-forward-only strategy.

    Attributes:
        repo_path: Path to the main git repository.
        worktree_base: Base path for worktree directories (default: /tmp).
    """

    def __init__(
        self,
        repo_path: str,
        worktree_base: str = "/tmp",
        disk_threshold: float = 80.0,
    ) -> None:
        """Initialize WorktreeManager.

        Args:
            repo_path: Path to the main git repository.
            worktree_base: Base path for worktree directories.
            disk_threshold: Maximum disk usage percentage before failing.
        """
        self.repo_path = Path(repo_path).resolve()
        self.worktree_base = Path(worktree_base)
        self.disk_threshold = disk_threshold

    def _get_worktree_path(self, task_id: str) -> Path:
        """Get the worktree path for a task."""
        return self.worktree_base / f"hc_worktree_{task_id}"

    def _get_branch_name(self, task_id: str, attempt: int) -> str:
        """Get the branch name for a task attempt."""
        return f"feature/{task_id}_attempt_{attempt}"

    def create(self, task_id: str, attempt: int = 1, symlink_node_modules: bool = True) -> str:
        """Create a new worktree for a task.

        Args:
            task_id: Unique identifier for the task.
            attempt: Attempt number (default: 1).
            symlink_node_modules: Whether to symlink node_modules from root (default: True).

        Returns:
            Path to the created worktree as a string.

        Raises:
            DiskSpaceError: If disk usage exceeds threshold.
            WorktreeCreateError: If git worktree creation fails.
        """
        # Pre-flight disk check
        worktree_path = self._get_worktree_path(task_id)
        check_disk_space(str(self.worktree_base), threshold=self.disk_threshold)

        branch_name = self._get_branch_name(task_id, attempt)

        logger.info(
            f"Creating worktree for task '{task_id}' at {worktree_path} "
            f"with branch '{branch_name}'"
        )

        try:
            # Create the worktree with a new branch
            result = subprocess.run(
                [
                    "git",
                    "worktree",
                    "add",
                    "-b",
                    branch_name,
                    str(worktree_path),
                ],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )

            if result.returncode != 0:
                raise WorktreeCreateError(
                    f"Failed to create worktree: {result.stderr}"
                )

            logger.info(f"Worktree created successfully at {worktree_path}")
            
            if symlink_node_modules:
                ensure_node_modules(str(worktree_path), str(self.repo_path))
                
            return str(worktree_path)

        except WorktreeCreateError:
            # Cleanup any partial state
            self._cleanup_partial_worktree(worktree_path, branch_name)
            raise
        except Exception as e:
            self._cleanup_partial_worktree(worktree_path, branch_name)
            raise WorktreeCreateError(f"Unexpected error creating worktree: {e}")

    def _cleanup_partial_worktree(
        self,
        worktree_path: Path,
        branch_name: str,
    ) -> None:
        """Clean up any partial state from a failed worktree creation."""
        # Remove directory if it exists
        if worktree_path.exists():
            shutil.rmtree(worktree_path, onerror=_rmtree_onerror)

        # Try to delete the branch if it was created
        subprocess.run(
            ["git", "branch", "-D", branch_name],
            cwd=self.repo_path,
            capture_output=True,
        )

        # Prune worktree metadata
        subprocess.run(
            ["git", "worktree", "prune"],
            cwd=self.repo_path,
            capture_output=True,
        )

    def cleanup(
        self,
        task_id: str,
        delete_branch: bool = True,
        attempt: Optional[int] = None,
    ) -> None:
        """Remove a worktree and optionally its branch.

        Args:
            task_id: Task identifier for the worktree to clean.
            delete_branch: Whether to delete the feature branch (default: True).
            attempt: Specific attempt to clean (if None, cleans all attempts).

        Note:
            This method is idempotent - calling it on an already-cleaned
            worktree will not raise an error.
        """
        worktree_path = self._get_worktree_path(task_id)

        logger.info(f"Cleaning up worktree for task '{task_id}'")

        # Remove worktree directory via git
        if worktree_path.exists():
            result = subprocess.run(
                ["git", "worktree", "remove", str(worktree_path), "--force"],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                # Try manual removal as fallback
                shutil.rmtree(worktree_path, onerror=_rmtree_onerror)
                subprocess.run(
                    ["git", "worktree", "prune"],
                    cwd=self.repo_path,
                    capture_output=True,
                )

        # Delete branches if requested
        if delete_branch:
            # Find and delete all matching attempt branches
            result = subprocess.run(
                ["git", "branch", "--list", f"feature/{task_id}_attempt_*"],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )
            for branch in result.stdout.strip().split("\n"):
                branch = branch.strip()
                if branch:
                    subprocess.run(
                        ["git", "branch", "-D", branch],
                        cwd=self.repo_path,
                        capture_output=True,
                    )
                    logger.info(f"Deleted branch '{branch}'")

        logger.info(f"Cleanup completed for task '{task_id}'")

    def _clean_pycache_dirs(self) -> int:
        """Clean all __pycache__ directories from the repo to prevent merge conflicts.

        Returns:
            Number of directories cleaned.
        """
        count = 0
        for pycache_dir in self.repo_path.rglob("__pycache__"):
            if pycache_dir.is_dir():
                try:
                    shutil.rmtree(pycache_dir, onerror=_rmtree_onerror)
                    count += 1
                except Exception as e:
                    logger.warning(f"Failed to clean {pycache_dir}: {e}")
        if count > 0:
            logger.info(f"Cleaned {count} __pycache__ directories before merge")
        return count

    def _is_ff_possible(self, target_branch: str, feature_branch: str) -> bool:
        """Check if fast-forward merge is possible.

        Returns True if target_branch is an ancestor of feature_branch,
        meaning ff-only merge will succeed.
        """
        result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", target_branch, feature_branch],
            cwd=self.repo_path,
            capture_output=True,
            text=True,
        )
        return result.returncode == 0

    def _rebase_branch(
        self,
        feature_branch: str,
        target_branch: str,
        worktree_path: Optional[Path] = None,
    ) -> tuple[bool, str, list[str]]:
        """Rebase feature branch onto target branch.

        Args:
            feature_branch: Branch to rebase.
            target_branch: Branch to rebase onto.
            worktree_path: Path to worktree if branch is checked out there.

        Returns:
            Tuple of (success, message, conflicting_files).
        """
        # Determine where to run the rebase
        # If worktree exists and has the branch checked out, rebase from there
        # (avoids "branch already in use" error from git)
        if worktree_path and worktree_path.exists():
            rebase_cwd = worktree_path
            logger.info(f"Running rebase from worktree at {worktree_path}")
        else:
            rebase_cwd = self.repo_path
            # Checkout the feature branch first (only needed when not using worktree)
            checkout_result = subprocess.run(
                ["git", "checkout", feature_branch],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )
            if checkout_result.returncode != 0:
                return False, f"Failed to checkout '{feature_branch}': {checkout_result.stderr}", []

        # For worktrees: rebase onto local target branch (worktrees share the repo)
        # For main repo: try origin first, fall back to local
        rebase_target = target_branch  # Use local branch (works for worktrees)

        if not worktree_path:
            # Only fetch from origin when not using worktree
            fetch_result = subprocess.run(
                ["git", "fetch", "origin", target_branch],
                cwd=rebase_cwd,
                capture_output=True,
                text=True,
            )
            # If fetch succeeded and origin/target exists, prefer it
            if fetch_result.returncode == 0:
                check_origin = subprocess.run(
                    ["git", "rev-parse", f"origin/{target_branch}"],
                    cwd=rebase_cwd,
                    capture_output=True,
                    text=True,
                )
                if check_origin.returncode == 0:
                    rebase_target = f"origin/{target_branch}"

        # Attempt rebase
        logger.info(f"Rebasing onto {rebase_target}")
        rebase_result = subprocess.run(
            ["git", "rebase", rebase_target],
            cwd=rebase_cwd,
            capture_output=True,
            text=True,
        )

        if rebase_result.returncode == 0:
            return True, "Rebase successful", []

        # Rebase failed - get conflicting files
        conflicting_files = []
        status_result = subprocess.run(
            ["git", "diff", "--name-only", "--diff-filter=U"],
            cwd=rebase_cwd,
            capture_output=True,
            text=True,
        )
        if status_result.stdout.strip():
            conflicting_files = status_result.stdout.strip().split("\n")

        # Abort the rebase to restore clean state
        abort_result = subprocess.run(
            ["git", "rebase", "--abort"],
            cwd=rebase_cwd,
            capture_output=True,
            text=True,
        )
        if abort_result.returncode != 0:
            logger.warning(f"Failed to abort rebase: {abort_result.stderr}")

        return False, f"Rebase conflicts: {rebase_result.stderr}", conflicting_files

    def merge(
        self,
        task_id: str,
        target_branch: str = "main",
        attempt: int = 1,
        queue_path: Optional[str] = None,
        northstar_path: Optional[str] = None,
        dna_check: bool = False,
    ) -> MergeResult:
        """Merge worktree changes into target branch using fast-forward only.

        Args:
            task_id: Task identifier for the worktree to merge.
            target_branch: Branch to merge into (default: 'main').
            attempt: Attempt number to merge.
            queue_path: Path to queue.json for DNA check (optional).
            northstar_path: Path to NORTHSTAR.md for DNA check (optional).
            dna_check: Whether to run DNA lineage check before merge (default: False).

        Returns:
            MergeResult with success status and message.

        Note:
            Uses --ff-only strategy. If fast-forward is not possible,
            attempts to rebase the feature branch onto target first.
            If rebase fails due to conflicts, the merge fails and the user
            must resolve conflicts manually.

            When dna_check=True, validates that the task traces to a NorthStar
            goal before allowing the merge. This prevents "orphan features"
            that don't align with project strategy.
        """
        worktree_path = self._get_worktree_path(task_id)

        # Detect actual branch from worktree (more reliable than attempt param)
        # This handles cases where cleanup deleted earlier attempt branches
        if worktree_path.exists():
            branch_detect_result = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=worktree_path,
                capture_output=True,
                text=True,
            )
            if branch_detect_result.returncode == 0:
                branch_name = branch_detect_result.stdout.strip()
            else:
                # Fallback to constructed name
                branch_name = self._get_branch_name(task_id, attempt)
        else:
            branch_name = self._get_branch_name(task_id, attempt)

        logger.info(
            f"Attempting to merge branch '{branch_name}' into '{target_branch}'"
        )

        # Clean __pycache__ directories to prevent merge conflicts
        self._clean_pycache_dirs()

        # First, commit any changes in the worktree
        # (TDD writes files but doesn't commit them)
        if worktree_path.exists():
            # Check for changes
            status_result = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=worktree_path,
                capture_output=True,
                text=True,
            )
            if status_result.stdout.strip():
                # Stage all changes
                add_result = subprocess.run(
                    ["git", "add", "-A"],
                    cwd=worktree_path,
                    capture_output=True,
                    text=True,
                )
                if add_result.returncode != 0:
                    logger.warning(f"Failed to stage changes: {add_result.stderr}")

                # Commit changes
                commit_result = subprocess.run(
                    ["git", "commit", "-m", f"feat({task_id}): implement task via TDD cycle"],
                    cwd=worktree_path,
                    capture_output=True,
                    text=True,
                )
                if commit_result.returncode != 0:
                    logger.warning(f"Failed to commit changes: {commit_result.stderr}")
                else:
                    logger.info(f"Committed TDD changes in worktree for task '{task_id}'")

        # DNA Drift Check (if enabled)
        if dna_check and queue_path and northstar_path:
            from orchestrator.dna_check import check_task_before_merge, TaskNotFoundError

            logger.info(f"Running DNA drift check for task '{task_id}'")
            try:
                gate_result = check_task_before_merge(task_id, queue_path, northstar_path)
                if not gate_result.approved:
                    logger.warning(f"DNA drift detected: {gate_result.reason}")
                    return MergeResult(
                        success=False,
                        message=f"DNA drift detected - merge blocked: {gate_result.reason}",
                    )
                logger.info(f"DNA check passed: {gate_result.reason}")
            except TaskNotFoundError as e:
                logger.warning(f"Task not found for DNA check: {e}")
                return MergeResult(
                    success=False,
                    message=f"DNA check failed - task not found: {e}",
                )
            except Exception as e:
                logger.error(f"DNA check error: {e}")
                return MergeResult(
                    success=False,
                    message=f"DNA check error: {e}",
                )

        # Fetch latest target branch state to ensure we're up to date
        subprocess.run(
            ["git", "fetch", "origin", target_branch],
            cwd=self.repo_path,
            capture_output=True,
            text=True,
        )

        # First, checkout the target branch
        checkout_result = subprocess.run(
            ["git", "checkout", target_branch],
            cwd=self.repo_path,
            capture_output=True,
            text=True,
        )

        if checkout_result.returncode != 0:
            return MergeResult(
                success=False,
                message=f"Failed to checkout '{target_branch}': {checkout_result.stderr}",
            )

        # Check if fast-forward merge is possible
        logger.info("Attempting fast-forward merge...")
        ff_possible = self._is_ff_possible(target_branch, branch_name)

        if not ff_possible:
            # Fast-forward not possible - main has moved forward
            # Attempt to rebase feature branch onto target
            logger.info(
                f"Fast-forward not possible ('{target_branch}' has moved forward). "
                f"Attempting rebase of '{branch_name}' onto '{target_branch}'..."
            )

            rebase_success, rebase_msg, conflicting_files = self._rebase_branch(
                branch_name, target_branch, worktree_path=worktree_path
            )

            if not rebase_success:
                conflict_info = ""
                if conflicting_files:
                    conflict_info = f" Conflicting files: {', '.join(conflicting_files)}"
                return MergeResult(
                    success=False,
                    message=f"Rebase failed - cannot auto-resolve conflicts. "
                    f"{rebase_msg}{conflict_info} "
                    f"Please resolve conflicts manually in worktree at {worktree_path}",
                )

            logger.info("Rebase successful, retrying merge...")

            # After successful rebase, checkout target again for merge
            checkout_result = subprocess.run(
                ["git", "checkout", target_branch],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )
            if checkout_result.returncode != 0:
                return MergeResult(
                    success=False,
                    message=f"Failed to checkout '{target_branch}' after rebase: {checkout_result.stderr}",
                )

        # Attempt fast-forward merge (should succeed now after rebase if needed)
        merge_result = subprocess.run(
            ["git", "merge", "--ff-only", branch_name],
            cwd=self.repo_path,
            capture_output=True,
            text=True,
        )

        if merge_result.returncode != 0:
            # Merge still failed - this shouldn't happen after successful rebase
            return MergeResult(
                success=False,
                message=f"Fast-forward merge failed after rebase. "
                f"This is unexpected - please investigate. "
                f"Error: {merge_result.stderr}",
            )

        # Merge successful - cleanup worktree
        logger.info("Merge successful, cleaning up worktree")
        self.cleanup(task_id, delete_branch=True)

        return MergeResult(
            success=True,
            message=f"Successfully merged '{branch_name}' into '{target_branch}'",
        )


def find_orphaned_worktrees(repo_path: str) -> list[str]:
    """Find worktrees that are orphaned (stale directories or missing git entries).

    Args:
        repo_path: Path to the main git repository.

    Returns:
        List of paths to orphaned worktree directories.
    """
    repo_path = Path(repo_path).resolve()
    orphaned = []

    # Get list of registered worktrees from git
    result = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=repo_path,
        capture_output=True,
        text=True,
    )

    registered_paths = set()
    for line in result.stdout.split("\n"):
        if line.startswith("worktree "):
            registered_paths.add(line.split(" ", 1)[1])

    # Find all hc_worktree_* directories in /tmp
    tmp_path = Path("/tmp")
    if tmp_path.exists():
        for path in tmp_path.glob("hc_worktree_*"):
            if path.is_dir():
                path_str = str(path.resolve())
                if path_str not in registered_paths:
                    orphaned.append(path_str)

    # Also find worktrees registered in git but missing from disk
    for reg_path in registered_paths:
        if "hc_worktree_" in reg_path and not Path(reg_path).exists():
            orphaned.append(reg_path)

    return orphaned


def cleanup_orphaned_worktrees(repo_path: str) -> int:
    """Clean up all orphaned worktrees.

    Args:
        repo_path: Path to the main git repository.

    Returns:
        Number of worktrees cleaned up.
    """
    repo_path = Path(repo_path).resolve()
    orphaned = find_orphaned_worktrees(str(repo_path))

    count = 0
    for path in orphaned:
        path_obj = Path(path)
        if path_obj.exists():
            logger.info(f"Removing orphaned worktree directory: {path}")
            shutil.rmtree(path_obj, onerror=_rmtree_onerror)
            count += 1

    # Prune git worktree metadata
    subprocess.run(
        ["git", "worktree", "prune"],
        cwd=repo_path,
        capture_output=True,
    )
    logger.info(f"Ran git worktree prune")

    return count


def startup_recovery(repo_path: str) -> None:
    """Perform startup recovery by cleaning orphaned worktrees.

    Called when the orchestrator starts to clean up any orphaned
    worktrees from previous crashed sessions.

    Args:
        repo_path: Path to the main git repository.
    """
    count = cleanup_orphaned_worktrees(repo_path)
    if count > 0:
        logger.info(f"Recovered {count} orphaned worktrees")

def ensure_node_modules(worktree_path: str, project_root: str) -> bool:
    """Ensure node_modules exists in worktree by symlinking from project root.

    Searches both the root and common frontend subdirectories for node_modules.

    Args:
        worktree_path: Path to the worktree.
        project_root: Path to the project root.

    Returns:
        True if node_modules is present (or symlinked), False otherwise.
    """
    wt_path = Path(worktree_path)
    root_path = Path(project_root)

    # Common frontend subdirectories that might contain node_modules
    search_paths = [
        root_path,
        root_path / "ui",
        root_path / "frontend",
        root_path / "client",
        root_path / "web",
        root_path / "app",
    ]

    # Find where node_modules exists in the source project
    for src_dir in search_paths:
        src_node_modules = src_dir / "node_modules"
        if src_node_modules.exists() and src_node_modules.is_dir():
            # Determine corresponding target in worktree
            rel_path = src_dir.relative_to(root_path) if src_dir != root_path else Path(".")
            wt_target_dir = wt_path / rel_path
            wt_node_modules = wt_target_dir / "node_modules"

            # Skip if already exists
            if wt_node_modules.exists() or wt_node_modules.is_symlink():
                logger.debug(f"node_modules already exists at {wt_node_modules}")
                continue

            # Ensure target directory exists
            wt_target_dir.mkdir(parents=True, exist_ok=True)

            try:
                wt_node_modules.symlink_to(src_node_modules, target_is_directory=True)
                logger.info(f"Symlinked node_modules from {src_dir} to {wt_target_dir}")
            except Exception as e:
                logger.warning(f"Failed to symlink node_modules from {src_dir}: {e}")

    # Return True if any node_modules exists in the worktree (root or subdirs)
    for src_dir in search_paths:
        rel_path = src_dir.relative_to(root_path) if src_dir != root_path else Path(".")
        wt_node_modules = wt_path / rel_path / "node_modules"
        if wt_node_modules.exists() or wt_node_modules.is_symlink():
            return True

    logger.warning(f"No node_modules found in source project at {root_path}")
    return False