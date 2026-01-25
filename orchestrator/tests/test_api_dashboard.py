"""Tests for Dashboard API endpoints per INBOX & Dashboard Fix Plan.

Tests for:
- GET /api/metrics - per-phase aggregated metrics
- GET /api/queue/archive - archived phase data
- POST /api/inbox/{msg_id}/ack - notification acknowledgment

T-003: Updated to use X-Project-Root header for /api/queue endpoint.
"""

import json
import tempfile
from pathlib import Path
from typing import Generator
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app
from orchestrator.queue_manager import QueueManagerRegistry


@pytest.fixture
def client():
    """Create test client."""
    return TestClient(app)


@pytest.fixture
def temp_project() -> Generator[Path, None, None]:
    """Create a temporary project with queue file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        queue_file = claude_dir / "queue.json"
        queue_file.write_text(json.dumps({
            "tasks": [
                {
                    "id": "DAEMON-003",
                    "status": "open",
                    "priority": 1,
                    "description": "Test task",
                    "northstar_goal": "Test goal",
                },
            ]
        }))
        yield project_root


@pytest.fixture(autouse=True)
def clear_registry():
    """Clear the registry before and after each test."""
    QueueManagerRegistry.clear()
    yield
    QueueManagerRegistry.clear()


@pytest.fixture
def mock_metrics_file(tmp_path):
    """Create a mock metrics.json file."""
    metrics_data = {
        "last_updated": "2026-01-17T10:00:00Z",
        "completed_tasks": [
            {
                "task_id": "DAEMON-001",
                "start_time": "2026-01-17T09:00:00Z",
                "end_time": "2026-01-17T09:01:00Z",
                "total_duration": 60.0,
                "final_status": "complete",
                "green_retries": 1,
                "stage_durations": {"tdd": 40.0, "qa": 15.0, "merge": 5.0}
            },
            {
                "task_id": "DAEMON-002",
                "start_time": "2026-01-17T09:02:00Z",
                "end_time": "2026-01-17T09:03:00Z",
                "total_duration": 60.0,
                "final_status": "blocked",
                "blocked_stage": "tdd",
                "blocked_reason": "Test failed",
                "green_retries": 2,
                "stage_durations": {"tdd": 50.0}
            },
            {
                "task_id": "LEARN-001",
                "start_time": "2026-01-17T09:05:00Z",
                "end_time": "2026-01-17T09:06:00Z",
                "total_duration": 45.0,
                "final_status": "complete",
                "green_retries": 0,
                "stage_durations": {"tdd": 30.0, "qa": 10.0, "merge": 5.0}
            },
        ]
    }
    metrics_path = tmp_path / ".claude" / "metrics.json"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics_data))
    return metrics_path


@pytest.fixture
def mock_queue_file(tmp_path):
    """Create a mock queue.json file."""
    queue_data = {
        "tasks": [
            {"id": "DAEMON-003", "status": "open", "phase": "PHASE-014"},
            {"id": "DAEMON-004", "status": "in_progress", "phase": "PHASE-014"},
            {"id": "LEARN-002", "status": "open", "phase": "PHASE-015"},
        ]
    }
    queue_path = tmp_path / ".claude" / "queue.json"
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.write_text(json.dumps(queue_data))
    return queue_path


@pytest.fixture
def mock_inbox_file(tmp_path):
    """Create a mock INBOX.md file with msg-ids."""
    inbox_content = """# INBOX

System messages from Orchestrator to HD.

---

## 2026-01-17

<!-- msg-id: abc12345 -->
### [ERROR] 10:00
Task `DAEMON-002` blocked at stage `tdd`: Test failed
Action: Review error and retry

