"""Tests for FastAPI wrapper per ADR-013.

BOS-006: Tests for orchestrator REST API.
T-003: Updated to use X-Project-Root header for context-aware DI.
"""

import json
import tempfile
from pathlib import Path
from typing import Generator
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app, _is_running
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
    api_module._current_execution_id = None
    api_module._current_task_id = None
    api_module._progress = 0.0


@pytest.fixture
def temp_project() -> Generator[Path, None, None]:
    """Create a temporary project with queue file for API tests."""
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


class TestApiRun:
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
        assert data["message"] == "Execution started"

    def test_run_rejects_when_running(self, client, reset_state, temp_project):
        """POST /api/run should reject if already running."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_execution_id = "exec_test_001"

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
        """POST /api/run should reject if lock held."""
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


class TestApiStatus:
    """Tests for GET /api/status endpoint."""

    def test_status_idle(self, client, reset_state):
        """GET /api/status should return idle when not running."""
        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "idle"
        assert data["progress"] == 0.0

    def test_status_running(self, client, reset_state):
        """GET /api/status should return running when executing."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_execution_id = "exec_test_002"
        api_module._current_task_id = "BOS-007"
        api_module._progress = 50.0

        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "running"
        assert data["execution_id"] == "exec_test_002"
        assert data["current_task"] == "BOS-007"
        assert data["progress"] == 50.0


class TestApiSummary:
    """Tests for GET /api/summary endpoint."""

    def test_summary_returns_json(self, client, tmp_path, reset_state):
        """GET /api/summary should return summary.json content."""
        # Create a mock summary file
        summary_data = {
            "execution_id": "exec_summary_001",
            "status": "SUCCESS",
            "duration_secs": 42.0,
        }

        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = summary_data

            response = client.get("/api/summary")

        assert response.status_code == 200
        data = response.json()
        assert data["execution_id"] == "exec_summary_001"
        assert data["status"] == "SUCCESS"

    def test_summary_404_when_missing(self, client, reset_state):
        """GET /api/summary should return 404 if no summary exists."""
        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = None

            response = client.get("/api/summary")

        assert response.status_code == 404
        assert "No summary.json found" in response.json()["detail"]


class TestApiHealth:
    """Tests for GET /api/health endpoint."""

    def test_health_returns_checks(self, client, reset_state):
        """GET /api/health should return health checks."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert "healthy" in data
        assert "checks" in data

    def test_health_unhealthy_when_missing_files(self, client, reset_state):
        """GET /api/health should be unhealthy if required files missing."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = False
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert data["healthy"] is False


class TestStatusPage:
    """Tests for GET /status HTML page."""

    def test_status_page_returns_html(self, client, reset_state):
        """GET /status should return HTML page."""
        response = client.get("/status")

        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        assert "H-Conductor Status" in response.text

    def test_status_page_shows_current_state(self, client, reset_state):
        """Status page should show current execution state."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_execution_id = "exec_html_001"
        api_module._progress = 75.0

        response = client.get("/status")

        assert response.status_code == 200
        assert "RUNNING" in response.text
        assert "exec_html_001" in response.text
        assert "75.0%" in response.text


class TestApiIntegration:
    """Integration tests for API endpoints."""

    def test_full_workflow(self, client, reset_state, temp_project):
        """Test typical API workflow: health -> run -> status."""
        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = False
            headers = {"X-Project-Root": str(temp_project)}

            # Check health first (with project context)
            health_response = client.get("/api/health", headers=headers)
            assert health_response.status_code == 200

            # Start execution
            run_response = client.post("/api/run", json={}, headers=headers)
            assert run_response.status_code == 200
            exec_id = run_response.json()["execution_id"]

            # Check status
            status_response = client.get("/api/status")
            assert status_response.status_code == 200
