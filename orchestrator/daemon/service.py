import json
import hashlib
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Set

from .watcher import NorthstarWatcher
from .detector import ActivationDetector
from .dispatcher import Dispatcher
from .dispatch_state import DispatchState
from .resolution_watcher import ResolutionWatcher, Resolution

DEFAULT_PID_FILE = ".claude/daemon.pid"
DEFAULT_STATE_FILE = ".claude/daemon-state.json"
DEFAULT_NORTHSTAR = ".claude/PM/SSoT/NORTHSTAR.md"
DEFAULT_RESOLUTIONS = ".claude/PM/RESOLUTIONS.json"
HEARTBEAT_FILE = ".claude/daemon-heartbeat.json"
HEARTBEAT_INTERVAL = 30  # ADR-007: 30s interval for HD visibility
PROCESSED_FILE = ".claude/daemon-processed.json"

# ADR-024: Timeout escalation thresholds (in seconds)
TIMEOUT_WARNING_THRESHOLD = 300  # 5 minutes
TIMEOUT_ESCALATION_THRESHOLD = 600  # 10 minutes
TIMEOUT_MARK_THRESHOLD = 900  # 15 minutes


class PidFileLock:
    """PID file locking to prevent multiple daemon instances."""

    def __init__(self, pid_file: str = DEFAULT_PID_FILE):
        self.pid_file = Path(pid_file)
        self._locked = False

    def acquire(self) -> bool:
        """Acquire PID lock. Returns False if another instance is running."""
        if self.pid_file.exists():
            try:
                old_pid = int(self.pid_file.read_text().strip())
                # Check if process is still running
                os.kill(old_pid, 0)
                return False  # Process exists, can't acquire
            except (ValueError, ProcessLookupError, PermissionError):
                # PID file is stale, remove it
                self.pid_file.unlink(missing_ok=True)

        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        self.pid_file.write_text(str(os.getpid()))
        self._locked = True
        return True

    def release(self):
        """Release PID lock."""
        if self._locked and self.pid_file.exists():
            try:
                current_pid = int(self.pid_file.read_text().strip())
                if current_pid == os.getpid():
                    self.pid_file.unlink(missing_ok=True)
            except (ValueError, OSError):
                pass
        self._locked = False

    def is_running(self) -> tuple[bool, int | None]:
        """Check if daemon is running. Returns (is_running, pid)."""
        if not self.pid_file.exists():
            return False, None
        try:
            pid = int(self.pid_file.read_text().strip())
            os.kill(pid, 0)
            return True, pid
        except (ValueError, ProcessLookupError, PermissionError):
            return False, None


