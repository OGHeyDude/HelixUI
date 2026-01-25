"""Test runners package.

DEPRECATION NOTICE (ADR-019 supersedes ADR-014):
============================================

The pluggable test runners introduced in ADR-014 are DEPRECATED.
ADR-019 (Language-Agnostic Verification Cycle) replaces this with
agent-driven test execution.

Migration Status: Phase 1 (Transition)
- Runners still functional but emit DeprecationWarning
- Used as fallback in tdd_cycle.py during transition
- Will be removed in Phase 3/4 of migration

What remains (NOT deprecated):
- TestRunner (base class) - kept for type definitions
- TestResult, TestStatus - kept for result typing

What IS deprecated:
- PytestRunner, VitestRunner - use agent-driven execution
- RunnerFactory, get_runner - use agent-driven execution
- detect_language - constraints in Context Packet specify framework

See ADR-019 "Migration from ADR-014" section for full migration plan.
"""

import warnings

from orchestrator.runners.base import TestRunner, TestResult, TestStatus


def _deprecated_import(name: str):
    """Emit deprecation warning for deprecated imports."""
    warnings.warn(
        f"orchestrator.runners.{name} is DEPRECATED (ADR-019 supersedes ADR-014). "
        "Use agent-driven test execution instead. "
        "See ADR-019 'Migration from ADR-014' for details.",
        DeprecationWarning,
        stacklevel=3
    )


# Lazy imports with deprecation warnings for deprecated components
def __getattr__(name: str):
    if name == "RunnerFactory":
        _deprecated_import("RunnerFactory")
        from orchestrator.runners.factory import RunnerFactory
        return RunnerFactory
    elif name == "get_runner":
        _deprecated_import("get_runner")
        from orchestrator.runners.factory import get_runner
        return get_runner
    elif name == "UnsupportedLanguageError":
        _deprecated_import("UnsupportedLanguageError")
        from orchestrator.runners.factory import UnsupportedLanguageError
        return UnsupportedLanguageError
    elif name == "PytestRunner":
        _deprecated_import("PytestRunner")
        from orchestrator.runners.pytest_runner import PytestRunner
        return PytestRunner
    elif name == "VitestRunner":
        _deprecated_import("VitestRunner")
        from orchestrator.runners.vitest_runner import VitestRunner
        return VitestRunner
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    # Kept (not deprecated)
    "TestRunner",
    "TestResult",
    "TestStatus",
    # Deprecated (will emit warnings on import)
    "RunnerFactory",
    "get_runner",
    "UnsupportedLanguageError",
    "PytestRunner",
    "VitestRunner",
]