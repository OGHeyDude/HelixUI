"""Vitest implementation of TestRunner.

DEPRECATED: This module is deprecated per ADR-019 (Language-Agnostic TDD).
Use agent-driven test execution instead. The agent determines the test framework
from project files and runs tests via bash commands.
"""

import json
import logging
import subprocess
import os
import signal
import warnings
from pathlib import Path
from typing import Optional, List

from orchestrator.runners.base import TestRunner, TestResult, TestStatus
from orchestrator.utils import cleanup_process_tree

# Emit deprecation warning when module is imported
warnings.warn(
    "orchestrator.runners.vitest_runner is deprecated per ADR-019. "
    "Use agent-driven test execution instead.",
    DeprecationWarning,
    stacklevel=2
)

logger = logging.getLogger(__name__)

class VitestRunner(TestRunner):
    """Vitest execution runner for TypeScript and JavaScript tests."""

    def __init__(self, default_timeout: int = 30) -> None:
        """Initialize VitestRunner.

        Args:
            default_timeout: Default timeout in seconds (default: 30).
        """
        self._default_timeout = default_timeout

    @property
    def default_timeout(self) -> int:
        """Default timeout in seconds for this runner."""
        return self._default_timeout

    @property
    def name(self) -> str:
        return "vitest"

    @property
    def supported_extensions(self) -> List[str]:
        return [".ts", ".tsx", ".js", ".jsx"]

    def _find_config(self, working_dir: Path) -> Optional[Path]:
        """Locate vitest.config.ts or tsconfig.json in working_dir or parent directories."""
        # Vitest configs to look for
        vitest_configs = [
            "vitest.config.ts",
            "vitest.config.mts",
            "vitest.config.cts",
            "vitest.config.js",
            "vitest.config.mjs",
            "vitest.config.cjs",
        ]

        # Search up the directory tree for vitest config
        search_dir = working_dir
        while search_dir != search_dir.parent:  # Stop at filesystem root
            for config_name in vitest_configs:
                path = search_dir / config_name
                if path.exists():
                    return path
            # Also check for package.json which indicates project root
            if (search_dir / "package.json").exists():
                break
            search_dir = search_dir.parent

        # fallback to tsconfig.json in working_dir
        tsconfig = working_dir / "tsconfig.json"
        if tsconfig.exists():
            return tsconfig

        return None

    def _load_tsconfig(self, tsconfig_path: Path) -> dict:
        """Load and parse tsconfig.json, handling errors."""
        try:
            with open(tsconfig_path, 'r') as f:
                return json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Malformed tsconfig.json at {tsconfig_path}: {e}")
        except Exception as e:
            raise ValueError(f"Error reading tsconfig.json at {tsconfig_path}: {e}")

    def run_tests(
        self,
        test_path: str,
        working_dir: Optional[Path] = None,
        timeout_seconds: Optional[int] = None,
    ) -> TestResult:
        """Run vitest and return parsed results."""
        timeout = timeout_seconds if timeout_seconds is not None else self.default_timeout
        test_path_obj = Path(test_path)

        # If working_dir is not provided, use the directory containing the test file
        initial_cwd = working_dir or test_path_obj.parent

        # Locate config - this might be in a parent directory
        config_path = self._find_config(initial_cwd)

        # Use the config's directory as cwd (vitest needs to run from project root)
        # If no config found, fall back to initial_cwd
        if config_path:
            cwd = config_path.parent
        else:
            cwd = initial_cwd

        # Build vitest command with JSON reporter
        # We use npx vitest to ensure it's available in the project
        # --run: run tests once and exit (no watch mode)
        # --reporter=json: output results in JSON format
        cmd = [
            "npx", "vitest", "run",
            str(test_path_obj),
            "--reporter=json"
        ]

        # Add config flag if found
        if config_path:
            if config_path.name.startswith("vitest.config"):
                cmd.extend(["--config", str(config_path)])
                logger.info(f"Using Vitest config: {config_path}")
            elif config_path.name == "tsconfig.json":
                try:
                    # Validate tsconfig
                    self._load_tsconfig(config_path)
                    logger.info(f"Detected and validated tsconfig.json: {config_path}")
                except ValueError as e:
                    return TestResult(
                        status=TestStatus.ERROR,
                        stdout="",
                        stderr=str(e),
                        exit_code=-1,
                        error_message=str(e)
                    )

        logger.info(f"Running vitest: {' '.join(cmd)} (cwd={cwd})")
        
        try:
            # Use process group to ensure child processes are killed on timeout
            process = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                preexec_fn=os.setsid if hasattr(os, 'setsid') and os.name != 'nt' else None
            )
            
            try:
                stdout, stderr = process.communicate(timeout=timeout)
                exit_code = process.returncode
            except subprocess.TimeoutExpired:
                # Kill the whole process group
                cleanup_process_tree(process.pid)
                
                stdout, stderr = process.communicate()
                logger.warning(f"Vitest timed out after {timeout}s")
                return TestResult(
                    status=TestStatus.TIMEOUT,
                    stdout=stdout,
                    stderr=stderr,
                    exit_code=-1,
                    error_message=f"Timed out after {timeout}s"
                )

            # Parse results from stdout (vitest with --reporter=json writes to stdout)
            result = self.parse_results(stdout)
            
            # Enrich with stderr and exit code if not already set
            result.stderr = stderr
            result.exit_code = exit_code
            
            # If status is PASSED/FAILED but exit code indicates error (not 0 or 1), 
            # or if JSON parsing failed and gave us a default PASSED, check for collection errors.
            if result.status in [TestStatus.PASSED, TestStatus.FAILED] and exit_code not in [0, 1]:
                # Heuristic for collection/import errors
                if "error" in stderr.lower() or "failed" in stderr.lower() or not stdout:
                    result.status = TestStatus.ERROR
                    result.error_message = result.error_message or "Collection or execution error"

            return result

        except Exception as e:
            logger.error(f"Unexpected error running vitest: {e}")
            return TestResult(
                status=TestStatus.ERROR,
                stdout="",
                stderr=str(e),
                exit_code=-1,
                error_message=str(e)
            )

    def _strip_cjs_warning(self, output: str) -> str:
        """Strip the Vite CJS deprecation warning from output."""
        # This warning is noise that obscures actual test results
        import re
        return re.sub(
            r'\[33mThe CJS build of Vite\'s Node API is deprecated\.[^\[]*\[39m\s*',
            '',
            output
        )

    def _extract_failure_messages(self, data: dict) -> str:
        """Extract failure messages from vitest JSON results."""
        failures = []
        for tr in data.get("testResults", []):
            for ar in tr.get("assertionResults", []):
                if ar.get("status") == "failed":
                    test_name = ar.get("fullName", ar.get("title", "unknown test"))
                    for msg in ar.get("failureMessages", []):
                        # Truncate long stack traces - just keep the assertion error
                        lines = msg.split('\n')
                        error_line = lines[0] if lines else msg
                        failures.append(f"{test_name}: {error_line}")
        return "\n".join(failures[:5])  # Limit to first 5 failures

    def parse_results(self, raw_output: str) -> TestResult:
        """Parse vitest JSON output into TestResult."""
        try:
            # Strip Vite CJS warning for cleaner output
            raw_output = self._strip_cjs_warning(raw_output)

            # Find JSON in output (might have noise from npx or vitest startup)
            data = None
            if "{" in raw_output:
                start_idx = raw_output.find("{")
                end_idx = raw_output.rfind("}") + 1
                json_str = raw_output[start_idx:end_idx]
                try:
                    data = json.loads(json_str)
                except json.JSONDecodeError:
                    pass

            if not data:
                return TestResult(
                    status=TestStatus.FAILED, # Default if we can't parse but expected JSON
                    stdout=raw_output,
                    stderr="",
                    exit_code=-1,
                    error_message="Could not parse Vitest JSON output"
                )

            # Vitest JSON reporter format
            passed = data.get("numPassedTests", 0)
            failed = data.get("numFailedTests", 0)
            skipped = data.get("numPendingTests", 0) + data.get("numTodoTests", 0)
            
            # success is true if all tests passed
            success = data.get("success", False)
            
            # Determine status
            if success:
                status = TestStatus.PASSED
            else:
                status = TestStatus.FAILED
            
            # Check for collection errors (total tests = 0 and success = false)
            if data.get("numTotalTests", 0) == 0 and not success:
                status = TestStatus.ERROR
                # Try to find error message in testResults if available
                error_msg = "No tests were executed"
                for tr in data.get("testResults", []):
                    if tr.get("message"):
                        error_msg = tr.get("message")
                        break
                return TestResult(
                    status=TestStatus.ERROR,
                    stdout=raw_output,
                    stderr="",
                    exit_code=-1,
                    passed_count=passed,
                    failed_count=failed,
                    skipped_count=skipped,
                    error_message=error_msg
                )

            # Extract failure messages for better feedback to model
            error_message = None
            if not success:
                error_message = self._extract_failure_messages(data)

            return TestResult(
                status=status,
                stdout=raw_output,
                stderr="",
                exit_code=0 if success else 1,
                passed_count=passed,
                failed_count=failed,
                skipped_count=skipped,
                duration_ms=0,  # Duration could be calculated from testResults if needed
                error_message=error_message
            )

        except Exception as e:
            logger.error(f"Error parsing vitest results: {e}")
            return TestResult(
                status=TestStatus.ERROR,
                stdout=raw_output,
                stderr="",
                exit_code=-1,
                error_message=f"Parse error: {str(e)}"
            )
