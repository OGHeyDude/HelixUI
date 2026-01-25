"""HD Interface sub-package - Product Owner layer for H-Conductor.

This package provides the HD Interface layer for human-AI collaboration:
- NORTHSTAR link detection and activation pattern
- Definition of Ready validation
- Hash monitoring for stale spec detection
- Auto-checkbox on task completion
- Dependency cascade on parent reset
- Orphan task pruning
- INBOX.md system messages
- ESCALATION.md for human-actionable items (ADR-022)
- HC-LOG/execution.log for internal process details (ADR-022)
"""

from orchestrator.hd.hasher import compute_hash, check_hash_changed, normalize_for_hash
from orchestrator.hd.checkbox import atomic_checkbox_update
from orchestrator.hd.scanner import scan_northstar, get_active_links, prune_orphans
from orchestrator.hd.definition_of_ready import validate_file, ValidationResult
from orchestrator.hd.inbox_writer import InboxWriter
from orchestrator.hd.cascade import reset_task_with_cascade, find_dependents
from orchestrator.hd.escalation_writer import EscalationWriter, has_pending_escalations
from orchestrator.hd.execution_logger import ExecutionLogger, get_execution_logger
from orchestrator.hd.validation import (
    validate_separation,
    validate_commit_separation,
    SeparationResult,
    is_factory_file,
    is_product_file,
)

__all__ = [
    # Hash monitoring
    "compute_hash",
    "check_hash_changed",
    "normalize_for_hash",
    # Auto-checkbox
    "atomic_checkbox_update",
    # Link detection + pruning
    "scan_northstar",
    "get_active_links",
    "prune_orphans",
    # Definition of Ready
    "validate_file",
    "ValidationResult",
    # INBOX writer (legacy + routing)
    "InboxWriter",
    # Escalation channel (ADR-022)
    "EscalationWriter",
    "has_pending_escalations",
    # Execution logger (ADR-022)
    "ExecutionLogger",
    "get_execution_logger",
    # Cascade logic
    "reset_task_with_cascade",
    "find_dependents",
    # Task/Phase completion
    "on_phase_complete",
    # Factory/Product validation (ADR-001)
    "validate_separation",
    "validate_commit_separation",
    "SeparationResult",
    "is_factory_file",
    "is_product_file",
]


def check_for_changes(queue_tasks: list, northstar_path: str, inbox_writer: InboxWriter = None) -> list[str]:
    """
    Check for hash changes in source files and cascade resets.

    Args:
        queue_tasks: List of task dicts with source_file and source_hash
        northstar_path: Path to NORTHSTAR.md
        inbox_writer: Optional InboxWriter for logging

    Returns:
        List of task IDs that were reset or paused
    """
    affected = []

    for task in queue_tasks:
        source_file = task.get("source_file")
        stored_hash = task.get("source_hash")

        if not source_file or not stored_hash:
            continue

        if task.get("status") in ("complete", "cancelled"):
            continue

        try:
            if check_hash_changed(source_file, stored_hash):
                # Reset this task and cascade to dependents
                reset_ids = reset_task_with_cascade(
                    task["id"], queue_tasks, inbox_writer
                )
                affected.extend(reset_ids)
        except FileNotFoundError:
            # File was deleted - will be caught by pruning
            pass
        except PermissionError:
            # Cannot read file - log error if writer available
            if inbox_writer:
                inbox_writer.log(
                    "ERROR",
                    f"Permission denied reading {source_file}",
                    f"Task `{task.get('id')}` - check file permissions",
                    user_escalation=True,  # ADR-022: User needs to fix permissions
                )
        except (IOError, OSError) as e:
            # Other I/O errors
            if inbox_writer:
                inbox_writer.log(
                    "ERROR",
                    f"I/O error reading {source_file}: {e}",
                    f"Task `{task.get('id')}` - verify file accessibility",
                    user_escalation=True,  # ADR-022: User needs to fix file access
                )

    return affected


def on_task_complete(task: dict, northstar_path: str, inbox_writer: InboxWriter = None) -> bool:
    """
    Handle task completion: update checkbox and log to INBOX.

    Only updates checkboxes for UserStory-sourced tasks (single-task items).
    ADR-sourced tasks represent phases with multiple tasks - their checkboxes
    are updated via on_phase_complete() when ALL phase tasks are done.

    Args:
        task: Task dict with source_file
        northstar_path: Path to NORTHSTAR.md
        inbox_writer: Optional InboxWriter for logging

    Returns:
        True if checkbox updated successfully (or skipped for ADR-sourced tasks)
    """
    source_file = task.get("source_file")
    if not source_file:
        return False

    # Skip checkbox update for ADR-sourced tasks (multi-task phases)
    # These are handled by on_phase_complete() when all phase tasks complete
    if "/ADRs/" in source_file or source_file.startswith("ADRs/"):
        if inbox_writer:
            # ADR-sourced individual task completion: internal log only (not escalated)
            inbox_writer.log(
                "COMPLETE",
                f"Task `{task.get('id')}` complete.",
                f"Phase checkbox will be updated when all phase tasks complete",
                user_escalation=False,  # ADR-022: Internal, not user-actionable
            )
        return True  # Not a failure - intentionally skipped

    success = atomic_checkbox_update(northstar_path, source_file)

    if inbox_writer:
        if success:
            # UserStory completion: escalate to user (user-relevant milestone)
            inbox_writer.log(
                "COMPLETE",
                f"{source_file} delivered.",
                f"Task `{task.get('id')}` marked complete in NORTHSTAR",
                user_escalation=True,  # ADR-022: User-requested work done
            )
        else:
            inbox_writer.log(
                "ERROR",
                f"Failed to update checkbox for {source_file}",
                "Manual update may be required",
                user_escalation=True,  # User needs to know about failure
            )

    return success


def on_phase_complete(phase_source_file: str, northstar_path: str, inbox_writer: InboxWriter = None) -> bool:
    """
    Handle phase completion: update the phase checkbox in NORTHSTAR.

    Called when ALL tasks in a phase are complete. This handles ADR-sourced
    checkboxes that represent multi-task phases.

    Args:
        phase_source_file: Source file for the phase (e.g., "ADRs/ADR-006.md")
        northstar_path: Path to NORTHSTAR.md
        inbox_writer: Optional InboxWriter for logging

    Returns:
        True if checkbox updated successfully
    """
    success = atomic_checkbox_update(northstar_path, phase_source_file)

    if inbox_writer:
        if success:
            # Phase completion: escalate to user (major milestone)
            inbox_writer.log(
                "COMPLETE",
                f"Phase complete: {phase_source_file}",
                "All phase tasks delivered, NORTHSTAR updated",
                user_escalation=True,  # ADR-022: User-requested work done
            )
        else:
            inbox_writer.log(
                "ERROR",
                f"Failed to update phase checkbox for {phase_source_file}",
                "Manual update may be required",
                user_escalation=True,  # User needs to know about failure
            )

    return success
