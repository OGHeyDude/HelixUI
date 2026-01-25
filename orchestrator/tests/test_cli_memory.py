"""Integration tests for CLI memory commands (ADR-025).

Tests the `hc tt memory` commands using real CLI invocation
(no mocking) and real file operations.

W5-005: Create test_memory_cli.py in orchestrator/tests/
"""

import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def temp_project(tmp_path):
    """Create temporary project structure with memory directory."""
    claude_dir = tmp_path / ".claude"
    pm_dir = claude_dir / "PM"
    memory_dir = pm_dir / "memory"

    claude_dir.mkdir(parents=True)
    pm_dir.mkdir(parents=True)

    return {
        "root": tmp_path,
        "claude_dir": claude_dir,
        "pm_dir": pm_dir,
        "memory_dir": memory_dir,
    }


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


class TestMemoryListCommand:
    """Test `hc tt memory --list` command."""

    def test_memory_list_no_directory(self, temp_project):
        """Test listing when memory directory doesn't exist."""
        # Don't create memory directory
        result = run_cli("tt", "memory", "--list", cwd=temp_project["root"])

        assert result.returncode == 0
        assert "does not exist" in result.stdout

    def test_memory_list_empty_directory(self, temp_project):
        """Test listing when memory directory exists but is empty."""
        # Create empty memory directory
        temp_project["memory_dir"].mkdir(parents=True)

        result = run_cli("tt", "memory", "--list", cwd=temp_project["root"])

        assert result.returncode == 0
        assert "No memory subjects found" in result.stdout

    def test_memory_list_shows_subjects(self, temp_project):
        """Test listing shows available memory subjects."""
        # Create memory directory with subjects
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)

        # Create subject directories with YAML files
        auth_dir = memory_dir / "authentication"
        auth_dir.mkdir()
        (auth_dir / "session_001.yaml").write_text("topic: OAuth2 implementation\n")
        (auth_dir / "session_002.yaml").write_text("topic: JWT tokens\n")

        api_dir = memory_dir / "api-design"
        api_dir.mkdir()
        (api_dir / "session_001.yaml").write_text("topic: REST vs GraphQL\n")

        result = run_cli("tt", "memory", "--list", cwd=temp_project["root"])

        # Assertions
        assert result.returncode == 0
        assert "Memory Subjects" in result.stdout
        assert "authentication" in result.stdout
        assert "api-design" in result.stdout
        assert "2 files" in result.stdout  # authentication has 2 files
        assert "1 files" in result.stdout or "1 file" in result.stdout  # api-design has 1 file
        assert "Usage:" in result.stdout  # Help text shown

    def test_memory_list_ignores_hidden_dirs(self, temp_project):
        """Test listing ignores directories starting with underscore."""
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)

        # Create normal subject
        subject_dir = memory_dir / "visible-subject"
        subject_dir.mkdir()
        (subject_dir / "session.yaml").write_text("topic: test\n")

        # Create hidden directory (should be ignored)
        hidden_dir = memory_dir / "_hidden"
        hidden_dir.mkdir()
        (hidden_dir / "session.yaml").write_text("topic: hidden\n")

        result = run_cli("tt", "memory", "--list", cwd=temp_project["root"])

        assert result.returncode == 0
        assert "visible-subject" in result.stdout
        assert "_hidden" not in result.stdout


