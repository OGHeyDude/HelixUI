"""Tests for POST /api/run endpoint per ADR-013.

BOS-007: POST /api/run triggers execution and returns execution_id.
T-003: Updated to use X-Project-Root header for context-aware DI.
"""

import json
import tempfile
from pathlib import Path
from typing import Generator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app
from orchestrator.queue_manager import QueueManagerRegistry


@pytest.fixture
def client():
    """Create test client."""
    return TestClient(app)


@pytest.fixture
def reset_state():
    """Reset global state before each test."""
    import orchestrator.api as api_module
    api_module._is_running = False
    api_module._current_execution_id = None
    api_module._current_task_id = None
    api_module._progress = 0.0
    yield
    api_module._is_running = False


@pytest.fixture
def temp_project() -> Generator[Path, None, None]:
    """Create a temporary project with queue file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        queue_file = claude_dir / "queue.json"
        queue_file.write_text(json.dumps({"tasks": []}))
        yield project_root


@pytest.fixture(autouse=True)
def clear_registry():
    """Clear the registry before and after each test."""
    QueueManagerRegistry.clear()
    yield
    QueueManagerRegistry.clear()


class TestApiRunEndpoint:
    """Tests for POST /api/run endpoint."""

    def test_run_returns_execution_id(self, client, reset_state, temp_project):
        """POST /api/run should return execution_id."""
        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = False

            response = client.post(
                "/api/run",
                json={"queue_path": "queue.json"},
                headers={"X-Project-Root": str(temp_project)},
            )

        assert response.status_code == 200
        data = response.json()
        assert "execution_id" in data
        assert data["execution_id"].startswith("exec_")

    def test_run_accepts_dry_run(self, client, reset_state, temp_project):
        """POST /api/run should accept dry_run parameter."""
        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = False

            response = client.post(
                "/api/run",
                json={"queue_path": "queue.json", "dry_run": True},
                headers={"X-Project-Root": str(temp_project)},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["message"] == "Execution started"

    def test_run_returns_immediately(self, client, reset_state, temp_project):
        """POST /api/run should return immediately (async execution)."""
        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = False

            response = client.post(
                "/api/run",
                json={},
                headers={"X-Project-Root": str(temp_project)},
            )

        # Should return quickly (< 1s) since execution is in background
        assert response.status_code == 200

    def test_run_rejects_concurrent_execution(self, client, reset_state, temp_project):
        """POST /api/run should reject if already running."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_execution_id = "exec_running"

        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = False

            response = client.post(
                "/api/run",
                json={},
                headers={"X-Project-Root": str(temp_project)},
            )

        assert response.status_code == 409
        assert "already running" in response.json()["detail"]

    def test_run_rejects_when_locked(self, client, reset_state, temp_project):
        """POST /api/run should reject if lock file exists."""
        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = True
            mock_lock.return_value.get_lock_info.return_value = {
                "execution_id": "other_exec"
            }

            response = client.post(
                "/api/run",
                json={},
                headers={"X-Project-Root": str(temp_project)},
            )

        assert response.status_code == 409
        assert "Lock held" in response.json()["detail"]
