"""Atomizer agent invocation for H-Claude planning.

The Atomizer (Opus model - V2) is responsible for:
- Task Architecture: Design work packages for TDD agents with HIGH success probability
- Atomic Principle: ONE concept, ZERO decisions per task
- Context Gatekeeper: Ensure downstream workers have everything they need
- Ordering: Sequence tasks to avoid dependency knots
- ADR Compliance: Query ADRs for mandated patterns (ADR-021)

Input: STRATEGIC_BRIEF.yaml
Output: JSON array of tasks for queue.json
"""

import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx

from orchestrator.config import get_proxy_config
from orchestrator.planning.constants import (
    MAX_SKELETON_SIZE,
    MAX_PROMPT_SIZE,
    PROMPT_SIZE_WARNING_THRESHOLD,
    load_skeleton,
)

logger = logging.getLogger(__name__)

from orchestrator.planning.self_containment import (
    SelfContainmentValidator,
    BatchValidationResult as SelfContainmentBatchResult,
    IssueSeverity,
)
from orchestrator.planning.strategist import TechProfile, load_tech_profile


def query_adr_compliance(
    tasks: list[dict],
    adr_path: Optional[str] = None,
    working_dir: Optional[str] = None,
) -> list[dict]:
    """Query ADRs for mandated patterns and attach to tasks (ADR-021).

    Per ADR-021 Section E (Atomizer ADR Compliance):
    "For each task, query ADRs for mandated libraries/patterns.
    Add to `context.required_context`."

    Args:
        tasks: List of task dicts from Atomizer
        adr_path: Optional explicit path to ADRs directory
        working_dir: Optional working directory for ScoutAgent

    Returns:
        Tasks with enriched context.required_context
    """
    try:
        from orchestrator.scout import ScoutAgent
    except ImportError:
        logger.warning("ScoutAgent not available for ADR compliance check")
        return tasks

    # Determine ADR path
    adrs_dir = Path(adr_path) if adr_path else Path(".claude/PM/SSoT/ADRs")
    if not adrs_dir.exists():
        logger.debug(f"ADRs directory not found: {adrs_dir}")
        return tasks

    # Initialize ScoutAgent
    scout = ScoutAgent(
        working_dir=working_dir or ".",
        timeout=15.0,
        max_results_per_pattern=5,
    )

    if not scout.is_available():
        logger.warning("ScoutAgent not available (ripgrep missing), skipping ADR compliance check")
        return tasks

    for task in tasks:
        task_id = task.get("id", "UNKNOWN")
        description = task.get("description", "")
        target_file = task.get("target_file", "")

        # Build queries based on task content
        queries = []

        # Query for patterns related to the target module
        if target_file:
            module_name = Path(target_file).stem
            queries.append(f"patterns for {module_name}")

        # Query for keywords in description
        if description:
            # Extract key terms
            terms = [w for w in description.lower().split()
                    if len(w) > 4 and w not in ("should", "must", "will", "that", "this", "with")]
            for term in terms[:3]:
                queries.append(f"mandated {term}")

        # Ensure context and required_context exist
        if "context" not in task:
            task["context"] = {}
        if "required_context" not in task["context"]:
            task["context"]["required_context"] = []

        # Run queries and collect results
        for query in queries:
            try:
                report = scout.query(query, search_path=str(adrs_dir))
                if report.total_matches > 0:
                    # Add query as required_context so TDD workers will get this context
                    query_str = f"ADR compliance: {query}"
                    if query_str not in task["context"]["required_context"]:
                        task["context"]["required_context"].append(query_str)
                        logger.debug(f"Added ADR compliance query to {task_id}: {query}")
            except Exception as e:
                logger.debug(f"ADR query failed for {task_id}, query '{query}': {e}")
                continue

    # Log summary
    enriched_count = sum(1 for t in tasks if t.get("context", {}).get("required_context"))
    logger.info(f"ADR compliance check: {enriched_count}/{len(tasks)} tasks enriched with required_context")

    return tasks


class AtomizerError(Exception):
    """Raised when Atomizer invocation fails."""
    pass