class TestMemoryNewCommand:
    """Test `hc tt memory --new <subject>` command."""

    def test_memory_new_creates_folder(self, temp_project):
        """Test creating a new memory subject."""
        result = run_cli(
            "tt", "memory", "--new", "database-design",
            cwd=temp_project["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "Created memory subject: database-design" in result.stdout

        # Verify directory was created
        subject_dir = temp_project["memory_dir"] / "database-design"
        assert subject_dir.exists()
        assert subject_dir.is_dir()

    def test_memory_new_already_exists(self, temp_project):
        """Test creating a subject that already exists."""
        # Create subject first
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)
        existing = memory_dir / "existing-subject"
        existing.mkdir()

        # Try to create again
        result = run_cli(
            "tt", "memory", "--new", "existing-subject",
            cwd=temp_project["root"]
        )

        assert result.returncode == 0
        assert "already exists" in result.stdout

    def test_memory_new_creates_parent_dirs(self, temp_project):
        """Test creating a subject when memory directory doesn't exist."""
        # Don't create memory directory
        result = run_cli(
            "tt", "memory", "--new", "new-subject",
            cwd=temp_project["root"]
        )

        assert result.returncode == 0
        assert "Created memory subject: new-subject" in result.stdout

        # Verify both memory dir and subject dir were created
        assert temp_project["memory_dir"].exists()
        subject_dir = temp_project["memory_dir"] / "new-subject"
        assert subject_dir.exists()

    def test_memory_new_missing_subject_name(self, temp_project):
        """Test --new without subject name returns error."""
        result = run_cli("tt", "memory", "--new", cwd=temp_project["root"])

        assert result.returncode == 1
        assert "requires a subject name" in result.stdout


class TestMemorySubjectCommand:
    """Test `hc tt memory <subject>` command."""

    def test_memory_subject_shows_state(self, temp_project):
        """Test retrieving memory for a subject."""
        # Create memory directory with subject
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)

        subject_dir = memory_dir / "security"
        subject_dir.mkdir()
        (subject_dir / "session_001.yaml").write_text("topic: CORS setup\n")
        (subject_dir / "session_002.yaml").write_text("topic: CSP headers\n")
        (subject_dir / "decision_log.yaml").write_text("topic: Auth decisions\n")

        result = run_cli("tt", "memory", "security", cwd=temp_project["root"])

        # Assertions
        assert result.returncode == 0
        assert "Memory: security" in result.stdout
        assert "3 files" in result.stdout
        assert "session_001.yaml" in result.stdout
        assert "session_002.yaml" in result.stdout
        assert "decision_log.yaml" in result.stdout

    def test_memory_subject_not_found(self, temp_project):
        """Test retrieving non-existent subject returns error."""
        # Create memory directory with other subjects
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)

        other_subject = memory_dir / "other-subject"
        other_subject.mkdir()

        result = run_cli("tt", "memory", "nonexistent", cwd=temp_project["root"])

        # Assertions
        assert result.returncode == 1
        assert "not found" in result.stdout
        assert "Available subjects:" in result.stdout
        assert "other-subject" in result.stdout

    def test_memory_subject_no_files(self, temp_project):
        """Test retrieving subject with no YAML files."""
        # Create memory directory with empty subject
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)

        subject_dir = memory_dir / "empty-subject"
        subject_dir.mkdir()
        # Create non-YAML file (should be ignored)
        (subject_dir / "notes.txt").write_text("Some notes\n")

        result = run_cli("tt", "memory", "empty-subject", cwd=temp_project["root"])

        assert result.returncode == 0
        assert "No memory files found" in result.stdout

    def test_memory_subject_with_query(self, temp_project):
        """Test retrieving subject with query parameter."""
        # Create memory directory with subject
        memory_dir = temp_project["memory_dir"]
        memory_dir.mkdir(parents=True)

        subject_dir = memory_dir / "testing"
        subject_dir.mkdir()
        (subject_dir / "session_001.yaml").write_text("topic: Unit tests\n")

        result = run_cli(
            "tt", "memory", "testing", "What are the test strategies?",
            cwd=temp_project["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "Memory: testing" in result.stdout
        assert "Query:" in result.stdout
        assert "What are the test strategies?" in result.stdout
        assert "not implemented yet" in result.stdout  # Query execution not implemented


class TestMemoryCommandErrors:
    """Test error handling for memory commands."""

    def test_memory_no_args(self, temp_project):
        """Test memory command with no arguments returns error."""
        result = run_cli("tt", "memory", cwd=temp_project["root"])

        assert result.returncode == 1
        assert "requires --list, --new, or a subject name" in result.stdout

    def test_memory_custom_path(self, temp_project):
        """Test memory command with custom memory path."""
        # Create custom memory directory
        custom_memory = temp_project["root"] / "custom_memory"
        custom_memory.mkdir()

        subject_dir = custom_memory / "custom-subject"
        subject_dir.mkdir()
        (subject_dir / "session.yaml").write_text("topic: Custom\n")

        result = run_cli(
            "tt", "memory", "--list",
            "--memory-path", str(custom_memory),
            cwd=temp_project["root"]
        )

        assert result.returncode == 0
        assert "custom-subject" in result.stdout


class TestMemoryIntegrationFlow:
    """Test complete workflow: create -> list -> retrieve."""

    def test_full_memory_workflow(self, temp_project):
        """Test complete memory workflow from creation to retrieval."""
        # Step 1: Create new subject
        result = run_cli(
            "tt", "memory", "--new", "workflow-test",
            cwd=temp_project["root"]
        )
        assert result.returncode == 0
        assert "Created memory subject: workflow-test" in result.stdout

        # Step 2: Add YAML files to subject
        subject_dir = temp_project["memory_dir"] / "workflow-test"
        (subject_dir / "session_001.yaml").write_text("topic: First session\n")
        (subject_dir / "session_002.yaml").write_text("topic: Second session\n")

        # Step 3: List subjects (should show workflow-test)
        result = run_cli("tt", "memory", "--list", cwd=temp_project["root"])
        assert result.returncode == 0
        assert "workflow-test" in result.stdout
        assert "2 files" in result.stdout

        # Step 4: Retrieve subject state
        result = run_cli("tt", "memory", "workflow-test", cwd=temp_project["root"])
        assert result.returncode == 0
        assert "Memory: workflow-test" in result.stdout
        assert "session_001.yaml" in result.stdout
        assert "session_002.yaml" in result.stdout

        # Step 5: Create another subject
        result = run_cli(
            "tt", "memory", "--new", "another-subject",
            cwd=temp_project["root"]
        )
        assert result.returncode == 0

        # Step 6: List again (should show both)
        result = run_cli("tt", "memory", "--list", cwd=temp_project["root"])
        assert result.returncode == 0
        assert "workflow-test" in result.stdout
        assert "another-subject" in result.stdout
