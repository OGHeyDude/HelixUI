"""Tests for Reality Metric API endpoints."""

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from orchestrator.api import app
from orchestrator.queue_manager import QueueManagerRegistry

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def temp_project(tmp_path):
    project_root = tmp_path / "project"
    project_root.mkdir()
    claude_dir = project_root / ".claude"
    claude_dir.mkdir()
    return project_root

@pytest.fixture(autouse=True)
def clear_registry():
    QueueManagerRegistry.clear()
    yield
    QueueManagerRegistry.clear()

def test_get_reality_empty(client, temp_project):
    """Test /api/reality with no metrics file."""
    headers = {"X-Project-Root": str(temp_project)}
    response = client.get("/api/reality", headers=headers)
    
    assert response.status_code == 200
    data = response.json()
    assert data["average_score"] is None
    assert data["average_percentage"] is None
    assert data["last_n"] == 10

def test_get_reality_with_data(client, temp_project):
    """Test /api/reality with metrics data."""
    metrics_path = temp_project / ".claude" / "metrics.json"
    metrics_data = {
        "reality_metrics": [
            {"score": 0.8, "task_id": "T1"},
            {"score": 1.0, "task_id": "T2"}
        ]
    }
    metrics_path.write_text(json.dumps(metrics_data))
    
    headers = {"X-Project-Root": str(temp_project)}
    response = client.get("/api/reality", headers=headers)
    
    assert response.status_code == 200
    data = response.json()
    assert data["average_score"] == 0.9
    assert data["average_percentage"] == 90.0

def test_get_reality_history(client, temp_project):
    """Test /api/reality/history."""
    metrics_path = temp_project / ".claude" / "metrics.json"
    metrics_data = {
        "reality_metrics": [
            {"score": 0.8, "task_id": "T1"},
            {"score": 1.0, "task_id": "T2"},
            {"score": 0.9, "task_id": "T3"}
        ]
    }
    metrics_path.write_text(json.dumps(metrics_data))
    
    headers = {"X-Project-Root": str(temp_project)}
    response = client.get("/api/reality/history?limit=2", headers=headers)
    
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 3
    assert data["showing"] == 2
    assert len(data["metrics"]) == 2
    assert data["metrics"][0]["task_id"] == "T2"
    assert data["metrics"][1]["task_id"] == "T3"

def test_get_reality_history_no_file(client, temp_project):
    """Test /api/reality/history when file doesn't exist."""
    headers = {"X-Project-Root": str(temp_project)}
    response = client.get("/api/reality/history", headers=headers)
    
    assert response.status_code == 200
    data = response.json()
    assert data["metrics"] == []
    assert data["count"] == 0
    assert data["showing"] == 0
