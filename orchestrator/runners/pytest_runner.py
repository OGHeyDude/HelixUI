"""Pytest implementation of TestRunner.

This module provides the PytestRunner class which wraps pytest execution
and captures output for the TDD execution loop, extending the base TestRunner.

DEPRECATED: This module is deprecated per ADR-019 (Language-Agnostic TDD).
Use agent-driven test execution instead. The agent determines the test framework
from project files and runs tests via bash commands.
"""

import logging
import subprocess
import warnings

# Emit deprecation warning when module is imported
warnings.warn(
    "orchestrator.runners.pytest_runner is deprecated per ADR-019. "
    "Use agent-driven test execution instead.",
    DeprecationWarning,
    stacklevel=2
)
from pathlib import Path
from typing import Optional

from orchestrator.runners.base import TestRunner, TestResult, TestStatus

logger = logging.getLogger(__name__)


class PytestRunner(TestRunner):
    """Wraps pytest execution with output capture and timeout support."""

    def __init__(self, default_timeout: int = 10) -> None:
        """Initialize PytestRunner.

        Args:
            default_timeout: Default timeout in seconds (default: 10).
        """
        self._default_timeout = default_timeout

    @property
    def default_timeout(self) -> int:
        """Default timeout in seconds for this runner."""
        return self._default_timeout

    def run_tests(
        self,
        test_path: str,
        working_dir: Optional[Path] = None,
        timeout_seconds: Optional[int] = None,
    ) -> TestResult:
        """Execute pytest on a test file.

        Args:
            test_path: Path to the test file to execute.
            working_dir: Working directory for pytest (uses test file dir if None).
            timeout_seconds: Timeout in seconds (uses default_timeout if None).

        Returns:
            TestResult with status, exit code, and captured output.
        """
        timeout = timeout_seconds if timeout_seconds is not None else self.default_timeout
        test_path_obj = Path(test_path)

        # Check if test file exists
        if not test_path_obj.exists():
            logger.warning(f"Test file not found: {test_path}")
            return TestResult(
                status=TestStatus.ERROR,
                stdout="",
                stderr=f"Test file not found: {test_path}",
                exit_code=2,
                error_message=f"Test file not found: {test_path}"
            )

        # Determine working directory
        cwd = working_dir if working_dir else test_path_obj.parent

        # Build pytest command
        cmd = [
            "python3",
            "-m",
            "pytest",
            str(test_path_obj),
            "-v",
            "--tb=short",
            "-s",  # Capture stdout
        ]

        logger.info(f"Running pytest on {test_path} with timeout={timeout}s")

        try:
            result = subprocess.run(
                cmd,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=timeout,
            )

            # Parse the results
            parsed_result = self.parse_results(result.stdout + result.stderr)
            
            # Update with exit code and raw output
            parsed_result.exit_code = result.returncode
            parsed_result.stdout = result.stdout
            parsed_result.stderr = result.stderr
            
            # Determine status from exit code if not already set by parse_results
            if result.returncode == 0:
                parsed_result.status = TestStatus.PASSED
            elif result.returncode == 1:
                parsed_result.status = TestStatus.FAILED
            else:
                # Exit code 2 = user interrupt, 3 = internal error, etc.
                parsed_result.status = TestStatus.ERROR
                if not parsed_result.error_message:
                    parsed_result.error_message = f"Pytest failed with exit code {result.returncode}"

            logger.info(f"Pytest completed with status={parsed_result.status}, exit_code={result.returncode}")
            return parsed_result

        except subprocess.TimeoutExpired:
            logger.warning(f"Pytest timed out after {timeout}s on {test_path}")
            return TestResult(
                status=TestStatus.TIMEOUT,
                stdout="",
                stderr=f"Test execution timed out after {timeout} seconds",
                exit_code=-1,
                error_message=f"Test execution timed out after {timeout} seconds"
            )

        except Exception as e:
            logger.error(f"Unexpected error running pytest: {e}")
            return TestResult(
                status=TestStatus.ERROR,
                stdout="",
                stderr=str(e),
                exit_code=-1,
                error_message=str(e)
            )

    def parse_results(self, raw_output: str) -> TestResult:
        """Parse raw test output into TestResult.

        Args:
            raw_output: Raw stdout/stderr from test command

        Returns:
            Parsed TestResult
        """
        # Basic parsing of pytest output summary line
        # Example: "=== 1 passed, 2 failed, 1 skipped in 0.12s ==="
        passed = 0
        failed = 0
        skipped = 0
        duration = 0

        # Look for the summary line
        import re
        summary_match = re.search(r"==.* (\d+) passed.*==", raw_output)
        if summary_match:
            passed = int(summary_match.group(1))
            
        summary_match = re.search(r"==.* (\d+) failed.*==", raw_output)
        if summary_match:
            failed = int(summary_match.group(1))
            
        summary_match = re.search(r"==.* (\d+) skipped.*==", raw_output)
        if summary_match:
            skipped = int(summary_match.group(1))
            
        duration_match = re.search(r"in (\d+\.\d+)s", raw_output)
        if duration_match:
            duration = int(float(duration_match.group(1)) * 1000)

        # Detect collection errors
        is_error = False
        error_message = None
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
        
        for pattern in collection_patterns:
            if pattern.lower() in raw_output.lower():
                is_error = True
                # Try to find a more specific message
                lines = raw_output.splitlines()
                for line in lines:
                    if pattern.lower() in line.lower():
                        error_message = line.strip()
                        break
                if not error_message:
                    error_message = f"Collection error: {pattern}"
                break

        status = TestStatus.PASSED
        if is_error:
            status = TestStatus.ERROR
        elif failed > 0:
            status = TestStatus.FAILED

        return TestResult(
            status=status,
            stdout="",  # Will be filled by run_tests
            stderr="",  # Will be filled by run_tests
            exit_code=0, # Will be filled by run_tests
            passed_count=passed,
            failed_count=failed,
            skipped_count=skipped,
            duration_ms=duration,
            error_message=error_message
        )

    @property
    def supported_extensions(self) -> list[str]:
        """File extensions this runner supports."""
        return [".py"]

    @property
    def name(self) -> str:
        """Human-readable runner name."""
        return "pytest"

    def run(self, test_path: str, timeout: Optional[int] = None, working_dir: Optional[str] = None) -> TestResult:
        """Legacy run method for backward compatibility."""
        return self.run_tests(test_path, Path(working_dir) if working_dir else None, timeout)
