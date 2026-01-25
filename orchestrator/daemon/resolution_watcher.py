"""ResolutionWatcher for detecting new resolutions in RESOLUTIONS.json.

Per ADR-026: The daemon watches RESOLUTIONS.json for new entries and calls
a callback when new resolutions are detected. This enables the retry-on-resolve
flow where HD resolves an escalation and the daemon automatically retries
the blocked task.
"""

import json
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Set


@dataclass
class Resolution:
    """Parsed resolution from RESOLUTIONS.json."""
    esc_id: str
    task_id: str
    resolution: str
    resolved_by: str
    resolved_at: str
    spec_updated: Optional[str] = None
    retry_requested: bool = True


class ResolutionWatcher:
    """Watches RESOLUTIONS.json for new resolutions.

    Polls the file at a configurable interval (default 5 seconds) and calls
    the on_resolution callback when new entries are detected.

    Uses a set of processed esc_ids to avoid re-processing the same resolution.
    """

    DEFAULT_PATH = ".claude/PM/RESOLUTIONS.json"

    def __init__(
        self,
        resolutions_path: Optional[str] = None,
        on_resolution: Optional[Callable[[Resolution], None]] = None,
        poll_interval: float = 5.0,
    ):
        """Initialize the ResolutionWatcher.

        Args:
            resolutions_path: Path to RESOLUTIONS.json. Defaults to .claude/PM/RESOLUTIONS.json
            on_resolution: Callback function called with Resolution dataclass on new entry
            poll_interval: How often to check for new resolutions (seconds)
        """
        self.resolutions_path = Path(resolutions_path or self.DEFAULT_PATH)
        self.on_resolution = on_resolution
        self.poll_interval = poll_interval
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._processed_ids: Set[str] = set()

    def start(self) -> None:
        """Start the watcher thread."""
        self._stop_event.clear()
        # Load existing resolutions to avoid reprocessing on startup
        self._load_existing_ids()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the watcher thread."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=self.poll_interval + 1)

    def _load_existing_ids(self) -> None:
        """Load existing resolution IDs to avoid reprocessing on startup."""
        if not self.resolutions_path.exists():
            return

        try:
            data = json.loads(self.resolutions_path.read_text())
            self._processed_ids = set(data.keys())
        except (json.JSONDecodeError, OSError):
            pass

    def _get_mtime(self) -> Optional[float]:
        """Get file modification time, or None if file doesn't exist."""
        try:
            if self.resolutions_path.exists():
                return os.path.getmtime(self.resolutions_path)
        except (OSError, FileNotFoundError):
            pass
        return None

    def _run(self) -> None:
        """Main watcher loop."""
        last_mtime = self._get_mtime()

        while not self._stop_event.is_set():
            current_mtime = self._get_mtime()

            # Check if file was modified
            if current_mtime is not None and current_mtime != last_mtime:
                last_mtime = current_mtime
                self._process_new_resolutions()

            # Use shorter sleep intervals to allow faster stop
            remaining = self.poll_interval
            while remaining > 0 and not self._stop_event.is_set():
                sleep_time = min(0.5, remaining)
                time.sleep(sleep_time)
                remaining -= sleep_time

    def _process_new_resolutions(self) -> None:
        """Process any new resolutions in the file."""
        if not self.resolutions_path.exists():
            return

        try:
            data = json.loads(self.resolutions_path.read_text())
        except (json.JSONDecodeError, OSError):
            return

        for esc_id, record in data.items():
            if esc_id in self._processed_ids:
                continue

            # Mark as processed immediately to avoid duplicate callbacks
            self._processed_ids.add(esc_id)

            # Only process if retry_requested is True
            if not record.get("retry_requested", False):
                continue

            # Build Resolution dataclass
            resolution = Resolution(
                esc_id=esc_id,
                task_id=record.get("task_id", "UNKNOWN"),
                resolution=record.get("resolution", ""),
                resolved_by=record.get("resolved_by", "unknown"),
                resolved_at=record.get("resolved_at", ""),
                spec_updated=record.get("spec_updated"),
                retry_requested=record.get("retry_requested", True),
            )

            # Call the callback
            if self.on_resolution:
                try:
                    self.on_resolution(resolution)
                except Exception as e:
                    # Log but don't crash the watcher
                    import logging
                    logging.getLogger(__name__).error(
                        f"Error in on_resolution callback for {esc_id}: {e}"
                    )

    def mark_processed(self, esc_id: str) -> None:
        """Manually mark a resolution as processed.

        Useful for marking resolutions that were processed through other means
        (e.g., loaded from state file on restart).
        """
        self._processed_ids.add(esc_id)

    def get_processed_count(self) -> int:
        """Get the number of processed resolutions."""
        return len(self._processed_ids)
