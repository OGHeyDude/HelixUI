"""INBOX.md writer utility for HD Interface.

This module provides the InboxWriter class for logging system messages
to INBOX.md, enabling asynchronous communication from H-Conductor to HD.

NOTE (ADR-022): This module now routes messages to the two-channel architecture:
- EscalationWriter (ESCALATION.md): Human-actionable items
- ExecutionLogger (HC-LOG/execution.log): Internal process details

INBOX.md is maintained for backward compatibility during transition.
"""

import uuid
import warnings
from datetime import datetime
from pathlib import Path
from typing import Optional

# Valid categories for inbox entries
VALID_CATEGORIES = frozenset({
    "REJECTED",
    "CANCELLED",
    "CHANGED",
    "PAUSED",
    "COMPLETE",
    "RETRY",
    "INFO",
    "ERROR",
    "REPLAN",
    "APPROVAL_NEEDED",
    "SECRET_REQUIRED",
    "QUESTION",  # For orchestrator questions to user
})

# Categories that require user escalation (routed to ESCALATION.md)
ESCALATION_CATEGORIES = frozenset({
    "SECRET_REQUIRED",
    "APPROVAL_NEEDED",
    "CHANGED",
    "QUESTION",
    "REPLAN",
})

# Map from INBOX categories to escalation categories
CATEGORY_TO_ESCALATION = {
    "SECRET_REQUIRED": "SECRET",
    "APPROVAL_NEEDED": "APPROVAL",
    "CHANGED": "DRIFT",
    "QUESTION": "QUESTION",
    "REPLAN": "DECISION",
    "COMPLETE": "COMPLETE",  # For user-requested work completions
    "ERROR": "DECISION",     # Errors requiring user decision
}


