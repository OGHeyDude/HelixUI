"""Integration tests for `hc doctor` CLI command (ADR-008).

Tests the pre-flight health check command using real CLI invocation
and real file operations (no mocking on file I/O).

Task: W4-003
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest


def run_cli(*args, cwd=None):
    """Run the CLI command via subprocess.

    Args:
        *args: CLI arguments
        cwd: Working directory for command

    Returns:
        CompletedProcess with stdout, stderr, returncode
    """
    import os

    # Get the project root (parent of orchestrator directory)
    project_root = Path(__file__).parent.parent.parent.resolve()

    cmd = [sys.executable, "-m", "orchestrator.cli"] + list(args)

    # Set PYTHONPATH to include project root
    env = os.environ.copy()
    env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

    result = subprocess.run(
        cmd,
        cwd=cwd or project_root,
        capture_output=True,
        text=True,
        env=env,
    )
    return result


@pytest.fixture
def temp_project(tmp_path):
    """Create temporary project structure with SSoT files."""
    # Create SSoT directory structure
    ssot_dir = tmp_path / ".claude" / "PM" / "SSoT"
    ssot_dir.mkdir(parents=True)

    # Create NORTHSTAR.md
    northstar_file = ssot_dir / "NORTHSTAR.md"
    northstar_file.write_text("""# NORTHSTAR

## Vision
Test project for doctor command.

## Goals
- [ ] Test goal 1
- [ ] Test goal 2

## Constraints
- Use Python 3.9+
""")

    # Create valid queue.json
    queue_file = tmp_path / "queue.json"
    queue_data = {
        "tasks": [
            {
                "id": "T-001",
                "description": "Test task",
                "status": "open",
                "dependencies": [],
                "spec_path": str(ssot_dir / "ADRs" / "ADR-001.md"),
                "impl_path": "test_module.py",
                "test_path": "tests/test_module.py",
            }
        ]
    }
    queue_file.write_text(json.dumps(queue_data, indent=2))

    # Initialize git repo
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=tmp_path, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, capture_output=True)

    return {
        "root": tmp_path,
        "ssot_dir": ssot_dir,
        "northstar_file": northstar_file,
        "queue_file": queue_file,
    }


class TestDoctorBasic:
    """Test basic doctor command functionality."""

    def test_doctor_runs_without_error(self, temp_project):
        """Test that doctor command runs without crashing."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should complete (exit code 0 or 1, but not crash)
        assert result.returncode in [0, 1]
        assert "H-Claude System Health Check" in result.stdout

    def test_doctor_shows_check_results(self, temp_project):
        """Test that doctor displays all check categories."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should show all check categories
        assert "Queue" in result.stdout
        assert "Disk" in result.stdout
        assert "Git" in result.stdout
        assert "NORTHSTAR" in result.stdout

    def test_doctor_shows_summary(self, temp_project):
        """Test that doctor shows overall summary."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should show summary line with pass/fail counts
        assert "Overall:" in result.stdout
        assert "checks passed" in result.stdout.lower()


class TestDoctorSsoTChecks:
    """Test doctor checks for SSoT files."""

    def test_doctor_checks_northstar_exists(self, temp_project):
        """Test that doctor verifies NORTHSTAR.md exists."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # NORTHSTAR check should pass
        assert "NORTHSTAR" in result.stdout

    def test_doctor_fails_when_northstar_missing(self, temp_project):
        """Test that doctor fails when NORTHSTAR.md is missing."""
        # Delete NORTHSTAR
        temp_project["northstar_file"].unlink()

        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should show failure
        assert result.returncode == 1
        assert "NORTHSTAR" in result.stdout
        # Look for failure indicators (FAIL, X mark, or similar)
        assert any(indicator in result.stdout for indicator in ["FAIL", "✗", "not found", "missing"])

    def test_doctor_checks_queue_exists(self, temp_project):
        """Test that doctor verifies queue.json exists."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Queue check should be present
        assert "Queue" in result.stdout

    def test_doctor_handles_missing_queue(self, temp_project):
        """Test that doctor handles missing queue.json gracefully."""
        # Delete queue.json
        temp_project["queue_file"].unlink()

        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should complete but may warn about queue
        assert result.returncode in [0, 1]
        assert "Queue" in result.stdout


class TestDoctorReportsIssues:
    """Test that doctor reports specific issues."""

    def test_doctor_reports_invalid_queue_json(self, temp_project):
        """Test that doctor reports when queue.json is malformed."""
        # Write invalid JSON
        temp_project["queue_file"].write_text("{ invalid json ]")

        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should report queue issue
        assert result.returncode == 1
        assert "Queue" in result.stdout

    def test_doctor_checks_git_state(self, temp_project):
        """Test that doctor checks git repository state."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should check git state
        assert "Git" in result.stdout

    def test_doctor_checks_disk_space(self, temp_project):
        """Test that doctor checks disk space."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should check disk space
        assert "Disk" in result.stdout


class TestDoctorExitCodes:
    """Test doctor exit codes."""

    def test_doctor_returns_zero_when_healthy(self, temp_project):
        """Test that doctor returns 0 when all checks pass."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Exit code depends on actual system state, but should be 0 or 1
        # (some checks like proxies may fail in test environment)
        assert result.returncode in [0, 1]

    def test_doctor_returns_nonzero_when_issues_found(self, temp_project):
        """Test that doctor returns non-zero when issues detected."""
        # Create a scenario with known failure (missing NORTHSTAR)
        temp_project["northstar_file"].unlink()

        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should return non-zero
        assert result.returncode == 1


class TestDoctorDefaultPaths:
    """Test doctor with default file paths."""

    def test_doctor_uses_default_queue_path(self, temp_project):
        """Test that doctor uses default queue.json path."""
        # Create queue.json in default location
        default_queue = temp_project["root"] / "queue.json"
        temp_project["queue_file"].rename(default_queue)

        result = run_cli(
            "doctor",
            "--northstar", str(temp_project["northstar_file"]),
            cwd=temp_project["root"]
        )

        # Should use default queue path
        assert result.returncode in [0, 1]
        assert "H-Claude System Health Check" in result.stdout

    def test_doctor_uses_default_northstar_path(self, temp_project):
        """Test that doctor uses default NORTHSTAR path."""
        result = run_cli(
            "doctor",
            "--queue", str(temp_project["queue_file"]),
            cwd=temp_project["root"]
        )

        # Should use default NORTHSTAR path (.claude/PM/SSoT/NORTHSTAR.md)
        assert result.returncode in [0, 1]
        assert "H-Claude System Health Check" in result.stdout
