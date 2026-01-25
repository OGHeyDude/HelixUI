"""Wiki sync orchestrator for Stage 6.5 pipeline integration.

Coordinates wiki updates after successful task merges:
1. Determines if task warrants documentation update (trigger detection)
2. Maps changed files to relevant wiki pages
3. Hands off to ADR-016's Doc-PR workflow for:
   - Archetype-based automation rules
   - Update generation via Flash model
   - Doc-PR staging
4. Notifies HD via ESCALATION.md (per ADR-022) for pages requiring review

**ADR Division of Responsibility:**
- ADR-009: Stage 6.5 trigger detection, file-to-page mapping (this module)
- ADR-016: Governance rules, archetypes, Doc-PR workflow
- ADR-022: HD notification via ESCALATION.md

See ADR-009 and ADR-016 for full specification.
"""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional
import logging

logger = logging.getLogger(__name__)


class SyncStatus(Enum):
    """Result status for wiki sync operation."""
    SKIPPED = "skipped"       # Task not doc-worthy
    TRIGGERED = "triggered"   # Updates proposed for review
    NO_PAGES = "no_pages"     # No relevant wiki pages found
    ERROR = "error"           # Sync failed


@dataclass
class WikiSyncResult:
    """Result of wiki sync operation."""
    status: SyncStatus
    task_id: str
    branch: Optional[str] = None
    pages_updated: list[str] = field(default_factory=list)
    message: str = ""

    @property
    def triggered(self) -> bool:
        """Check if updates were staged for review."""
        return self.status == SyncStatus.TRIGGERED


