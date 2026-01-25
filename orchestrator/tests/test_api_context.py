"""Tests for context-aware dependency injection (T-003).

Tests cover:
- X-Project-Root header dependency injection
- QueueManager resolution via QueueManagerRegistry
- Multi-project isolation in API endpoints
- Error handling for missing/invalid headers
- Backward compatibility for optional header endpoints
"""

import json
import tempfile
from pathlib import Path
from typing import Generator
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app, get_queue_manager, get_optional_queue_manager
from orchestrator.queue_manager import QueueManagerRegistry


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def client() -> TestClient:
    """Create test client."""
    return TestClient(app)


@pytest.fixture
def reset_state():
    """Reset global API state before each test."""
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
    """Create a temporary project with queue file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)

        # Create queue.json
        queue_file = claude_dir / "queue.json"
        queue_file.write_text(json.dumps({
            "tasks": [{
                "id": "test_001",
                "status": "open",
                "priority": 1,
                "description": "Test task",
                "northstar_goal": "Test goal",
            }]
        }))

        # Create NORTHSTAR.md
        ssot_dir = claude_dir / "PM" / "SSoT"
        ssot_dir.mkdir(parents=True)
        (ssot_dir / "NORTHSTAR.md").write_text("# NORTHSTAR\n")

        yield project_root


@pytest.fixture
def temp_projects() -> Generator[list[Path], None, None]:
    """Create multiple temporary projects."""
    projects = []
    tmpdirs = []

    for i in range(2):
        tmpdir = tempfile.mkdtemp()
        tmpdirs.append(tmpdir)
        project_root = Path(tmpdir)
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)

        queue_file = claude_dir / "queue.json"
        queue_file.write_text(json.dumps({
            "tasks": [{
                "id": f"proj{i}_task_001",
                "status": "open",
                "priority": 1,
                "description": f"Task from project {i}",
                "northstar_goal": "Test goal",
            }]
        }))

        ssot_dir = claude_dir / "PM" / "SSoT"
        ssot_dir.mkdir(parents=True)
        (ssot_dir / "NORTHSTAR.md").write_text(f"# NORTHSTAR Project {i}\n")

        projects.append(project_root)

    yield projects

    # Cleanup
    import shutil
    for tmpdir in tmpdirs:
        shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.fixture(autouse=True)
def clear_registry():
    """Clear the registry before and after each test."""
    QueueManagerRegistry.clear()
    yield
    QueueManagerRegistry.clear()


# =============================================================================
# DEPENDENCY INJECTION TESTS
# =============================================================================


class TestGetQueueManagerDependency:
    """Test the get_queue_manager dependency function."""

    def test_returns_queue_manager_for_valid_project(self, temp_project: Path) -> None:
        """Dependency returns QueueManager for valid project root."""
        from fastapi import Request

        # Simulate the dependency call
        manager = get_queue_manager(x_project_root=str(temp_project))

        assert manager is not None
        assert manager.project_root == temp_project.resolve()

    def test_raises_400_for_missing_header(self) -> None:
        """Dependency raises 400 if header is empty."""
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            get_queue_manager(x_project_root="")

        assert exc_info.value.status_code == 400
        assert "required" in exc_info.value.detail.lower()

    def test_raises_400_for_invalid_path(self) -> None:
        """Dependency raises 400 if project path doesn't exist."""
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            get_queue_manager(x_project_root="/nonexistent/path/12345")

        assert exc_info.value.status_code == 400
        assert "does not exist" in exc_info.value.detail

    def test_registry_caches_instance(self, temp_project: Path) -> None:
        """Same project root returns same QueueManager instance."""
        manager1 = get_queue_manager(x_project_root=str(temp_project))
        manager2 = get_queue_manager(x_project_root=str(temp_project))

        assert manager1 is manager2
        assert QueueManagerRegistry.instance_count() == 1


class TestGetOptionalQueueManagerDependency:
    """Test the get_optional_queue_manager dependency function."""

    def test_returns_none_for_missing_header(self) -> None:
        """Optional dependency returns None if header not provided."""
        result = get_optional_queue_manager(x_project_root=None)
        assert result is None

    def test_returns_manager_for_valid_project(self, temp_project: Path) -> None:
        """Optional dependency returns QueueManager for valid project."""
        manager = get_optional_queue_manager(x_project_root=str(temp_project))

        assert manager is not None
        assert manager.project_root == temp_project.resolve()

    def test_raises_400_for_invalid_path_when_provided(self) -> None:
        """Optional dependency raises 400 if path provided but invalid."""
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            get_optional_queue_manager(x_project_root="/nonexistent/path/12345")

        assert exc_info.value.status_code == 400


# =============================================================================
# API ENDPOINT TESTS
# =============================================================================


class TestApiRunWithContext:
    """Test POST /api/run with project context."""

    def test_run_requires_project_header(self, client: TestClient, reset_state) -> None:
        """POST /api/run returns 422 without X-Project-Root header."""
        response = client.post("/api/run", json={"queue_path": "queue.json"})

        # FastAPI returns 422 for missing required header
        assert response.status_code == 422

    def test_run_with_valid_project(
        self, client: TestClient, temp_project: Path, reset_state
    ) -> None:
        """POST /api/run succeeds with valid X-Project-Root header."""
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
        assert data["message"] == "Execution started"

    def test_run_with_invalid_project_returns_400(
        self, client: TestClient, reset_state
    ) -> None:
        """POST /api/run returns 400 for invalid project path."""
        response = client.post(
            "/api/run",
            json={},
            headers={"X-Project-Root": "/nonexistent/path/12345"},
        )

        assert response.status_code == 400
        assert "does not exist" in response.json()["detail"]


