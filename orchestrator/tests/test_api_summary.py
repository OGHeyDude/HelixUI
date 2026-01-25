"""Tests for GET /api/summary endpoint per ADR-013.

BOS-009: GET /api/summary returns last summary.json contents.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app


@pytest.fixture
def client():
    """Create test client."""
    return TestClient(app)


class TestApiSummaryEndpoint:
    """Tests for GET /api/summary endpoint."""

    def test_summary_returns_json(self, client):
        """GET /api/summary should return summary.json content."""
        summary_data = {
            "execution_id": "exec_summary_001",
            "status": "SUCCESS",
            "duration_secs": 42.5,
            "tasks": {"total": 5, "completed": 4, "failed": 1, "skipped": 0},
            "test_results": {"passed": 10, "failed": 2, "coverage_pct": 85.0},
        }

        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = summary_data

            response = client.get("/api/summary")

        assert response.status_code == 200
        data = response.json()
        assert data["execution_id"] == "exec_summary_001"
        assert data["status"] == "SUCCESS"

    def test_summary_returns_404_when_missing(self, client):
        """GET /api/summary should return 404 if no summary exists."""
        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = None

            response = client.get("/api/summary")

        assert response.status_code == 404
        assert "No summary.json found" in response.json()["detail"]

    def test_summary_includes_task_counts(self, client):
        """GET /api/summary should include task counts."""
        summary_data = {
            "tasks": {"total": 10, "completed": 8, "failed": 1, "skipped": 1}
        }

        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = summary_data

            response = client.get("/api/summary")

        assert response.status_code == 200
        data = response.json()
        assert data["tasks"]["total"] == 10
        assert data["tasks"]["completed"] == 8

    def test_summary_includes_test_results(self, client):
        """GET /api/summary should include test results."""
        summary_data = {
            "test_results": {"passed": 50, "failed": 5, "coverage_pct": 92.0}
        }

        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = summary_data

            response = client.get("/api/summary")

        assert response.status_code == 200
        data = response.json()
        assert data["test_results"]["passed"] == 50
        assert data["test_results"]["coverage_pct"] == 92.0