class InboxWriter:
    """Writer for INBOX.md system messages.

    Appends timestamped entries under date sections, creating the file
    and date sections as needed.

    NOTE (ADR-022): This class now routes messages to the two-channel architecture:
    - Escalations (user_escalation=True) → EscalationWriter
    - Internal logs (user_escalation=False) → ExecutionLogger
    - INBOX.md still receives all messages for backward compatibility
    """

    def __init__(
        self,
        inbox_path: str,
        enable_routing: bool = True,
    ) -> None:
        """Initialize the InboxWriter.

        Args:
            inbox_path: Path to the INBOX.md file.
            enable_routing: If True, routes to new channels (ADR-022).
                           Set to False for legacy behavior.
        """
        self.inbox_path = Path(inbox_path)
        self.enable_routing = enable_routing

        # Initialize new channel writers (lazy import to avoid circular deps)
        self._escalation_writer = None
        self._execution_logger = None

    @property
    def escalation_writer(self):
        """Lazy-load EscalationWriter to avoid circular imports."""
        if self._escalation_writer is None and self.enable_routing:
            from orchestrator.hd.escalation_writer import EscalationWriter
            # Derive escalation path from inbox path
            escalation_path = self.inbox_path.parent / "ESCALATION.md"
            self._escalation_writer = EscalationWriter(str(escalation_path))
        return self._escalation_writer

    @property
    def execution_logger(self):
        """Lazy-load ExecutionLogger to avoid circular imports."""
        if self._execution_logger is None and self.enable_routing:
            from orchestrator.hd.execution_logger import ExecutionLogger
            # Derive log path from inbox path
            log_path = self.inbox_path.parent / "HC-LOG" / "execution.log"
            self._execution_logger = ExecutionLogger(str(log_path))
        return self._execution_logger

    def log(
        self,
        category: str,
        message: str,
        action: Optional[str] = None,
        user_escalation: Optional[bool] = None,
    ) -> bool:
        """Append an entry to INBOX.md.

        Args:
            category: Entry category (REJECTED, CANCELLED, CHANGED, PAUSED,
                     COMPLETE, RETRY, INFO, ERROR, REPLAN).
            message: The message content.
            action: Optional action line to include.
            user_escalation: Whether this requires user attention.
                If None, defaults based on category:
                - True for: SECRET_REQUIRED, APPROVAL_NEEDED, CHANGED, QUESTION, REPLAN
                - False for: ERROR, COMPLETE, INFO, RETRY, CANCELLED, PAUSED, REJECTED

        Returns:
            True if entry was written successfully, False otherwise.
        """
        if category not in VALID_CATEGORIES:
            return False

        # Determine escalation based on category if not explicitly set
        if user_escalation is None:
            user_escalation = category in ESCALATION_CATEGORIES

        # ADR-022: Route to appropriate channel
        if self.enable_routing:
            self._route_to_channel(category, message, action, user_escalation)

        try:
            now = datetime.now()
            date_str = now.strftime("%Y-%m-%d")
            time_str = now.strftime("%H:%M")

            # Generate unique message ID for reliable archival
            msg_id = uuid.uuid4().hex[:8]

            # Build entry with msg-id and escalation metadata
            escalate_str = "true" if user_escalation else "false"
            entry_lines = [
                f"<!-- msg-id: {msg_id} | escalate: {escalate_str} -->",
                f"### [{category}] {time_str}",
                message,
            ]
            if action:
                entry_lines.append(f"Action: {action}")
            entry_lines.append("")  # Trailing newline

            entry = "\n".join(entry_lines)

            # Ensure file exists with header
            if not self.inbox_path.exists():
                self._create_file()

            # Read current content
            content = self.inbox_path.read_text()

            # Find or create date section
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
                # Add new date section after the horizontal rule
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

            self.inbox_path.write_text(new_content)
            return True

        except (OSError, IOError):
            return False

    def _create_file(self) -> None:
        """Create INBOX.md with standard header."""
        header = """# INBOX

System messages from H-Conductor to HD (Product Owner).

---
"""
        self.inbox_path.parent.mkdir(parents=True, exist_ok=True)
        self.inbox_path.write_text(header)

    def _route_to_channel(
        self,
        category: str,
        message: str,
        action: Optional[str],
        user_escalation: bool,
    ) -> None:
        """Route message to appropriate ADR-022 channel.

        Args:
            category: INBOX category
            message: Message content
            action: Optional action line
            user_escalation: Whether this is a user escalation
        """
        try:
            if user_escalation and self.escalation_writer:
                # Route to ESCALATION.md
                esc_category = CATEGORY_TO_ESCALATION.get(category, "QUESTION")

                # Extract task ID from message if present (pattern: Task `T-XXX`)
                task_id = "UNKNOWN"
                if "Task `" in message:
                    start = message.find("Task `") + 6
                    end = message.find("`", start)
                    if end > start:
                        task_id = message[start:end]
                elif "task " in message.lower():
                    # Try to find task ID after "task "
                    import re
                    match = re.search(r'task[:\s]+([A-Z0-9_-]+)', message, re.IGNORECASE)
                    if match:
                        task_id = match.group(1)

                # Build context from message lines
                context_lines = [line.strip() for line in message.split('\n') if line.strip()]

                self.escalation_writer.escalate(
                    category=esc_category,
                    task_id=task_id,
                    title=f"{category} notification",
                    what=context_lines[0] if context_lines else message[:100],
                    context=context_lines[1:4] if len(context_lines) > 1 else [message[:200]],
                    awaiting="User review" if action else None,
                )
            elif not user_escalation and self.execution_logger:
                # Route to execution.log
                # Map category to log level
                level_map = {
                    "ERROR": "ERROR",
                    "REJECTED": "ERROR",
                    "RETRY": "WARN",
                    "CANCELLED": "WARN",
                    "PAUSED": "WARN",
                    "COMPLETE": "INFO",
                    "INFO": "INFO",
                }
                level = level_map.get(category, "INFO")

                # Extract task ID if present
                task_id = None
                if "Task `" in message:
                    start = message.find("Task `") + 6
                    end = message.find("`", start)
                    if end > start:
                        task_id = message[start:end]

                self.execution_logger.log(
                    level=level,
                    event=category.lower(),
                    task_id=task_id,
                    details={"message": message[:500], "action": action} if action else {"message": message[:500]},
                )
        except Exception:
            # Routing failure should not prevent INBOX write
            # Silently continue to maintain backward compatibility
            pass

    def archive_message(self, msg_id: str) -> bool:
        """Archive a message from INBOX.md to INBOX_ARCHIVE.md.

        Finds the message block by msg-id comment, removes it from INBOX.md,
        and appends it to INBOX_ARCHIVE.md with archive timestamp.

        Args:
            msg_id: The unique message ID (e.g., 'a1b2c3d4').

        Returns:
            True if message was archived successfully, False if not found or error.
        """
        try:
            if not self.inbox_path.exists():
                return False

            content = self.inbox_path.read_text()

            # Support both old format (msg-id only) and new format (msg-id | escalate)
            msg_marker_old = f"<!-- msg-id: {msg_id} -->"
            msg_marker_new_prefix = f"<!-- msg-id: {msg_id} |"

            if msg_marker_old in content:
                msg_marker = msg_marker_old
            elif msg_marker_new_prefix in content:
                # Find the full marker with escalate flag
                start = content.find(msg_marker_new_prefix)
                end = content.find("-->", start) + 3
                msg_marker = content[start:end]
            else:
                return False

            # Find the message block boundaries
            start_idx = content.find(msg_marker)

            # Find the end of this message block (next msg-id comment or date header)
            search_start = start_idx + len(msg_marker)
            next_msg_idx = content.find("<!-- msg-id:", search_start)
            next_date_idx = content.find("\n## ", search_start)

            # Determine end boundary
            if next_msg_idx == -1 and next_date_idx == -1:
                # This is the last message - take until end
                end_idx = len(content)
            elif next_msg_idx == -1:
                end_idx = next_date_idx
            elif next_date_idx == -1:
                end_idx = next_msg_idx
            else:
                end_idx = min(next_msg_idx, next_date_idx)

            # Extract the message block
            message_block = content[start_idx:end_idx].rstrip()

            # Remove the message from INBOX.md
            # Include any leading newlines that were part of this entry
            removal_start = start_idx
            while removal_start > 0 and content[removal_start - 1] == '\n':
                removal_start -= 1
                # Keep at least one newline before the next content
                if removal_start > 0 and content[removal_start - 1] != '\n':
                    removal_start += 1
                    break

            new_content = content[:removal_start] + content[end_idx:]
            # Clean up any excessive blank lines
            new_content = new_content.replace("\n\n\n", "\n\n")
            self.inbox_path.write_text(new_content)

            # Append to archive file
            self._append_to_archive(message_block)

            return True

        except (OSError, IOError):
            return False

    def write_secret_request(
        self,
        task_id: str,
        secret_name: str,
        env_var: str,
        purpose: Optional[str] = None,
    ) -> bool:
        """Write a secret request to INBOX.md for user action.

        Called when a task requires a user_required secret that is not
        present in the environment. Blocks the task until user provides
        the secret via .env file or environment variable.

        Args:
            task_id: The task ID that requires the secret.
            secret_name: Human-readable name of the secret.
            env_var: Environment variable name to set.
            purpose: Optional description of why the secret is needed.

        Returns:
            True if the request was written successfully.
        """
        purpose_line = f"Purpose: {purpose}\n" if purpose else ""
        message = f"""Task `{task_id}` requires secret: **{secret_name}**

{purpose_line}To provide this secret:
1. Add `{env_var}=<your-value>` to `.env` file
2. Or export the environment variable: `export {env_var}=<your-value>`
3. Then re-run the task

The task is blocked until this secret is available."""

        return self.log(
            "SECRET_REQUIRED",
            message,
            action=f"Provide {env_var} environment variable"
        )

    def _append_to_archive(self, message_block: str) -> None:
        """Append a message block to INBOX_ARCHIVE.md."""
        archive_path = self.inbox_path.parent / "INBOX_ARCHIVE.md"
        now = datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M")

        # Build the archived entry with timestamp
        archived_entry = f"{message_block}\n*Archived: {date_str} {time_str}*\n"

        if not archive_path.exists():
            # Create archive file with header
            header = """# INBOX Archive

Acknowledged notifications moved here for audit trail.

---

"""
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            archive_path.write_text(header)

        content = archive_path.read_text()
        date_header = f"## {date_str}"

        if date_header in content:
            # Insert entry after date header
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
            # Add new date section after the horizontal rule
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
                # Append at end if no HR found
                new_content = content.rstrip() + "\n\n" + date_header + "\n\n" + archived_entry

        archive_path.write_text(new_content)
