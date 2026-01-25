"""Tests for FastAPI Bearer Token Auth Middleware (T-002).

Tests the auth middleware integration in api.py using auth.py module.
Verifies:
- Optional auth (passthrough when HC_AUTH_TOKEN not set)
- Required auth when HC_AUTH_TOKEN is configured
- Proper 401 responses with WWW-Authenticate header
"""

import os
import pytest
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient

from orchestrator.api import app, verify_token
from orchestrator.auth import AUTH_TOKEN_ENV_VAR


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


class TestOptionalAuth:
    """Tests for optional auth (when HC_AUTH_TOKEN is not configured)."""

    @patch.dict(os.environ, {}, clear=True)
    def test_passthrough_when_no_token_configured(self, client, reset_state):
        """Requests should pass through when HC_AUTH_TOKEN is not set."""
        # Ensure token env var is not set
        os.environ.pop(AUTH_TOKEN_ENV_VAR, None)

        response = client.get("/api/status")

        assert response.status_code == 200
        data = response.json()
        assert "status" in data

    @patch.dict(os.environ, {}, clear=True)
    def test_passthrough_without_auth_header(self, client, reset_state):
        """Requests without Authorization header should work when auth disabled."""
        os.environ.pop(AUTH_TOKEN_ENV_VAR, None)

        response = client.get("/api/status")

        assert response.status_code == 200

    @patch.dict(os.environ, {}, clear=True)
    def test_passthrough_with_any_token(self, client, reset_state):
        """Any token should be accepted when auth is disabled (passthrough)."""
        os.environ.pop(AUTH_TOKEN_ENV_VAR, None)

        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer any-random-token"}
        )

        assert response.status_code == 200


class TestRequiredAuth:
    """Tests for required auth (when HC_AUTH_TOKEN is configured)."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-secret-token"})
    def test_valid_token_accepted(self, client, reset_state):
        """Valid token should be accepted and request should succeed."""
        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer valid-secret-token"}
        )

        assert response.status_code == 200
        data = response.json()
        assert "status" in data

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-secret-token"})
    def test_missing_auth_header_returns_401(self, client, reset_state):
        """Missing Authorization header should return 401 when auth is required."""
        response = client.get("/api/status")

        assert response.status_code == 401
        assert response.json()["detail"] == "Authorization header required"
        assert response.headers.get("WWW-Authenticate") == "Bearer"

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-secret-token"})
    def test_invalid_token_returns_401(self, client, reset_state):
        """Invalid token should return 401."""
        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer wrong-token"}
        )

        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid token"
        assert response.headers.get("WWW-Authenticate") == "Bearer"

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-secret-token"})
    def test_empty_token_returns_401(self, client, reset_state):
        """Empty token in header should return 401."""
        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer "}
        )

        assert response.status_code == 401

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-secret-token"})
    def test_non_bearer_scheme_returns_401(self, client, reset_state):
        """Non-Bearer auth scheme should return 401."""
        response = client.get(
            "/api/status",
            headers={"Authorization": "Basic dXNlcjpwYXNz"}
        )

        # HTTPBearer security scheme rejects non-Bearer
        assert response.status_code == 401


class TestProtectedEndpoints:
    """Tests that protected endpoints properly require auth."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_status_endpoint_protected(self, client, reset_state):
        """GET /api/status should require auth when configured."""
        response = client.get("/api/status")
        assert response.status_code == 401

        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer secret"}
        )
        assert response.status_code == 200

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_summary_endpoint_protected(self, client, reset_state):
        """GET /api/summary should require auth when configured."""
        response = client.get("/api/summary")
        assert response.status_code == 401

        with patch("orchestrator.api.SummaryManager") as mock_sm:
            mock_sm.return_value.read_summary.return_value = {"test": "data"}
            response = client.get(
                "/api/summary",
                headers={"Authorization": "Bearer secret"}
            )
            assert response.status_code == 200

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_queue_endpoint_protected(self, client, reset_state):
        """GET /api/queue should require auth when configured."""
        response = client.get("/api/queue")
        assert response.status_code == 401

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_inbox_endpoint_protected(self, client, reset_state):
        """GET /api/inbox should require auth when configured."""
        response = client.get("/api/inbox")
        assert response.status_code == 401

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_metrics_endpoint_protected(self, client, reset_state):
        """GET /api/metrics should require auth when configured."""
        response = client.get("/api/metrics")
        assert response.status_code == 401


class TestUnprotectedEndpoints:
    """Tests that health endpoint is NOT protected (public)."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_health_endpoint_public(self, client, reset_state):
        """GET /api/health should be public (no auth required)."""
        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True
            with patch("orchestrator.api.NorthstarLock") as mock_lock:
                mock_lock.return_value.is_locked.return_value = False

                response = client.get("/api/health")

        # Health endpoint should work without auth
        assert response.status_code == 200
        assert "healthy" in response.json()


class TestAuthHeaderFormats:
    """Tests for various Authorization header formats."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "my-token"})
    def test_bearer_case_sensitivity(self, client, reset_state):
        """Bearer scheme should be case-insensitive per RFC 7235."""
        # Standard Bearer
        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer my-token"}
        )
        assert response.status_code == 200

        # Lowercase bearer - FastAPI's HTTPBearer handles this
        response = client.get(
            "/api/status",
            headers={"Authorization": "bearer my-token"}
        )
        assert response.status_code == 200

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "token-with-special-chars!@#"})
    def test_token_with_special_characters(self, client, reset_state):
        """Tokens with special characters should work."""
        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer token-with-special-chars!@#"}
        )
        assert response.status_code == 200

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "a" * 256})
    def test_long_token(self, client, reset_state):
        """Long tokens should be handled correctly."""
        long_token = "a" * 256
        response = client.get(
            "/api/status",
            headers={"Authorization": f"Bearer {long_token}"}
        )
        assert response.status_code == 200


class TestWWWAuthenticateHeader:
    """Tests for WWW-Authenticate header in 401 responses."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_www_authenticate_on_missing_header(self, client, reset_state):
        """401 should include WWW-Authenticate: Bearer header."""
        response = client.get("/api/status")

        assert response.status_code == 401
        assert "WWW-Authenticate" in response.headers
        assert response.headers["WWW-Authenticate"] == "Bearer"

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"})
    def test_www_authenticate_on_invalid_token(self, client, reset_state):
        """401 for invalid token should include WWW-Authenticate header."""
        response = client.get(
            "/api/status",
            headers={"Authorization": "Bearer wrong"}
        )

        assert response.status_code == 401
        assert response.headers.get("WWW-Authenticate") == "Bearer"


class TestAuthStatePersistence:
    """Tests that auth state doesn't leak between requests."""

    def test_auth_check_per_request(self, client, reset_state):
        """Each request should independently check auth."""
        # First: no auth configured, request succeeds
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop(AUTH_TOKEN_ENV_VAR, None)
            response = client.get("/api/status")
            assert response.status_code == 200

        # Second: auth configured, request without token fails
        with patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret"}):
            response = client.get("/api/status")
            assert response.status_code == 401

        # Third: back to no auth, request succeeds again
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop(AUTH_TOKEN_ENV_VAR, None)
            response = client.get("/api/status")
            assert response.status_code == 200
