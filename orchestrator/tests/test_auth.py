"""
Tests for stateless Bearer Token authentication.
"""

import os
import pytest
from unittest.mock import patch

from orchestrator.auth import (
    AUTH_TOKEN_ENV_VAR,
    AuthError,
    authenticate,
    get_configured_token,
    get_token_from_header,
    require_auth,
    verify_token,
)


class TestGetTokenFromHeader:
    """Tests for Bearer token extraction from Authorization header."""

    def test_valid_bearer_token(self):
        """Standard Bearer token format."""
        assert get_token_from_header("Bearer abc123") == "abc123"

    def test_bearer_case_insensitive(self):
        """Bearer scheme should be case-insensitive per RFC 7235."""
        assert get_token_from_header("bearer abc123") == "abc123"
        assert get_token_from_header("BEARER abc123") == "abc123"
        assert get_token_from_header("BeArEr abc123") == "abc123"

    def test_empty_string(self):
        """Empty header returns None."""
        assert get_token_from_header("") is None

    def test_none_input(self):
        """None input returns None (defensive)."""
        assert get_token_from_header(None) is None

    def test_missing_token(self):
        """Bearer without token returns None."""
        assert get_token_from_header("Bearer") is None
        assert get_token_from_header("Bearer ") is None

    def test_wrong_scheme(self):
        """Non-Bearer schemes return None."""
        assert get_token_from_header("Basic abc123") is None
        assert get_token_from_header("Digest abc123") is None

    def test_no_scheme(self):
        """Just a token without scheme returns None."""
        assert get_token_from_header("abc123") is None

    def test_token_with_spaces(self):
        """Token containing spaces (everything after 'Bearer ')."""
        # maxsplit=1 means "token with space" is preserved
        assert get_token_from_header("Bearer token with space") == "token with space"

    def test_extra_whitespace(self):
        """Multiple spaces between Bearer and token - stripped by split."""
        # split() without args splits on any whitespace, but maxsplit=1
        # means "Bearer" is first part, rest is second - but split strips leading
        result = get_token_from_header("Bearer   abc123")
        # split(maxsplit=1) with whitespace delimiter strips leading whitespace from second part
        assert result == "abc123"


class TestVerifyToken:
    """Tests for token verification."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret-token-123"})
    def test_valid_token(self):
        """Correct token returns True."""
        assert verify_token("secret-token-123") is True

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret-token-123"})
    def test_invalid_token(self):
        """Wrong token returns False."""
        assert verify_token("wrong-token") is False

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret-token-123"})
    def test_empty_token(self):
        """Empty token returns False."""
        assert verify_token("") is False

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret-token-123"})
    def test_similar_token(self):
        """Similar but not exact token returns False."""
        assert verify_token("secret-token-12") is False
        assert verify_token("secret-token-1234") is False

    @patch.dict(os.environ, {}, clear=True)
    def test_no_configured_token(self):
        """Missing env var raises AuthError."""
        # Ensure the var is not set
        os.environ.pop(AUTH_TOKEN_ENV_VAR, None)

        with pytest.raises(AuthError) as exc_info:
            verify_token("any-token")

        assert exc_info.value.code == "TOKEN_NOT_CONFIGURED"
        assert AUTH_TOKEN_ENV_VAR in exc_info.value.message

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: ""})
    def test_empty_configured_token(self):
        """Empty env var - empty input is rejected by early check."""
        # The verify_token function checks for empty token input first
        # and returns False before compare_digest is called
        assert verify_token("") is False
        assert verify_token("anything") is False


class TestGetConfiguredToken:
    """Tests for reading configured token from environment."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "test-token"})
    def test_token_present(self):
        """Returns token when set."""
        assert get_configured_token() == "test-token"

    @patch.dict(os.environ, {}, clear=True)
    def test_token_missing(self):
        """Returns None when not set."""
        os.environ.pop(AUTH_TOKEN_ENV_VAR, None)
        assert get_configured_token() is None


class TestAuthenticate:
    """Tests for full authentication flow."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_valid_auth(self):
        """Valid Bearer token authenticates."""
        assert authenticate("Bearer valid-token") is True

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_invalid_token(self):
        """Invalid token raises AuthError."""
        with pytest.raises(AuthError) as exc_info:
            authenticate("Bearer wrong-token")

        assert exc_info.value.code == "INVALID_TOKEN"

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_invalid_header_format(self):
        """Non-Bearer header raises AuthError."""
        with pytest.raises(AuthError) as exc_info:
            authenticate("Basic credentials")

        assert exc_info.value.code == "INVALID_HEADER"

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_empty_header(self):
        """Empty header raises AuthError."""
        with pytest.raises(AuthError) as exc_info:
            authenticate("")

        assert exc_info.value.code == "INVALID_HEADER"


class TestRequireAuth:
    """Tests for require_auth helper."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_valid_auth(self):
        """Valid auth passes."""
        assert require_auth("Bearer valid-token") is True

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_none_header(self):
        """None header raises with MISSING_HEADER code."""
        with pytest.raises(AuthError) as exc_info:
            require_auth(None)

        assert exc_info.value.code == "MISSING_HEADER"

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "valid-token"})
    def test_invalid_token(self):
        """Invalid token raises with INVALID_TOKEN code."""
        with pytest.raises(AuthError) as exc_info:
            require_auth("Bearer bad-token")

        assert exc_info.value.code == "INVALID_TOKEN"


class TestAuthError:
    """Tests for AuthError exception."""

    def test_error_message(self):
        """AuthError contains message."""
        err = AuthError("Test message", code="TEST_CODE")
        assert err.message == "Test message"
        assert err.code == "TEST_CODE"
        assert str(err) == "Test message"

    def test_default_code(self):
        """AuthError has default code."""
        err = AuthError("Test message")
        assert err.code == "AUTH_ERROR"


class TestConstantTimeComparison:
    """Tests to verify constant-time comparison is used."""

    @patch.dict(os.environ, {AUTH_TOKEN_ENV_VAR: "secret-token"})
    def test_uses_secrets_compare_digest(self):
        """Verify secrets.compare_digest is called (via code inspection)."""
        # We can't easily test timing, but we can verify the code path
        # The implementation uses secrets.compare_digest which is constant-time
        # This test serves as documentation that we're security-conscious
        import secrets as secrets_module

        original_compare = secrets_module.compare_digest
        call_count = [0]

        def mock_compare(a, b):
            call_count[0] += 1
            return original_compare(a, b)

        with patch.object(secrets_module, 'compare_digest', mock_compare):
            verify_token("secret-token")

        assert call_count[0] == 1, "secrets.compare_digest should be called"