class AtomizerParseError(Exception):
    """Raised when Atomizer output cannot be parsed."""
    pass


@dataclass
class AtomizerResult:
    """Result of Atomizer invocation.

    Attributes:
        tasks: List of parsed task dicts
        raw_response: Original response text
        latency_ms: Request time in milliseconds
    """
    tasks: list[dict]
    raw_response: str
    latency_ms: int


def load_prompt_template() -> str:
    """Load the Atomizer prompt template."""
    # New SSoT location: .claude/prompts/planning/atomizer.md
    # Navigate from orchestrator/planning/ -> orchestrator/ -> project_root/ -> .claude/
    template_path = Path(__file__).parent.parent.parent / ".claude" / "prompts" / "planning" / "atomizer.md"
    if not template_path.exists():
        raise AtomizerError(f"Atomizer prompt template not found: {template_path}")
    return template_path.read_text()


def format_atomizer_prompt(
    template: str,
    strategic_brief: dict,
    file_tree: str = "",
    existing_patterns: str = "",
    tech_profile_content: str = "",
) -> str:
    """Format the Atomizer prompt with context.

    Args:
        template: Raw prompt template
        strategic_brief: Parsed STRATEGIC_BRIEF dict
        file_tree: Optional file tree context
        existing_patterns: Optional code patterns
        tech_profile_content: Optional tech profile formatted string

    Returns:
        Formatted prompt string
    """
    import yaml
    brief_yaml = yaml.dump(strategic_brief, default_flow_style=False)

    # Use replace instead of format to avoid JSON brace conflicts
    result = template
    result = result.replace("{strategic_brief_yaml}", brief_yaml)
    result = result.replace("{file_tree}", file_tree or "(File tree not provided)")
    result = result.replace("{existing_patterns}", existing_patterns or "(No patterns specified)")
    result = result.replace("{tech_profile_content}", tech_profile_content or "(No tech profile available)")
    return result


def extract_json_from_response(response: str) -> list[dict]:
    """Extract JSON tasks array from Atomizer response.

    Args:
        response: Raw response text

    Returns:
        List of task dicts

    Raises:
        AtomizerParseError: If JSON cannot be extracted
    """
    # Try to find JSON in code block
    json_block_pattern = r"```json\n(.*?)```"
    matches = re.findall(json_block_pattern, response, re.DOTALL)

    if matches:
        try:
            data = json.loads(matches[0])
            # Handle both direct array and wrapped format
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and "tasks" in data:
                return data["tasks"]
            else:
                raise AtomizerParseError("JSON is not a task array or queue object")
        except json.JSONDecodeError as e:
            raise AtomizerParseError(f"Invalid JSON in code block: {e}")

    # Try to parse entire response as JSON
    try:
        data = json.loads(response)
        if isinstance(data, list):
            return data
        elif isinstance(data, dict) and "tasks" in data:
            return data["tasks"]
    except json.JSONDecodeError:
        pass

    # Try to find JSON array pattern
    array_pattern = r"\[\s*\{.*?\}\s*(?:,\s*\{.*?\}\s*)*\]"
    array_matches = re.findall(array_pattern, response, re.DOTALL)
    if array_matches:
        try:
            return json.loads(array_matches[0])
        except json.JSONDecodeError:
            pass

    raise AtomizerParseError(
        "Could not extract JSON tasks from response. "
        f"Response preview: {response[:200]}..."
    )


