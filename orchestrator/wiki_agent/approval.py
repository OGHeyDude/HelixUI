"""Wiki update approval workflow for ADR-009.

Handles HD review flow for wiki updates via Doc-PR workflow:
- List pending wiki-sync branches
- Approve and merge wiki updates
- Reject updates with reason
- Propose updates for a task (manual trigger)

Per ADR-009 & ADR-016: Updates staged on docs/wiki-sync-{timestamp} branches
require HD approval before merge, especially for architecture/concept archetypes.

Per ADR-022: Notifications go to ESCALATION.md
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from orchestrator.wiki_agent.generator import WikiUpdate, WikiUpdateGenerator
from orchestrator.wiki_agent.publisher import WikiPublisher, PublishResult
from orchestrator.wiki_agent.sync import WikiSync

logger = logging.getLogger(__name__)


@dataclass
class WikiProposal:
    """A pending wiki update proposal.

    Attributes:
        branch: Git branch name (docs/wiki-sync-{timestamp})
        task_id: Task that triggered the proposal
        pages: List of pages affected
        created_at: When the proposal was created
        commit_message: Summary from commit message
        requires_review: Whether manual review is required
    """

    branch: str
    task_id: str = ""
    pages: list[str] = field(default_factory=list)
    created_at: Optional[datetime] = None
    commit_message: str = ""
    requires_review: bool = True


@dataclass
class ApprovalResult:
    """Result of an approval/rejection operation.

    Attributes:
        success: Whether the operation succeeded
        message: Human-readable status message
        branch: The branch that was processed
        error: Error message if failed
    """

    success: bool
    message: str
    branch: str = ""
    error: Optional[str] = None


class WikiApprovalManager:
    """Manages wiki update approval workflow.

    Provides methods for listing, approving, and rejecting wiki updates.

    Example:
        manager = WikiApprovalManager()

        # List pending updates
        proposals = manager.list_pending()
        for p in proposals:
            print(f"{p.branch}: {p.pages}")

        # Approve an update
        result = manager.approve("docs/wiki-sync-20260118-143000")
        if result.success:
            print("Merged successfully")

        # Reject with reason
        result = manager.reject("docs/wiki-sync-20260118-143000", "Incorrect info")
    """

    def __init__(self, project_root: Optional[Path] = None):
        """Initialize the approval manager.

        Args:
            project_root: Path to project root. Defaults to current directory.
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.publisher = WikiPublisher(project_root=self.project_root)

    def list_pending(self) -> list[WikiProposal]:
        """List all pending wiki update proposals.

        Returns:
            List of WikiProposal objects for pending branches.
        """
        branches_info = self.publisher.list_pending_branches()

        proposals = []
        for info in branches_info:
            branch = info.get("branch", "")
            if not branch:
                continue

            # Extract task ID from commit message if possible
            commit_msg = info.get("task_info", "")
            task_id = self._extract_task_id(commit_msg)

            # Parse created_at
            created_at = None
            created_str = info.get("created_at")
            if created_str:
                try:
                    created_at = datetime.fromisoformat(created_str)
                except ValueError:
                    pass

            # Get pages from diff (simplified - could parse commit message)
            pages = self._extract_pages_from_commit(commit_msg)

            proposals.append(
                WikiProposal(
                    branch=branch,
                    task_id=task_id,
                    pages=pages,
                    created_at=created_at,
                    commit_message=commit_msg,
                    requires_review=True,  # Default to requiring review
                )
            )

        return proposals

    def approve(self, branch_or_task: str) -> ApprovalResult:
        """Approve and merge a wiki update.

        Args:
            branch_or_task: Either full branch name or task ID.
                If task ID, will find matching branch.

        Returns:
            ApprovalResult with status.
        """
        branch = self._resolve_branch(branch_or_task)
        if not branch:
            return ApprovalResult(
                success=False,
                message=f"No pending wiki update found for: {branch_or_task}",
                error=f"Branch not found: {branch_or_task}",
            )

        # Merge the branch
        success = self.publisher.merge_approved(branch)

        if success:
            # Acknowledge escalation if exists
            self._acknowledge_escalation(branch)

            return ApprovalResult(
                success=True,
                message=f"Wiki update merged from {branch}",
                branch=branch,
            )
        else:
            return ApprovalResult(
                success=False,
                message=f"Failed to merge {branch}",
                branch=branch,
                error="Git merge failed - check for conflicts",
            )

    def reject(self, branch_or_task: str, reason: str) -> ApprovalResult:
        """Reject a wiki update proposal.

        Args:
            branch_or_task: Either full branch name or task ID.
            reason: Reason for rejection.

        Returns:
            ApprovalResult with status.
        """
        branch = self._resolve_branch(branch_or_task)
        if not branch:
            return ApprovalResult(
                success=False,
                message=f"No pending wiki update found for: {branch_or_task}",
                error=f"Branch not found: {branch_or_task}",
            )

        # Delete the branch
        success = self.publisher.reject_update(branch, reason)

        if success:
            # Acknowledge escalation if exists
            self._acknowledge_escalation(branch)

            # Log rejection to execution log
            self._log_rejection(branch, reason)

            return ApprovalResult(
                success=True,
                message=f"Wiki update rejected: {reason}",
                branch=branch,
            )
        else:
            return ApprovalResult(
                success=False,
                message=f"Failed to reject {branch}",
                branch=branch,
                error="Failed to delete branch",
            )

    def get_diff(self, branch_or_task: str) -> str:
        """Get the diff for a wiki update proposal.

        Args:
            branch_or_task: Either full branch name or task ID.

        Returns:
            Git diff output as string, or empty string if not found.
        """
        branch = self._resolve_branch(branch_or_task)
        if not branch:
            return ""

        return self.publisher.get_branch_diff(branch)

    def propose(
        self,
        task_id: str,
        task_description: str,
        files_changed: list[str],
        dry_run: bool = False,
    ) -> ApprovalResult:
        """Manually propose wiki updates for a task.

        This is the CLI entry point for `hc wiki propose TASK-ID`.

        Args:
            task_id: Task identifier.
            task_description: Description of the task.
            files_changed: List of files changed by the task.
            dry_run: If True, don't create branch, just show what would happen.

        Returns:
            ApprovalResult with status.
        """
        sync = WikiSync(project_root=self.project_root)

        # Find relevant pages
        pages = sync.find_relevant_pages(files_changed)
        if not pages:
            return ApprovalResult(
                success=False,
                message="No relevant wiki pages found for the changed files",
                error="No page mapping found",
            )

        # Generate updates
        generator = WikiUpdateGenerator(project_root=self.project_root)
        gen_result = generator.generate(
            task_id=task_id,
            task_description=task_description,
            files_changed=files_changed,
            pages=pages,
        )

        if not gen_result.success or not gen_result.updates:
            return ApprovalResult(
                success=False,
                message="No wiki updates generated",
                error=gen_result.error or "Generator produced no updates",
            )

        # Publish to branch
        pub_result = self.publisher.publish(
            task_id=task_id,
            updates=gen_result.updates,
            dry_run=dry_run,
        )

        if not pub_result.success:
            return ApprovalResult(
                success=False,
                message="Failed to stage wiki updates",
                error=pub_result.error,
            )

        # Notify HD via escalation
        if not dry_run:
            self._notify_hd(task_id, pub_result, gen_result.updates)

        return ApprovalResult(
            success=True,
            message=f"Wiki updates staged on {pub_result.branch_name}"
            + (" [DRY RUN]" if dry_run else ""),
            branch=pub_result.branch_name,
        )

    def _resolve_branch(self, branch_or_task: str) -> Optional[str]:
        """Resolve branch name from branch or task ID.

        Args:
            branch_or_task: Either full branch name or task ID.

        Returns:
            Full branch name if found, None otherwise.
        """
        # If it's already a full branch name
        if branch_or_task.startswith("docs/wiki-sync-"):
            return branch_or_task

        # Search for matching branch by task ID
        pending = self.list_pending()
        for proposal in pending:
            if proposal.task_id == branch_or_task:
                return proposal.branch
            # Also check commit message for task ID
            if branch_or_task in proposal.commit_message:
                return proposal.branch

        return None

    def _extract_task_id(self, commit_message: str) -> str:
        """Extract task ID from commit message.

        Args:
            commit_message: Git commit message.

        Returns:
            Task ID if found, empty string otherwise.
        """
        # Match patterns like "for BF-002" or "T-001:" etc.
        patterns = [
            r"for\s+([A-Z]+-\d+)",  # "for BF-002"
            r"([A-Z]+-\d+):",  # "T-001:"
            r"\[([A-Z]+-\d+)\]",  # "[BF-002]"
        ]

        for pattern in patterns:
            match = re.search(pattern, commit_message)
            if match:
                return match.group(1)

        return ""

    def _extract_pages_from_commit(self, commit_message: str) -> list[str]:
        """Extract page paths from commit message.

        Args:
            commit_message: Git commit message.

        Returns:
            List of page paths.
        """
        # Look for wiki paths in commit message
        pages = []
        for line in commit_message.split("\n"):
            line = line.strip()
            if line.startswith("- wiki/"):
                pages.append(line[2:])  # Remove "- " prefix
            elif "wiki/" in line:
                # Try to extract wiki path
                match = re.search(r"(wiki/[^\s,]+\.md)", line)
                if match:
                    pages.append(match.group(1))

        return pages

    def _acknowledge_escalation(self, branch: str) -> None:
        """Acknowledge any escalation related to this branch.

        Args:
            branch: Branch name to search for in escalations.
        """
        try:
            from orchestrator.hd import EscalationWriter

            writer = EscalationWriter()
            if not writer.escalation_path.exists():
                return

            # Read escalation file to find matching esc-id
            content = writer.escalation_path.read_text()

            # Search for escalation mentioning this branch
            if branch not in content:
                return

            # Find esc-id near the branch reference
            # Pattern: <!-- esc-id: XXXXXXXX | ... -->
            lines = content.split("\n")
            for i, line in enumerate(lines):
                if branch in "\n".join(lines[i : i + 10]):
                    match = re.search(r"esc-id:\s*([a-f0-9]+)", line)
                    if match:
                        esc_id = match.group(1)
                        writer.acknowledge(esc_id)
                        logger.info(f"Acknowledged escalation {esc_id} for {branch}")
                        return

        except Exception as e:
            logger.warning(f"Failed to acknowledge escalation: {e}")

    def _log_rejection(self, branch: str, reason: str) -> None:
        """Log rejection to execution log.

        Args:
            branch: Branch that was rejected.
            reason: Rejection reason.
        """
        try:
            from orchestrator.hd import ExecutionLogger, get_execution_logger

            ex_logger = get_execution_logger()
            ex_logger.log(
                level="INFO",
                event="wiki_update_rejected",
                data={
                    "branch": branch,
                    "reason": reason,
                },
            )
        except Exception as e:
            logger.warning(f"Failed to log rejection: {e}")

    def _notify_hd(
        self,
        task_id: str,
        pub_result: PublishResult,
        updates: list[WikiUpdate],
    ) -> None:
        """Notify HD via ESCALATION.md about pending wiki update.

        Args:
            task_id: Task identifier.
            pub_result: Publishing result.
            updates: List of wiki updates.
        """
        try:
            from orchestrator.hd import EscalationWriter

            writer = EscalationWriter()

            # Determine if review is required (architecture/concept archetypes)
            requires_review = any(u.requires_review for u in updates)
            archetype_info = []
            for u in updates:
                review_marker = " (NEEDS REVIEW)" if u.requires_review else " (auto-approved)"
                archetype_info.append(f"{u.page_path}{review_marker}")

            context = [
                f"Branch: {pub_result.branch_name}",
                "Pages affected:",
            ] + [f"  - {info}" for info in archetype_info]

            context.append("")
            context.append(f"Review: git diff main...{pub_result.branch_name}")

            writer.escalate(
                category="APPROVAL",
                task_id=task_id,
                title="Wiki Update Ready",
                what="Wiki changes need review before merge",
                context=context,
                options=[
                    ("A", f"Approve: hc wiki approve {task_id}"),
                    ("B", f"Reject: hc wiki reject {task_id} --reason \"...\""),
                ],
                awaiting="Your review and approval",
                if_no_response="Branch will expire after 7 days",
            )

            logger.info(f"Escalation written for wiki update {task_id}")

        except Exception as e:
            logger.warning(f"Failed to notify HD: {e}")


