"""Scout module for codebase exploration.

ADR Hierarchy (Context Injection):
- ADR-000: The Constitution - WHY rich context matters (philosophy)
- ADR-018: The Data Model - WHAT ContextPacket contains (schema, contracts)
- ADR-021: The Resolution - HOW to populate packets (this module implements it)

This module implements ADR-021's retrieval strategy, providing the search
and analysis capabilities that fulfill ADR-000's "rich context" mandate.
The results feed into ADR-018's ContextPacket structure.

Provides standardized interfaces for searching and analyzing codebase patterns
using various strategies (e.g., grep-based, AST-based).

Per ADR-021: Grep-First Scout with recursion control and budget tracking.

Phases implemented:
- Phase 1: Grep-First Scout using Flash model
- Phase 3: Pre-flight routing (complexity classification)
- Phase 4: Budget tracking (recursion_depth, max_depth)
- Phase 5: Deep-scout escalation to Pro model

References:
- ADR-000: Global Context, Atomic Action (The Constitution)
- ADR-018: Context Packets (Data Model - packets populated with our results)
- ADR-021: Recursive Context Strategy (Resolution - we implement this)
"""

from .grep import GrepScout
from .types import (
    ScoutMatch,
    ScoutResult,
    ScoutReport,
    ScoutMode,
    QueryComplexity,
    RecursionBudget,
    ScoutConfig,
    EscalationEvent,
)
from .agent import ScoutAgent, ScoutAgentError
from .delegator import (
    ScoutDelegator,
    DelegationResult,
    classify_and_route,
    estimate_complexity,
)

__version__ = "0.3.0"

__all__ = [
    # Core types
    "ScoutMatch",
    "ScoutResult",
    "ScoutReport",
    # ADR-021: Recursion control types
    "ScoutMode",
    "QueryComplexity",
    "RecursionBudget",
    "ScoutConfig",
    "EscalationEvent",
    # Grep scout
    "GrepScout",
    # Agent
    "ScoutAgent",
    "ScoutAgentError",
    # Delegator (ADR-021 Phase 3/5)
    "ScoutDelegator",
    "DelegationResult",
    "classify_and_route",
    "estimate_complexity",
]