def invoke_atomizer(
    strategic_brief: dict,
    file_tree: str = "",
    existing_patterns: str = "",
    skeleton_path: Optional[str] = None,
    tech_profile_path: Optional[str] = None,
    ssot_path: Optional[str] = None,
    timeout: float = 90.0,
    workdir: Optional[str] = None,
) -> AtomizerResult:
    """Invoke the Atomizer agent via Opus proxy (V2).

    The Atomizer is a Task Architect that designs work packages with
    HIGH agent success probability. Uses Opus for judgment-based decomposition.

    Atomic Principle: ONE concept, ZERO decisions per task.

    Args:
        strategic_brief: Parsed STRATEGIC_BRIEF dict from Strategist
        file_tree: Optional file tree for context (overrides skeleton)
        existing_patterns: Optional code patterns
        skeleton_path: Optional path to SKELETON.yaml (ADR-012)
        tech_profile_path: Optional path to TECH_PROFILE.yaml
        ssot_path: Optional path to SSoT directory for profile discovery
        timeout: Request timeout in seconds
        workdir: Working directory for proxy

    Returns:
        AtomizerResult with parsed tasks

    Raises:
        AtomizerError: If invocation fails
        AtomizerParseError: If response parsing fails
    """
    # Load template
    template = load_prompt_template()

    # Use skeleton for file_tree if not explicitly provided (ADR-012)
    effective_file_tree = file_tree
    if not file_tree:
        effective_file_tree = load_skeleton(skeleton_path, ssot_path)

    # Load tech profile (optional, graceful if missing)
    tech_profile_content = ""
    tech_profile = load_tech_profile(
        profile_path=tech_profile_path,
        ssot_path=ssot_path,
    )
    if tech_profile:
        tech_profile_content = tech_profile.to_context_string()

    # Format prompt
    prompt = format_atomizer_prompt(
        template,
        strategic_brief,
        effective_file_tree,
        existing_patterns,
        tech_profile_content,
    )

    # Prompt size safety check
    prompt_size = len(prompt)
    if prompt_size > MAX_PROMPT_SIZE:
        raise AtomizerError(
            f"Prompt too large: {prompt_size:,} bytes exceeds {MAX_PROMPT_SIZE:,} byte limit. "
            f"Skeleton may need further reduction or manual summarization."
        )
    if prompt_size > PROMPT_SIZE_WARNING_THRESHOLD:
        logger.warning(
            f"Atomizer prompt is large: {prompt_size:,} bytes "
            f"(warning threshold: {PROMPT_SIZE_WARNING_THRESHOLD:,}). "
            f"Consider reducing skeleton or context size."
        )
    else:
        logger.debug(f"Atomizer prompt size: {prompt_size:,} bytes")

    # Get Opus proxy config (V2: Atomizer requires judgment, not pattern matching)
    config = get_proxy_config("opus")

    # Build request payload
    payload = {
        "prompt": prompt,
        "workdir": workdir or "/tmp",
    }

    # Send request
    start = time.time()
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{config.base_url}/prompt",
                json=payload,
            )
            latency_ms = int((time.time() - start) * 1000)

            if response.status_code != 200:
                raise AtomizerError(
                    f"Opus proxy returned {response.status_code}: {response.text}"
                )

            data = response.json()
            raw_response = data.get("response", "")

            # Parse tasks from response
            tasks = extract_json_from_response(raw_response)

            # ADR-021: Enrich tasks with ADR compliance context
            try:
                tasks = query_adr_compliance(
                    tasks,
                    adr_path=None,  # Use default
                    working_dir=workdir,
                )
            except Exception as e:
                logger.warning(f"ADR compliance check failed (non-blocking): {e}")

            return AtomizerResult(
                tasks=tasks,
                raw_response=raw_response,
                latency_ms=latency_ms,
            )

    except httpx.TimeoutException:
        raise AtomizerError(f"Atomizer request timed out after {timeout}s")
    except httpx.ConnectError as e:
        raise AtomizerError(f"Failed to connect to Opus proxy: {e}")
    except AtomizerParseError:
        raise
    except Exception as e:
        raise AtomizerError(f"Atomizer invocation failed: {e}")


def validate_atomizer_output(tasks: list[dict]) -> tuple[bool, list[str]]:
    """Basic validation of Atomizer output format.

    Args:
        tasks: List of task dicts

    Returns:
        Tuple of (valid, list of error messages)
    """
    errors = []

    if not tasks:
        errors.append("No tasks generated")
        return False, errors

    required_fields = ["id", "description", "target_file"]

    for i, task in enumerate(tasks):
        if not isinstance(task, dict):
            errors.append(f"Task {i}: not a dict")
            continue

        for field in required_fields:
            if field not in task or not task[field]:
                errors.append(f"Task {i}: missing or empty '{field}'")

    return len(errors) == 0, errors


