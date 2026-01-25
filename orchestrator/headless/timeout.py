"""
Hard timeout implementation per ADR-013.

Kills orchestrator process after configurable timeout.
Reads configuration from context.yaml.
"""
import os
import signal
import threading
import logging
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import yaml

from .specs import DEFAULT_HARD_TIMEOUT_MINS, DEFAULT_STAGE_TIMEOUT_MINS


class TimeoutError(Exception):
    """Raised when execution exceeds the hard timeout."""
    pass


def cleanup_process_tree(
    pid: int,
    timeout: float = 5.0,
) -> None:
    """Send SIGTERM to process group, fallback to SIGKILL after timeout.

    Args:
        pid: PID of the process (group leader).
        timeout: Grace period in seconds before SIGKILL.
    """
    if os.name == 'nt':
        # Simple fallback for Windows
        try:
            import subprocess
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)],
                           capture_output=True, check=False)
        except Exception as e:
            logging.debug(f"Failed to kill process tree on Windows: {e}")
        return

    # POSIX cleanup
    try:
        pgid = os.getpgid(pid)
    except (ProcessLookupError, PermissionError):
        # Process already gone or we don't have permission
        return
    except Exception as e:
        logging.debug(f"Failed to get pgid for {pid}: {e}")
        # Fallback to just the pid if pgid fails
        pgid = pid

    try:
        # Send SIGTERM to process group
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    except Exception as e:
        logging.debug(f"Failed to send SIGTERM to pgid {pgid}: {e}")

    # Wait for processes to exit
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            # Check if any process in the group still exists
            # os.kill(pid, 0) checks if process exists
            os.kill(pid, 0)
            time.sleep(0.1)
        except (ProcessLookupError, PermissionError):
            # Lead process is gone
            return

    # Fallback to SIGKILL
    try:
        os.killpg(pgid, signal.SIGKILL)
        logging.warning(f"Sent SIGKILL to process group {pgid} after {timeout}s grace period")
    except (ProcessLookupError, PermissionError):
        pass
    except Exception as e:
        logging.debug(f"Failed to send SIGKILL to pgid {pgid}: {e}")


class ExecutionTimeout:
    """Manages hard timeout for orchestrator execution per ADR-013.

    Configuration in context.yaml:
    ```yaml
    execution:
      hard_timeout_mins: 60      # Kill process after 60 min total
      stage_timeout_mins: 15     # Escalate after 15 min per stage
      retry_timeout_mins: 5      # Per-retry timeout for TDD
    ```
    """

    def __init__(
        self,
        context_path: Optional[Path] = None,
        hard_timeout_mins: Optional[int] = None,
        stage_timeout_mins: Optional[int] = None,
        on_timeout: Optional[Callable[[], None]] = None,
    ):
        self.context_path = context_path or Path(".claude/context.yaml")
        self._config = self._load_config()

        # Override with explicit params if provided
        self.hard_timeout_mins = hard_timeout_mins or self._config.get(
            "hard_timeout_mins", DEFAULT_HARD_TIMEOUT_MINS
        )
        self.stage_timeout_mins = stage_timeout_mins or self._config.get(
            "stage_timeout_mins", DEFAULT_STAGE_TIMEOUT_MINS
        )
        self.on_timeout = on_timeout

        self._timer: Optional[threading.Timer] = None
        self._stage_timer: Optional[threading.Timer] = None
        self._current_stage: Optional[str] = None
        self._timed_out = False

    def _load_config(self) -> Dict[str, Any]:
        """Load execution config from context.yaml."""
        if not self.context_path.exists():
            return {}

        try:
            content = yaml.safe_load(self.context_path.read_text(encoding="utf-8"))
            return content.get("execution", {}) if content else {}
        except (yaml.YAMLError, OSError) as e:
            logging.warning(f"Failed to load timeout config: {e}")
            return {}

    def _handle_timeout(self) -> None:
        """Handle hard timeout - kill the process."""
        self._timed_out = True
        logging.critical(
            f"Hard timeout reached ({self.hard_timeout_mins} min). "
            f"Killing process."
        )

        # Call custom handler if provided
        if self.on_timeout:
            try:
                self.on_timeout()
            except Exception as e:
                logging.error(f"Timeout handler failed: {e}")

        # Kill current process group
        cleanup_process_tree(os.getpid())

    def _handle_stage_timeout(self) -> None:
        """Handle stage timeout - log warning but don't kill."""
        logging.warning(
            f"Stage timeout ({self.stage_timeout_mins} min) for stage: "
            f"{self._current_stage}. Stage may be stuck."
        )

    def start(self) -> None:
        """Start the hard timeout timer."""
        if self._timer:
            self._timer.cancel()

        timeout_secs = self.hard_timeout_mins * 60
        self._timer = threading.Timer(timeout_secs, self._handle_timeout)
        self._timer.daemon = True
        self._timer.start()

        logging.info(
            f"Execution timeout started: {self.hard_timeout_mins} min "
            f"(kill at {timeout_secs}s)"
        )

    def start_stage(self, stage_name: str) -> None:
        """Start stage timeout timer."""
        self.stop_stage()  # Cancel any existing stage timer

        self._current_stage = stage_name
        timeout_secs = self.stage_timeout_mins * 60
        self._stage_timer = threading.Timer(timeout_secs, self._handle_stage_timeout)
        self._stage_timer.daemon = True
        self._stage_timer.start()

        logging.debug(f"Stage timeout started for {stage_name}: {self.stage_timeout_mins} min")

    def stop_stage(self) -> None:
        """Stop the current stage timeout timer."""
        if self._stage_timer:
            self._stage_timer.cancel()
            self._stage_timer = None
        self._current_stage = None

    def stop(self) -> None:
        """Stop all timeout timers."""
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.stop_stage()
        logging.debug("Execution timeout stopped")

    @property
    def timed_out(self) -> bool:
        """Check if execution timed out."""
        return self._timed_out

    def remaining_secs(self) -> Optional[float]:
        """Get remaining time in seconds, if timer is running."""
        if not self._timer or not self._timer.is_alive():
            return None
        # Note: Timer doesn't expose remaining time directly
        # This is an approximation based on when timer was created
        return None  # Cannot accurately determine

    def __enter__(self) -> "ExecutionTimeout":
        self.start()
        return self

    def __exit__(
        self,
        exc_type: Optional[type],
        exc_val: Optional[BaseException],
        exc_tb: Optional[object],
    ) -> None:
        self.stop()