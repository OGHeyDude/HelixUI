"""
Stateless Bearer Token Authentication for H-Claude Orchestrator.

Simple token-based auth using environment variable comparison.
No database, no sessions - just secure constant-time comparison.
"""

import os
import secrets
from typing import Optional

# Environment variable name for the auth token
AUTH_TOKEN_ENV_VAR = "HC_AUTH_TOKEN"


class AuthError(Exception):
    """Authentication error with clear message."""

    def __init__(self, message: str, code: str = "AUTH_ERROR"):
        self.message = message
        self.code = code
        super().__init__(self.message)


def get_configured_token() -> Optional[str]:
    """
    Get the configured auth token from environment.

    Returns:
        The token string if configured, None otherwise.
    """
    return os.environ.get(AUTH_TOKEN_ENV_VAR)


def verify_token(token: str) -> bool:
    """
    Verify a token against the configured environment token.

    Uses constant-time comparison to prevent timing attacks.

    Args:
        token: The token to verify.

    Returns:
        True if token matches, False otherwise.

    Raises:
        AuthError: If no token is configured in environment.
    """
    configured_token = get_configured_token()

    if configured_token is None:
        raise AuthError(
            f"No auth token configured. Set {AUTH_TOKEN_ENV_VAR} environment variable.",
            code="TOKEN_NOT_CONFIGURED"
        )

    if not token:
        return False

    # Use constant-time comparison to prevent timing attacks
    return secrets.compare_digest(token, configured_token)


def get_token_from_header(authorization: str) -> Optional[str]:
    """
    Extract Bearer token from Authorization header.

    Args:
        authorization: The Authorization header value (e.g., "Bearer xxx").

    Returns:
        The extracted token if valid Bearer format, None otherwise.
    """
    if not authorization:
        return None

    parts = authorization.split(maxsplit=1)

    if len(parts) != 2:
        return None

    scheme, token = parts

    if scheme.lower() != "bearer":
        return None

    return token if token else None


def authenticate(authorization: str) -> bool:
    """
    Full authentication flow: extract token from header and verify.

    Args:
        authorization: The Authorization header value.

    Returns:
        True if authenticated successfully.

    Raises:
        AuthError: If authentication fails with details.
    """
    token = get_token_from_header(authorization)

    if token is None:
        raise AuthError(
            "Invalid Authorization header. Expected 'Bearer <token>' format.",
            code="INVALID_HEADER"
        )

    if not verify_token(token):
        raise AuthError(
            "Invalid or expired token.",
            code="INVALID_TOKEN"
        )

    return True


def require_auth(authorization: Optional[str]) -> bool:
    """
    Require authentication, handling missing header gracefully.

    Args:
        authorization: The Authorization header value, may be None.

    Returns:
        True if authenticated successfully.

    Raises:
        AuthError: If authentication fails.
    """
    if authorization is None:
        raise AuthError(
            "Authorization header required.",
            code="MISSING_HEADER"
        )

    return authenticate(authorization)