def validate_atomizer_v2_output(
    output: dict,
) -> tuple[bool, list[str], list[str]]:
    """Validate Atomizer V2 output format with atomic checks.

    V2 adds:
    - Top-level status (success|blocked)
    - atomic_check block on each task
    - modification_anchor for wire/modify tasks
    - Structured pattern_refs

    Args:
        output: Full Atomizer output dict with meta, status, tasks

    Returns:
        Tuple of (valid, errors, warnings)
    """
    errors = []
    warnings = []

    # Check top-level status
    status = output.get("status")
    if status not in ("success", "blocked"):
        errors.append(f"Missing or invalid top-level 'status': {status}")

    # If blocked, tasks should be empty and blocking_reason set
    if status == "blocked":
        if output.get("tasks"):
            warnings.append("Status is 'blocked' but tasks array is not empty")
        if not output.get("blocking_reason"):
            errors.append("Status is 'blocked' but 'blocking_reason' is missing")
        # Blocked output is valid if it has a reason
        return len(errors) == 0, errors, warnings

    tasks = output.get("tasks", [])
    if not tasks:
        errors.append("No tasks generated (status is 'success' but tasks empty)")
        return False, errors, warnings

    for i, task in enumerate(tasks):
        task_id = task.get("id", f"task_{i}")

        # Basic required fields
        for field in ["id", "description", "target_file", "northstar_goal"]:
            if not task.get(field):
                errors.append(f"{task_id}: missing required field '{field}'")

        # V2: atomic_check validation
        atomic_check = task.get("atomic_check")
        if atomic_check:
            for check in ["single_concept", "no_decisions", "contract_defined", "verification_clear"]:
                if atomic_check.get(check) is not True:
                    warnings.append(f"{task_id}: atomic_check.{check} is not true")

            pattern_strategy = atomic_check.get("pattern_strategy")
            if pattern_strategy not in ("existing_ref", "inline_defined"):
                warnings.append(f"{task_id}: atomic_check.pattern_strategy should be 'existing_ref' or 'inline_defined'")
        else:
            warnings.append(f"{task_id}: missing atomic_check block")

        # V2: modification_anchor for wire/modify tasks
        task_type = task.get("task_type", "build")
        if task_type in ("wire", "modify"):
            context = task.get("context", {})
            anchor = context.get("modification_anchor")
            if not anchor:
                warnings.append(f"{task_id}: task_type='{task_type}' but no modification_anchor")
            elif anchor:
                for field in ["target_file", "search_text", "action", "content_description"]:
                    if not anchor.get(field):
                        warnings.append(f"{task_id}: modification_anchor missing '{field}'")
                if "is_approximate" not in anchor:
                    warnings.append(f"{task_id}: modification_anchor missing 'is_approximate' field")

        # V2: verification with tdd_phase
        context = task.get("context", {})
        verification = context.get("verification")
        if verification:
            if not verification.get("command"):
                warnings.append(f"{task_id}: verification missing 'command'")
            if verification.get("tdd_phase") not in ("red", "green", "refactor", "n/a", None):
                warnings.append(f"{task_id}: verification.tdd_phase should be red|green|refactor|n/a")
        else:
            warnings.append(f"{task_id}: missing context.verification")

        # V2: constraints check
        constraints = context.get("constraints", [])
        if not constraints:
            warnings.append(f"{task_id}: missing context.constraints")

    return len(errors) == 0, errors, warnings


# Integration keywords that signal a task needs wiring
INTEGRATION_KEYWORDS = [
    "command", "cli", "endpoint", "route", "api", "service",
    "handler", "controller", "view", "action", "plugin"
]

# Known entry points for wiring
ENTRY_POINTS = {
    "orchestrator/cli.py": "CLI commands",
    "orchestrator/api.py": "API endpoints",
    "orchestrator/execution.py": "Pipeline stages",
    "orchestrator/daemon/service.py": "Daemon services",
}


