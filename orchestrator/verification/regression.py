"""Regression verification module for H-Claude pipeline.

This module implements full test suite execution to detect regressions -
tests that were passing before but fail after code changes.

The RegressionVerifier runs the complete test suite and compares results
to baseline to identify new failures introduced by the current task.
"""

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class RegressionResult:
    """Result of regression verification.

    Attributes:
        success: True if no new failures detected.
        new_failures: Tests that were passing before but now fail.
        total_tests: Total number of tests run.
        passed_tests: Number of tests that passed.
        failed_tests: Number of tests that failed (including pre-existing).
        test_output: Raw output from test runner.
        error: Error message if test execution failed.
    """

    success: bool
    new_failures: list[str] = field(default_factory=list)
    total_tests: int = 0
    passed_tests: int = 0
    failed_tests: int = 0
    test_output: str = ""
    error: Optional[str] = None

    @classmethod
    def from_error(cls, error: str) -> "RegressionResult":
        """Create a failed result from an error message."""
        return cls(success=False, error=error)


class RegressionVerifier:
    """Verify code changes don't break existing tests.

    Runs the full test suite and detects new failures that indicate
    regressions caused by the current code changes.

    Example:
        verifier = RegressionVerifier(project_root=Path("."))
        result = verifier.run_full_suite()
        if not result.success:
            print(f"Regressions found: {result.new_failures}")
    """

    def __init__(
        self,
        project_root: Path,
        test_command: Optional[str] = None,
        baseline_path: Optional[Path] = None,
        timeout: int = 300,
    ):
        """Initialize the regression verifier.

        Args:
            project_root: Root path of the project.
            test_command: Command to run tests (auto-detected if None).
            baseline_path: Path to baseline test results for comparison.
            timeout: Test execution timeout in seconds.
        """
        self.project_root = project_root
        self.test_command = test_command or self._detect_test_command()
        self.baseline_path = baseline_path
        self.timeout = timeout

    def _detect_test_command(self) -> str:
        """Auto-detect the appropriate test command for the project."""
        # Check for Python projects
        if (self.project_root / "pyproject.toml").exists() or (
            self.project_root / "pytest.ini"
        ).exists():
            return "python -m pytest --tb=short -q"

        # Check for Node.js projects
        package_json = self.project_root / "package.json"
        if package_json.exists():
            try:
                pkg = json.loads(package_json.read_text())
                if "vitest" in pkg.get("devDependencies", {}):
                    return "npm test"
                elif "jest" in pkg.get("devDependencies", {}):
                    return "npm test"
            except (json.JSONDecodeError, KeyError):
                pass
            return "npm test"

        # Check for Go projects
        if (self.project_root / "go.mod").exists():
            return "go test ./..."

        # Check for Rust projects
        if (self.project_root / "Cargo.toml").exists():
            return "cargo test"

        # Default to pytest
        return "python -m pytest --tb=short -q"

    def run_full_suite(
        self,
        test_dir: Optional[str] = None,
        extra_args: Optional[list[str]] = None,
    ) -> RegressionResult:
        """Run the full test suite.

        Args:
            test_dir: Specific test directory (uses project default if None).
            extra_args: Additional arguments to pass to the test runner.

        Returns:
            RegressionResult with test outcomes.
        """
        cmd = self.test_command
        if test_dir:
            cmd = f"{cmd} {test_dir}"
        if extra_args:
            cmd = f"{cmd} {' '.join(extra_args)}"

        logger.info(f"Running regression tests: {cmd}")

        try:
            result = subprocess.run(
                cmd,
                shell=True,
                cwd=self.project_root,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )

            output = result.stdout + result.stderr

            # Parse test results
            total, passed, failed = self._parse_test_output(output, result.returncode)

            # Compare with baseline to find new failures
            new_failures = []
            if self.baseline_path and self.baseline_path.exists():
                new_failures = self._compare_with_baseline(output)

            # Success if no new failures (or no failures at all)
            success = result.returncode == 0 or (
                len(new_failures) == 0 and self.baseline_path is not None
            )

            return RegressionResult(
                success=success,
                new_failures=new_failures,
                total_tests=total,
                passed_tests=passed,
                failed_tests=failed,
                test_output=output,
            )

        except subprocess.TimeoutExpired:
            return RegressionResult.from_error(
                f"Test execution timed out after {self.timeout}s"
            )
        except Exception as e:
            return RegressionResult.from_error(f"Test execution failed: {e}")

    def _parse_test_output(
        self, output: str, exit_code: int
    ) -> tuple[int, int, int]:
        """Parse test output to extract counts.

        Args:
            output: Raw test output.
            exit_code: Test runner exit code.

        Returns:
            Tuple of (total, passed, failed) counts.
        """
        import re

        total = passed = failed = 0

        # Try pytest format: "5 passed, 2 failed, 1 error"
        pytest_match = re.search(
            r"(\d+)\s+passed.*?(\d+)\s+failed", output, re.IGNORECASE
        )
        if pytest_match:
            passed = int(pytest_match.group(1))
            failed = int(pytest_match.group(2))
            total = passed + failed
            return total, passed, failed

        # Try "X passed" only
        passed_match = re.search(r"(\d+)\s+passed", output, re.IGNORECASE)
        if passed_match:
            passed = int(passed_match.group(1))
            total = passed

        # Try "X failed" only
        failed_match = re.search(r"(\d+)\s+failed", output, re.IGNORECASE)
        if failed_match:
            failed = int(failed_match.group(1))
            total = passed + failed if passed else failed

        # Try jest/vitest format: "Tests: 3 passed, 1 failed, 4 total"
        jest_match = re.search(
            r"Tests?:\s*(?:(\d+)\s+passed,?\s*)?(?:(\d+)\s+failed,?\s*)?(\d+)\s+total",
            output,
            re.IGNORECASE,
        )
        if jest_match:
            passed = int(jest_match.group(1) or 0)
            failed = int(jest_match.group(2) or 0)
            total = int(jest_match.group(3))
            return total, passed, failed

        # If we couldn't parse, use exit code
        if exit_code == 0 and total == 0:
            # Assume at least some tests passed
            total = passed = 1

        return total, passed, failed

    def _compare_with_baseline(self, current_output: str) -> list[str]:
        """Compare current failures with baseline to find new failures.

        Args:
            current_output: Current test run output.

        Returns:
            List of test names that are new failures.
        """
        import re

        # Extract failed test names from current output
        current_failures = set()

        # Pytest format: FAILED tests/test_foo.py::test_bar
        for match in re.finditer(r"FAILED\s+([^\s]+)", current_output):
            current_failures.add(match.group(1))

        # Jest/Vitest format: ✕ test name
        for match in re.finditer(r"[✕✗x]\s+(.+)", current_output):
            current_failures.add(match.group(1).strip())

        if not current_failures:
            return []

        # Load baseline failures
        try:
            baseline_content = self.baseline_path.read_text()
            baseline_data = json.loads(baseline_content)
            baseline_failures = set(baseline_data.get("known_failures", []))
        except (json.JSONDecodeError, KeyError):
            # If baseline is raw output, parse it the same way
            baseline_failures = set()
            for match in re.finditer(r"FAILED\s+([^\s]+)", baseline_content):
                baseline_failures.add(match.group(1))

        # New failures = current - baseline
        new_failures = current_failures - baseline_failures
        return sorted(list(new_failures))

    def save_baseline(self, output_path: Path, test_output: str) -> None:
        """Save current test results as baseline for future comparison.

        Args:
            output_path: Path to save baseline.
            test_output: Current test output to use as baseline.
        """
        import re

        failures = []
        for match in re.finditer(r"FAILED\s+([^\s]+)", test_output):
            failures.append(match.group(1))

        baseline = {
            "known_failures": failures,
            "created_at": __import__("datetime").datetime.now().isoformat(),
        }

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(baseline, indent=2))
        logger.info(f"Saved baseline with {len(failures)} known failures to {output_path}")


def run_regression_check(
    project_root: Path,
    test_command: Optional[str] = None,
    baseline_path: Optional[Path] = None,
) -> RegressionResult:
    """Convenience function to run regression verification.

    Args:
        project_root: Root path of the project.
        test_command: Command to run tests (auto-detected if None).
        baseline_path: Path to baseline test results.

    Returns:
        RegressionResult with test outcomes.
    """
    verifier = RegressionVerifier(
        project_root=project_root,
        test_command=test_command,
        baseline_path=baseline_path,
    )
    return verifier.run_full_suite()
