"""Deprecated Pytest execution wrapper.

This module is deprecated. Please use orchestrator.runners.pytest_runner instead.
"""

import logging
import warnings
import subprocess  # Kept for backward compatibility with tests patching this module
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Import new implementation
from orchestrator.runners.pytest_runner import PytestRunner as NewPytestRunner
from orchestrator.runners.base import TestResult, TestStatus

logger = logging.getLogger(__name__)

# Deprecation warning
warnings.warn(
    "orchestrator.pytest_runner is deprecated, use orchestrator.runners.pytest_runner instead",
    DeprecationWarning,
    stacklevel=2
)


@dataclass
class PytestResult(TestResult):
    """Result of a pytest execution (Legacy compatibility).

    Attributes:
        status: Test execution status (PASSED, FAILED, ERROR, TIMEOUT).
        exit_code: pytest exit code.
        stdout: Captured stdout output.
        stderr: Captured stderr output.
        test_path: Path to the test file that was executed.
    """
    test_path: str = ""

    def is_collection_error(self) -> bool:
        """Check if this result is a collection/import error.
        
        Legacy helper for backward compatibility.
        """
        if self.status != TestStatus.ERROR:
            return False

        # Patterns that indicate collection/import failures
        combined_output = self.stdout + self.stderr
        collection_patterns = [
            "collection error",
            "ImportError",
            "ModuleNotFoundError",
            "SyntaxError",
            "IndentationError",
            "collected 0 items / 1 error",
            "no tests ran",
            "ERROR collecting",
            "cannot import",
        ]

        return any(
            pattern.lower() in combined_output.lower()
            for pattern in collection_patterns
        )

    def get_collection_error_message(self) -> str:
        """Extract a concise error message from collection failure.

        Legacy override for backward compatibility.
        """
        if self.status != TestStatus.ERROR:
            return ""
            
        # If error_message is already set (e.g. by new PytestRunner), use it
        if self.error_message and self.error_message != "Unknown collection error":
            return self.error_message

        combined = self.stdout + self.stderr

        # Try to extract the specific error
        if "ImportError" in combined or "ModuleNotFoundError" in combined:
            return f"Import error: test file cannot import required modules"
        if "SyntaxError" in combined:
            return f"Syntax error: test file has invalid Python syntax"
        if "IndentationError" in combined:
            return f"Indentation error: test file has indentation problems"
        if "collection error" in combined.lower():
            return f"Collection error: pytest could not collect tests from file"

        return f"Test collection failed (exit code {self.exit_code})"


class PytestRunner(NewPytestRunner):
    """Wraps pytest execution (Legacy compatibility)."""

    def run(
        self,
        test_path: str,
        timeout: Optional[int] = None,
        working_dir: Optional[str] = None,
    ) -> PytestResult:
        """Execute pytest on a test file (Legacy method)."""
        # Call the new run_tests method
        base_result = self.run_tests(
            test_path=test_path,
            working_dir=Path(working_dir) if working_dir else None,
            timeout_seconds=timeout,
        )
        
        # Convert to PytestResult
        return PytestResult(
            status=base_result.status,
            stdout=base_result.stdout,
            stderr=base_result.stderr,
            exit_code=base_result.exit_code,
            passed_count=base_result.passed_count,
            failed_count=base_result.failed_count,
            skipped_count=base_result.skipped_count,
            duration_ms=base_result.duration_ms,
            error_message=base_result.error_message,
            test_path=test_path
        )