def detect_wire_requirements(
    task: dict,
    skeleton: str,
    existing_files: Optional[list[str]] = None,
) -> Optional[dict]:
    """Detect if a BUILD task needs a WIRE task for integration.

    Signals for requiring wiring:
    1. New file not in skeleton
    2. Integration keywords in description
    3. Explicit integration context

    Args:
        task: Task dict to analyze
        skeleton: SKELETON.yaml content
        existing_files: List of existing file paths

    Returns:
        Wire task template dict if needed, None otherwise
    """
    target_file = task.get("target_file", "")
    description = task.get("description", "").lower()
    task_type = task.get("task_type", "build")

    # Skip if already a wire or modify task
    if task_type in ("wire", "modify"):
        return None

    # Skip if task already has integration context marked as not requiring wiring
    context = task.get("context", {})
    integration = context.get("integration", {})
    if integration.get("requires_wiring") is False:
        return None

    # Signal 1: New file not in skeleton or existing files
    is_new_file = True
    if existing_files and target_file:
        is_new_file = target_file not in existing_files
    if skeleton and target_file:
        is_new_file = is_new_file and target_file not in skeleton

    # Signal 2: Integration keywords
    has_integration_keyword = any(kw in description for kw in INTEGRATION_KEYWORDS)

    # Signal 3: Explicit requires_wiring
    explicit_wiring = integration.get("requires_wiring", False)

    # Determine if wiring is needed
    needs_wiring = explicit_wiring or (is_new_file and has_integration_keyword)

    if not needs_wiring:
        return None

    # Determine wire target (entry point)
    wire_target = integration.get("wire_target")
    if not wire_target:
        # Auto-detect based on keywords
        if any(kw in description for kw in ["cli", "command"]):
            wire_target = "orchestrator/cli.py"
        elif any(kw in description for kw in ["api", "endpoint", "route"]):
            wire_target = "orchestrator/api.py"
        elif any(kw in description for kw in ["daemon", "service"]):
            wire_target = "orchestrator/daemon/service.py"
        else:
            wire_target = "orchestrator/cli.py"  # Default

    # Extract symbol to wire
    export_requirements = integration.get("export_requirements", [])
    if not export_requirements:
        # Try to extract from target_file name
        if target_file:
            module_name = Path(target_file).stem
            export_requirements = [module_name]

    # Build wire task template
    wire_task = {
        "id": f"{task['id']}-WIRE",
        "task_type": "wire",
        "description": f"Wire {task['id']} into {Path(wire_target).stem}",
        "target_file": wire_target,
        "dependencies": [task["id"]],
        "northstar_goal": task.get("northstar_goal", ""),
        "status": "open",
        "priority": task.get("priority", 2),
        "context": {
            "wire_source": {
                "from_task": task["id"],
                "symbol": export_requirements[0] if export_requirements else "",
                "import_path": target_file.replace("/", ".").replace(".py", "") if target_file else "",
            },
            "constraints": [
                f"MUST import from {target_file.replace('/', '.').replace('.py', '') if target_file else 'module'}",
                f"MUST add integration to {wire_target}",
            ],
        },
    }

    return wire_task


def validate_wire_coverage(tasks: list[dict]) -> tuple[bool, list[str]]:
    """Validate that all BUILD tasks requiring wiring have WIRE tasks.

    Args:
        tasks: List of task dicts

    Returns:
        Tuple of (valid, list of error messages)
    """
    errors = []

    # Find all BUILD tasks requiring wiring
    build_tasks_needing_wire = {}
    for task in tasks:
        task_type = task.get("task_type", "build")
        if task_type != "build":
            continue

        context = task.get("context", {})
        integration = context.get("integration", {})
        if integration.get("requires_wiring", False):
            build_tasks_needing_wire[task["id"]] = task

    # Find all WIRE tasks and their dependencies
    wire_task_deps = set()
    for task in tasks:
        task_type = task.get("task_type", "build")
        if task_type != "wire":
            continue

        # Check wire_source.from_task
        context = task.get("context", {})
        wire_source = context.get("wire_source", {})
        from_task = wire_source.get("from_task")
        if from_task:
            wire_task_deps.add(from_task)

        # Also check dependencies
        for dep in task.get("dependencies", []):
            wire_task_deps.add(dep)

    # Validate all BUILD tasks requiring wiring have WIRE tasks
    for task_id, task in build_tasks_needing_wire.items():
        if task_id not in wire_task_deps:
            errors.append(
                f"Validation failed: BUILD task {task_id} has requires_wiring=true "
                f"but no WIRE task depends on it"
            )

    return len(errors) == 0, errors


