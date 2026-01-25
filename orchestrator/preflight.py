"""Pre-flight checks for orchestrator operations (ADR-021).

This module provides validation functions that should be run before
starting orchestrator operations. Per ADR-021, ripgrep is a prerequisite
for the Agentic RAG system.

Usage:
    from orchestrator.preflight import check_ripgrep, run_preflight_checks

    if not check_ripgrep():
        print("Warning: ripgrep (rg) not installed. Install for better search performance.")

    # Or run all preflight checks
    results = run_preflight_checks()
"""

import shutil
from dataclasses import dataclass
from typing import Callable


def check_ripgrep() -> bool:
    """Verify ripgrep (rg) is installed and available on PATH.

    Ripgrep is required for the "Grep First" rule in ADR-021.
    It provides 10x faster search than standard grep and respects .gitignore.

    Returns:
        True if ripgrep is available, False otherwise.
    """
    return shutil.which("rg") is not None


@dataclass
class PreflightResult:
    """Result of a preflight check.

    Attributes:
        name: Name of the check.
        passed: True if check passed.
        message: Description or error message.
    """
    name: str
    passed: bool
    message: str


def run_preflight_checks() -> list[PreflightResult]:
    """Run all preflight checks and return results.

    Returns:
        List of PreflightResult for each check.
    """
    checks: list[tuple[str, Callable[[], bool], str, str]] = [
        (
            "ripgrep",
            check_ripgrep,
            "ripgrep (rg) is available",
            "ripgrep (rg) not found. Install: https://github.com/BurntSushi/ripgrep"
        ),
    ]

    results = []
    for name, check_fn, success_msg, failure_msg in checks:
        passed = check_fn()
        results.append(PreflightResult(
            name=name,
            passed=passed,
            message=success_msg if passed else failure_msg
        ))

    return results