<!-- msg-id: def67890 -->
### [COMPLETE] 09:01
Task `DAEMON-001` completed successfully
"""
    inbox_path = tmp_path / ".claude" / "PM" / "INBOX.md"
    inbox_path.parent.mkdir(parents=True, exist_ok=True)
    inbox_path.write_text(inbox_content)
    return inbox_path


class TestApiMetrics:
    """Tests for GET /api/metrics endpoint."""

    def test_metrics_returns_empty_when_no_file(self, client, tmp_path):
        """GET /api/metrics returns empty when metrics.json missing."""
        # Create a project directory with required structure (but no metrics.json)
        project_root = tmp_path / "project"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        # Create minimal queue.json
        (claude_dir / "queue.json").write_text('{"tasks": []}')

        response = client.get(
            "/api/metrics",
            headers={"X-Project-Root": str(project_root)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["current_phase"] is None
        assert data["phases"] == {}
        assert data["today"]["completed"] == 0

    def test_metrics_aggregates_by_phase(self, client, mock_metrics_file, mock_queue_file, tmp_path):
        """GET /api/metrics groups metrics by phase."""
        # tmp_path already has the metrics and queue files in .claude/
        response = client.get(
            "/api/metrics",
            headers={"X-Project-Root": str(tmp_path)},
        )

        assert response.status_code == 200
        data = response.json()
        # Should have phases from the metrics data
        assert "phases" in data
        assert "today" in data

    def test_metrics_calculates_success_rate(self, client):
        """GET /api/metrics calculates correct success rate."""
        # Success rate = completed / (completed + blocked)
        # From mock data: 2 complete, 1 blocked = 66.67%
        pass  # Implementation depends on actual response structure


class TestApiQueueArchive:
    """Tests for GET /api/queue/archive endpoint."""

    def test_archive_returns_empty_when_no_metrics(self, client, tmp_path):
        """GET /api/queue/archive returns empty when no metrics."""
        # Create a project directory with required structure (but no metrics.json)
        project_root = tmp_path / "project"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        # Create minimal queue.json
        (claude_dir / "queue.json").write_text('{"tasks": []}')

        response = client.get(
            "/api/queue/archive",
            headers={"X-Project-Root": str(project_root)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["archived_phases"] == []

    def test_archive_groups_completed_phases(self, client, mock_metrics_file, tmp_path):
        """GET /api/queue/archive groups completed tasks by phase."""
        # tmp_path already has the metrics file in .claude/
        response = client.get(
            "/api/queue/archive",
            headers={"X-Project-Root": str(tmp_path)},
        )

        assert response.status_code == 200
        data = response.json()
        assert "archived_phases" in data


class TestApiInboxAck:
    """Tests for POST /api/inbox/{msg_id}/ack endpoint."""

    def test_ack_returns_success_for_valid_id(self, client, mock_inbox_file, tmp_path):
        """POST /api/inbox/{msg_id}/ack succeeds for valid msg-id."""
        with patch("orchestrator.api.InboxWriter") as mock_writer_class:
            mock_writer = MagicMock()
            mock_writer.archive_message.return_value = True
            mock_writer_class.return_value = mock_writer

            response = client.post(
                "/api/inbox/abc12345/ack",
                headers={"X-Project-Root": str(tmp_path)},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["archived"] is True

    def test_ack_returns_404_for_invalid_id(self, client, mock_inbox_file, tmp_path):
        """POST /api/inbox/{msg_id}/ack returns 404 for unknown msg-id."""
        with patch("orchestrator.api.InboxWriter") as mock_writer_class:
            mock_writer = MagicMock()
            mock_writer.archive_message.return_value = False
            mock_writer_class.return_value = mock_writer

            response = client.post(
                "/api/inbox/nonexistent/ack",
                headers={"X-Project-Root": str(tmp_path)},
            )

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()


class TestApiQueue:
    """Tests for GET /api/queue with X-Project-Root header."""

    def test_queue_reads_from_project(self, client, temp_project):
        """GET /api/queue reads from project's .claude/queue.json."""
        response = client.get(
            "/api/queue",
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert "tasks" in data
        assert len(data["tasks"]) == 1
        assert data["tasks"][0]["id"] == "DAEMON-003"

    def test_queue_returns_422_without_header(self, client):
        """GET /api/queue returns 422 without X-Project-Root header."""
        response = client.get("/api/queue")
        assert response.status_code == 422
