"""H-Claude Planning Module.

Two-agent planning architecture for bridging NORTHSTAR goals to queue.json tasks.

Agents:
- Strategist (Pro): Validation, risk assessment, decision classification
- Atomizer (Flash): Atomic task decomposition using 3 criteria

Components:
- strategist: Invokes Pro model for strategic validation
- atomizer: Invokes Flash model for task decomposition
- validator: Validates tasks against 3 atomic criteria
- resolver: Builds dependency DAG, detects cycles
- generator: Produces queue.json from validated tasks
- planner: Main orchestrator entry point
- controller: Routes GO/BLOCKED flows
- suggestion: Post-phase completion suggestions
- self_containment: Validates tasks are self-contained (no external doc reads needed)

Usage:
    from orchestrator.planning import PlanningOrchestrator

    planner = PlanningOrchestrator()
    result = planner.plan_phase("PHASE-011", northstar_path, roadmap_path)
"""

__version__ = "0.1.0"

from orchestrator.planning.strategist import (
    invoke_strategist,
    StrategistResult,
    StrategistError,
    StrategistBlockedError,
    save_brief,
    save_blocker_report,
    TechProfile,
    load_tech_profile,
    clear_tech_profile_cache,
)
from orchestrator.planning.atomizer import (
    invoke_atomizer,
    AtomizerResult,
    AtomizerError,
    AtomizerParseError,
    validate_atomizer_output,
    validate_atomizer_hallucinations,
    validate_atomizer_full,
    AtomizerValidationResult,
)
from orchestrator.planning.hallucination_check import (
    HallucinationChecker,
    HallucinationReport,
    HallucinationCheckError,
    Claim,
    ClaimType,
    check_task_hallucinations,
    check_all_tasks_hallucinations,
    format_hallucination_report,
)
from orchestrator.planning.validator import (
    validate_task,
    validate_all_tasks,
    ValidationResult,
    ValidationIssue,
    ValidationError,
)
from orchestrator.planning.resolver import (
    build_graph,
    detect_cycle,
    topological_sort,
    resolve_dependencies,
    DependencyGraph,
    ResolutionResult,
    CycleDetectedError,
    MissingDependencyError,
)
from orchestrator.planning.generator import (
    generate_queue,
    save_queue,
    merge_with_existing,
    GeneratedQueue,
    QueueMeta,
    GeneratorError,
    format_queue_summary,
)
from orchestrator.planning.controller import (
    route_flow,
    should_proceed,
    evaluate_strategist_result,
    FlowDecision,
    FlowStatus,
)
from orchestrator.planning.planner import (
    PlanningOrchestrator,
    PlanningResult,
    PlanningError,
    plan_phase_cli,
)
from orchestrator.planning.suggestion import (
    generate_suggestion,
    print_completion_suggestion,
    PhaseSuggestion,
    SuggestionError,
)
from orchestrator.planning.context_resolver import (
    ContextResolver,
    ContextResolverError,
    ASTParseError,
    resolve_context_for_task,
)
from orchestrator.planning.self_containment import (
    SelfContainmentValidator,
    SelfContainmentResult,
    SelfContainmentIssue,
    BatchValidationResult as SelfContainmentBatchResult,
    IssueSeverity,
    validate_task_self_containment,
    validate_tasks_self_containment,
    format_self_containment_report,
)

__all__ = [
    # Version
    "__version__",
    # Strategist
    "invoke_strategist",
    "StrategistResult",
    "StrategistError",
    "StrategistBlockedError",
    "save_brief",
    "save_blocker_report",
    # Tech Profile
    "TechProfile",
    "load_tech_profile",
    "clear_tech_profile_cache",
    # Atomizer
    "invoke_atomizer",
    "AtomizerResult",
    "AtomizerError",
    "AtomizerParseError",
    "validate_atomizer_output",
    "validate_atomizer_hallucinations",
    "validate_atomizer_full",
    "AtomizerValidationResult",
    # Hallucination Check
    "HallucinationChecker",
    "HallucinationReport",
    "HallucinationCheckError",
    "Claim",
    "ClaimType",
    "check_task_hallucinations",
    "check_all_tasks_hallucinations",
    "format_hallucination_report",
    # Validator
    "validate_task",
    "validate_all_tasks",
    "ValidationResult",
    "ValidationIssue",
    "ValidationError",
    # Resolver
    "build_graph",
    "detect_cycle",
    "topological_sort",
    "resolve_dependencies",
    "DependencyGraph",
    "ResolutionResult",
    "CycleDetectedError",
    "MissingDependencyError",
    # Generator
    "generate_queue",
    "save_queue",
    "merge_with_existing",
    "GeneratedQueue",
    "QueueMeta",
    "GeneratorError",
    "format_queue_summary",
    # Controller
    "route_flow",
    "should_proceed",
    "evaluate_strategist_result",
    "FlowDecision",
    "FlowStatus",
    # Planner
    "PlanningOrchestrator",
    "PlanningResult",
    "PlanningError",
    "plan_phase_cli",
    # Suggestion
    "generate_suggestion",
    "print_completion_suggestion",
    "PhaseSuggestion",
    "SuggestionError",
    # Context Resolver
    "ContextResolver",
    "ContextResolverError",
    "ASTParseError",
    "resolve_context_for_task",
    # Self-Containment
    "SelfContainmentValidator",
    "SelfContainmentResult",
    "SelfContainmentIssue",
    "SelfContainmentBatchResult",
    "IssueSeverity",
    "validate_task_self_containment",
    "validate_tasks_self_containment",
    "format_self_containment_report",
]
