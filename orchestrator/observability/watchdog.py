"""Watchdog module for stuck task detection and resource monitoring.

This module provides the Watchdog class that monitors for:
1. Stuck tasks - Tasks/stages exceeding time thresholds
2. Resource issues - Disk space warnings and errors
3. Proxy health - Unresponsive model proxies

Alerts are written to INBOX.md for HD visibility.

---
QUIET MODE PHILOSOPHY (INBOX Fix Plan B7)
---
The Watchdog follows "Quiet Mode" principles to reduce INBOX noise:

1. STUCK_TASK alerts use generous thresholds - TDD cycles can legitimately
   take 5+ minutes with retries. Only alert for truly stuck tasks.

2. Disk warnings trigger early (70% warn, 85% critical) to give time
   to react before pipeline failure.

3. Alerts are deduplicated per task+stage to prevent flooding.

4. Proxy checks only alert once per unresponsive proxy until recovered.

The goal: HD should only see alerts that require action, not noise
from normal TDD iteration cycles.
---

SSoT: ADR-008-observability-module.md
"""

import shutil
import socket
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from orchestrator.config import PROXIES

# Core proxies required for orchestrator operation (TDD, QA, Strategy)
# These are monitored by watchdog health checks
# Update this set if core proxy requirements change
CORE_PROXY_NAMES = frozenset({"flash", "pro", "opus"})


@dataclass
class Alert:
    """Alert for HD attention.

    Attributes:
        severity: Alert severity level (INFO, WARN, ERROR).
        category: Alert category (STUCK_TASK, RESOURCE, PROXY, etc.).
        message: Human-readable alert message.
        task_id: Optional task ID if alert is task-related.
        timestamp: When the alert was generated.
        details: Optional additional details for debugging.
        action: Suggested action for HD to take.
    """

    severity: Literal["INFO", "WARN", "ERROR"]
    category: str
    message: str
    task_id: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.now)
    details: Optional[dict] = None
    action: Optional[str] = None


