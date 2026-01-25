"""Context management for H-Conductor orchestrator (ADR-021).

This package provides:
- ScoutCache: SQLite-based persistent cache for Scout query results
- IterationContext: Context for task iteration tracking (re-exported)
- ExecutionContext: Context for pipeline execution (re-exported)
- validate_prompt_context: ADR-000 pre-dispatch context validation
- estimate_tokens: Token count estimation utility
"""

from orchestrator.context.scout_cache import ScoutCache
from orchestrator.context.validator import (
    validate_prompt_context,
    estimate_tokens,
    get_context_metrics,
    MIN_CONTEXT_CHARS,
    REQUIRED_SECTIONS,
)

# Re-export from iteration_context module (renamed from context.py conflict)
# Note: orchestrator/context.py was renamed to orchestrator/iteration_context.py
# to avoid package/module naming conflict
try:
    from orchestrator.iteration_context import (
        IterationContext,
        get_budget_for_complexity,
        QARejection,
        TDDError,
        CodeReference,
        BUDGET_TRIVIAL,
        BUDGET_STANDARD,
        BUDGET_COMPLEX,
    )
except ImportError:
    # Fallback for backward compatibility - context.py still exists
    # This uses exec to load it as a different module name
    import sys
    import importlib.util
    from pathlib import Path

    _context_py = Path(__file__).parent.parent / "context.py"
    if _context_py.exists():
        _spec = importlib.util.spec_from_file_location(
            "orchestrator.iteration_context", _context_py
        )
        _module = importlib.util.module_from_spec(_spec)
        sys.modules["orchestrator.iteration_context"] = _module
        _spec.loader.exec_module(_module)
        IterationContext = _module.IterationContext
        get_budget_for_complexity = _module.get_budget_for_complexity
        QARejection = _module.QARejection
        TDDError = _module.TDDError
        CodeReference = _module.CodeReference
        BUDGET_TRIVIAL = _module.BUDGET_TRIVIAL
        BUDGET_STANDARD = _module.BUDGET_STANDARD
        BUDGET_COMPLEX = _module.BUDGET_COMPLEX
    else:
        IterationContext = None
        get_budget_for_complexity = None
        QARejection = None
        TDDError = None
        CodeReference = None
        BUDGET_TRIVIAL = None
        BUDGET_STANDARD = None
        BUDGET_COMPLEX = None

# Re-export ExecutionContext from execution module
from orchestrator.execution import ExecutionContext

# ADR-000: ContextBuilder for rich context injection
from orchestrator.context.builder import (
    ContextBuilder,
    ContextPacket,
    build_tdd_context,
    build_planning_context,
    DEFAULT_TOKEN_BUDGET,
    TDD_WORKER_BUDGET,
    PLANNING_AGENT_BUDGET,
)

__all__ = [
    "ScoutCache",
    "IterationContext",
    "ExecutionContext",
    "get_budget_for_complexity",
    "QARejection",
    "TDDError",
    "CodeReference",
    "BUDGET_TRIVIAL",
    "BUDGET_STANDARD",
    "BUDGET_COMPLEX",
    # ADR-000 context validation
    "validate_prompt_context",
    "estimate_tokens",
    "get_context_metrics",
    "MIN_CONTEXT_CHARS",
    "REQUIRED_SECTIONS",
    # ADR-000 ContextBuilder
    "ContextBuilder",
    "ContextPacket",
    "build_tdd_context",
    "build_planning_context",
    "DEFAULT_TOKEN_BUDGET",
    "TDD_WORKER_BUDGET",
    "PLANNING_AGENT_BUDGET",
]
