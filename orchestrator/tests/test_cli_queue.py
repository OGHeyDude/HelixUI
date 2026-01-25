"""Integration tests for CLI queue commands.

Tests the `hc queue list`, `hc queue add`, and `hc queue show` commands using real CLI
invocation (no mocking) and real file operations.

TASK: W4-004 - Create test_cli_queue.py
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def temp_queue(tmp_path):
    """Create temporary queue.json file."""
    queue_file = tmp_path / "queue.json"

    # Create minimal queue structure
    queue_data = {
        "tasks": []
    }
    queue_file.write_text(json.dumps(queue_data, indent=2))

    return {
        "root": tmp_path,
        "queue_file": queue_file,
    }


@pytest.fixture
def populated_queue(tmp_path):
    """Create temporary queue.json with sample tasks."""
    queue_file = tmp_path / "queue.json"

    # Create queue with two tasks
    queue_data = {
        "tasks": [
            {
                "id": "T-001",
                "status": "open",
                "priority": 10,
                "description": "Implement user authentication",
                "northstar_goal": "Secure user access",
                "dependencies": [],
                "files": []
            },
            {
                "id": "T-002",
                "status": "in_progress",
                "priority": 5,
                "description": "Add database migrations",
                "northstar_goal": "Data persistence",
                "dependencies": ["T-001"],
                "files": []
            }
        ]
    }
    queue_file.write_text(json.dumps(queue_data, indent=2))

    return {
        "root": tmp_path,
        "queue_file": queue_file,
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


class TestQueueListCommand:
    """Test `hc queue list` command."""

    def test_cli_queue_list_empty(self, temp_queue):
        """Test listing tasks when queue is empty."""
        # Run CLI command
        result = run_cli(
            "queue", "list",
            "-q", str(temp_queue["queue_file"]),
            cwd=temp_queue["root"]
        )

        # Assertions
        assert result.returncode == 0
        # Empty queue should show no tasks or 0 tasks
        output_lower = result.stdout.lower()
        assert "0" in output_lower or "no tasks" in output_lower or "empty" in output_lower

    def test_cli_queue_list_with_tasks(self, populated_queue):
        """Test listing tasks when queue has entries."""
        # Run CLI command
        result = run_cli(
            "queue", "list",
            "-q", str(populated_queue["queue_file"]),
            cwd=populated_queue["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "T-001" in result.stdout
        assert "T-002" in result.stdout
        assert "authentication" in result.stdout.lower()
        assert "migrations" in result.stdout.lower()

    def test_cli_queue_list_nonexistent_file(self, tmp_path):
        """Test listing tasks when queue file doesn't exist."""
        nonexistent = tmp_path / "nonexistent.json"

        # Run CLI command
        result = run_cli(
            "queue", "list",
            "-q", str(nonexistent),
            cwd=tmp_path
        )

        # Should handle gracefully (return code 1 or show error)
        assert result.returncode == 1 or "not found" in result.stdout.lower()

    def test_cli_queue_list_invalid_json(self, tmp_path):
        """Test listing tasks when queue file has invalid JSON."""
        queue_file = tmp_path / "invalid.json"
        queue_file.write_text("{ invalid json }")

        # Run CLI command
        result = run_cli(
            "queue", "list",
            "-q", str(queue_file),
            cwd=tmp_path
        )

        # Should show error
        assert result.returncode == 1
        assert "invalid" in result.stdout.lower() or "error" in result.stdout.lower()