class DaemonService:
    """Main daemon service with PID locking and crash recovery."""

    def __init__(
        self,
        pid_file: str = DEFAULT_PID_FILE,
        state_file: str = DEFAULT_STATE_FILE,
        northstar_path: str = DEFAULT_NORTHSTAR,
        resolutions_path: str = DEFAULT_RESOLUTIONS,
        queue_path: str = ".claude/queue.json",
        poll_interval: float = 30.0,
        enable_parallel_execution: bool = False,
    ):
        self.running = True
        self.stop_event = threading.Event()
        self._last_heartbeat = 0
        self.pid_lock = PidFileLock(pid_file)
        self.state_file = Path(state_file)
        self.northstar_path = Path(northstar_path)
        self.resolutions_path = Path(resolutions_path)
        self._queue_path = Path(queue_path)
        self.poll_interval = poll_interval
        self.state = {}
        # ADR-011: Parallel execution config (default: False for safety)
        self.enable_parallel_execution = enable_parallel_execution

        # Components for NORTHSTAR watching
        self.detector = ActivationDetector()
        self.dispatcher = self._create_dispatcher()
        self.watcher = None
        self._processed: Set[str] = set()
        self._processed_file = Path(PROCESSED_FILE)
        self._load_processed()

        # ADR-026: Resolution watcher for retry-on-resolve
        self.resolution_watcher = ResolutionWatcher(
            resolutions_path=str(self.resolutions_path),
            on_resolution=self._handle_resolution,
            poll_interval=5.0,  # 5 second poll interval per ADR-026
        )

    def _create_dispatcher(self) -> Dispatcher:
        """Create dispatcher with planning orchestrator if available.

        ADR-011: Passes enable_parallel_execution config to dispatcher.
        """
        try:
            from orchestrator.planning import PlanningOrchestrator
            planner = PlanningOrchestrator(
                output_dir=".claude/PM/TEMP",
                queue_path=".claude/queue.json",
                verbose=True,
            )
            return Dispatcher(
                planning_orchestrator=planner,
                enable_parallel_execution=self.enable_parallel_execution,
            )
        except ImportError:
            return Dispatcher(enable_parallel_execution=self.enable_parallel_execution)

    def _setup_signals(self):
        try:
            for sig in (signal.SIGTERM, signal.SIGINT):
                signal.signal(sig, lambda *_: self.stop())
        except (ValueError, RuntimeError):
            pass

    def _load_state(self) -> dict:
        """Load state from disk for crash recovery."""
        if not self.state_file.exists():
            return {}
        try:
            with self.state_file.open("r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_state(self):
        """Persist state to disk."""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        with self.state_file.open("w") as f:
            json.dump(self.state, f, indent=2)

    def recover_from_crash(self) -> dict | None:
        """Recover interrupted work from previous crash. Returns recovered state or None."""
        state = self._load_state()
        if not state:
            return None

        # Check if there was interrupted work
        if state.get("current_task") and state.get("status") == "running":
            return {
                "task_id": state.get("current_task"),
                "stage": state.get("current_stage"),
                "interrupted": True
            }
        return None

    def update_state(self, **kwargs):
        """Update daemon state and persist."""
        self.state.update(kwargs)
        self.state["last_updated"] = time.time()
        self._save_state()

    def clear_state(self):
        """Clear current task state (on completion)."""
        self.state.pop("current_task", None)
        self.state.pop("current_stage", None)
        self.state["status"] = "idle"
        self._save_state()

    def start(self) -> bool:
        """Start the daemon. Returns False if already running."""
        if not self.pid_lock.acquire():
            return False

        self._setup_signals()

        # Check for crash recovery
        recovered = self.recover_from_crash()
        if recovered:
            self.state["recovered_from"] = recovered

        self.state["status"] = "running"
        self.state["started_at"] = time.time()
        self._save_state()

        try:
            self.run()
        finally:
            self.pid_lock.release()
            self.clear_state()

        return True

    def stop(self):
        self.running = False
        self.stop_event.set()
        self._write_final_heartbeat()

    def _write_final_heartbeat(self):
        """Write final heartbeat on shutdown with stopped state."""
        heartbeat_path = Path(HEARTBEAT_FILE)
        try:
            data = {
                "last_heartbeat": time.time(),
                "pid": os.getpid(),
                "state": "stopped",
                "current_task": None,
                "last_dispatch": self.state.get("last_dispatch"),
                "last_dispatch_result": self.state.get("last_dispatch_result"),
            }
            with heartbeat_path.open("w") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    @classmethod
    def stop_running_daemon(cls, pid_file: str = DEFAULT_PID_FILE) -> bool:
        """Stop a running daemon by sending SIGTERM. Returns True if stopped."""
        lock = PidFileLock(pid_file)
        is_running, pid = lock.is_running()
        if not is_running or pid is None:
            return False
        try:
            os.kill(pid, signal.SIGTERM)
            # Wait briefly for graceful shutdown
            for _ in range(10):
                time.sleep(0.1)
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
            return True
        except (ProcessLookupError, PermissionError):
            return False

    @classmethod
    def get_status(cls, pid_file: str = DEFAULT_PID_FILE) -> dict:
        """Get daemon status."""
        lock = PidFileLock(pid_file)
        is_running, pid = lock.is_running()
        state_file = Path(DEFAULT_STATE_FILE)

        result = {"running": is_running, "pid": pid}

        if state_file.exists():
            try:
                with state_file.open() as f:
                    state = json.load(f)
                    result.update(state)
            except (json.JSONDecodeError, OSError):
                pass

        return result

    def _load_processed(self):
        """Load set of already-processed activation hashes."""
        if self._processed_file.exists():
            try:
                with self._processed_file.open() as f:
                    data = json.load(f)
                    self._processed = set(data.get("hashes", []))
            except (json.JSONDecodeError, OSError):
                self._processed = set()

    def _save_processed(self):
        """Persist processed activation hashes."""
        self._processed_file.parent.mkdir(parents=True, exist_ok=True)
        with self._processed_file.open("w") as f:
            json.dump({"hashes": list(self._processed)}, f)

    def _activation_hash(self, activation: dict) -> str:
        """Generate a stable hash for an activation to track processing.

        Includes source_file to differentiate activations with same description
        but different linked documents.
        """
        content = f"{activation.get('type', '')}:{activation.get('description', '')}:{activation.get('source_file', '')}"
        return hashlib.md5(content.encode()).hexdigest()[:12]

    def _on_northstar_change(self, file_path: str):
        """Callback when NORTHSTAR.md changes - detect and dispatch new activations."""
        try:
            content = Path(file_path).read_text()
        except OSError:
            return

        activations = self.detector.detect(content)
        new_count = 0

        for activation in activations:
            act_hash = self._activation_hash(activation)
            if act_hash in self._processed:
                continue

            # Mark as processed before dispatching
            self._processed.add(act_hash)
            self._save_processed()

            # Classify and dispatch
            desc = activation.get("description", "")
            if desc.startswith("PHASE-"):
                activation["type"] = "phase"

            self.update_state(
                current_activation=desc[:50],
                last_detection=time.time(),
            )

            result = self.dispatcher.dispatch(activation)
            new_count += 1

            self.update_state(
                last_dispatch=time.time(),
                last_dispatch_result=result,
            )

        if new_count > 0:
            self.update_state(activations_processed=new_count)

    def _handle_resolution(self, resolution: Resolution) -> None:
        """Handle a new resolution - retry blocked task (ADR-026).

        Called by ResolutionWatcher when a new resolution is detected in
        RESOLUTIONS.json. Finds the blocked task and resets it to open status.
        """
        task_id = resolution.task_id
        esc_id = resolution.esc_id

        # Log the resolution
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"Resolution {esc_id} -> Retrying task {task_id}")

        # Try to find and reset the blocked task in queue.json
        if not self._queue_path.exists():
            logger.warning(f"Resolution {esc_id} -> queue.json not found at {self._queue_path}")
            return

        try:
            with self._queue_path.open() as f:
                queue_data = json.load(f)

            tasks = queue_data.get("tasks", [])
            task_found = False

            for task in tasks:
                if task.get("id") == task_id and task.get("status") == "blocked":
                    task["status"] = "open"
                    task["resolution_esc_id"] = esc_id
                    task["resolution"] = resolution.resolution
                    if resolution.spec_updated:
                        task["spec_updated"] = resolution.spec_updated
                    task_found = True
                    break

            if task_found:
                # Atomic write back
                import tempfile
                import shutil
                tmp_fd, tmp_path = tempfile.mkstemp(
                    dir=self._queue_path.parent,
                    prefix=".queue_",
                    suffix=".tmp"
                )
                try:
                    with open(tmp_fd, 'w') as f:
                        json.dump(queue_data, f, indent=2)
                    shutil.move(tmp_path, self._queue_path)
                    logger.info(f"Resolution {esc_id} -> Task {task_id} reset to open")
                except Exception:
                    Path(tmp_path).unlink(missing_ok=True)
                    raise
            else:
                logger.warning(f"Resolution {esc_id} -> Task {task_id} not found or not blocked")

            self.update_state(
                last_resolution=time.time(),
                last_resolution_esc_id=esc_id,
                last_resolution_task_id=task_id,
            )

        except (json.JSONDecodeError, OSError) as e:
            logger.error(f"Resolution {esc_id} -> Error processing queue: {e}")

    def _should_write_heartbeat(self, now):
        return self._last_heartbeat == 0 or (now - self._last_heartbeat) >= HEARTBEAT_INTERVAL

    def _check_timeout_escalation(self, dispatch_state: DispatchState, now: float):
        """Check if current dispatch has exceeded timeout thresholds (ADR-024).

        Thresholds:
        - 5 min: Log warning to state
        - 10 min: Write escalation to user
        - 15 min: Mark as timed_out (no auto-kill)
        """
        elapsed_sec = now - dispatch_state.started_at
        escalation_key = f"escalation_{dispatch_state.task_id}"

        # Track what level we've already escalated to
        current_level = self.state.get(escalation_key, 0)

        if elapsed_sec >= TIMEOUT_MARK_THRESHOLD and current_level < 3:
            # 15 min: Mark as timed_out
            self.update_state(
                **{escalation_key: 3},
                timeout_status="timed_out",
                timeout_task=dispatch_state.task_id,
            )
            self._write_timeout_escalation(
                dispatch_state,
                level="TIMEOUT",
                message=f"Proxy call exceeded 15 minutes. Task: {dispatch_state.task_id}, "
                        f"Phase: {dispatch_state.phase}, Proxy: {dispatch_state.proxy}. "
                        "Consider checking the proxy server or killing the daemon.",
            )

        elif elapsed_sec >= TIMEOUT_ESCALATION_THRESHOLD and current_level < 2:
            # 10 min: Escalate to user
            self.update_state(**{escalation_key: 2})
            self._write_timeout_escalation(
                dispatch_state,
                level="WARNING",
                message=f"Proxy call running for 10+ minutes. Task: {dispatch_state.task_id}, "
                        f"Phase: {dispatch_state.phase}, Proxy: {dispatch_state.proxy}.",
            )

        elif elapsed_sec >= TIMEOUT_WARNING_THRESHOLD and current_level < 1:
            # 5 min: Log warning
            self.update_state(
                **{escalation_key: 1},
                long_running_warning=f"{dispatch_state.task_id} at {int(elapsed_sec)}s",
            )

    def _write_timeout_escalation(self, dispatch_state: DispatchState, level: str, message: str):
        """Write timeout escalation to ESCALATION.md (ADR-024)."""
        try:
            from orchestrator.hd.inbox_writer import InboxWriter
            writer = InboxWriter(".claude/PM/INBOX.md")
            writer.log(
                category="TIMEOUT" if level == "TIMEOUT" else "WARNING",
                content=message,
                action=f"Proxy Timeout: {dispatch_state.task_id}",
                user_escalation=True,
            )
        except Exception:
            pass  # Non-blocking: don't crash on write failures

    def _write_heartbeat(self):
        """Write daemon heartbeat for HD visibility (ADR-007, ADR-024).

        Includes current task info so HD can show status to user.
        ADR-024: Also includes current_dispatch with elapsed time for proxy visibility.
        """
        now = time.time()
        if self._should_write_heartbeat(now):
            heartbeat_path = Path(HEARTBEAT_FILE)
            heartbeat_path.parent.mkdir(parents=True, exist_ok=True)

            # ADR-024: Read current dispatch state for proxy visibility
            current_dispatch = None
            dispatch_state = DispatchState.load()
            if dispatch_state:
                elapsed_ms = int((now - dispatch_state.started_at) * 1000)
                timeout_in_ms = int((dispatch_state.timeout_at - now) * 1000) if dispatch_state.timeout_at else None
                current_dispatch = {
                    "task_id": dispatch_state.task_id,
                    "phase": dispatch_state.phase,
                    "proxy": dispatch_state.proxy,
                    "elapsed_ms": elapsed_ms,
                    "timeout_in_ms": timeout_in_ms,
                }
                # ADR-024: Check for timeout escalation
                self._check_timeout_escalation(dispatch_state, now)

            data = {
                "last_heartbeat": now,
                "pid": os.getpid(),
                "state": "running" if self.running else "stopped",
                "current_task": self.state.get("current_activation"),
                "last_dispatch": self.state.get("last_dispatch"),
                "last_dispatch_result": self.state.get("last_dispatch_result"),
                "current_dispatch": current_dispatch,  # ADR-024
            }
            try:
                with heartbeat_path.open("w") as f:
                    json.dump(data, f, indent=2)
            except OSError:
                pass  # Non-blocking: don't crash on write failures
            self._last_heartbeat = now

    def run(self):
        """Main daemon loop - watch NORTHSTAR and process activations."""
        # Create and start the NORTHSTAR watcher
        self.watcher = NorthstarWatcher(
            str(self.northstar_path),
            self._on_northstar_change,
            debounce_interval=1.0,
        )
        self.watcher.start()

        # ADR-026: Start resolution watcher
        self.resolution_watcher.start()

        # Do an initial scan on startup
        if self.northstar_path.exists():
            self._on_northstar_change(str(self.northstar_path))

        try:
            while self.running:
                self._write_heartbeat()
                if self.stop_event.wait(self.poll_interval):
                    break
        finally:
            if self.watcher:
                self.watcher.stop()
            # ADR-026: Stop resolution watcher
            self.resolution_watcher.stop()
            self.stop()
