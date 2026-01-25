"""Wiki Agent module for ADR-009: Automatic wiki updates after task completion.

This module handles Stage 6.5 in the pipeline - post-merge wiki synchronization.
It detects doc-worthy task completions and maps files to wiki pages, then
hands off to ADR-016's Doc-PR workflow for governance and staging.

**ADR Division:**
- ADR-009: Stage 6.5 trigger detection, file-to-page mapping (this module)
- ADR-016: Governance rules, archetypes, Doc-PR workflow
- ADR-022: HD notification via ESCALATION.md

Key components:
- WikiSync: Trigger detection and page mapping
- sync_after_merge(): Pipeline integration point
- WikiApprovalManager: HD approval workflow

See ADR-009 and ADR-016 for full specification.
"""

from orchestrator.wiki_agent.sync import WikiSync, sync_after_merge, WikiSyncResult
from orchestrator.wiki_agent.generator import WikiUpdate, WikiUpdateGenerator, GeneratorResult
from orchestrator.wiki_agent.publisher import WikiPublisher, PublishResult
from orchestrator.wiki_agent.approval import (
    WikiApprovalManager,
    WikiProposal,
    ApprovalResult,
    list_pending_wiki_updates,
    approve_wiki_update,
    reject_wiki_update,
    propose_wiki_update,
)

__all__ = [
    # Sync (Stage 6.5)
    "WikiSync",
    "sync_after_merge",
    "WikiSyncResult",
    # Generator
    "WikiUpdate",
    "WikiUpdateGenerator",
    "GeneratorResult",
    # Publisher
    "WikiPublisher",
    "PublishResult",
    # Approval workflow
    "WikiApprovalManager",
    "WikiProposal",
    "ApprovalResult",
    "list_pending_wiki_updates",
    "approve_wiki_update",
    "reject_wiki_update",
    "propose_wiki_update",
]
