"""Session management - READ ONLY from daemon state.

Per architecture: Daemon is single writer, SessionManager only reads.
Generates request_id per proxy call for activity correlation.
"""

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

DAEMON_STATE_FILE = ".claude/daemon-state.json"
DAEMON_HEARTBEAT_FILE = ".claude/daemon-heartbeat.json"


@dataclass
class SessionContext:
    """Session context for activity correlation."""
    execution_id: Optional[str] = None
    task_id: Optional[str] = None
    request_id: Optional[str] = None


def generate_request_id() -> str:
    """Generate unique request ID for proxy calls."""
    return f"req_{uuid.uuid4().hex[:12]}"


class SessionManager:
    """Read-only session manager - reads from daemon state files."""

    def __init__(self, project_root: Optional[Path] = None):
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self._daemon_state_file = self.project_root / DAEMON_STATE_FILE
        self._heartbeat_file = self.project_root / DAEMON_HEARTBEAT_FILE

    def get_context(self) -> SessionContext:
        """Get current session context from daemon state."""
        ctx = SessionContext()

        # Read from daemon state (single source of truth)
        if self._daemon_state_file.exists():
            try:
                data = json.loads(self._daemon_state_file.read_text())
                ctx.execution_id = data.get("current_task")
                ctx.task_id = data.get("current_activation")
            except (json.JSONDecodeError, OSError):
                pass

        return ctx

    def new_request_id(self) -> str:
        """Generate new request ID for a proxy call."""
        return generate_request_id()

    def get_context_with_request(self) -> SessionContext:
        """Get context with a fresh request_id."""
        ctx = self.get_context()
        ctx.request_id = self.new_request_id()
        return ctx

    def is_daemon_running(self) -> bool:
        """Check if daemon is running based on heartbeat."""
        import time
        if not self._heartbeat_file.exists():
            return False
        try:
            data = json.loads(self._heartbeat_file.read_text())
            last_beat = data.get("last_heartbeat", 0)
            # Consider dead if no heartbeat in 2 minutes
            return (time.time() - last_beat) < 120
        except (json.JSONDecodeError, OSError):
            return False


# Singleton
_manager: Optional[SessionManager] = None


def get_session_manager(project_root: Optional[Path] = None) -> SessionManager:
    """Get global session manager."""
    global _manager
    if _manager is None:
        _manager = SessionManager(project_root)
    return _manager


def reset_session_manager() -> None:
    """Reset singleton (for testing)."""
    global _manager
    _manager = None
