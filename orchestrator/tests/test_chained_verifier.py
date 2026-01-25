"""Integration tests for ChainedVerifier (ADR-020).

Tests REAL verification chain execution.
NO MOCKS - uses actual subprocess calls.
"""

import tempfile
from pathlib import Path
import pytest

from orchestrator.verification.chained import ChainedVerifier, ChainResult, StepResult


class TestChainedVerifier:
    """Integration tests for ChainedVerifier with real subprocess execution."""

    def test_successful_chain(self):
        """Test chain where all steps pass."""
        steps = [
            {"type": "command", "command": "echo step1", "success_exit_code": 0},
            {"type": "command", "command": "echo step2", "success_exit_code": 0},
            {"type": "command", "command": "echo step3", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is True
        assert result.failed_step is None
        assert len(result.results) == 3

        # Verify all steps executed successfully
        for idx, step_result in enumerate(result.results):
            assert step_result.success is True
            assert step_result.exit_code == 0
            assert step_result.step_index == idx
            assert f"step{idx+1}" in step_result.stdout

    def test_failing_chain_stops_at_first_failure(self):
        """Test chain stops at first failing step."""
        steps = [
            {"type": "command", "command": "echo step1", "success_exit_code": 0},
            {"type": "command", "command": "false", "success_exit_code": 0},  # This will fail
            {"type": "command", "command": "echo step3", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is False
        assert result.failed_step == 1
        assert len(result.results) == 2  # Only first two steps executed

        # Verify first step passed
        assert result.results[0].success is True
        assert result.results[0].exit_code == 0

        # Verify second step failed
        assert result.results[1].success is False
        assert result.results[1].exit_code == 1

    def test_empty_chain(self):
        """Test empty verification chain."""
        steps = []
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is True
        assert result.failed_step is None
        assert len(result.results) == 0

    def test_single_step_chain_success(self):
        """Test single step that passes."""
        steps = [
            {"type": "command", "command": "echo hello", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is True
        assert result.failed_step is None
        assert len(result.results) == 1
        assert result.results[0].success is True
        assert "hello" in result.results[0].stdout

    def test_single_step_chain_failure(self):
        """Test single step that fails."""
        steps = [
            {"type": "command", "command": "false", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is False
        assert result.failed_step == 0
        assert len(result.results) == 1
        assert result.results[0].success is False

    def test_working_directory_context(self):
        """Test command execution respects working directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)

            # Create a test file
            test_file = tmppath / "marker.txt"
            test_file.write_text("exists")

            steps = [
                {"type": "command", "command": "test -f marker.txt", "success_exit_code": 0},
            ]
            verifier = ChainedVerifier(steps, cwd=str(tmppath))
            result = verifier.run()

            assert result.success is True
            assert result.results[0].exit_code == 0

    def test_working_directory_failure(self):
        """Test command fails when file doesn't exist in working directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            steps = [
                {"type": "command", "command": "test -f nonexistent.txt", "success_exit_code": 0},
            ]
            verifier = ChainedVerifier(steps, cwd=tmpdir)
            result = verifier.run()

            assert result.success is False
            assert result.failed_step == 0

    def test_custom_success_exit_code(self):
        """Test verification with non-zero success exit code."""
        steps = [
            # Use 'test' command which returns 1 for false - treat as success
            {"type": "command", "command": "test 1 -eq 2", "success_exit_code": 1},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is True
        assert result.results[0].exit_code == 1
        assert result.results[0].success is True

    def test_stdout_stderr_capture(self):
        """Test stdout and stderr are captured correctly."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)

            # Create a script that writes to both stdout and stderr
            script = tmppath / "test.sh"
            script.write_text("#!/bin/bash\necho 'output to stdout'\necho 'output to stderr' >&2\n")
            script.chmod(0o755)

            steps = [
                {"type": "command", "command": str(script), "success_exit_code": 0},
            ]
            verifier = ChainedVerifier(steps)
            result = verifier.run()

            assert result.success is True
            assert "output to stdout" in result.results[0].stdout
            assert "output to stderr" in result.results[0].stderr

    def test_timeout_handling(self):
        """Test timeout is handled gracefully."""
        steps = [
            {"type": "command", "command": "sleep 10", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps, timeout_secs=1)
        result = verifier.run()

        assert result.success is False
        assert result.failed_step == 0
        assert result.results[0].exit_code == -1
        assert "timed out" in result.results[0].stderr.lower()

    def test_command_with_arguments(self):
        """Test commands with arguments are parsed correctly."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            test_file = tmppath / "test.txt"
            test_file.write_text("content\n")

            steps = [
                {"type": "command", "command": f"cat {test_file}", "success_exit_code": 0},
            ]
            verifier = ChainedVerifier(steps)
            result = verifier.run()

            assert result.success is True
            assert "content" in result.results[0].stdout

    def test_command_with_pipes_not_supported(self):
        """Test that shell pipes are not supported (shlex limitation).

        Note: shlex.split treats pipes as literal arguments, not shell operators.
        Commands with pipes will be passed literally to the command (echo in this case),
        which succeeds but doesn't execute the pipe as expected.
        """
        steps = [
            {"type": "command", "command": "echo 'hello world' | grep hello", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        # Command succeeds but pipes are literal args to echo, not shell pipes
        assert result.success is True
        assert "|" in result.results[0].stdout  # Pipe character appears in output
        assert "grep" in result.results[0].stdout  # grep appears as literal text

    def test_multiple_failures_only_first_recorded(self):
        """Test that only first failure is recorded in chain."""
        steps = [
            {"type": "command", "command": "echo step1", "success_exit_code": 0},
            {"type": "command", "command": "false", "success_exit_code": 0},
            {"type": "command", "command": "false", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        assert result.success is False
        assert result.failed_step == 1  # First failure
        assert len(result.results) == 2  # Third step never ran

    def test_chain_result_attributes(self):
        """Test ChainResult contains all expected attributes."""
        steps = [
            {"type": "command", "command": "echo test", "success_exit_code": 0},
        ]
        verifier = ChainedVerifier(steps)
        result = verifier.run()

        # Verify ChainResult structure
        assert hasattr(result, 'success')
        assert hasattr(result, 'failed_step')
        assert hasattr(result, 'results')
        assert isinstance(result.results, list)

        # Verify StepResult structure
        step_result = result.results[0]
        assert hasattr(step_result, 'step_index')
        assert hasattr(step_result, 'command')
        assert hasattr(step_result, 'exit_code')
        assert hasattr(step_result, 'stdout')
        assert hasattr(step_result, 'stderr')
        assert hasattr(step_result, 'success')

    def test_file_based_verification(self):
        """Test verification steps that check file existence and content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)

            # Create test files
            (tmppath / "file1.txt").write_text("content1")
            (tmppath / "file2.txt").write_text("content2")

            steps = [
                {"type": "command", "command": "test -f file1.txt", "success_exit_code": 0},
                {"type": "command", "command": "test -f file2.txt", "success_exit_code": 0},
                {"type": "command", "command": "grep content1 file1.txt", "success_exit_code": 0},
            ]
            verifier = ChainedVerifier(steps, cwd=str(tmppath))
            result = verifier.run()

            assert result.success is True
            assert len(result.results) == 3
            assert all(r.success for r in result.results)
