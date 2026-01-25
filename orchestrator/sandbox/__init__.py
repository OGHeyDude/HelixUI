"""Sandbox execution module for ADR-021 Recursive Context Strategy.

Provides tiered sandboxed code execution:
- Tier 1: RestrictedPython for simple filter operations
- Tier 2: HC-Open proxy if running
- Tier 3: Docker container for full isolation

Usage:
    from orchestrator.sandbox import SafeExecutor, ProbeResult

    executor = SafeExecutor()
    result = executor.execute(
        code="[f for f in files if f.endswith('.py')]",
        context_files=["main.py", "test.py", "README.md"]
    )

    if result.success:
        print(f"Output: {result.output}")
        print(f"Tier used: {result.tier_used}")
    else:
        print(f"Error: {result.error}")
"""

from orchestrator.sandbox.models import ProbeResult
from orchestrator.sandbox.executor import SafeExecutor

__all__ = [
    "ProbeResult",
    "SafeExecutor",
]
