"""ESCALATION.md writer utility for HD Interface.

This module provides the EscalationWriter class for human-actionable
escalations only. Internal process logs go to execution_logger.py.

Per ADR-022: Two-channel architecture separates:
- ESCALATION.md: Human-actionable items (read by HD at session start)
- HC-LOG/execution.log: Internal process details (machine-to-machine)
"""

import json
import re
import uuid
import tempfile
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional


# Escalation categories per ADR-022
ESCALATION_CATEGORIES = frozenset({
    "DECISION",    # needs_user_input=True - ambiguous requirement
    "SECRET",      # Missing credential needed
    "APPROVAL",    # Gate waiting for confirmation
    "QUESTION",    # Orchestrator asking user directly
    "COMPLETE",    # User-requested work done
    "DRIFT",       # Source doc changed during execution
})


@dataclass
class Escalation:
    """Parsed escalation from ESCALATION.md."""
    esc_id: str
    category: str
    task_id: str
    what: str
    context: list[str] = field(default_factory=list)
    options: Optional[list[tuple[str, str]]] = None
    awaiting: Optional[str] = None


class EscalationWriter:
    """Writer for ESCALATION.md - human-actionable items only.

    Each escalation is self-contained with enough context to act without
    reading additional files.
    """

    DEFAULT_PATH = ".claude/PM/ESCALATION.md"
    RESOLUTIONS_PATH = ".claude/PM/RESOLUTIONS.json"

    def __init__(self, escalation_path: Optional[str] = None) -> None:
        """Initialize the EscalationWriter.

        Args:
            escalation_path: Path to ESCALATION.md. Defaults to .claude/PM/ESCALATION.md
        """
        self.escalation_path = Path(escalation_path or self.DEFAULT_PATH)
        self.resolutions_path = self.escalation_path.parent / "RESOLUTIONS.json"

    def escalate(
        self,
        category: Literal["DECISION", "SECRET", "APPROVAL", "QUESTION", "COMPLETE", "DRIFT"],
        task_id: str,
        title: str,
        what: str,
        context: list[str],
        options: Optional[list[tuple[str, str]]] = None,
        awaiting: Optional[str] = None,
        if_no_response: Optional[str] = None,
    ) -> str:
        """Write self-contained escalation to ESCALATION.md.

        Args:
            category: Escalation type (DECISION, SECRET, APPROVAL, QUESTION, COMPLETE, DRIFT)
            task_id: Task identifier (e.g., "T-001")
            title: Brief title for the escalation
            what: Description of what needs attention
            context: List of context lines (bullet points)
            options: Optional list of (label, description) tuples for choices
            awaiting: What the escalation is waiting for
            if_no_response: What happens if no response is given

        Returns:
            Escalation ID (8-char hex string)
        """
        if category not in ESCALATION_CATEGORIES:
            raise ValueError(f"Invalid category: {category}. Must be one of {ESCALATION_CATEGORIES}")

        esc_id = uuid.uuid4().hex[:8]
        now = datetime.now()
        time_str = now.strftime("%H:%M")
        date_str = now.strftime("%Y-%m-%d")

        # Build the self-contained escalation message
        lines = [
            f"<!-- esc-id: {esc_id} | category: {category} | task: {task_id} -->",
            f"### [{category}] {time_str} | {task_id}: {title}",
            "",
            f"**What:** {what}",
            "",
            "**Context:**",
        ]

        for ctx_line in context:
            lines.append(f"- {ctx_line}")

        if options:
            lines.append("")
            lines.append("**Options:**")
            for label, description in options:
                lines.append(f"{label}) **{label}** - {description}")

        if awaiting:
            lines.append("")
            lines.append(f"**Awaiting:** {awaiting}")

        if if_no_response:
            lines.append("")
            lines.append(f"**If no response:** {if_no_response}")

        lines.append("")  # Trailing blank line

        entry = "\n".join(lines)

        # Atomic write using temp file
        self._atomic_append(entry, date_str)

        return esc_id

    def _atomic_append(self, entry: str, date_str: str) -> None:
        """Atomically append entry to escalation file.

        Uses temp file + rename pattern to prevent corruption from crashes.
        """
        # Ensure parent directory exists
        self.escalation_path.parent.mkdir(parents=True, exist_ok=True)

        # Create file if it doesn't exist
        if not self.escalation_path.exists():
            self._create_file()

        # Read current content
        content = self.escalation_path.read_text()

        # Build new content with entry under date section
        date_header = f"## {date_str}"
        if date_header in content:
            # Insert entry after date header
            idx = content.find(date_header)
            end_of_header = content.find("\n", idx) + 1
            new_content = (
                content[:end_of_header]
                + "\n"
                + entry
                + content[end_of_header:]
            )
        else:
            # Add new date section after the header/separator
            hr_marker = "\n---\n"
            if hr_marker in content:
                idx = content.find(hr_marker) + len(hr_marker)
                new_content = (
                    content[:idx]
                    + "\n"
                    + date_header
                    + "\n\n"
                    + entry
                    + content[idx:]
                )
            else:
                # Append at end if no HR found
                new_content = content.rstrip() + "\n\n" + date_header + "\n\n" + entry

        # Atomic write: write to temp file, then rename
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=self.escalation_path.parent,
            prefix=".escalation_",
            suffix=".tmp"
        )
        try:
            with open(tmp_fd, 'w') as f:
                f.write(new_content)
            shutil.move(tmp_path, self.escalation_path)
        except Exception:
            # Clean up temp file on failure
            Path(tmp_path).unlink(missing_ok=True)
            raise

    def _create_file(self) -> None:
        """Create ESCALATION.md with standard header."""
        header = """# ESCALATION

Human-actionable items from Orchestrator to HD.
Internal process logs are in HC-LOG/execution.log.

---
"""
        self.escalation_path.write_text(header)

    def acknowledge(self, esc_id: str) -> bool:
        """Acknowledge an escalation by moving it to archive.

        Args:
            esc_id: The escalation ID (8-char hex string)

        Returns:
            True if escalation was acknowledged and archived, False if not found
        """
        if not self.escalation_path.exists():
            return False

        content = self.escalation_path.read_text()
        esc_marker = f"<!-- esc-id: {esc_id} |"

        if esc_marker not in content:
            return False

        # Find the escalation block boundaries
        start_idx = content.find(esc_marker)

        # Find end: next esc-id comment, next date header, or end of file
        search_start = start_idx + len(esc_marker)
        next_esc_idx = content.find("<!-- esc-id:", search_start)
        next_date_idx = content.find("\n## ", search_start)

        if next_esc_idx == -1 and next_date_idx == -1:
            end_idx = len(content)
        elif next_esc_idx == -1:
            end_idx = next_date_idx
        elif next_date_idx == -1:
            end_idx = next_esc_idx
        else:
            end_idx = min(next_esc_idx, next_date_idx)

        # Extract the escalation block
        escalation_block = content[start_idx:end_idx].rstrip()

        # Remove from ESCALATION.md
        removal_start = start_idx
        while removal_start > 0 and content[removal_start - 1] == '\n':
            removal_start -= 1
            if removal_start > 0 and content[removal_start - 1] != '\n':
                removal_start += 1
                break

        new_content = content[:removal_start] + content[end_idx:]
        new_content = new_content.replace("\n\n\n", "\n\n")
        self.escalation_path.write_text(new_content)

        # Append to archive
        self._append_to_archive(escalation_block)

        return True

    def _append_to_archive(self, escalation_block: str) -> None:
        """Append acknowledged escalation to ESCALATION_ARCHIVE.md."""
        archive_path = self.escalation_path.parent / "ESCALATION_ARCHIVE.md"
        now = datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M")

        archived_entry = f"{escalation_block}\n*Acknowledged: {date_str} {time_str}*\n"

        if not archive_path.exists():
            header = """# ESCALATION Archive

Acknowledged escalations moved here for audit trail.

---

"""
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            archive_path.write_text(header)

        content = archive_path.read_text()
        date_header = f"## {date_str}"

        if date_header in content:
            idx = content.find(date_header)
            end_of_header = content.find("\n", idx) + 1
            new_content = (
                content[:end_of_header]
                + "\n"
                + archived_entry
                + "\n"
                + content[end_of_header:]
            )
        else:
            hr_marker = "\n---\n"
            if hr_marker in content:
                idx = content.find(hr_marker) + len(hr_marker)
                new_content = (
                    content[:idx]
                    + "\n"
                    + date_header
                    + "\n\n"
                    + archived_entry
                    + "\n"
                    + content[idx:]
                )
            else:
                new_content = content.rstrip() + "\n\n" + date_header + "\n\n" + archived_entry

        archive_path.write_text(new_content)

    def has_pending(self) -> bool:
        """Check if there are pending (unacknowledged) escalations.

        Returns:
            True if ESCALATION.md has at least one escalation entry
        """
        if not self.escalation_path.exists():
            return False

        content = self.escalation_path.read_text()
        return "<!-- esc-id:" in content

    def get_pending_count(self) -> int:
        """Count pending escalations.

        Returns:
            Number of unacknowledged escalations
        """
        if not self.escalation_path.exists():
            return 0

        content = self.escalation_path.read_text()
        return content.count("<!-- esc-id:")

    def get_pending(self) -> list[Escalation]:
        """Get all pending escalations as structured data.

        Returns:
            List of Escalation dataclasses parsed from ESCALATION.md
        """
        if not self.escalation_path.exists():
            return []

        content = self.escalation_path.read_text()
        escalations = []

        # Pattern to match escalation metadata comment
        # <!-- esc-id: xxx | category: xxx | task: xxx -->
        meta_pattern = re.compile(
            r'<!-- esc-id: (\w+) \| category: (\w+) \| task: ([^\s]+) -->'
        )

        # Find all escalation blocks
        for match in meta_pattern.finditer(content):
            esc_id = match.group(1)
            category = match.group(2)
            task_id = match.group(3)

            # Find the block boundaries for this escalation
            start_idx = match.end()

            # Find end: next esc-id comment, next date header, or end of file
            next_esc = meta_pattern.search(content, start_idx)
            next_date_idx = content.find("\n## ", start_idx)

            if next_esc and next_date_idx != -1:
                end_idx = min(next_esc.start(), next_date_idx)
            elif next_esc:
                end_idx = next_esc.start()
            elif next_date_idx != -1:
                end_idx = next_date_idx
            else:
                end_idx = len(content)

            block = content[start_idx:end_idx]

            # Parse "What:" field
            what_match = re.search(r'\*\*What:\*\* (.+?)(?:\n|$)', block)
            what = what_match.group(1).strip() if what_match else ""

            # Parse "Context:" field - collect bullet points
            context_lines = []
            context_match = re.search(r'\*\*Context:\*\*\n((?:- .+\n?)+)', block)
            if context_match:
                context_block = context_match.group(1)
                context_lines = [
                    line[2:].strip()  # Remove "- " prefix
                    for line in context_block.strip().split('\n')
                    if line.startswith('- ')
                ]

            # Parse "Options:" field
            options = None
            options_match = re.search(r'\*\*Options:\*\*\n((?:[A-Z]\).+\n?)+)', block)
            if options_match:
                options = []
                options_block = options_match.group(1)
                # Pattern: A) **A** - description
                opt_pattern = re.compile(r'([A-Z])\) \*\*\1\*\* - (.+?)(?:\n|$)')
                for opt_match in opt_pattern.finditer(options_block):
                    label = opt_match.group(1)
                    description = opt_match.group(2).strip()
                    options.append((label, description))

            # Parse "Awaiting:" field
            awaiting = None
            awaiting_match = re.search(r'\*\*Awaiting:\*\* (.+?)(?:\n|$)', block)
            if awaiting_match:
                awaiting = awaiting_match.group(1).strip()

            escalations.append(Escalation(
                esc_id=esc_id,
                category=category,
                task_id=task_id,
                what=what,
                context=context_lines,
                options=options,
                awaiting=awaiting,
            ))

        return escalations

    def resolve(
        self,
        esc_id: str,
        resolution: str,
        resolved_by: Literal['user', 'hd', 'governance_agent'],
        spec_updated: Optional[str] = None,
    ) -> bool:
        """Resolve an escalation and write to RESOLUTIONS.json.

        Per ADR-026: Writes resolution data for the daemon to detect and retry
        blocked tasks.

        Args:
            esc_id: The escalation ID (8-char hex string)
            resolution: The answer/decision
            resolved_by: Who/what resolved it
            spec_updated: If resolution required spec update, path to the file

        Returns:
            True if resolution was written, False if escalation not found
        """
        if not self.escalation_path.exists():
            return False

        content = self.escalation_path.read_text()
        esc_marker = f"<!-- esc-id: {esc_id} |"

        if esc_marker not in content:
            return False

        # ADR-026: Validate spec_updated path exists if provided
        if spec_updated:
            spec_path = Path(spec_updated)
            if not spec_path.exists():
                raise ValueError(
                    f"spec_updated path does not exist: {spec_updated}. "
                    "Update the spec file before calling resolve()."
                )

        # Extract task_id from the escalation metadata
        meta_pattern = re.compile(
            rf'<!-- esc-id: {esc_id} \| category: \w+ \| task: ([^\s]+) -->'
        )
        meta_match = meta_pattern.search(content)
        task_id = meta_match.group(1) if meta_match else "UNKNOWN"

        # Build resolution record
        now = datetime.now()
        resolution_record = {
            "esc_id": esc_id,
            "task_id": task_id,
            "resolution": resolution,
            "resolved_by": resolved_by,
            "resolved_at": now.isoformat() + "Z",
            "retry_requested": True,
        }
        if spec_updated:
            resolution_record["spec_updated"] = spec_updated

        # Atomic write to RESOLUTIONS.json
        self._atomic_write_resolution(esc_id, resolution_record)

        # Move escalation to archive (reuse existing acknowledge logic)
        self.acknowledge(esc_id)

        return True

    def _atomic_write_resolution(self, esc_id: str, record: dict) -> None:
        """Atomically write/update resolution in RESOLUTIONS.json.

        Uses temp file + rename pattern to prevent corruption.
        """
        self.resolutions_path.parent.mkdir(parents=True, exist_ok=True)

        # Load existing resolutions or start fresh
        resolutions = {}
        if self.resolutions_path.exists():
            try:
                resolutions = json.loads(self.resolutions_path.read_text())
            except json.JSONDecodeError:
                resolutions = {}

        # Add/update this resolution
        resolutions[esc_id] = record

        # Atomic write
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=self.resolutions_path.parent,
            prefix=".resolutions_",
            suffix=".tmp"
        )
        try:
            with open(tmp_fd, 'w') as f:
                json.dump(resolutions, f, indent=2)
                f.write('\n')  # Trailing newline
            shutil.move(tmp_path, self.resolutions_path)
        except Exception:
            Path(tmp_path).unlink(missing_ok=True)
            raise


def has_pending_escalations(escalation_path: Optional[str] = None) -> bool:
    """Module-level function to check for pending escalations.

    Args:
        escalation_path: Optional path to ESCALATION.md

    Returns:
        True if there are pending escalations
    """
    writer = EscalationWriter(escalation_path)
    return writer.has_pending()
