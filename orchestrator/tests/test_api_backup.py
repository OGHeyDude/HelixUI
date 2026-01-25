"""Tests for Backup/Restore and JSON Schema API endpoints (T-006).

Tests cover:
- POST /api/backup - Create project backups
- GET /api/backups - List available backups
- POST /api/restore - Restore project from backup
- GET /api/schemas - List available model schemas
- GET /api/schemas/{model_name} - Get JSON schema for a model
- Auth protection for all endpoints
- X-Project-Root header requirement
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Generator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import app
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
    """Create a temporary project with standard structure."""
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

        # Create some test files
        (project_root / "test_file.txt").write_text("test content")
        src_dir = project_root / "src"
        src_dir.mkdir()
        (src_dir / "main.py").write_text("print('hello')")

        yield project_root


@pytest.fixture
def temp_project_with_backup(temp_project: Path) -> Generator[tuple[Path, Path], None, None]:
    """Create a temporary project with an existing backup."""
    from orchestrator.backup import backup_project

    backup_dir = temp_project / ".claude" / "backups"
    backup_dir.mkdir(parents=True)

    # Create a backup
    backup_path = backup_project(str(temp_project), str(backup_dir))

    yield temp_project, Path(backup_path)


@pytest.fixture(autouse=True)
def clear_registry():
    """Clear the registry before and after each test."""
    QueueManagerRegistry.clear()
    yield
    QueueManagerRegistry.clear()


# =============================================================================
# BACKUP ENDPOINT TESTS
# =============================================================================


class TestBackupEndpoint:
    """Test POST /api/backup endpoint."""

    def test_backup_requires_project_header(self, client: TestClient) -> None:
        """POST /api/backup returns 422 without X-Project-Root header."""
        response = client.post("/api/backup", json={})
        assert response.status_code == 422

    def test_backup_creates_archive(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """POST /api/backup creates a backup archive."""
        response = client.post(
            "/api/backup",
            json={"backup_dir": ".claude/backups"},
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["backup_path"].endswith(".tar.gz")
        assert Path(data["backup_path"]).exists()
        assert "Backup created successfully" in data["message"]

    def test_backup_with_default_dir(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """POST /api/backup uses default backup directory."""
        response = client.post(
            "/api/backup",
            json={},
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        # Default dir is .claude/backups
        assert ".claude/backups" in data["backup_path"]

    def test_backup_with_absolute_path(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """POST /api/backup works with absolute backup directory."""
        with tempfile.TemporaryDirectory() as backup_dir:
            response = client.post(
                "/api/backup",
                json={"backup_dir": backup_dir},
                headers={"X-Project-Root": str(temp_project)},
            )

            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True
            assert data["backup_path"].startswith(backup_dir)

    def test_backup_invalid_project_returns_400(self, client: TestClient) -> None:
        """POST /api/backup returns 400 for invalid project path."""
        response = client.post(
            "/api/backup",
            json={},
            headers={"X-Project-Root": "/nonexistent/path/12345"},
        )
        assert response.status_code == 400

    @patch.dict(os.environ, {"HC_AUTH_TOKEN": "secret"})
    def test_backup_requires_auth(self, client: TestClient, temp_project: Path) -> None:
        """POST /api/backup requires authentication when configured."""
        # Without token
        response = client.post(
            "/api/backup",
            json={},
            headers={"X-Project-Root": str(temp_project)},
        )
        assert response.status_code == 401

        # With valid token
        response = client.post(
            "/api/backup",
            json={},
            headers={
                "X-Project-Root": str(temp_project),
                "Authorization": "Bearer secret",
            },
        )
        assert response.status_code == 200


# =============================================================================
# LIST BACKUPS ENDPOINT TESTS
# =============================================================================


class TestListBackupsEndpoint:
    """Test GET /api/backups endpoint."""

    def test_list_backups_requires_project_header(self, client: TestClient) -> None:
        """GET /api/backups returns 422 without X-Project-Root header."""
        response = client.get("/api/backups")
        assert response.status_code == 422

    def test_list_backups_empty_dir(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """GET /api/backups returns empty list for non-existent backup dir."""
        response = client.get(
            "/api/backups",
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["backups"] == []
        assert data["total"] == 0

    def test_list_backups_returns_backup_info(
        self, client: TestClient, temp_project_with_backup: tuple[Path, Path]
    ) -> None:
        """GET /api/backups returns backup information."""
        temp_project, backup_path = temp_project_with_backup

        response = client.get(
            "/api/backups",
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["backups"]) == 1

        backup_info = data["backups"][0]
        assert backup_info["path"] == str(backup_path)
        assert backup_info["filename"] == backup_path.name
        assert backup_info["size_bytes"] > 0
        assert "created" in backup_info

    def test_list_backups_custom_dir(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """GET /api/backups accepts custom backup directory."""
        from orchestrator.backup import backup_project

        # Create backup in custom location
        custom_backup_dir = temp_project / "custom_backups"
        custom_backup_dir.mkdir()
        backup_project(str(temp_project), str(custom_backup_dir))

        response = client.get(
            "/api/backups",
            params={"backup_dir": "custom_backups"},
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1

    @patch.dict(os.environ, {"HC_AUTH_TOKEN": "secret"})
    def test_list_backups_requires_auth(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """GET /api/backups requires authentication when configured."""
        # Without token
        response = client.get(
            "/api/backups",
            headers={"X-Project-Root": str(temp_project)},
        )
        assert response.status_code == 401

        # With valid token
        response = client.get(
            "/api/backups",
            headers={
                "X-Project-Root": str(temp_project),
                "Authorization": "Bearer secret",
            },
        )
        assert response.status_code == 200


# =============================================================================
# RESTORE ENDPOINT TESTS
# =============================================================================


class TestRestoreEndpoint:
    """Test POST /api/restore endpoint."""

    def test_restore_requires_project_header(self, client: TestClient) -> None:
        """POST /api/restore returns 422 without X-Project-Root header."""
        response = client.post("/api/restore", json={"backup_path": "/some/path"})
        assert response.status_code == 422

    def test_restore_project_success(
        self, client: TestClient, temp_project_with_backup: tuple[Path, Path]
    ) -> None:
        """POST /api/restore successfully restores from backup."""
        temp_project, backup_path = temp_project_with_backup

        # Create a new target directory
        with tempfile.TemporaryDirectory() as target_dir:
            response = client.post(
                "/api/restore",
                json={
                    "backup_path": str(backup_path),
                    "target_dir": target_dir,
                },
                headers={"X-Project-Root": str(temp_project)},
            )

            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True
            assert data["restored_path"] == str(Path(target_dir).resolve())
            assert "Project restored successfully" in data["message"]

            # Verify files were restored
            assert (Path(target_dir) / "test_file.txt").exists()

    def test_restore_with_relative_path(
        self, client: TestClient, temp_project_with_backup: tuple[Path, Path]
    ) -> None:
        """POST /api/restore works with relative backup path."""
        temp_project, backup_path = temp_project_with_backup

        # Calculate relative path from project root
        rel_path = backup_path.relative_to(temp_project)

        with tempfile.TemporaryDirectory() as target_dir:
            response = client.post(
                "/api/restore",
                json={
                    "backup_path": str(rel_path),
                    "target_dir": target_dir,
                },
                headers={"X-Project-Root": str(temp_project)},
            )

            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True

    def test_restore_invalid_backup_path_returns_400(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """POST /api/restore returns 400 for non-existent backup file."""
        response = client.post(
            "/api/restore",
            json={"backup_path": "/nonexistent/backup.tar.gz"},
            headers={"X-Project-Root": str(temp_project)},
        )

        assert response.status_code == 400
        assert "does not exist" in response.json()["detail"].lower()

    @patch.dict(os.environ, {"HC_AUTH_TOKEN": "secret"})
    def test_restore_requires_auth(
        self, client: TestClient, temp_project_with_backup: tuple[Path, Path]
    ) -> None:
        """POST /api/restore requires authentication when configured."""
        temp_project, backup_path = temp_project_with_backup

        # Without token
        response = client.post(
            "/api/restore",
            json={"backup_path": str(backup_path)},
            headers={"X-Project-Root": str(temp_project)},
        )
        assert response.status_code == 401

        # With valid token - use a new target to avoid conflicts
        with tempfile.TemporaryDirectory() as target_dir:
            response = client.post(
                "/api/restore",
                json={
                    "backup_path": str(backup_path),
                    "target_dir": target_dir,
                },
                headers={
                    "X-Project-Root": str(temp_project),
                    "Authorization": "Bearer secret",
                },
            )
            assert response.status_code == 200


# =============================================================================
# JSON SCHEMA ENDPOINT TESTS
# =============================================================================


class TestListSchemasEndpoint:
    """Test GET /api/schemas endpoint."""

    def test_list_schemas_returns_model_names(self, client: TestClient) -> None:
        """GET /api/schemas returns list of available model names."""
        response = client.get("/api/schemas")

        assert response.status_code == 200
        data = response.json()
        assert "models" in data
        assert isinstance(data["models"], list)
        assert len(data["models"]) > 0

        # Check that some expected models are present
        assert "BackupRequest" in data["models"]
        assert "RestoreRequest" in data["models"]
        assert "TaskModel" in data["models"]

    def test_list_schemas_sorted(self, client: TestClient) -> None:
        """GET /api/schemas returns models in sorted order."""
        response = client.get("/api/schemas")

        assert response.status_code == 200
        data = response.json()
        models = data["models"]
        assert models == sorted(models)

    @patch.dict(os.environ, {"HC_AUTH_TOKEN": "secret"})
    def test_list_schemas_requires_auth(self, client: TestClient) -> None:
        """GET /api/schemas requires authentication when configured."""
        # Without token
        response = client.get("/api/schemas")
        assert response.status_code == 401

        # With valid token
        response = client.get(
            "/api/schemas",
            headers={"Authorization": "Bearer secret"},
        )
        assert response.status_code == 200


class TestGetSchemaEndpoint:
    """Test GET /api/schemas/{model_name} endpoint."""

    def test_get_schema_returns_json_schema(self, client: TestClient) -> None:
        """GET /api/schemas/{model_name} returns valid JSON schema."""
        response = client.get("/api/schemas/BackupRequest")

        assert response.status_code == 200
        data = response.json()
        assert data["model_name"] == "BackupRequest"
        assert "schema" in data
        assert "properties" in data["schema"]
        assert "backup_dir" in data["schema"]["properties"]

    def test_get_schema_for_various_models(self, client: TestClient) -> None:
        """GET /api/schemas/{model_name} works for various models."""
        models_to_test = [
            "BackupRequest",
            "BackupResponse",
            "RestoreRequest",
            "StatusResponse",
            "TaskModel",
        ]

        for model_name in models_to_test:
            response = client.get(f"/api/schemas/{model_name}")
            assert response.status_code == 200, f"Failed for model: {model_name}"
            data = response.json()
            assert data["model_name"] == model_name
            assert "schema" in data

    def test_get_schema_unknown_model_returns_404(self, client: TestClient) -> None:
        """GET /api/schemas/{model_name} returns 404 for unknown model."""
        response = client.get("/api/schemas/UnknownModel")

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        assert "Available models" in response.json()["detail"]

    def test_schema_has_required_fields(self, client: TestClient) -> None:
        """JSON schema includes required field information."""
        response = client.get("/api/schemas/RestoreRequest")

        assert response.status_code == 200
        data = response.json()
        schema = data["schema"]

        # RestoreRequest has required backup_path field
        assert "required" in schema
        assert "backup_path" in schema["required"]

    def test_schema_has_type_info(self, client: TestClient) -> None:
        """JSON schema includes type information."""
        response = client.get("/api/schemas/BackupInfo")

        assert response.status_code == 200
        data = response.json()
        schema = data["schema"]

        properties = schema["properties"]
        assert properties["path"]["type"] == "string"
        assert properties["size_bytes"]["type"] == "integer"

    @patch.dict(os.environ, {"HC_AUTH_TOKEN": "secret"})
    def test_get_schema_requires_auth(self, client: TestClient) -> None:
        """GET /api/schemas/{model_name} requires authentication when configured."""
        # Without token
        response = client.get("/api/schemas/BackupRequest")
        assert response.status_code == 401

        # With valid token
        response = client.get(
            "/api/schemas/BackupRequest",
            headers={"Authorization": "Bearer secret"},
        )
        assert response.status_code == 200


# =============================================================================
# INTEGRATION TESTS
# =============================================================================


class TestBackupRestoreIntegration:
    """Integration tests for backup/restore workflow."""

    def test_full_backup_restore_cycle(
        self, client: TestClient, temp_project: Path
    ) -> None:
        """Test complete backup -> list -> restore workflow."""
        # 1. Create backup
        backup_response = client.post(
            "/api/backup",
            json={},
            headers={"X-Project-Root": str(temp_project)},
        )
        assert backup_response.status_code == 200
        backup_path = backup_response.json()["backup_path"]

        # 2. List backups
        list_response = client.get(
            "/api/backups",
            headers={"X-Project-Root": str(temp_project)},
        )
        assert list_response.status_code == 200
        assert list_response.json()["total"] >= 1
        listed_paths = [b["path"] for b in list_response.json()["backups"]]
        assert backup_path in listed_paths

        # 3. Restore to new location
        with tempfile.TemporaryDirectory() as restore_target:
            restore_response = client.post(
                "/api/restore",
                json={
                    "backup_path": backup_path,
                    "target_dir": restore_target,
                },
                headers={"X-Project-Root": str(temp_project)},
            )
            assert restore_response.status_code == 200
            assert restore_response.json()["success"] is True

            # Verify restoration
            assert (Path(restore_target) / "test_file.txt").exists()
            assert (Path(restore_target) / "src" / "main.py").exists()

    def test_schema_driven_backup_request(self, client: TestClient, temp_project: Path) -> None:
        """Test using schema to construct valid backup request."""
        # 1. Get schema for BackupRequest
        schema_response = client.get("/api/schemas/BackupRequest")
        assert schema_response.status_code == 200
        schema = schema_response.json()["schema"]

        # 2. Build request from schema defaults
        properties = schema.get("properties", {})
        request_body = {}
        for prop_name, prop_info in properties.items():
            if "default" in prop_info:
                request_body[prop_name] = prop_info["default"]

        # 3. Use the schema-derived request
        backup_response = client.post(
            "/api/backup",
            json=request_body,
            headers={"X-Project-Root": str(temp_project)},
        )
        assert backup_response.status_code == 200