class TestQueueShowCommand:
    """Test `hc queue show` command."""

    def test_cli_queue_show_existing_task(self, populated_queue):
        """Test showing details of an existing task."""
        # Run CLI command
        result = run_cli(
            "queue", "show",
            "T-001",  # task_id is positional
            "-q", str(populated_queue["queue_file"]),
            cwd=populated_queue["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "T-001" in result.stdout
        assert "authentication" in result.stdout.lower()
        assert "Secure user access" in result.stdout

    def test_cli_queue_show_nonexistent_task(self, populated_queue):
        """Test showing details of a non-existent task."""
        # Run CLI command
        result = run_cli(
            "queue", "show",
            "T-999",  # task_id is positional
            "-q", str(populated_queue["queue_file"]),
            cwd=populated_queue["root"]
        )

        # Should show error
        assert result.returncode == 1
        assert "not found" in result.stdout.lower() or "error" in result.stdout.lower()

    def test_cli_queue_show_with_dependencies(self, populated_queue):
        """Test showing task that has dependencies."""
        # Run CLI command
        result = run_cli(
            "queue", "show",
            "T-002",  # task_id is positional
            "-q", str(populated_queue["queue_file"]),
            cwd=populated_queue["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "T-002" in result.stdout
        assert "T-001" in result.stdout  # Should show dependency


class TestQueueAddCommand:
    """Test `hc queue add` command."""

    def test_cli_queue_add_basic(self, temp_queue):
        """Test adding a basic task to the queue."""
        # Run CLI command
        result = run_cli(
            "queue", "add",
            "T-NEW-001",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            "--description", "Add new feature",
            "--goal", "Improve functionality",
            "--priority", "10",
            cwd=temp_queue["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "T-NEW-001" in result.stdout or "added" in result.stdout.lower()

        # Verify task was added to queue file
        queue_data = json.loads(temp_queue["queue_file"].read_text())
        assert len(queue_data["tasks"]) == 1
        assert queue_data["tasks"][0]["id"] == "T-NEW-001"
        assert queue_data["tasks"][0]["description"] == "Add new feature"
        assert queue_data["tasks"][0]["northstar_goal"] == "Improve functionality"
        assert queue_data["tasks"][0]["priority"] == 10
        assert queue_data["tasks"][0]["status"] == "open"

    def test_cli_queue_add_with_dependencies(self, populated_queue):
        """Test adding a task with dependencies."""
        # Run CLI command
        result = run_cli(
            "queue", "add",
            "T-003",  # task_id is positional
            "-q", str(populated_queue["queue_file"]),
            "--description", "Add API endpoints",
            "--goal", "Enable API access",
            "--priority", "7",
            "--depends", "T-001",
            "--depends", "T-002",
            cwd=populated_queue["root"]
        )

        # Assertions
        assert result.returncode == 0

        # Verify task was added with dependencies
        queue_data = json.loads(populated_queue["queue_file"].read_text())
        new_task = next(t for t in queue_data["tasks"] if t["id"] == "T-003")
        assert new_task is not None
        assert set(new_task["dependencies"]) == {"T-001", "T-002"}

    def test_cli_queue_add_duplicate_id(self, populated_queue):
        """Test adding a task with duplicate ID fails."""
        # Run CLI command with existing ID
        result = run_cli(
            "queue", "add",
            "T-001",  # Already exists
            "-q", str(populated_queue["queue_file"]),
            "--description", "Duplicate task",
            "--goal", "Should fail",
            cwd=populated_queue["root"]
        )

        # Should fail
        assert result.returncode == 1
        assert "already exists" in result.stdout.lower() or "duplicate" in result.stdout.lower()

    def test_cli_queue_add_invalid_dependency(self, temp_queue):
        """Test adding a task with non-existent dependency fails."""
        # Run CLI command with invalid dependency
        result = run_cli(
            "queue", "add",
            "T-NEW-002",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            "--description", "Task with bad dep",
            "--goal", "Should fail",
            "--depends", "T-NONEXISTENT",
            cwd=temp_queue["root"]
        )

        # Should fail
        assert result.returncode == 1
        assert "not found" in result.stdout.lower() or "dependency" in result.stdout.lower()

    def test_cli_queue_add_missing_required_fields(self, temp_queue):
        """Test adding a task without required fields fails."""
        # Run CLI command without description
        result = run_cli(
            "queue", "add",
            "T-NEW-003",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            "--goal", "Should fail",
            # Missing --description
            cwd=temp_queue["root"]
        )

        # Should fail
        assert result.returncode != 0

    def test_cli_queue_add_with_source_file(self, temp_queue):
        """Test adding a task with source file reference."""
        # Create a source file
        source_file = temp_queue["root"] / "source.md"
        source_file.write_text("# Source Document\n\nThis is a source.")

        # Run CLI command
        result = run_cli(
            "queue", "add",
            "T-NEW-004",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            "--description", "Task with source",
            "--goal", "Track source changes",
            "--source", str(source_file),
            cwd=temp_queue["root"]
        )

        # Assertions
        assert result.returncode == 0

        # Verify source_file and source_hash were set
        queue_data = json.loads(temp_queue["queue_file"].read_text())
        new_task = queue_data["tasks"][0]
        assert new_task["source_file"] == str(source_file)
        assert new_task["source_hash"] is not None
        assert len(new_task["source_hash"]) == 64  # SHA256 hex digest


class TestQueueCLIIntegrationFlow:
    """Test complete workflow: list -> add -> show -> list."""

    def test_full_queue_workflow(self, temp_queue):
        """Test complete queue workflow from empty to populated."""
        # Step 1: List empty queue
        result = run_cli(
            "queue", "list",
            "-q", str(temp_queue["queue_file"]),
            cwd=temp_queue["root"]
        )
        assert result.returncode == 0

        # Step 2: Add first task
        result = run_cli(
            "queue", "add",
            "T-FLOW-001",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            "--description", "First task",
            "--goal", "Start project",
            "--priority", "10",
            cwd=temp_queue["root"]
        )
        assert result.returncode == 0

        # Step 3: Show the task
        result = run_cli(
            "queue", "show",
            "T-FLOW-001",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            cwd=temp_queue["root"]
        )
        assert result.returncode == 0
        assert "T-FLOW-001" in result.stdout
        assert "First task" in result.stdout

        # Step 4: Add second task with dependency
        result = run_cli(
            "queue", "add",
            "T-FLOW-002",  # task_id is positional
            "-q", str(temp_queue["queue_file"]),
            "--description", "Second task",
            "--goal", "Continue project",
            "--priority", "8",
            "--depends", "T-FLOW-001",
            cwd=temp_queue["root"]
        )
        assert result.returncode == 0

        # Step 5: List all tasks (should show 2)
        result = run_cli(
            "queue", "list",
            "-q", str(temp_queue["queue_file"]),
            cwd=temp_queue["root"]
        )
        assert result.returncode == 0
        assert "T-FLOW-001" in result.stdout
        assert "T-FLOW-002" in result.stdout

        # Step 6: Verify queue file contains both tasks
        queue_data = json.loads(temp_queue["queue_file"].read_text())
        assert len(queue_data["tasks"]) == 2
        task_ids = {t["id"] for t in queue_data["tasks"]}
        assert task_ids == {"T-FLOW-001", "T-FLOW-002"}
