"""
Safeguards module for ADR-015 Self-Healing Pipeline.

Provides safety mechanisms to prevent:
- Runaway costs (CostCircuitBreaker)
- Scope reduction during simplification (SimplifyGuardrail)
"""

from .cost import CostCircuitBreaker, CostCheckResult
from .simplify import SimplifyGuardrail, create_approval_request

__all__ = [
    "CostCircuitBreaker",
    "CostCheckResult",
    "SimplifyGuardrail",
    "create_approval_request",
]