class TestApiQueueWithContext:
    """Test GET /api/queue with project context."""

    def test_queue_requires_project_header(self, client: TestClient) -> None:
        """GET /api/queue returns 422 without X-Project-Root header."""
        response = client.get("/api/queue")

        assert response.status_code == 422

    def test_queue_returns_project_data(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """GET /api/queue returns queue data for specified project."""
        response = client.get(
            "/api/queue",
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert "tasks" in data
        assert len(data["tasks"]) == 1
        assert data["tasks"][0]["id"] == "test_001"

    def test_queue_isolation_between_projects(
        self, client: TestClient, temp_projects: list[Path]
    ) -> None:
        """GET /api/queue returns different data for different projects."""
        # Get queue for project 0
        response0 = client.get(
            "/api/queue",
            headers={"X-Project-Root": str(temp_projects[0])},
        )

        # Get queue for project 1
        response1 = client.get(
            "/api/queue",
            headers={"X-Project-Root": str(temp_projects[1])},
        )

        assert response0.status_code == 200
        assert response1.status_code == 200

        data0 = response0.json()
        data1 = response1.json()

        # Verify isolation - different task IDs
        assert data0["tasks"][0]["id"] == "proj0_task_001"
        assert data1["tasks"][0]["id"] == "proj1_task_001"


class TestApiHealthWithContext:
    """Test GET /api/health with optional project context."""

    def test_health_works_without_header(self, client: TestClient) -> None:
        """GET /api/health works without X-Project-Root header (backward compat)."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        assert response.status_code == 200
        data = response.json()
        assert "healthy" in data
        assert "checks" in data
        # Should not have project_root in checks when no header
        assert "project_root" not in data["checks"]

    def test_health_with_project_header(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """GET /api/health includes project-specific checks with header."""
        with patch("orchestrator.api.NorthstarLock") as mock_lock:
            mock_lock.return_value.is_locked.return_value = False

            response = client.get(
                "/api/health",
                headers={"X-Project-Root": str(temp_project)},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["healthy"] is True
        assert data["checks"]["queue_exists"] is True
        assert data["checks"]["northstar_exists"] is True
        assert data["checks"]["project_root"] == str(temp_project.resolve())

    def test_health_reports_missing_files_for_project(
        self, client: TestClient
    ) -> None:
        """GET /api/health reports unhealthy for project with missing files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create project without queue.json
            project_root = Path(tmpdir)

            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get(
                    "/api/health",
                    headers={"X-Project-Root": str(project_root)},
                )

        assert response.status_code == 200
        data = response.json()
        assert data["healthy"] is False
        assert data["checks"]["queue_exists"] is False


# =============================================================================
# MULTI-PROJECT ISOLATION TESTS
# =============================================================================


class TestMultiProjectIsolation:
    """Test that multiple projects are properly isolated."""

    def test_concurrent_project_access(
        self, client: TestClient, temp_projects: list[Path]
    ) -> None:
        """Multiple projects can be accessed concurrently."""
        responses = []

        for project in temp_projects:
            response = client.get(
                "/api/queue",
                headers={"X-Project-Root": str(project)},
            )
            responses.append(response)

        # All requests should succeed
        assert all(r.status_code == 200 for r in responses)

        # Each should have different task IDs
        task_ids = [r.json()["tasks"][0]["id"] for r in responses]
        assert len(set(task_ids)) == len(temp_projects)

    def test_registry_tracks_all_projects(
        self, client: TestClient, temp_projects: list[Path]
    ) -> None:
        """Registry tracks all accessed projects."""
        # Access all projects
        for project in temp_projects:
            client.get(
                "/api/queue",
                headers={"X-Project-Root": str(project)},
            )

        # Registry should have all projects
        assert QueueManagerRegistry.instance_count() == len(temp_projects)

        # Verify all projects are tracked
        tracked = QueueManagerRegistry.list_projects()
        for project in temp_projects:
            assert str(project.resolve()) in tracked


# =============================================================================
# ERROR HANDLING TESTS
# =============================================================================


class TestErrorHandling:
    """Test error handling in context-aware endpoints."""

    def test_queue_returns_404_for_missing_file(
        self, client: TestClient
    ) -> None:
        """GET /api/queue returns 404 if queue file doesn't exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create project directory without queue.json
            project_root = Path(tmpdir)

            response = client.get(
                "/api/queue",
                headers={"X-Project-Root": str(project_root)},
            )

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_invalid_json_header_value(self, client: TestClient) -> None:
        """Header with spaces/special chars is handled."""
        # Path with spaces should work if exists
        with tempfile.TemporaryDirectory(prefix="test project ") as tmpdir:
            project_root = Path(tmpdir)
            claude_dir = project_root / ".claude"
            claude_dir.mkdir()
            (claude_dir / "queue.json").write_text('{"tasks": []}')

            response = client.get(
                "/api/queue",
                headers={"X-Project-Root": str(project_root)},
            )

        assert response.status_code == 200


# =============================================================================
# BACKWARD COMPATIBILITY TESTS
# =============================================================================


class TestBackwardCompatibility:
    """Test backward compatibility with existing API patterns."""

    def test_status_endpoint_unchanged(
        self, client: TestClient, reset_state
    ) -> None:
        """GET /api/status still works without project header."""
        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "idle"

    def test_summary_endpoint_unchanged(self, client: TestClient) -> None:
        """GET /api/summary still works without project header."""
        with patch("orchestrator.api.SummaryManager") as mock_manager:
            mock_manager.return_value.read_summary.return_value = {
                "execution_id": "test_001",
                "status": "SUCCESS",
            }

            response = client.get("/api/summary")

        assert response.status_code == 200