def validate_atomizer_hallucinations(
    tasks: list[dict],
    skeleton_path: Optional[str] = None,
    requirements_path: Optional[str] = None,
    package_json_path: Optional[str] = None,
    threshold: int = 2,
) -> tuple[bool, list[str]]:
    """Validate tasks for hallucinated claims.

    Anti-hallucination gate that verifies:
    - File paths exist in SKELETON.yaml or are marked for creation
    - Dependencies exist in requirements.txt or package.json
    - Module references exist in SKELETON.yaml

    Args:
        tasks: List of task dicts from Atomizer
        skeleton_path: Path to SKELETON.yaml
        requirements_path: Path to requirements.txt
        package_json_path: Path to package.json
        threshold: Max unverified claims before blocking (default: 2)

    Returns:
        Tuple of (all_passed, list of error messages)
    """
    from orchestrator.planning.hallucination_check import (
        HallucinationChecker,
        HallucinationReport,
    )

    # Build package paths list
    package_paths = []
    if requirements_path:
        package_paths.append(Path(requirements_path))
    if package_json_path:
        package_paths.append(Path(package_json_path))

    # Auto-discover paths if not provided
    if not skeleton_path:
        default_skeleton = Path(".claude/PM/SSoT/SKELETON.yaml")
        if default_skeleton.exists():
            skeleton_path = str(default_skeleton)

    if not package_paths:
        default_req = Path("requirements.txt")
        if default_req.exists():
            package_paths.append(default_req)
        default_pkg = Path("ui/package.json")
        if default_pkg.exists():
            package_paths.append(default_pkg)

    checker = HallucinationChecker(
        skeleton_path=Path(skeleton_path) if skeleton_path else None,
        package_paths=package_paths if package_paths else None,
        threshold=threshold,
    )

    errors = []
    all_passed = True

    for task in tasks:
        task_id = task.get("id", "UNKNOWN")
        report = checker.check(task)

        if report.blocked:
            all_passed = False
            errors.append(
                f"Task {task_id}: BLOCKED by hallucination gate - "
                f"{len(report.unverified_claims)} unverified claims (threshold: {threshold})"
            )
            for claim in report.unverified_claims:
                errors.append(f"  [UNVERIFIED] {claim.type.value}: {claim.value}")

    return all_passed, errors


@dataclass
class AtomizerValidationResult:
    """Complete validation result for Atomizer output.

    Attributes:
        format_valid: Whether format validation passed
        format_errors: Format validation errors
        hallucination_valid: Whether hallucination check passed
        hallucination_errors: Hallucination check errors
        self_containment_valid: Whether self-containment check passed
        self_containment_errors: Self-containment error messages
        self_containment_warnings: Self-containment warning messages
        wire_coverage_valid: Whether BUILD tasks have WIRE tasks
        wire_coverage_errors: Wire coverage validation errors
        valid: Overall validity (all error checks must pass)
    """
    format_valid: bool
    format_errors: list[str]
    hallucination_valid: bool
    hallucination_errors: list[str]
    self_containment_valid: bool = True
    self_containment_errors: list[str] = None
    self_containment_warnings: list[str] = None
    wire_coverage_valid: bool = True
    wire_coverage_errors: list[str] = None

    def __post_init__(self):
        if self.self_containment_errors is None:
            self.self_containment_errors = []
        if self.self_containment_warnings is None:
            self.self_containment_warnings = []
        if self.wire_coverage_errors is None:
            self.wire_coverage_errors = []

    @property
    def valid(self) -> bool:
        return (
            self.format_valid
            and self.hallucination_valid
            and self.self_containment_valid
            and self.wire_coverage_valid
        )

    @property
    def all_errors(self) -> list[str]:
        return (
            self.format_errors
            + self.hallucination_errors
            + self.self_containment_errors
            + self.wire_coverage_errors
        )

    @property
    def all_warnings(self) -> list[str]:
        return self.self_containment_warnings