class Watchdog:
    """Monitor for stuck tasks and anomalies.

    Integrated into daemon loop to check periodically.
    Alerts via INBOX.md when issues detected.

    Example:
        >>> watchdog = Watchdog()
        >>> alerts = watchdog.run_checks(
        ...     current_task_id="TASK-001",
        ...     current_stage="tdd_green",
        ...     stage_start=datetime.now() - timedelta(minutes=20)
        ... )
        >>> for alert in alerts:
        ...     print(f"{alert.severity}: {alert.message}")
    """

    # Overall task stuck threshold (minutes)
    # QUIET MODE: Generous default to avoid false alarms
    STUCK_THRESHOLD_MINS = 30

    # Per-stage thresholds (minutes)
    # QUIET MODE (B7): Increased thresholds to allow for long TDD iterations.
    # TDD cycles can legitimately take 5+ minutes with retries - we only want
    # to alert for truly stuck tasks (>10 min with no progress in most stages).
    #
    # Previous thresholds were too aggressive and flooded INBOX with "stuck"
    # alerts during normal TDD retry cycles.
    STAGE_THRESHOLDS = {
        "worktree": 5,       # 5 min max - simple git operations (unchanged)
        "tdd_red": 15,       # 15 min max - test creation (was 10 min)
        "tdd_green": 20,     # 20 min max - implementation w/ retries (was 15 min)
        "tdd_refactor": 15,  # 15 min max - cleanup (was 10 min)
        "qa": 15,            # 15 min max - quality review (was 10 min)
        "dna": 10,           # 10 min max - NORTHSTAR validation (was 5 min)
        "merge": 5,          # 5 min max - git merge (unchanged)
        "memory": 5,         # 5 min max - context update (unchanged)
        "cleanup": 2,        # 2 min max - worktree removal (unchanged)
    }

    # Disk thresholds (percentage)
    # QUIET MODE (B7): DISK_CRITICAL lowered from 90% to 85% for earlier warning.
    # This gives more time to react before pipeline failure.
    DISK_WARN_THRESHOLD = 70       # Warn at 70%
    DISK_CRITICAL_THRESHOLD = 85   # Critical at 85% (was 90%)

    # Proxy health check timeout (seconds)
    PROXY_TIMEOUT_SECS = 5

    # Key proxies to monitor (required for orchestrator operation)
    # Derived from PROXIES config, filtered by CORE_PROXY_NAMES
    KEY_PROXIES = [name for name in PROXIES.keys() if name in CORE_PROXY_NAMES]

    def __init__(
        self,
        inbox_path: str = ".claude/PM/INBOX.md",
        project_root: Optional[str] = None,
    ) -> None:
        """Initialize the Watchdog.

        Args:
            inbox_path: Path to INBOX.md (relative to project_root or cwd).
            project_root: Project root directory. Defaults to current directory.
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.inbox_path = self.project_root / inbox_path
        self._alerted_tasks: set[str] = set()  # Track alerted task+stage combos
        self._alerted_resources: set[str] = set()  # Track alerted resource issues
        self._alerted_proxies: set[str] = set()  # Track alerted proxy issues

    def check_stuck(
        self,
        task_id: str,
        stage: str,
        stage_start: datetime,
    ) -> Optional[Alert]:
        """Check if current task/stage is stuck.

        Returns Alert if stuck, None otherwise.
        Uses stage-specific thresholds from STAGE_THRESHOLDS.

        Args:
            task_id: The task identifier.
            stage: Current pipeline stage name.
            stage_start: When the current stage started.

        Returns:
            Alert if the task/stage is stuck, None otherwise.
        """
        # Get threshold for this stage (default to overall threshold)
        threshold_mins = self.STAGE_THRESHOLDS.get(stage, self.STUCK_THRESHOLD_MINS)

        elapsed = datetime.now() - stage_start
        elapsed_mins = elapsed.total_seconds() / 60

        if elapsed_mins < threshold_mins:
            return None

        # Create unique key for deduplication
        alert_key = f"{task_id}:{stage}"
        if alert_key in self._alerted_tasks:
            return None

        # Mark as alerted
        self._alerted_tasks.add(alert_key)

        # Determine severity based on how much over threshold
        if elapsed_mins > threshold_mins * 2:
            severity: Literal["INFO", "WARN", "ERROR"] = "ERROR"
        else:
            severity = "WARN"

        return Alert(
            severity=severity,
            category="STUCK_TASK",
            message=(
                f"Task {task_id} stuck in stage '{stage}' for "
                f"{elapsed_mins:.1f} minutes (threshold: {threshold_mins} min)"
            ),
            task_id=task_id,
            details={
                "stage": stage,
                "elapsed_mins": round(elapsed_mins, 1),
                "threshold_mins": threshold_mins,
                "started_at": stage_start.isoformat(),
            },
            action=(
                f"Check orchestrator logs for {task_id}. "
                f"May need manual intervention or task cancellation. "
                f"Run: hc queue show {task_id}"
            ),
        )

    def check_resources(self) -> list[Alert]:
        """Check for resource issues.

        Checks:
        - Root partition (/) disk usage
        - /tmp partition disk usage (if separate)

        Returns:
            List of alerts for any resource issues detected.
        """
        alerts: list[Alert] = []

        # Check root partition
        root_alert = self._check_disk("/", "root")
        if root_alert:
            alerts.append(root_alert)

        # Check /tmp partition (may be same as root on some systems)
        tmp_alert = self._check_disk("/tmp", "tmp")
        if tmp_alert:
            alerts.append(tmp_alert)

        return alerts

    def _check_disk(self, path: str, label: str) -> Optional[Alert]:
        """Check disk usage for a specific path.

        Args:
            path: Filesystem path to check.
            label: Human-readable label for the path.

        Returns:
            Alert if disk usage exceeds thresholds, None otherwise.
        """
        try:
            usage = shutil.disk_usage(path)
            usage_percent = (usage.used / usage.total) * 100
        except (OSError, PermissionError) as e:
            # Can't check this path - create info alert only once
            alert_key = f"disk:{label}:error"
            if alert_key in self._alerted_resources:
                return None
            self._alerted_resources.add(alert_key)
            return Alert(
                severity="INFO",
                category="RESOURCE",
                message=f"Cannot check disk usage for {path}: {e}",
                details={"path": path, "error": str(e)},
            )

        # Determine alert level
        if usage_percent >= self.DISK_CRITICAL_THRESHOLD:
            severity: Literal["INFO", "WARN", "ERROR"] = "ERROR"
            threshold = self.DISK_CRITICAL_THRESHOLD
        elif usage_percent >= self.DISK_WARN_THRESHOLD:
            severity = "WARN"
            threshold = self.DISK_WARN_THRESHOLD
        else:
            # No alert needed - clear any previous alerts for this path
            self._alerted_resources.discard(f"disk:{label}")
            return None

        # Check for duplicate alerts
        alert_key = f"disk:{label}"
        if alert_key in self._alerted_resources:
            return None
        self._alerted_resources.add(alert_key)

        # Calculate free space in GB
        free_gb = usage.free / (1024**3)

        return Alert(
            severity=severity,
            category="RESOURCE",
            message=(
                f"Disk usage on {path} ({label}) is {usage_percent:.1f}% "
                f"(threshold: {threshold}%). Free: {free_gb:.1f} GB"
            ),
            details={
                "path": path,
                "label": label,
                "usage_percent": round(usage_percent, 1),
                "free_gb": round(free_gb, 1),
                "total_gb": round(usage.total / (1024**3), 1),
                "threshold": threshold,
            },
            action=(
                "Free up disk space immediately. "
                "Run: docker system prune, rm temp files, or expand storage. "
                "Pipeline will fail if disk reaches 85%."
                if severity == "WARN"
                else "CRITICAL: Pipeline blocked. Free disk space NOW. "
                "Run: df -h; docker system prune -af; "
                "find /tmp -type f -mtime +1 -delete"
            ),
        )

    def check_proxies(self) -> list[Alert]:
        """Check proxy health.

        Tests TCP connectivity to key proxies (flash, pro, opus).
        Does not make actual API calls - just verifies port is open.

        Returns:
            List of alerts for unresponsive proxies.
        """
        alerts: list[Alert] = []

        for proxy_name in self.KEY_PROXIES:
            proxy_config = PROXIES.get(proxy_name)
            if not proxy_config:
                continue

            port = proxy_config.port
            is_up = self._check_port("localhost", port)

            if is_up:
                # Proxy is responding - clear any previous alerts
                self._alerted_proxies.discard(proxy_name)
                continue

            # Check for duplicate alerts
            if proxy_name in self._alerted_proxies:
                continue
            self._alerted_proxies.add(proxy_name)

            alerts.append(
                Alert(
                    severity="ERROR",
                    category="PROXY",
                    message=(
                        f"Proxy HC-{proxy_name.capitalize()} (port {port}) "
                        "is not responding"
                    ),
                    details={
                        "proxy": proxy_name,
                        "port": port,
                        "base_url": proxy_config.base_url,
                    },
                    action=(
                        f"Check if HC-{proxy_name.capitalize()} is running. "
                        f"Start with: ./HC-Proxies/start-{proxy_name}.sh "
                        f"or verify port {port} is not blocked."
                    ),
                )
            )

        return alerts

    def _check_port(self, host: str, port: int) -> bool:
        """Check if a port is open and accepting connections.

        Args:
            host: Hostname to check.
            port: Port number to check.

        Returns:
            True if port is open, False otherwise.
        """
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.PROXY_TIMEOUT_SECS)
                result = sock.connect_ex((host, port))
                return result == 0
        except (socket.error, socket.timeout):
            return False

    def alert_inbox(self, alert: Alert) -> None:
        """Write alert to INBOX.md for HD visibility.

        Format follows the InboxWriter standard from orchestrator/hd/inbox_writer.py.
        Uses streaming read for memory efficiency with large files.

        Args:
            alert: The alert to write to INBOX.md.
        """
        try:
            now = datetime.now()
            date_str = now.strftime("%Y-%m-%d")
            time_str = now.strftime("%H:%M")

            # Generate unique message ID for reliable archival (B4.1 consistency)
            msg_id = uuid.uuid4().hex[:8]

            # Build entry content with msg-id header
            lines = [
                f"<!-- msg-id: {msg_id} -->",
                f"### [WATCHDOG_{alert.category}] {time_str}",
                f"**Severity:** {alert.severity}",
            ]

            if alert.task_id:
                lines.append(f"**Task:** {alert.task_id}")

            lines.append(f"**Message:** {alert.message}")

            if alert.details:
                # Format details as compact key-value pairs
                detail_parts = [f"{k}={v}" for k, v in alert.details.items()]
                lines.append(f"**Details:** {', '.join(detail_parts)}")

            if alert.action:
                lines.append(f"**Action:** {alert.action}")

            lines.append("")  # Trailing newline
            entry = "\n".join(lines)

            # Ensure file exists with header
            if not self.inbox_path.exists():
                self._create_inbox()

            # Stream-read file line by line for memory efficiency
            date_header = f"## {date_str}"
            file_lines: list[str] = []
            date_header_line_idx: int | None = None
            last_hr_line_idx: int | None = None

            with open(self.inbox_path, encoding="utf-8") as f:
                for idx, line in enumerate(f):
                    file_lines.append(line)
                    line_stripped = line.rstrip("\n").strip()

                    # Track date header position (first match)
                    # Normalize whitespace for robust matching
                    if date_header_line_idx is None and line_stripped == date_header:
                        date_header_line_idx = idx

                    # Track horizontal rule position (last match before content)
                    # HR patterns: "---", "***", "___" (3+ chars), per Markdown spec
                    if self._is_horizontal_rule(line_stripped):
                        # Only track HR in header area (before first ## date section)
                        if date_header_line_idx is None:
                            last_hr_line_idx = idx

            # Build new content based on what we found
            new_lines = self._build_inbox_content(
                file_lines=file_lines,
                entry=entry,
                date_header=date_header,
                date_header_line_idx=date_header_line_idx,
                last_hr_line_idx=last_hr_line_idx,
            )

            self.inbox_path.write_text("".join(new_lines))

        except (OSError, IOError):
            # Silently fail - watchdog should not crash the daemon
            pass

    def _is_horizontal_rule(self, line: str) -> bool:
        """Check if a line is a Markdown horizontal rule.

        Matches: ---, ***, ___ (3 or more of same char, with optional spaces).

        Args:
            line: Line content (already stripped of leading/trailing whitespace).

        Returns:
            True if line is a valid horizontal rule.
        """
        if len(line) < 3:
            return False
        # Remove spaces (HR can have spaces between chars like "- - -")
        chars_only = line.replace(" ", "")
        if len(chars_only) < 3:
            return False
        # Must be all same character: -, *, or _
        first_char = chars_only[0]
        return first_char in "-*_" and all(c == first_char for c in chars_only)

    def _build_inbox_content(
        self,
        file_lines: list[str],
        entry: str,
        date_header: str,
        date_header_line_idx: int | None,
        last_hr_line_idx: int | None,
    ) -> list[str]:
        """Build new INBOX content with entry inserted at correct position.

        Strategy (priority order):
        1. If date header exists: insert after it
        2. If HR exists in header: add new date section after HR
        3. Fallback: append with date section at end

        Args:
            file_lines: Current file content as list of lines.
            entry: Formatted alert entry to insert.
            date_header: Date header string (## YYYY-MM-DD).
            date_header_line_idx: Index of existing date header or None.
            last_hr_line_idx: Index of last HR in header area or None.

        Returns:
            New file content as list of lines.
        """
        if date_header_line_idx is not None:
            # Insert entry after date header line
            insert_idx = date_header_line_idx + 1
            return (
                file_lines[:insert_idx]
                + ["\n", entry]
                + file_lines[insert_idx:]
            )

        if last_hr_line_idx is not None:
            # Add new date section after horizontal rule
            insert_idx = last_hr_line_idx + 1
            return (
                file_lines[:insert_idx]
                + ["\n", date_header + "\n", "\n", entry]
                + file_lines[insert_idx:]
            )

        # Fallback: append at end with new date section
        # Ensure proper spacing before new content
        result = list(file_lines)
        if result and not result[-1].endswith("\n"):
            result[-1] += "\n"
        result.extend(["\n", date_header + "\n", "\n", entry])
        return result

    def _create_inbox(self) -> None:
        """Create INBOX.md with standard header."""
        header = """# INBOX

System messages from H-Conductor to HD (Product Owner).

---
"""
        self.inbox_path.parent.mkdir(parents=True, exist_ok=True)
        self.inbox_path.write_text(header)

    def run_checks(
        self,
        current_task_id: Optional[str] = None,
        current_stage: Optional[str] = None,
        stage_start: Optional[datetime] = None,
    ) -> list[Alert]:
        """Run all watchdog checks.

        This is the main entry point for daemon integration.
        Runs stuck task check (if task info provided), resource checks,
        and proxy health checks.

        Args:
            current_task_id: ID of currently executing task (optional).
            current_stage: Current pipeline stage (optional).
            stage_start: When current stage started (optional).

        Returns:
            List of all alerts generated (also written to INBOX.md).
        """
        alerts: list[Alert] = []

        # Check stuck task (only if task info provided)
        if current_task_id and current_stage and stage_start:
            stuck_alert = self.check_stuck(current_task_id, current_stage, stage_start)
            if stuck_alert:
                alerts.append(stuck_alert)

        # Check resources
        resource_alerts = self.check_resources()
        alerts.extend(resource_alerts)

        # Check proxies
        proxy_alerts = self.check_proxies()
        alerts.extend(proxy_alerts)

        # Write all alerts to INBOX.md
        for alert in alerts:
            self.alert_inbox(alert)

        return alerts

    def clear_task_alerts(self, task_id: str) -> None:
        """Clear alert tracking for a completed task.

        Call this when a task completes (success or failure) to allow
        future alerts for the same task ID if it's retried.

        Args:
            task_id: The task identifier to clear.
        """
        # Clear all stage alerts for this task
        keys_to_remove = [key for key in self._alerted_tasks if key.startswith(f"{task_id}:")]
        for key in keys_to_remove:
            self._alerted_tasks.discard(key)

    def clear_resource_alerts(self) -> None:
        """Clear all resource alert tracking.

        Call this after user acknowledges resource issues or after
        cleanup operations to re-enable alerting.
        """
        self._alerted_resources.clear()

    def clear_proxy_alerts(self) -> None:
        """Clear all proxy alert tracking.

        Call this after proxies are restarted to re-enable alerting.
        """
        self._alerted_proxies.clear()

    def reset(self) -> None:
        """Reset all alert tracking.

        Use with caution - typically only needed for testing or
        after major system recovery.
        """
        self._alerted_tasks.clear()
        self._alerted_resources.clear()
        self._alerted_proxies.clear()
