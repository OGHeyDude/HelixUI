"""Sandbox execution models for ADR-021 Recursive Context Strategy.

Provides data models for tiered sandbox execution:
- ProbeResult: Result of code probe execution
"""

from dataclasses import dataclass


@dataclass
class ProbeResult:
    """Result of a sandboxed code probe execution.

    Attributes:
        success: Whether the probe executed successfully
        output: The stdout/result from the probe
        error: Error message if execution failed
        tier_used: Which execution tier was used ("restricted", "hc_open", "docker")
    """
    success: bool
    output: str
    error: str | None = None
    tier_used: str = ""
