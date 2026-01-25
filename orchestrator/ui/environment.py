"""
Environment readiness check for Playwright and browser dependencies.

This module provides functions to verify that Playwright is properly installed
and that required browser dependencies are available before attempting UI tests.
"""

import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional


@dataclass
class EnvironmentStatus:
    """Result of an environment readiness check."""
    ready: bool
    playwright_installed: bool
    browsers_installed: bool
    error_message: Optional[str] = None


def check_playwright_installed() -> bool:
    """Check if Playwright Python package is installed."""
    try:
        import playwright
        return True
    except ImportError:
        return False


def check_browsers_installed() -> bool:
    """Check if Playwright browsers are installed."""
    try:
        result = subprocess.run(
            ["playwright", "install", "--dry-run"],
            capture_output=True,
            text=True,
            timeout=30
        )
        # If dry-run succeeds without errors, browsers are available
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def check_node_installed() -> bool:
    """Check if Node.js is available (required by Playwright)."""
    return shutil.which("node") is not None


def check_environment() -> EnvironmentStatus:
    """
    Perform a full environment readiness check for Playwright.

    Returns:
        EnvironmentStatus with details about what's available/missing.
    """
    playwright_ok = check_playwright_installed()

    if not playwright_ok:
        return EnvironmentStatus(
            ready=False,
            playwright_installed=False,
            browsers_installed=False,
            error_message="Playwright package not installed. Run: pip install playwright"
        )

    node_ok = check_node_installed()
    if not node_ok:
        return EnvironmentStatus(
            ready=False,
            playwright_installed=True,
            browsers_installed=False,
            error_message="Node.js not found. Playwright requires Node.js to run."
        )

    browsers_ok = check_browsers_installed()
    if not browsers_ok:
        return EnvironmentStatus(
            ready=False,
            playwright_installed=True,
            browsers_installed=False,
            error_message="Playwright browsers not installed. Run: playwright install"
        )

    return EnvironmentStatus(
        ready=True,
        playwright_installed=True,
        browsers_installed=True
    )


def ensure_environment_ready() -> None:
    """
    Check environment and raise if not ready.

    Raises:
        RuntimeError: If the environment is not ready for Playwright operations.
    """
    status = check_environment()
    if not status.ready:
        raise RuntimeError(f"Playwright environment not ready: {status.error_message}")
