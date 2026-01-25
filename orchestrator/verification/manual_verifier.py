"""Manual Verifier - Marks tasks for human review.

Implements the 'manual' verification type per ADR-020.
Writes to ESCALATION.md for human attention and marks task as pending_review.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


@dataclass
class VerificationResult:
    """Result of a verification operation."""
    success: bool
    message: str
    details: Optional[Dict[str, Any]] = None


class ManualVerifier:
    """Marks tasks as requiring human review.

    Writes escalation to ESCALATION.md (per ADR-022) and returns a
    result indicating the task should be marked as pending_review.

    Usage:
        verifier = ManualVerifier()
        result = verifier.verify(
            spec={
                'task_id': 'T-001',
                'title': 'Review API design',
                'reason': 'Complex architectural decision needs human approval'
            },
            context={'workdir': '/path/to/project'}
        )
    """

    def __init__(self, escalation_path: Optional[str] = None):
        """Initialize the manual verifier.

        Args:
            escalation_path: Path to ESCALATION.md. Defaults to .claude/PM/ESCALATION.md
        """
        self.escalation_path = escalation_path

    def verify(
        self,
        spec: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> VerificationResult:
        """Mark a task as requiring human review.

        Args:
            spec: Verification specification containing:
                - task_id: Task identifier (required)
                - title: Brief title for the review request (required)
                - reason: Why manual review is needed (required)
                - checklist: Optional list of items to verify
                - files: Optional list of files to review
                - approval_type: Type of approval needed (default: 'review')
            context: Optional context with:
                - workdir: Working directory
                - pm_path: Path to .claude/PM directory

        Returns:
            VerificationResult indicating task is pending review
        """
        try:
            # Validate required fields
            task_id = spec.get('task_id')
            title = spec.get('title')
            reason = spec.get('reason')

            if not task_id:
                return VerificationResult(
                    success=False,
                    message="Missing required field: task_id",
                    details={"error_type": "MISSING_FIELD", "field": "task_id"}
                )

            if not title:
                return VerificationResult(
                    success=False,
                    message="Missing required field: title",
                    details={"error_type": "MISSING_FIELD", "field": "title"}
                )

            if not reason:
                return VerificationResult(
                    success=False,
                    message="Missing required field: reason",
                    details={"error_type": "MISSING_FIELD", "field": "reason"}
                )

            # Determine escalation path
            escalation_path = self._get_escalation_path(context)

            # Build context lines for escalation
            context_lines = [reason]

            checklist = spec.get('checklist', [])
            if checklist:
                context_lines.append("Review checklist:")
                for item in checklist[:5]:
                    context_lines.append(f"  [ ] {item}")

            files = spec.get('files', [])
            if files:
                context_lines.append(f"Files to review: {', '.join(files[:5])}")
                if len(files) > 5:
                    context_lines.append(f"  ... and {len(files) - 5} more files")

            # Write escalation
            esc_id = self._write_escalation(
                escalation_path=escalation_path,
                task_id=task_id,
                title=title,
                what=reason,
                context_lines=context_lines,
                approval_type=spec.get('approval_type', 'review')
            )

            # Return result indicating pending review
            return VerificationResult(
                success=True,  # The escalation succeeded
                message=f"Task {task_id} marked for manual review (esc-id: {esc_id})",
                details={
                    "status": "pending_review",
                    "escalation_id": esc_id,
                    "task_id": task_id,
                    "title": title,
                    "requires_human": True,
                    "blocking": True  # Task should wait for human approval
                }
            )

        except Exception as e:
            logger.error(f"Manual verification error: {e}")
            return VerificationResult(
                success=False,
                message=f"Failed to create manual review request: {str(e)}",
                details={"error_type": "EXECUTION_ERROR", "exception": str(e)}
            )

    def _get_escalation_path(self, context: Optional[Dict[str, Any]]) -> Path:
        """Determine the escalation file path."""
        if self.escalation_path:
            return Path(self.escalation_path)

        if context:
            pm_path = context.get('pm_path')
            if pm_path:
                return Path(pm_path) / "ESCALATION.md"

            workdir = context.get('workdir')
            if workdir:
                return Path(workdir) / ".claude" / "PM" / "ESCALATION.md"

        return Path(".claude/PM/ESCALATION.md")

    def _write_escalation(
        self,
        escalation_path: Path,
        task_id: str,
        title: str,
        what: str,
        context_lines: list,
        approval_type: str
    ) -> str:
        """Write escalation using EscalationWriter.

        Returns the escalation ID.
        """
        try:
            from orchestrator.hd.escalation_writer import EscalationWriter

            writer = EscalationWriter(str(escalation_path))
            esc_id = writer.escalate(
                category="APPROVAL",
                task_id=task_id,
                title=title,
                what=what,
                context=context_lines,
                options=[
                    ("A", "Approve - proceed with task"),
                    ("R", "Reject - request changes"),
                    ("S", "Skip - defer for later"),
                ],
                awaiting=f"{approval_type.capitalize()} from user",
                if_no_response="Task remains blocked until acknowledged"
            )
            return esc_id

        except ImportError:
            # Fallback: write directly to file
            return self._write_escalation_fallback(
                escalation_path, task_id, title, what, context_lines
            )

    def _write_escalation_fallback(
        self,
        escalation_path: Path,
        task_id: str,
        title: str,
        what: str,
        context_lines: list
    ) -> str:
        """Fallback escalation writer if EscalationWriter is unavailable."""
        import uuid
        from datetime import datetime

        esc_id = uuid.uuid4().hex[:8]
        now = datetime.now()
        time_str = now.strftime("%H:%M")
        date_str = now.strftime("%Y-%m-%d")

        lines = [
            f"<!-- esc-id: {esc_id} | category: APPROVAL | task: {task_id} -->",
            f"### [APPROVAL] {time_str} | {task_id}: {title}",
            "",
            f"**What:** {what}",
            "",
            "**Context:**",
        ]
        for ctx_line in context_lines:
            lines.append(f"- {ctx_line}")

        lines.extend([
            "",
            "**Options:**",
            "A) **Approve** - proceed with task",
            "R) **Reject** - request changes",
            "S) **Skip** - defer for later",
            "",
            "**Awaiting:** Review from user",
            "",
        ])

        entry = "\n".join(lines)

        # Ensure directory exists
        escalation_path.parent.mkdir(parents=True, exist_ok=True)

        # Create file if it doesn't exist
        if not escalation_path.exists():
            header = """# ESCALATION

Human-actionable items from Orchestrator to HD.
Internal process logs are in HC-LOG/execution.log.

---
"""
            escalation_path.write_text(header)

        # Append entry
        content = escalation_path.read_text()
        date_header = f"## {date_str}"

        if date_header in content:
            idx = content.find(date_header)
            end_of_header = content.find("\n", idx) + 1
            new_content = content[:end_of_header] + "\n" + entry + content[end_of_header:]
        else:
            hr_marker = "\n---\n"
            if hr_marker in content:
                idx = content.find(hr_marker) + len(hr_marker)
                new_content = content[:idx] + "\n" + date_header + "\n\n" + entry + content[idx:]
            else:
                new_content = content.rstrip() + "\n\n" + date_header + "\n\n" + entry

        escalation_path.write_text(new_content)
        return esc_id


def verify_manual(
    spec: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None
) -> VerificationResult:
    """Module-level function for manual verification.

    Args:
        spec: Verification specification
        context: Optional execution context

    Returns:
        VerificationResult indicating pending review status
    """
    verifier = ManualVerifier()
    return verifier.verify(spec, context)
