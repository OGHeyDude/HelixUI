"""Runner factory for test execution.

DEPRECATED (ADR-019 supersedes ADR-014):
This module is deprecated. The pluggable runner pattern has been replaced
by agent-driven test execution with system-level verification.

Migration Status: Phase 1 (Transition)
- Still functional but emits DeprecationWarning
- Used as fallback in tdd_cycle.py
- Will be removed in Phase 3/4

See ADR-019 "Migration from ADR-014" for the full migration plan.
"""

import warnings
from pathlib import Path
from typing import Optional, Dict

from orchestrator.runners.base import TestRunner
from orchestrator.runners.detection import detect_language, RunnerType

# Emit deprecation warning when module is imported
warnings.warn(
    "orchestrator.runners.factory is DEPRECATED (ADR-019 supersedes ADR-014). "
    "Use agent-driven test execution instead. "
    "See ADR-019 'Migration from ADR-014' for details.",
    DeprecationWarning,
    stacklevel=2
)


class UnsupportedLanguageError(Exception):
    """Raised when no runner is available for the detected language."""
    pass


class RunnerFactory:
    """Factory for creating and caching test runners."""

    def __init__(self):
        self._runners: Dict[RunnerType, TestRunner] = {}

    def get_runner(self, file_path: str, project_root: Optional[Path] = None) -> TestRunner:
        """Get the appropriate runner for the given file.
        
        Args:
            file_path: Path to the test file
            project_root: Root directory of the project
            
        Returns:
            An instance of TestRunner
            
        Raises:
            UnsupportedLanguageError: If no runner is found for the file
        """
        info = detect_language(file_path, project_root)
        
        if info.runner_hint == RunnerType.PYTEST:
            return self._get_pytest_runner()
        elif info.runner_hint == RunnerType.VITEST:
            return self._get_vitest_runner()
        
        raise UnsupportedLanguageError(f"No runner supported for: {file_path} (detected: {info.language})")

    def _get_pytest_runner(self) -> TestRunner:
        if RunnerType.PYTEST not in self._runners:
            try:
                from orchestrator.runners.pytest_runner import PytestRunner
                self._runners[RunnerType.PYTEST] = PytestRunner()
            except ImportError:
                # Stub implementation if not yet available
                raise UnsupportedLanguageError("PytestRunner not implemented yet")
        return self._runners[RunnerType.PYTEST]

    def _get_vitest_runner(self) -> TestRunner:
        if RunnerType.VITEST not in self._runners:
            try:
                from orchestrator.runners.vitest_runner import VitestRunner
                self._runners[RunnerType.VITEST] = VitestRunner()
            except ImportError:
                # Stub implementation if not yet available
                raise UnsupportedLanguageError("VitestRunner not implemented yet")
        return self._runners[RunnerType.VITEST]


# Global instance for easy access
_factory = RunnerFactory()

def get_runner(file_path: str, project_root: Optional[Path] = None) -> TestRunner:
    """Convenience function to get a runner from the global factory."""
    return _factory.get_runner(file_path, project_root)
