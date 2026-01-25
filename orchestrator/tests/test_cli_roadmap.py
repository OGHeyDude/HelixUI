"""Integration tests for CLI roadmap commands.

Tests the `hc roadmap status` command using real CLI invocation (no mocking)
and real ROADMAP.yaml file at .claude/PM/SSoT/ROADMAP.yaml.

TASK: W4-005 - Create test_cli_roadmap.py
"""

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
        cwd=cwd or project_root,  # Default to project root if no cwd specified
        capture_output=True,
        text=True,
        env=env,
    )
    return result


@pytest.fixture
def project_root():
    """Get the project root directory."""
    return Path(__file__).parent.parent.parent.resolve()


@pytest.fixture
def real_roadmap_path(project_root):
    """Get the path to the real ROADMAP.yaml file."""
    roadmap_path = project_root / ".claude" / "PM" / "SSoT" / "ROADMAP.yaml"
    if not roadmap_path.exists():
        pytest.skip(f"ROADMAP.yaml not found at {roadmap_path}")
    return roadmap_path


class TestRoadmapStatusCommand:
    """Test `hc roadmap status` command."""

    def test_roadmap_status_shows_completion(self, project_root, real_roadmap_path):
        """Test that roadmap status shows completion information."""
        # Run CLI command with real ROADMAP.yaml
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(real_roadmap_path),
            cwd=project_root
        )

        # Assertions
        assert result.returncode == 0

        # Should show status information
        output = result.stdout
        assert "ROADMAP Status" in output or "roadmap" in output.lower()

        # Should show phase counts or active phases
        # Check for common roadmap elements
        assert (
            "phases" in output.lower() or
            "active" in output.lower() or
            "status" in output.lower() or
            "complete" in output.lower() or
            "pending" in output.lower()
        )

    def test_roadmap_list_shows_phases(self, project_root, real_roadmap_path):
        """Test that roadmap status lists phases from real ROADMAP.yaml."""
        # Run CLI command with real ROADMAP.yaml
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(real_roadmap_path),
            cwd=project_root
        )

        # Assertions
        assert result.returncode == 0

        # Should show phase information
        output = result.stdout.lower()

        # Real ROADMAP.yaml has phases, so we should see phase-related output
        # Check for typical phase status indicators
        assert (
            "phase" in output or
            "total" in output or
            "active" in output or
            "complete" in output or
            "pending" in output
        )

    def test_roadmap_handles_missing_file(self, project_root, tmp_path):
        """Test roadmap status handles missing ROADMAP.yaml gracefully."""
        nonexistent = tmp_path / "nonexistent.yaml"

        # Run CLI command with nonexistent file
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(nonexistent),
            cwd=project_root
        )

        # Should handle error gracefully
        assert result.returncode == 1
        assert (
            "not found" in result.stdout.lower() or
            "error" in result.stdout.lower() or
            "roadmap" in result.stdout.lower()
        )

    def test_roadmap_status_shows_active_phases(self, project_root, real_roadmap_path):
        """Test that roadmap status displays active phases from real ROADMAP.yaml."""
        # Run CLI command
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(real_roadmap_path),
            cwd=project_root
        )

        # Assertions
        assert result.returncode == 0

        # Should show active phases section
        output = result.stdout
        assert "Active Phases" in output or "active_phases" in output.lower()

    def test_roadmap_status_shows_total_phases(self, project_root, real_roadmap_path):
        """Test that roadmap status shows total phase count."""
        # Run CLI command
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(real_roadmap_path),
            cwd=project_root
        )

        # Assertions
        assert result.returncode == 0

        # Should show total phases
        output = result.stdout
        assert "Total Phases" in output or "total" in output.lower()

    def test_roadmap_status_default_path(self, project_root):
        """Test roadmap status with default path (no --roadmap flag)."""
        # Run CLI command without --roadmap flag (uses default)
        result = run_cli(
            "roadmap", "status",
            cwd=project_root
        )

        # Should work with default path or show appropriate error
        # Exit code 0 means success, 1 means file not found (acceptable)
        assert result.returncode in [0, 1]

        if result.returncode == 0:
            # If successful, should show roadmap info
            output = result.stdout.lower()
            assert "roadmap" in output or "phase" in output or "status" in output


class TestRoadmapStatusOutput:
    """Test roadmap status output formatting and content."""

    def test_roadmap_status_shows_status_breakdown(self, project_root, real_roadmap_path):
        """Test that roadmap status shows breakdown of phase statuses."""
        # Run CLI command
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(real_roadmap_path),
            cwd=project_root
        )

        # Assertions
        assert result.returncode == 0

        # Should show status breakdown (complete/pending/etc)
        output = result.stdout.lower()

        # Check for status indicators
        # Real ROADMAP has phases in various states
        status_indicators = [
            "complete",
            "pending",
            "backlog",
            "status",
        ]

        # At least one status indicator should be present
        assert any(indicator in output for indicator in status_indicators)

    def test_roadmap_status_output_is_readable(self, project_root, real_roadmap_path):
        """Test that roadmap status output is human-readable."""
        # Run CLI command
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(real_roadmap_path),
            cwd=project_root
        )

        # Assertions
        assert result.returncode == 0

        # Output should not be empty
        assert len(result.stdout.strip()) > 0

        # Should contain readable text (not binary/garbage)
        output = result.stdout
        assert output.isprintable() or all(c.isprintable() or c in '\n\t' for c in output)

        # Should have some structure (lines)
        lines = output.strip().split('\n')
        assert len(lines) > 0


class TestRoadmapStatusEdgeCases:
    """Test edge cases for roadmap status command."""

    def test_roadmap_status_empty_file(self, project_root, tmp_path):
        """Test roadmap status with empty YAML file."""
        empty_roadmap = tmp_path / "empty.yaml"
        empty_roadmap.write_text("")

        # Run CLI command
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(empty_roadmap),
            cwd=project_root
        )

        # Should handle empty file gracefully
        assert result.returncode == 0

        # Should show empty or no phases message
        output = result.stdout.lower()
        assert "empty" in output or "none" in output or "0" in output

    def test_roadmap_status_invalid_yaml(self, project_root, tmp_path):
        """Test roadmap status with invalid YAML syntax."""
        invalid_roadmap = tmp_path / "invalid.yaml"
        invalid_roadmap.write_text("{ invalid: yaml: syntax ]")

        # Run CLI command
        result = run_cli(
            "roadmap", "status",
            "--roadmap", str(invalid_roadmap),
            cwd=project_root
        )

        # Should show error
        assert result.returncode == 1
        output_lower = result.stdout.lower()
        assert "error" in output_lower or "invalid" in output_lower or "yaml" in output_lower
