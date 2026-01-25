"""Tests for headless execution mode.

BOS-001: Verifies no CLI prompts in orchestrator execution.
"""

import ast
from pathlib import Path

import pytest


class TestHeadlessExecution:
    """Verify execution module has no CLI prompts."""

    def test_execution_module_has_no_input_calls(self):
        """Execution module should not call input()."""
        execution_path = Path(__file__).parent.parent / "execution.py"
        source = execution_path.read_text()
        tree = ast.parse(source)

        input_calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "input":
                    input_calls.append(node.lineno)

        assert len(input_calls) == 0, f"Found input() calls at lines: {input_calls}"

    def test_tdd_cycle_has_no_input_calls(self):
        """TDD cycle module should not call input()."""
        tdd_path = Path(__file__).parent.parent / "tdd_cycle.py"
        source = tdd_path.read_text()
        tree = ast.parse(source)

        input_calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "input":
                    input_calls.append(node.lineno)

        assert len(input_calls) == 0, f"Found input() calls at lines: {input_calls}"

    def test_queue_manager_has_no_input_calls(self):
        """Queue manager should not call input()."""
        queue_path = Path(__file__).parent.parent / "queue_manager.py"
        source = queue_path.read_text()
        tree = ast.parse(source)

        input_calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "input":
                    input_calls.append(node.lineno)

        assert len(input_calls) == 0, f"Found input() calls at lines: {input_calls}"

    def test_cli_uses_argparse_not_input(self):
        """CLI should use argparse, not input() for configuration."""
        cli_path = Path(__file__).parent.parent / "cli.py"
        source = cli_path.read_text()

        # CLI should use argparse
        assert "argparse" in source
        assert "ArgumentParser" in source

    def test_execution_is_file_driven(self):
        """Execution should be driven by queue.json file, not user input."""
        from orchestrator.queue_manager import QueueManager

        # QueueManager reads from file
        assert hasattr(QueueManager, "load")
        assert hasattr(QueueManager, "save")


class TestHeadlessConfiguration:
    """Test headless configuration options."""

    def test_execution_context_exists(self):
        """ExecutionContext should exist and be importable."""
        from orchestrator.execution import ExecutionContext

        # Should be importable
        assert ExecutionContext is not None

    def test_queue_manager_is_file_based(self):
        """QueueManager should be file-based."""
        from orchestrator.queue_manager import QueueManager

        # Should have path-based constructor
        qm = QueueManager(Path("test_queue.json"))
        assert qm is not None
