"""Tests for GET /api/status endpoint per ADR-013.

BOS-008: GET /api/status returns current execution status.
"""

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app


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


class TestApiStatusEndpoint:
    """Tests for GET /api/status endpoint."""

    def test_status_returns_idle_when_not_running(self, client, reset_state):
        """GET /api/status should return idle when not running."""
        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "idle"

    def test_status_returns_running_when_executing(self, client, reset_state):
        """GET /api/status should return running when executing."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_execution_id = "exec_status_001"

        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "running"
        assert data["execution_id"] == "exec_status_001"

    def test_status_includes_current_task(self, client, reset_state):
        """GET /api/status should include current task ID."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_task_id = "BOS-008"

        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["current_task"] == "BOS-008"

    def test_status_includes_progress_percentage(self, client, reset_state):
        """GET /api/status should include progress percentage."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._progress = 65.5

        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["progress"] == 65.5

    def test_status_returns_all_fields(self, client, reset_state):
        """GET /api/status should return all required fields."""
        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()

        # All required fields present
        assert "status" in data
        assert "execution_id" in data
        assert "current_task" in data
        assert "progress" in data