def validate_self_containment(
    tasks: list[dict],
    worktree_root: Optional[Path] = None,
    known_terms: Optional[dict[str, str]] = None,
) -> tuple[bool, list[str], list[str]]:
    """Validate tasks for self-containment.

    Self-containment ensures tasks are actionable without external document reads:
    - File paths are explicit (absolute or worktree-relative)
    - Domain terms are defined inline
    - External doc references include relevant excerpts

    Args:
        tasks: List of task dicts from Atomizer
        worktree_root: Optional root path for file validation
        known_terms: Optional domain terms that should be defined

    Returns:
        Tuple of (all_passed, error_messages, warning_messages)
    """
    validator = SelfContainmentValidator(
        known_terms=known_terms,
        worktree_root=worktree_root,
    )

    result = validator.validate_batch(tasks)

    errors = []
    warnings = []

    for task_result in result.task_results:
        task_id = task_result.task_id
        for issue in task_result.issues:
            msg = f"Task {task_id} [{issue.field}]: {issue.message}"
            if issue.severity == IssueSeverity.ERROR:
                errors.append(msg)
            elif issue.severity == IssueSeverity.WARNING:
                warnings.append(msg)
            # INFO is not reported by default

    return result.valid, errors, warnings


def validate_atomizer_full(
    tasks: list[dict],
    skeleton_path: Optional[str] = None,
    requirements_path: Optional[str] = None,
    package_json_path: Optional[str] = None,
    hallucination_threshold: int = 2,
    skip_hallucination_check: bool = False,
    skip_self_containment_check: bool = False,
    skip_wire_coverage_check: bool = False,
    worktree_root: Optional[Path] = None,
    known_terms: Optional[dict[str, str]] = None,
) -> AtomizerValidationResult:
    """Full validation of Atomizer output with format, hallucination, self-containment, and wire coverage checks.

    Args:
        tasks: List of task dicts from Atomizer
        skeleton_path: Path to SKELETON.yaml
        requirements_path: Path to requirements.txt
        package_json_path: Path to package.json
        hallucination_threshold: Max unverified claims before blocking
        skip_hallucination_check: Skip hallucination check (default: False)
        skip_self_containment_check: Skip self-containment check (default: False)
        skip_wire_coverage_check: Skip wire coverage check (default: False)
        worktree_root: Root path for self-containment file validation
        known_terms: Domain terms for self-containment validation

    Returns:
        AtomizerValidationResult with all validation results
    """
    # Format validation
    format_valid, format_errors = validate_atomizer_output(tasks)

    # Hallucination validation
    if skip_hallucination_check:
        hallucination_valid = True
        hallucination_errors = []
    else:
        hallucination_valid, hallucination_errors = validate_atomizer_hallucinations(
            tasks,
            skeleton_path=skeleton_path,
            requirements_path=requirements_path,
            package_json_path=package_json_path,
            threshold=hallucination_threshold,
        )

    # Self-containment validation
    if skip_self_containment_check:
        self_containment_valid = True
        self_containment_errors = []
        self_containment_warnings = []
    else:
        self_containment_valid, self_containment_errors, self_containment_warnings = (
            validate_self_containment(
                tasks,
                worktree_root=worktree_root,
                known_terms=known_terms,
            )
        )

    # Wire coverage validation (BUILD tasks must have WIRE tasks)
    if skip_wire_coverage_check:
        wire_coverage_valid = True
        wire_coverage_errors = []
    else:
        wire_coverage_valid, wire_coverage_errors = validate_wire_coverage(tasks)

    return AtomizerValidationResult(
        format_valid=format_valid,
        format_errors=format_errors,
        hallucination_valid=hallucination_valid,
        hallucination_errors=hallucination_errors,
        self_containment_valid=self_containment_valid,
        self_containment_errors=self_containment_errors,
        self_containment_warnings=self_containment_warnings,
        wire_coverage_valid=wire_coverage_valid,
        wire_coverage_errors=wire_coverage_errors,
    )