class WikiSync:
    """Orchestrates wiki updates after task completion.

    Stage 6.5 in the pipeline - runs between Memory and Cleanup stages.
    Non-blocking: failures are logged but don't stop the pipeline.

    Attributes:
        project_root: Path to project root directory
        wiki_path: Path to wiki directory (default: wiki/)
        enabled: Whether wiki sync is enabled
    """

    # Keywords indicating doc-worthy changes
    DOC_KEYWORDS = ["add", "new", "change", "update", "introduce", "modify", "api"]

    # Keywords indicating non-doc-worthy changes
    SKIP_KEYWORDS = ["fix", "refactor", "cleanup", "test", "typo"]

    # Static mapping: code paths -> wiki pages
    PAGE_MAPPINGS: dict[str, list[str]] = {
        "orchestrator/execution.py": ["wiki/architecture/workflow-loop/components/pipeline-stages.md"],
        "orchestrator/tdd_cycle.py": ["wiki/architecture/workflow-loop/components/tdd-runner.md"],
        "orchestrator/dispatcher.py": ["wiki/architecture/workflow-loop/components/model-routing.md"],
        "orchestrator/hd/": ["wiki/architecture/dialogue-loop/"],
        "orchestrator/cli.py": ["wiki/reference/cli-reference.md"],
        "orchestrator/models/": ["wiki/reference/config-files.md"],
        ".claude/prompts/skills/": ["wiki/reference/skills.md"],
        ".claude/prompts/agents/": ["wiki/reference/agents.md"],
        ".claude/prompts/workers/": ["wiki/reference/prompt-index.md"],
        ".claude/prompts/planning/": ["wiki/reference/planning-prompts.md"],
        "orchestrator/wiki_agent/": ["wiki/architecture/workflow-loop/components/wiki-agent.md"],
    }

    def __init__(
        self,
        project_root: Optional[Path] = None,
        wiki_path: str = "wiki",
        enabled: bool = True,
    ):
        """Initialize WikiSync.

        Args:
            project_root: Path to project root. Defaults to current directory.
            wiki_path: Relative path to wiki directory.
            enabled: Whether wiki sync is enabled.
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.wiki_path = self.project_root / wiki_path
        self.enabled = enabled

    def should_trigger(self, task_description: str, skip_wiki: bool = False) -> bool:
        """Determine if task warrants wiki update.

        Args:
            task_description: Description of the completed task.
            skip_wiki: Explicit skip flag from task metadata.

        Returns:
            True if task should trigger wiki update.
        """
        if not self.enabled:
            return False

        if skip_wiki:
            return False

        desc_lower = task_description.lower()

        # Skip if clearly non-doc-worthy
        if any(kw in desc_lower for kw in self.SKIP_KEYWORDS):
            return False

        # Trigger if doc-worthy keywords present
        if any(kw in desc_lower for kw in self.DOC_KEYWORDS):
            return True

        # Default: skip (conservative)
        return False

    def find_relevant_pages(self, files_changed: list[str], max_pages: int = 2) -> list[str]:
        """Map changed files to relevant wiki pages.

        Args:
            files_changed: List of file paths that were modified.
            max_pages: Maximum number of pages to return.

        Returns:
            List of wiki page paths (limited to max_pages).
        """
        pages: set[str] = set()

        for file_path in files_changed:
            for pattern, wiki_pages in self.PAGE_MAPPINGS.items():
                if pattern in file_path:
                    pages.update(wiki_pages)

        return list(pages)[:max_pages]

    def sync(
        self,
        task_id: str,
        task_description: str,
        files_changed: list[str],
        skip_wiki: bool = False,
    ) -> WikiSyncResult:
        """Execute wiki sync workflow.

        This is the main entry point for Stage 6.5.

        Args:
            task_id: Unique task identifier.
            task_description: Description of completed task.
            files_changed: List of files modified by the task.
            skip_wiki: Explicit skip flag.

        Returns:
            WikiSyncResult with status and details.
        """
        # Check trigger conditions
        if not self.should_trigger(task_description, skip_wiki):
            logger.info(f"Wiki sync skipped for task {task_id}: not doc-worthy")
            return WikiSyncResult(
                status=SyncStatus.SKIPPED,
                task_id=task_id,
                message="Task not doc-worthy"
            )

        # Find relevant pages
        pages = self.find_relevant_pages(files_changed)
        if not pages:
            logger.info(f"Wiki sync skipped for task {task_id}: no relevant pages")
            return WikiSyncResult(
                status=SyncStatus.NO_PAGES,
                task_id=task_id,
                message="No relevant wiki pages found"
            )

        # Phase 2: ADR-016 Doc-PR workflow with generator + publisher
        try:
            from orchestrator.wiki_agent.generator import WikiUpdateGenerator
            from orchestrator.wiki_agent.publisher import WikiPublisher

            # Step 1: Generate wiki updates via Flash model
            generator = WikiUpdateGenerator(project_root=self.project_root)
            gen_result = generator.generate(
                task_id=task_id,
                task_description=task_description,
                files_changed=files_changed,
                pages=pages,
            )

            if not gen_result.success or not gen_result.updates:
                logger.info(f"Wiki sync: No updates generated for task {task_id}")
                return WikiSyncResult(
                    status=SyncStatus.NO_PAGES,
                    task_id=task_id,
                    message=gen_result.error or "No updates generated",
                )

            # Step 2: Stage updates to Doc-PR branch
            publisher = WikiPublisher(project_root=self.project_root)
            pub_result = publisher.publish(
                task_id=task_id,
                updates=gen_result.updates,
            )

            if not pub_result.success:
                logger.warning(f"Wiki sync: Failed to publish updates for task {task_id}")
                return WikiSyncResult(
                    status=SyncStatus.ERROR,
                    task_id=task_id,
                    message=pub_result.error or "Failed to publish updates",
                )

            # Step 3: Notify HD via ESCALATION.md (per ADR-022) if review needed
            requires_review = any(u.requires_review for u in gen_result.updates)
            if requires_review:
                try:
                    from orchestrator.hd import EscalationWriter
                    writer = EscalationWriter()
                    writer.escalate(
                        category="APPROVAL",
                        task_id=task_id,
                        title=f"Wiki Update Ready",
                        what=(
                            f"Task {task_id} has wiki updates requiring review."
                        ),
                        context=[
                            f"Branch: {pub_result.branch_name}",
                            f"Pages: {', '.join(pub_result.pages_updated)}",
                            f"Review: git diff main...{pub_result.branch_name}",
                        ],
                        awaiting="Your review and merge approval",
                    )
                except Exception as e:
                    logger.warning(f"Failed to write escalation: {e}")

            logger.info(
                f"Wiki sync completed for task {task_id}: "
                f"{len(pub_result.pages_updated)} pages on {pub_result.branch_name}"
            )

            return WikiSyncResult(
                status=SyncStatus.TRIGGERED,
                task_id=task_id,
                branch=pub_result.branch_name,
                pages_updated=pub_result.pages_updated,
                message=f"Wiki update staged on {pub_result.branch_name}"
                + (" (review required)" if requires_review else " (auto-update)"),
            )

        except ImportError as e:
            logger.error(f"Wiki agent modules not available: {e}")
            return WikiSyncResult(
                status=SyncStatus.ERROR,
                task_id=task_id,
                message=f"Wiki agent modules not available: {e}",
            )
        except Exception as e:
            logger.error(f"Wiki sync failed for task {task_id}: {e}")
            return WikiSyncResult(
                status=SyncStatus.ERROR,
                task_id=task_id,
                message=f"Sync error: {e}",
            )


def sync_after_merge(
    task_id: str,
    task_description: str,
    files_changed: list[str],
    project_root: Optional[Path] = None,
    skip_wiki: bool = False,
) -> WikiSyncResult:
    """Pipeline integration point for Stage 6.5.

    Call this after successful merge (Stage 5) and memory update (Stage 6).
    Non-blocking: catches all exceptions and returns error result.

    Args:
        task_id: Unique task identifier.
        task_description: Description of completed task.
        files_changed: List of files modified by the task.
        project_root: Path to project root.
        skip_wiki: Explicit skip flag from task metadata.

    Returns:
        WikiSyncResult with status and details.

    Example:
        >>> result = sync_after_merge(
        ...     task_id="BF-002",
        ...     task_description="Add patch strategy to TDD cycle",
        ...     files_changed=["orchestrator/tdd_cycle.py"],
        ... )
        >>> if result.triggered:
        ...     print(f"Review wiki changes on branch: {result.branch}")
    """
    try:
        wiki_sync = WikiSync(project_root=project_root)
        return wiki_sync.sync(
            task_id=task_id,
            task_description=task_description,
            files_changed=files_changed,
            skip_wiki=skip_wiki,
        )
    except Exception as e:
        logger.warning(f"Wiki sync failed (non-blocking): {e}")
        return WikiSyncResult(
            status=SyncStatus.ERROR,
            task_id=task_id,
            message=str(e)
        )
