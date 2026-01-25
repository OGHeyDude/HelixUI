"""Tests for GET /status HTML page per ADR-013.

BOS-011: Minimal status HTML page served at /status.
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


class TestStatusPage:
    """Tests for GET /status HTML page."""

    def test_returns_html(self, client, reset_state):
        """GET /status should return HTML content."""
        response = client.get("/status")

        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]

    def test_contains_title(self, client, reset_state):
        """Status page should contain H-Conductor title."""
        response = client.get("/status")

        assert response.status_code == 200
        assert "H-Conductor Status" in response.text

    def test_shows_idle_status(self, client, reset_state):
        """Status page should show IDLE when not running."""
        response = client.get("/status")

        assert response.status_code == 200
        assert "IDLE" in response.text

    def test_shows_running_status(self, client, reset_state):
        """Status page should show RUNNING when executing."""
        import orchestrator.api as api_module
        api_module._is_running = True

        response = client.get("/status")

        assert response.status_code == 200
        assert "RUNNING" in response.text

    def test_shows_execution_id(self, client, reset_state):
        """Status page should display execution ID."""
        import orchestrator.api as api_module
        api_module._current_execution_id = "exec_page_001"

        response = client.get("/status")

        assert response.status_code == 200
        assert "exec_page_001" in response.text

    def test_shows_current_task(self, client, reset_state):
        """Status page should display current task."""
        import orchestrator.api as api_module
        api_module._is_running = True
        api_module._current_task_id = "BOS-011"

        response = client.get("/status")

        assert response.status_code == 200
        assert "BOS-011" in response.text

    def test_shows_progress(self, client, reset_state):
        """Status page should display progress percentage."""
        import orchestrator.api as api_module
        api_module._progress = 75.0

        response = client.get("/status")

        assert response.status_code == 200
        assert "75.0%" in response.text

    def test_has_auto_refresh(self, client, reset_state):
        """Status page should auto-refresh."""
        response = client.get("/status")

        assert response.status_code == 200
        # Check for meta refresh tag
        assert 'refresh' in response.text.lower()

    def test_has_progress_bar(self, client, reset_state):
        """Status page should have a progress bar."""
        import orchestrator.api as api_module
        api_module._progress = 50.0

        response = client.get("/status")

        assert response.status_code == 200
        assert "progress" in response.text.lower()
