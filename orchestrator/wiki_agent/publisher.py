"""Wiki update publisher for branch staging per ADR-016 Doc-PR workflow.

Stages wiki updates to a Doc-PR branch for HD review:
- Creates branch: docs/wiki-sync-{timestamp}
- Applies diffs to wiki pages
- Commits changes with traceability
- Does NOT auto-merge to main

Per ADR-009 & ADR-016: Changes are staged, not auto-merged.
Human review required for architecture/concept archetypes.
"""

import json
import logging
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from orchestrator.wiki_agent.generator import WikiUpdate

logger = logging.getLogger(__name__)


@dataclass
class PublishResult:
    """Result of wiki update publishing.

    Attributes:
        success: Whether publishing succeeded.
        branch_name: Name of the created branch.
        commit_hash: Git commit hash.
        pages_updated: List of pages that were updated.
        error: Error message if failed.
    """

    success: bool
    branch_name: str = ""
    commit_hash: str = ""
    pages_updated: list[str] = None
    error: Optional[str] = None

    def __post_init__(self):
        if self.pages_updated is None:
            self.pages_updated = []


class WikiPublisher:
    """Stages wiki updates to a Doc-PR branch.

    Per ADR-016: Creates a docs/wiki-sync-{timestamp} branch with
    proposed wiki changes for HD review.

    Example:
        publisher = WikiPublisher()
        result = publisher.publish(
            task_id="BF-002",
            updates=[WikiUpdate(...)],
        )
        if result.success:
            print(f"Changes staged on: {result.branch_name}")
    """

    # Branch naming pattern per ADR-016
    BRANCH_PREFIX = "docs/wiki-sync-"

    def __init__(self, project_root: Optional[Path] = None):
        """Initialize the publisher.

        Args:
            project_root: Path to project root. Defaults to current directory.
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()

    def publish(
        self,
        task_id: str,
        updates: list[WikiUpdate],
        dry_run: bool = False,
    ) -> PublishResult:
        """Publish wiki updates to a Doc-PR branch.

        Args:
            task_id: Task identifier for commit message.
            updates: List of WikiUpdate objects to apply.
            dry_run: If True, don't create branch, just validate.

        Returns:
            PublishResult with branch name and status.
        """
        if not updates:
            return PublishResult(success=True, error="No updates to publish")

        # Generate branch name with timestamp
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        branch_name = f"{self.BRANCH_PREFIX}{timestamp}"

        if dry_run:
            logger.info(f"[DRY RUN] Would create branch: {branch_name}")
            return PublishResult(
                success=True,
                branch_name=branch_name,
                pages_updated=[u.page_path for u in updates],
            )

        try:
            # Create branch from main
            self._create_branch(branch_name)

            # Apply updates
            pages_updated = []
            for update in updates:
                if self._apply_update(update):
                    pages_updated.append(update.page_path)

            if not pages_updated:
                # No updates applied, cleanup branch
                self._delete_branch(branch_name)
                return PublishResult(
                    success=False,
                    error="No updates could be applied",
                )

            # Commit changes
            commit_hash = self._commit_changes(task_id, updates)

            # Switch back to original branch
            self._switch_to_main()

            return PublishResult(
                success=True,
                branch_name=branch_name,
                commit_hash=commit_hash,
                pages_updated=pages_updated,
            )

        except Exception as e:
            logger.error(f"Failed to publish wiki updates: {e}")
            # Try to cleanup
            try:
                self._switch_to_main()
                self._delete_branch(branch_name)
            except Exception:
                pass
            return PublishResult(success=False, error=str(e))

    def merge_approved(self, branch_name: str) -> bool:
        """Merge an approved Doc-PR branch to main.

        Args:
            branch_name: Name of the branch to merge.

        Returns:
            True if merge succeeded, False otherwise.
        """
        try:
            # Fast-forward merge only
            self._run_git(["merge", "--ff-only", branch_name])

            # Delete the branch after merge
            self._delete_branch(branch_name)

            logger.info(f"Merged and deleted branch: {branch_name}")
            return True

        except Exception as e:
            logger.error(f"Failed to merge {branch_name}: {e}")
            return False

    def reject_update(self, branch_name: str, reason: str) -> bool:
        """Reject a wiki update by deleting the branch.

        Args:
            branch_name: Name of the branch to reject.
            reason: Reason for rejection (for logging).

        Returns:
            True if deletion succeeded, False otherwise.
        """
        try:
            self._delete_branch(branch_name)
            logger.info(f"Rejected wiki update: {branch_name} - {reason}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete branch {branch_name}: {e}")
            return False

    def list_pending_branches(self) -> list[dict]:
        """List all pending wiki-sync branches.

        Returns:
            List of dicts with branch info (name, created_at, task_info).
        """
        try:
            result = self._run_git(
                ["branch", "--list", f"{self.BRANCH_PREFIX}*", "--format=%(refname:short)"]
            )
            branches = result.strip().split("\n") if result.strip() else []

            pending = []
            for branch in branches:
                if not branch:
                    continue

                # Extract timestamp from branch name
                # docs/wiki-sync-20260118-143000
                parts = branch.replace(self.BRANCH_PREFIX, "").split("-")
                if len(parts) >= 2:
                    try:
                        date_str = f"{parts[0]}-{parts[1]}" if len(parts) > 1 else parts[0]
                        created_at = datetime.strptime(parts[0], "%Y%m%d")
                    except ValueError:
                        created_at = None
                else:
                    created_at = None

                # Get commit message for task info
                try:
                    log_result = self._run_git(
                        ["log", "-1", "--format=%s", branch]
                    )
                    task_info = log_result.strip()
                except Exception:
                    task_info = "Unknown"

                pending.append({
                    "branch": branch,
                    "created_at": created_at.isoformat() if created_at else None,
                    "task_info": task_info,
                })

            return pending

        except Exception as e:
            logger.error(f"Failed to list pending branches: {e}")
            return []

    def get_branch_diff(self, branch_name: str) -> str:
        """Get the diff for a wiki-sync branch.

        Args:
            branch_name: Name of the branch.

        Returns:
            Git diff output as string.
        """
        try:
            return self._run_git(["diff", "main..." + branch_name])
        except Exception as e:
            logger.error(f"Failed to get diff for {branch_name}: {e}")
            return ""

    def _create_branch(self, branch_name: str) -> None:
        """Create a new branch from main."""
        # First ensure we're on main and up to date
        self._run_git(["checkout", "main"])
        self._run_git(["checkout", "-b", branch_name])
        logger.info(f"Created branch: {branch_name}")

    def _delete_branch(self, branch_name: str) -> None:
        """Delete a branch."""
        self._run_git(["branch", "-D", branch_name])
        logger.info(f"Deleted branch: {branch_name}")

    def _switch_to_main(self) -> None:
        """Switch back to main branch."""
        self._run_git(["checkout", "main"])

    def _apply_update(self, update: WikiUpdate) -> bool:
        """Apply a single wiki update to the file.

        Args:
            update: WikiUpdate to apply.

        Returns:
            True if update was applied, False otherwise.
        """
        file_path = self.project_root / update.page_path

        if not file_path.exists():
            logger.warning(f"Wiki page not found: {update.page_path}")
            return False

        try:
            content = file_path.read_text(encoding="utf-8")

            # Check if old_text exists in the file
            if update.old_text not in content:
                logger.warning(
                    f"Old text not found in {update.page_path}, "
                    f"cannot apply update"
                )
                return False

            # Apply the replacement
            new_content = content.replace(update.old_text, update.new_text, 1)

            # Write back
            file_path.write_text(new_content, encoding="utf-8")
            logger.info(f"Applied update to: {update.page_path}")
            return True

        except Exception as e:
            logger.error(f"Failed to apply update to {update.page_path}: {e}")
            return False

    def _commit_changes(self, task_id: str, updates: list[WikiUpdate]) -> str:
        """Commit the wiki changes.

        Args:
            task_id: Task identifier for commit message.
            updates: List of updates (for commit message).

        Returns:
            Commit hash.
        """
        # Stage all wiki changes
        for update in updates:
            self._run_git(["add", update.page_path])

        # Build commit message
        pages_str = "\n".join(f"- {u.page_path}" for u in updates)
        descriptions_str = "\n".join(
            f"- {u.page_path}: {u.description}" for u in updates if u.description
        )

        commit_msg = f"""docs(wiki): Stage wiki updates for {task_id}

