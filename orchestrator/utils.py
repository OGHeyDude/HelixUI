"""Utility functions for the orchestrator."""
import logging
import os
import signal
import time
from pathlib import Path
from typing import Optional, Tuple, Union

logger = logging.getLogger(__name__)

def truncate_logs(
    output: str,
    max_chars: int = 5000,
    head_chars: int = 500,
    tail_chars: int = 4000,
) -> str:
    """Truncate log output keeping HEAD and TAIL.

    Strategy: Keep first N chars (HEAD) + last M chars (TAIL).
    Cut MIDDLE which typically has verbose traceback spam.
    Pytest summary is at TAIL so its preserved.

    Args:
        output: Raw output string
        max_chars: Maximum total chars (default 5000)
        head_chars: Chars to keep at start (default 500)
        tail_chars: Chars to keep at end (default 4000)

    Returns:
        Truncated string with marker if truncated
    """
    if len(output) <= max_chars:
        return output

    cut_chars = len(output) - head_chars - tail_chars
    marker = f"\n\n[...truncated {cut_chars} chars...]\n\n"
    return output[:head_chars] + marker + output[-tail_chars:]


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
            logger.debug(f"Failed to kill process tree on Windows: {e}")
        return

    # POSIX cleanup
    try:
        pgid = os.getpgid(pid)
    except (ProcessLookupError, PermissionError):
        # Process already gone or we don't have permission
        return
    except Exception as e:
        logger.debug(f"Failed to get pgid for {pid}: {e}")
        # Fallback to just the pid if pgid fails
        pgid = pid

    try:
        # Send SIGTERM to process group
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    except Exception as e:
        logger.debug(f"Failed to send SIGTERM to pgid {pgid}: {e}")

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
        logger.warning(f"Sent SIGKILL to process group {pgid} after {timeout}s grace period")
    except (ProcessLookupError, PermissionError):
        pass
    except Exception as e:
        logger.debug(f"Failed to send SIGKILL to pgid {pgid}: {e}")


def check_file_size(
    path: Union[str, Path],
    warn_kb: int = 50,
    error_kb: int = 100
) -> Tuple[bool, Optional[str]]:
    """Check if file size is within limits.

    Args:
        path: Path to file
        warn_kb: Warning threshold in KB (default 50)
        error_kb: Error threshold in KB (default 100)

    Returns:
        tuple (ok, message/warning)
    """
    p = Path(path)
    if not p.exists():
        return True, None

    try:
        size_bytes = p.stat().st_size
        size_kb = size_bytes / 1024

        if size_kb > error_kb:
            return False, f"File {path} is too large: {size_kb:.1f}KB (max {error_kb}KB). Please split it."
        if size_kb > warn_kb:
            return True, f"Warning: File {path} is large: {size_kb:.1f}KB"
        return True, None
    except OSError as e:
        # File size check failed - return honest failure, not false success
        logger.warning(f"Could not check file size for {path}: {e}")
        return False, f"File size check failed for {path}: {e}"
