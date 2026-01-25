"""Integration tests for CLI daemon commands.

Tests the `hc daemon start`, `hc daemon stop`, and `hc daemon status` commands
using real CLI invocation (no mocking) and real file operations.

Task W4-002: Create test_cli_daemon.py
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.fixture
def temp_project(tmp_path):
    """Create temporary project structure with daemon files."""
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir(parents=True)

    pm_dir = claude_dir / "PM"
    pm_dir.mkdir(parents=True)

    ssot_dir = pm_dir / "SSoT"
    ssot_dir.mkdir(parents=True)

    # Create minimal NORTHSTAR.md
    northstar = ssot_dir / "NORTHSTAR.md"
    northstar.write_text("# NORTHSTAR\n\n## Goals\n- Test goal\n")

    # Create RESOLUTIONS.json
    resolutions = pm_dir / "RESOLUTIONS.json"
    resolutions.write_text("{}")

    pid_file = claude_dir / "daemon.pid"
    state_file = claude_dir / "daemon-state.json"
    heartbeat_file = claude_dir / "daemon-heartbeat.json"
    processed_file = claude_dir / "daemon-processed.json"

    return {
        "root": tmp_path,
        "claude_dir": claude_dir,
        "pm_dir": pm_dir,
        "northstar": northstar,
        "resolutions": resolutions,
        "pid_file": pid_file,
        "state_file": state_file,
        "heartbeat_file": heartbeat_file,
        "processed_file": processed_file,
    }


def run_cli(*args, cwd=None, timeout=5):
    """Run the CLI command via subprocess.

    Args:
        *args: CLI arguments
        cwd: Working directory for command
        timeout: Command timeout in seconds

    Returns:
        CompletedProcess with stdout, stderr, returncode
    """
    # Get the project root (parent of orchestrator directory)
    project_root = Path(__file__).parent.parent.parent.resolve()

    cmd = [sys.executable, "-m", "orchestrator.cli"] + list(args)

    # Set PYTHONPATH to include project root
    env = os.environ.copy()
    env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

    try:
        result = subprocess.run(
            cmd,
            cwd=cwd or project_root,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
        )
        return result
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=-1,
            stdout="",
            stderr="Command timed out",
        )


def is_process_running(pid: int) -> bool:
    """Check if a process is running."""
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


class TestDaemonStartCommand:
    """Test `hc daemon start` command."""

    def test_daemon_start_creates_pid_file(self, temp_project):
        """Test daemon start creates PID file in foreground mode."""
        # Start daemon in foreground with immediate stop
        # Use subprocess.Popen to start and then terminate
        project_root = Path(__file__).parent.parent.parent.resolve()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

        cmd = [
            sys.executable,
            "-m",
            "orchestrator.cli",
            "daemon",
            "start",
            "--foreground",
            "--northstar",
            str(temp_project["northstar"]),
        ]

        # Start process
        proc = subprocess.Popen(
            cmd,
            cwd=temp_project["root"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Wait briefly for daemon to initialize
        time.sleep(1)

        # Check PID file was created
        assert temp_project["pid_file"].exists()
        pid = int(temp_project["pid_file"].read_text().strip())
        assert pid == proc.pid
        assert is_process_running(pid)

        # Stop daemon gracefully
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)

        # PID file should be cleaned up
        assert not temp_project["pid_file"].exists()

    def test_daemon_start_already_running(self, temp_project):
        """Test daemon start when already running returns error."""
        # Create a fake PID file with current process (simulates running daemon)
        temp_project["pid_file"].write_text(str(os.getpid()))

        # Try to start daemon
        result = run_cli(
            "daemon",
            "start",
            "--foreground",
            "--northstar",
            str(temp_project["northstar"]),
            cwd=temp_project["root"],
        )

        # Should fail with already running error
        assert result.returncode == 1
        assert "already running" in result.stdout.lower() or "error" in result.stdout.lower()

        # Cleanup
        temp_project["pid_file"].unlink()

    def test_daemon_start_with_stale_pid_file(self, temp_project):
        """Test daemon start cleans up stale PID file."""
        # Create stale PID file with non-existent PID
        temp_project["pid_file"].write_text("999999")

        # Start daemon in foreground with immediate stop
        project_root = Path(__file__).parent.parent.parent.resolve()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

        cmd = [
            sys.executable,
            "-m",
            "orchestrator.cli",
            "daemon",
            "start",
            "--foreground",
            "--northstar",
            str(temp_project["northstar"]),
        ]

        proc = subprocess.Popen(
            cmd,
            cwd=temp_project["root"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Wait briefly
        time.sleep(1)

        # Should have replaced stale PID file
        assert temp_project["pid_file"].exists()
        new_pid = int(temp_project["pid_file"].read_text().strip())
        assert new_pid == proc.pid
        assert new_pid != 999999

        # Cleanup
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)


class TestDaemonStopCommand:
    """Test `hc daemon stop` command."""

    def test_daemon_stop_when_not_running(self, temp_project):
        """Test daemon stop when daemon is not running."""
        # Ensure no PID file exists
        temp_project["pid_file"].unlink(missing_ok=True)

        # Run stop command
        result = run_cli("daemon", "stop", cwd=temp_project["root"])

        # Should succeed with "not running" message
        assert result.returncode == 0
        assert "not running" in result.stdout.lower() or "stopped" in result.stdout.lower()

    def test_daemon_stop_removes_pid_file(self, temp_project):
        """Test daemon stop removes PID file when stopping running daemon."""
        # Start daemon in foreground
        project_root = Path(__file__).parent.parent.parent.resolve()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

        cmd = [
            sys.executable,
            "-m",
            "orchestrator.cli",
            "daemon",
            "start",
            "--foreground",
            "--northstar",
            str(temp_project["northstar"]),
        ]

        proc = subprocess.Popen(
            cmd,
            cwd=temp_project["root"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Wait for daemon to start
        time.sleep(1)
        assert temp_project["pid_file"].exists()
        pid = int(temp_project["pid_file"].read_text().strip())

        # Stop daemon using CLI command
        result = run_cli("daemon", "stop", cwd=temp_project["root"])

        # Should succeed
        assert result.returncode == 0
        assert "stopped" in result.stdout.lower()

        # Wait for process to terminate
        proc.wait(timeout=5)

        # PID file should be removed
        time.sleep(0.5)  # Brief delay for cleanup
        assert not temp_project["pid_file"].exists()
        assert not is_process_running(pid)

    def test_daemon_stop_with_stale_pid_file(self, temp_project):
        """Test daemon stop with stale PID file (process not running)."""
        # Create stale PID file
        temp_project["pid_file"].write_text("999999")

        # Run stop command
        result = run_cli("daemon", "stop", cwd=temp_project["root"])

        # Should succeed with "not running" message
        assert result.returncode == 0
        assert "not running" in result.stdout.lower() or "stopped" in result.stdout.lower()


class TestDaemonStatusCommand:
    """Test `hc daemon status` command."""

    def test_daemon_status_shows_stopped(self, temp_project):
        """Test daemon status when daemon is not running."""
        # Ensure no PID file exists
        temp_project["pid_file"].unlink(missing_ok=True)

        # Run status command
        result = run_cli("daemon", "status", cwd=temp_project["root"])

        # Should succeed and show stopped
        assert result.returncode == 0
        assert "stopped" in result.stdout.lower()
        assert "running" not in result.stdout.lower() or "not running" in result.stdout.lower()

    def test_daemon_status_shows_running(self, temp_project):
        """Test daemon status when daemon is running."""
        # Start daemon in foreground
        project_root = Path(__file__).parent.parent.parent.resolve()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

        cmd = [
            sys.executable,
            "-m",
            "orchestrator.cli",
            "daemon",
            "start",
            "--foreground",
            "--northstar",
            str(temp_project["northstar"]),
        ]

        proc = subprocess.Popen(
            cmd,
            cwd=temp_project["root"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Wait for daemon to start
        time.sleep(1)

        try:
            # Run status command
            result = run_cli("daemon", "status", cwd=temp_project["root"])

            # Should succeed and show running
            assert result.returncode == 0
            assert "running" in result.stdout.lower()

            # Should show PID
            pid = int(temp_project["pid_file"].read_text().strip())
            assert str(pid) in result.stdout

        finally:
            # Cleanup: stop daemon
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5)

    def test_daemon_status_with_stale_pid_file(self, temp_project):
        """Test daemon status with stale PID file shows stopped."""
        # Create stale PID file
        temp_project["pid_file"].write_text("999999")

        # Run status command
        result = run_cli("daemon", "status", cwd=temp_project["root"])

        # Should succeed and show stopped (stale PID is detected)
        assert result.returncode == 0
        assert "stopped" in result.stdout.lower()


class TestDaemonCLIIntegration:
    """Test complete daemon lifecycle: start -> status -> stop."""

    def test_daemon_full_lifecycle(self, temp_project):
        """Test complete daemon workflow: start, check status, stop."""
        # Step 1: Status should show stopped
        result = run_cli("daemon", "status", cwd=temp_project["root"])
        assert result.returncode == 0
        assert "stopped" in result.stdout.lower()

        # Step 2: Start daemon in background (fork mode)
        # For testing, we use foreground mode with subprocess
        project_root = Path(__file__).parent.parent.parent.resolve()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

        cmd = [
            sys.executable,
            "-m",
            "orchestrator.cli",
            "daemon",
            "start",
            "--foreground",
            "--northstar",
            str(temp_project["northstar"]),
        ]

        proc = subprocess.Popen(
            cmd,
            cwd=temp_project["root"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Wait for daemon to start
        time.sleep(1)

        try:
            # Step 3: Status should show running
            result = run_cli("daemon", "status", cwd=temp_project["root"])
            assert result.returncode == 0
            assert "running" in result.stdout.lower()

            pid = int(temp_project["pid_file"].read_text().strip())
            assert str(pid) in result.stdout
            assert is_process_running(pid)

            # Step 4: Stop daemon
            result = run_cli("daemon", "stop", cwd=temp_project["root"])
            assert result.returncode == 0
            assert "stopped" in result.stdout.lower()

            # Wait for process to terminate
            proc.wait(timeout=5)

            # Step 5: Status should show stopped
            time.sleep(0.5)
            result = run_cli("daemon", "status", cwd=temp_project["root"])
            assert result.returncode == 0
            assert "stopped" in result.stdout.lower()
            assert not is_process_running(pid)
            assert not temp_project["pid_file"].exists()

        finally:
            # Cleanup: ensure daemon is stopped
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=5)