Pages affected:
{pages_str}

Changes:
{descriptions_str}

---
Wiki update generated by ADR-009 Wiki Agent.
Review required before merge to main.
"""

        # Create the commit
        self._run_git(["commit", "-m", commit_msg])

        # Get the commit hash
        result = self._run_git(["rev-parse", "HEAD"])
        return result.strip()

    def _run_git(self, args: list[str]) -> str:
        """Run a git command.

        Args:
            args: Git command arguments.

        Returns:
            Command stdout.

        Raises:
            subprocess.CalledProcessError: If git command fails.
        """
        cmd = ["git"] + args
        result = subprocess.run(
            cmd,
            cwd=self.project_root,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout


def publish_wiki_updates(
    task_id: str,
    updates: list[WikiUpdate],
    project_root: Optional[Path] = None,
    dry_run: bool = False,
) -> PublishResult:
    """Module-level function for publishing wiki updates.

    Convenience wrapper around WikiPublisher.

    Args:
        task_id: Task identifier.
        updates: List of WikiUpdate objects.
        project_root: Project root path.
        dry_run: If True, don't create branch.

    Returns:
        PublishResult with branch info.
    """
    publisher = WikiPublisher(project_root=project_root)
    return publisher.publish(task_id=task_id, updates=updates, dry_run=dry_run)
