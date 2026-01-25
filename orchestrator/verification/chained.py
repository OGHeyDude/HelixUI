"""Chained verification executor.

Executes a sequence of verification steps, stopping at the first failure.
"""

import subprocess
import shlex
from dataclasses import dataclass
from typing import Optional


@dataclass
class StepResult:
    """Result of a single verification step."""
    step_index: int
    command: str
    exit_code: int
    stdout: str
    stderr: str
    success: bool


@dataclass
class ChainResult:
    """Result of a verification chain."""
    success: bool
    failed_step: Optional[int]
    results: list[StepResult]


class ChainedVerifier:
    """Executes verification steps sequentially, stopping at first failure."""

    def __init__(
        self,
        steps: list[dict],
        cwd: Optional[str] = None,
        timeout_secs: int = 300
    ):
        """Initialize the chained verifier.

        Args:
            steps: List of step dicts with keys: type, command, success_exit_code
            cwd: Working directory for command execution
            timeout_secs: Timeout per step in seconds
        """
        self.steps = steps
        self.cwd = cwd
        self.timeout_secs = timeout_secs

    def run(self) -> ChainResult:
        """Execute verification steps sequentially.

        Returns:
            ChainResult with overall success, failed step index, and all step results
        """
        results = []
        failed_step = None

        for idx, step in enumerate(self.steps):
            command = step.get("command", "")
            success_exit_code = step.get("success_exit_code", 0)

            # Parse and execute command
            try:
                cmd_parts = shlex.split(command)
                proc = subprocess.run(
                    cmd_parts,
                    cwd=self.cwd,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_secs
                )

                exit_code = proc.returncode
                stdout = proc.stdout
                stderr = proc.stderr
                success = (exit_code == success_exit_code)

            except subprocess.TimeoutExpired:
                exit_code = -1
                stdout = ""
                stderr = f"Command timed out after {self.timeout_secs} seconds"
                success = False
            except Exception as e:
                exit_code = -1
                stdout = ""
                stderr = f"Command execution failed: {str(e)}"
                success = False

            # Record result
            step_result = StepResult(
                step_index=idx,
                command=command,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                success=success
            )
            results.append(step_result)

            # Stop on first failure
            if not success:
                failed_step = idx
                break

        # Overall success if all steps passed
        overall_success = (failed_step is None)

        return ChainResult(
            success=overall_success,
            failed_step=failed_step,
            results=results
        )
