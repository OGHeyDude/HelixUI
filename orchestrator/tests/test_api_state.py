"""Tests for state and activity API endpoints."""

import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import app


class TestStateEndpoint:
    """Tests for /api/state endpoint."""

    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_get_state_returns_json(self, client):
        """State endpoint returns valid JSON structure."""
        response = client.get("/api/state")
        # Should return 200 even if SSoT doesn't exist (returns empty state)
        assert response.status_code == 200
        data = response.json()
        assert "project" in data
        assert "last_compiled" in data

    def test_get_state_structure(self, client):
        """State response has expected top-level keys."""
        response = client.get("/api/state")
        assert response.status_code == 200
        data = response.json()
        # All expected keys present
        assert "project" in data
        assert "northstar" in data
        assert "roadmap" in data
        assert "queue" in data
        assert "daemon" in data

    def test_get_state_project_info(self, client):
        """Project info includes name and path."""
        response = client.get("/api/state")
        assert response.status_code == 200
        data = response.json()
        assert "name" in data["project"]
        assert "path" in data["project"]


class TestActivityEndpoint:
    """Tests for /api/activity endpoint."""

    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_get_activity(self, client):
        """Activity endpoint returns expected structure."""
        response = client.get("/api/activity")
        assert response.status_code == 200
        data = response.json()
        assert "active" in data
        assert "history" in data
        assert isinstance(data["active"], list)
        assert isinstance(data["history"], list)

    def test_get_activity_not_found(self, client):
        """Non-existent activity ID returns 404."""
        response = client.get("/api/activity/nonexistent_id_12345")
        assert response.status_code == 404
        data = response.json()
        assert "detail" in data

    @patch("orchestrator.api.get_recent_events")
    def test_get_activity_with_events(self, mock_get_events, client):
        """Activity endpoint processes events correctly."""
        # Create mock events
        mock_event_start = MagicMock()
        mock_event_start.event_type = "execution_start"
        mock_event_start.timestamp = "2024-01-01T00:00:00Z"
        mock_event_start.data = {"task_id": "T-001", "task_description": "Test task"}

        mock_event_end = MagicMock()
        mock_event_end.event_type = "execution_end"
        mock_event_end.timestamp = "2024-01-01T00:01:00Z"
        mock_event_end.data = {"task_id": "T-001", "success": True}

        mock_get_events.return_value = [mock_event_start, mock_event_end]

        response = client.get("/api/activity")
        assert response.status_code == 200
        data = response.json()
        # T-001 should be in history (completed)
        assert len(data["history"]) == 1
        assert data["history"][0]["task_id"] == "T-001"
        assert data["history"][0]["success"] is True

    @patch("orchestrator.api.get_recent_events")
    def test_get_activity_by_id_found(self, mock_get_events, client):
        """Activity by ID returns events for that task."""
        mock_event = MagicMock()
        mock_event.event_type = "execution_start"
        mock_event.timestamp = "2024-01-01T00:00:00Z"
        mock_event.data = {"task_id": "T-002", "task_description": "Another task"}

        mock_get_events.return_value = [mock_event]

        response = client.get("/api/activity/T-002")
        assert response.status_code == 200
        data = response.json()
        assert data["activity_id"] == "T-002"
        assert data["event_count"] == 1


class TestActivityStream:
    """Tests for /api/activity/stream SSE endpoint."""

    def test_activity_stream_endpoint_registered(self):
        """Activity stream endpoint is registered in the app routes.

        SSE streaming endpoints require async clients for full testing.
        This test verifies the endpoint is registered correctly.
        """
        # Check that the route exists in the app
        routes = [route.path for route in app.routes]
        assert "/api/activity/stream" in routes
