"""Tests for GET /api/health endpoint per ADR-013.

BOS-010: GET /api/health returns pre-flight health checks.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app


@pytest.fixture
def client():
    """Create test client."""
    return TestClient(app)


class TestApiHealthEndpoint:
    """Tests for GET /api/health endpoint."""

    def test_health_returns_healthy_when_all_pass(self, client):
        """GET /api/health should return healthy when all checks pass."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert data["healthy"] is True

    def test_health_returns_checks_dict(self, client):
        """GET /api/health should return dict of checks."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert "checks" in data
        assert isinstance(data["checks"], dict)

    def test_health_checks_queue_exists(self, client):
        """GET /api/health should check if queue.json exists."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert "queue_exists" in data["checks"]

    def test_health_checks_northstar_exists(self, client):
        """GET /api/health should check if NORTHSTAR.md exists."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert "northstar_exists" in data["checks"]

    def test_health_checks_no_stale_lock(self, client):
        """GET /api/health should check for stale locks."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert "no_stale_lock" in data["checks"]

    def test_health_unhealthy_when_queue_missing(self, client):
        """GET /api/health should be unhealthy when queue.json missing."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = False
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert data["healthy"] is False

    def test_health_unhealthy_when_locked(self, client):
        """GET /api/health should be unhealthy when lock exists."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = True

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert data["checks"]["no_stale_lock"] is False