# Module-level convenience functions


def list_pending_wiki_updates(
    project_root: Optional[Path] = None,
) -> list[WikiProposal]:
    """List all pending wiki update proposals.

    Args:
        project_root: Project root path.

    Returns:
        List of WikiProposal objects.
    """
    manager = WikiApprovalManager(project_root=project_root)
    return manager.list_pending()


def approve_wiki_update(
    branch_or_task: str,
    project_root: Optional[Path] = None,
) -> ApprovalResult:
    """Approve and merge a wiki update.

    Args:
        branch_or_task: Branch name or task ID.
        project_root: Project root path.

    Returns:
        ApprovalResult with status.
    """
    manager = WikiApprovalManager(project_root=project_root)
    return manager.approve(branch_or_task)


def reject_wiki_update(
    branch_or_task: str,
    reason: str,
    project_root: Optional[Path] = None,
) -> ApprovalResult:
    """Reject a wiki update proposal.

    Args:
        branch_or_task: Branch name or task ID.
        reason: Rejection reason.
        project_root: Project root path.

    Returns:
        ApprovalResult with status.
    """
    manager = WikiApprovalManager(project_root=project_root)
    return manager.reject(branch_or_task, reason)


def propose_wiki_update(
    task_id: str,
    task_description: str,
    files_changed: list[str],
    project_root: Optional[Path] = None,
    dry_run: bool = False,
) -> ApprovalResult:
    """Manually propose wiki updates for a task.

    Args:
        task_id: Task identifier.
        task_description: Task description.
        files_changed: Files changed by the task.
        project_root: Project root path.
        dry_run: If True, don't create branch.

    Returns:
        ApprovalResult with status.
    """
    manager = WikiApprovalManager(project_root=project_root)
    return manager.propose(
        task_id=task_id,
        task_description=task_description,
        files_changed=files_changed,
        dry_run=dry_run,
    )
