"""DNA Drift Check module for H-Conductor.

This module implements the DNA traceability system that ensures every task
traces back to a NorthStar goal. It prevents "orphan features" - code that
doesn't connect to any strategic objective.

DNA Traceability: Goal 4 - "Every ticket must trace back to NorthStar; reject orphan features"
"""

import argparse
import json
import logging
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from orchestrator.models import TaskModel, QueueModel

# Optional metrics import - gracefully handle if not available
try:
    from orchestrator.observability.metrics import MetricsCollector
    _METRICS_AVAILABLE = True
except ImportError:
    _METRICS_AVAILABLE = False

# Global metrics collector instance for DNA checks
_dna_metrics: Optional["MetricsCollector"] = None


def _get_dna_metrics() -> Optional["MetricsCollector"]:
    """Get or create DNA metrics collector."""
    global _dna_metrics
    if not _METRICS_AVAILABLE:
        return None
    if _dna_metrics is None:
        _dna_metrics = MetricsCollector(metrics_path=".claude/metrics.json")
    return _dna_metrics

logger = logging.getLogger(__name__)


class NorthStarError(Exception):
    """Raised when NorthStar parsing fails."""

    pass


class TaskNotFoundError(Exception):
    """Raised when a task ID is not found in the queue."""

    pass


@dataclass
class LineageResult:
    """Result of a lineage check for a single task.

    Attributes:
        valid: Whether the task traces to a NorthStar goal.
        matched_goal: The goal ID that was matched (e.g., "goal_4"), or None if no match.
        message: Descriptive message about the lineage result.
    """

    valid: bool
    matched_goal: Optional[str]
    message: str


@dataclass
class DNAValidationResult:
    """Result of validating all tasks in a queue for DNA traceability.

    Attributes:
        valid: True if all tasks trace to NorthStar goals.
        orphan_tasks: List of task IDs that don't trace to any goal.
        valid_tasks: List of task IDs that have valid lineage.
    """

    valid: bool
    orphan_tasks: list[str]
    valid_tasks: list[str]


@dataclass
class MergeGateResult:
    """Result of pre-merge DNA gate check.

    Attributes:
        approved: Whether the merge is approved.
        reason: Explanation of the decision.
        lineage_valid: Whether goal lineage check passed.
        integration_valid: Whether code integration check passed.
        orphan_symbols: List of symbols not reachable from entry points.
    """

    approved: bool
    reason: str
    lineage_valid: bool = True
    integration_valid: bool = True
    orphan_symbols: list[str] = None

    def __post_init__(self):
        if self.orphan_symbols is None:
            self.orphan_symbols = []


def parse_northstar(path: str) -> dict[str, str]:
    """Parse NORTHSTAR.md and extract goals from multiple sections.

    Extracts:
    - Numbered goals from ## Goals section (goal_1, goal_2, etc.)
    - PHASE entries from entire document as checkbox items (phase_18, etc.)

    Args:
        path: Path to the NORTHSTAR.md file.

    Returns:
        Dictionary mapping goal IDs (e.g., "goal_1", "phase_18") to descriptions.

    Raises:
        NorthStarError: If the file is not found or cannot be parsed.
    """
    filepath = Path(path)
    if not filepath.exists():
        raise NorthStarError(f"NorthStar file not found: {path}")

    content = filepath.read_text()

    goals: dict[str, str] = {}

    # Parse ## Goals section (existing logic)
    goals_section_match = re.search(
        r"##\s*Goals\s*\n(.*?)(?:\n##|\Z)", content, re.DOTALL | re.IGNORECASE
    )

    if goals_section_match:
        goals_text = goals_section_match.group(1)

        # Match numbered goals: "N. **Title** - Description" or "N. **Title**"
        goal_pattern = re.compile(
            r"(\d+)\.\s*\*\*([^*]+)\*\*(?:\s*[-\u2013\u2014]\s*(.+?))?(?=\n\d+\.|\n##|\Z)",
            re.DOTALL,
        )

        for match in goal_pattern.finditer(goals_text):
            goal_num = match.group(1)
            goal_title = match.group(2).strip()
            goal_desc = match.group(3).strip() if match.group(3) else ""

            goal_id = f"goal_{goal_num}"
            full_description = f"{goal_title} - {goal_desc}" if goal_desc else goal_title
            goals[goal_id] = full_description

    # Parse ALL PHASE entries from document (more robust than section-based)
    # NORTHSTAR may have multiple "Activated Work" sections, so search entire doc
    # Match: - [ ] PHASE-NNN: Title -> [ADR] or - [x] PHASE-NNN: Title
    phase_pattern = re.compile(
        r"-\s*\[[x\s]\]\s*(PHASE-(\d+)):\s*([^\[\n]+?)(?:\s*(?:->|→)|\n|$)",
        re.IGNORECASE
    )

    for match in phase_pattern.finditer(content):
        phase_full = match.group(1).upper()  # "PHASE-018"
        phase_num = match.group(2)           # "018"
        phase_title = match.group(3).strip() # "Recursive Context Strategy (Phase 1)"

        # Register with normalized key
        phase_num_int = int(phase_num)  # Normalize "018" -> 18
        goals[f"phase_{phase_num_int}"] = f"{phase_full}: {phase_title}"

    # Parse ALL US (User Story) entries from document
    # Match: - [ ] Title -> [US-NNN] or - [x] Title -> [US-NNN]
    us_pattern = re.compile(
        r"-\s*\[[x\s]\]\s*([^\[\n]+?)(?:\s*(?:->|→)\s*\[)?(US-(\d+))\]",
        re.IGNORECASE
    )

    for match in us_pattern.finditer(content):
        us_title = match.group(1).strip()  # "Observability Dashboard KPIs"
        us_full = match.group(2).upper()   # "US-005"
        us_num = match.group(3)            # "005"

        # Register with normalized key
        us_num_int = int(us_num)  # Normalize "005" -> 5
        goals[f"us_{us_num_int}"] = f"{us_full}: {us_title}"

    return goals


def normalize_goal(goal_text: str) -> str:
    """Normalize a goal string for comparison.

    Converts various goal formats to a normalized form for matching:
    - "Goal 4: DNA Drift Check" -> "goal_4"
    - "PHASE-018: Recursive Context" -> "phase_18"
    - "US-005 Acceptance Criteria 1" -> "us_5"
    - "DNA Drift Check" -> "dna_drift_check"

    Args:
        goal_text: The goal text to normalize.

    Returns:
        Normalized goal key for matching.
    """
    text = goal_text.strip().lower()

    # Check for "Goal N:" format
    goal_num_match = re.match(r"goal\s+(\d+)\s*[:\-]?\s*(.*)", text, re.IGNORECASE)
    if goal_num_match:
        return f"goal_{goal_num_match.group(1)}"

    # Check for "PHASE-NNN:" format
    phase_match = re.match(r"phase[\-_]?(\d+)\s*[:\-]?\s*(.*)", text, re.IGNORECASE)
    if phase_match:
        phase_num = int(phase_match.group(1))  # Normalize "018" -> 18
        return f"phase_{phase_num}"

    # Check for "US-NNN" format (User Story)
    us_match = re.match(r"us[\-_]?(\d+)\s*[:\-]?\s*(.*)", text, re.IGNORECASE)
    if us_match:
        us_num = int(us_match.group(1))  # Normalize "005" -> 5
        return f"us_{us_num}"

    # Otherwise, normalize description to snake_case
    # Remove special characters except alphanumeric and spaces
    cleaned = re.sub(r"[^\w\s]", "", text)
    # Replace spaces with underscores
    normalized = re.sub(r"\s+", "_", cleaned.strip())

    return normalized


def check_lineage(task: TaskModel, northstar_goals: dict[str, str]) -> LineageResult:
    """Check if a task traces to a NorthStar goal.

    Matching strategies (in order):
    1. Exact ID match (goal_N or phase_N from normalize_goal)
    2. PHASE extraction from anywhere in task goal
    3. Keyword overlap with goal descriptions

    Args:
        task: The task to check.
        northstar_goals: Dictionary of NorthStar goals from parse_northstar().

    Returns:
        LineageResult indicating whether the task has valid lineage.
    """
    start_time = time.time()
    logger.debug(f"Checking lineage for task '{task.id}' with goal '{task.northstar_goal}'")
    task_goal_normalized = normalize_goal(task.northstar_goal)

    # Strategy 1: Exact match on goal/phase ID (e.g., "goal_4", "phase_18")
    if task_goal_normalized in northstar_goals:
        duration = time.time() - start_time
        metrics = _get_dna_metrics()
        if metrics:
            metrics.record_dna_check(
                task_id=task.id,
                check_type="lineage",
                passed=True,
                duration_secs=duration,
                matched_goal=task_goal_normalized,
            )
        return LineageResult(
            valid=True,
            matched_goal=task_goal_normalized,
            message=f"Task '{task.id}' traces to {task_goal_normalized}: {northstar_goals[task_goal_normalized]}",
        )

    # Strategy 2: Extract PHASE-NNN from anywhere in task goal
    phase_extract = re.search(r"phase[\-_]?(\d+)", task.northstar_goal, re.IGNORECASE)
    if phase_extract:
        phase_num = int(phase_extract.group(1))
        phase_key = f"phase_{phase_num}"
        if phase_key in northstar_goals:
            duration = time.time() - start_time
            metrics = _get_dna_metrics()
            if metrics:
                metrics.record_dna_check(
                    task_id=task.id,
                    check_type="lineage",
                    passed=True,
                    duration_secs=duration,
                    matched_goal=phase_key,
                )
            return LineageResult(
                valid=True,
                matched_goal=phase_key,
                message=f"Task '{task.id}' traces to {phase_key}: {northstar_goals[phase_key]}",
            )

    # Strategy 2b: Extract US-NNN from anywhere in task goal
    us_extract = re.search(r"us[\-_]?(\d+)", task.northstar_goal, re.IGNORECASE)
    if us_extract:
        us_num = int(us_extract.group(1))
        us_key = f"us_{us_num}"
        if us_key in northstar_goals:
            duration = time.time() - start_time
            metrics = _get_dna_metrics()
            if metrics:
                metrics.record_dna_check(
                    task_id=task.id,
                    check_type="lineage",
                    passed=True,
                    duration_secs=duration,
                    matched_goal=us_key,
                )
            return LineageResult(
                valid=True,
                matched_goal=us_key,
                message=f"Task '{task.id}' traces to {us_key}: {northstar_goals[us_key]}",
            )

    # Strategy 3: Keyword overlap with goal descriptions
    task_goal_lower = task.northstar_goal.lower()
    stop_words = {"goal", "the", "a", "an", "and", "or", "to", "in", "for", "phase"}
    for goal_id, goal_desc in northstar_goals.items():
        goal_desc_lower = goal_desc.lower()
        # Check if task goal contains key terms from NorthStar goal
        task_keywords = set(
            re.sub(r"[^\w\s]", "", task_goal_lower).split()
        ) - stop_words
        goal_keywords = set(
            re.sub(r"[^\w\s]", "", goal_desc_lower).split()
        ) - stop_words

        # Require at least 2 matching keywords or significant overlap
        matching = task_keywords & goal_keywords
        # Guard: Check task_keywords is non-empty before division to avoid ZeroDivisionError
        has_significant_overlap = (
            len(task_keywords) > 0 and len(matching) / len(task_keywords) >= 0.5
        )
        if len(matching) >= 2 or has_significant_overlap:
            duration = time.time() - start_time
            metrics = _get_dna_metrics()
            if metrics:
                metrics.record_dna_check(
                    task_id=task.id,
                    check_type="lineage",
                    passed=True,
                    duration_secs=duration,
                    matched_goal=goal_id,
                )
            return LineageResult(
                valid=True,
                matched_goal=goal_id,
                message=f"Task '{task.id}' traces to {goal_id} (keyword match): {goal_desc}",
            )

    # No match found - record drift
    duration = time.time() - start_time
    drift_msg = (
        f"Task '{task.id}' has no matching goal in NorthStar. "
        f"northstar_goal='{task.northstar_goal}' does not trace to any defined goal or phase."
    )
    metrics = _get_dna_metrics()
    if metrics:
        metrics.record_dna_check(
            task_id=task.id,
            check_type="lineage",
            passed=False,
            duration_secs=duration,
            drift_reason=drift_msg,
        )
    return LineageResult(
        valid=False,
        matched_goal=None,
        message=drift_msg,
    )


def validate_queue_dna(queue_path: str, northstar_path: str) -> DNAValidationResult:
    """Validate all tasks in a queue for DNA traceability.

    Args:
        queue_path: Path to queue.json file.
        northstar_path: Path to NORTHSTAR.md file.

    Returns:
        DNAValidationResult with lists of valid and orphan tasks.

    Raises:
        NorthStarError: If NorthStar file cannot be parsed.
        ValueError: If queue file is invalid.
    """
    # Parse NorthStar goals
    goals = parse_northstar(northstar_path)

    # Load queue
    queue_file = Path(queue_path)
    if not queue_file.exists():
        raise ValueError(f"Queue file not found: {queue_path}")

    queue_data = json.loads(queue_file.read_text())
    queue = QueueModel(**queue_data)

    valid_tasks: list[str] = []
    orphan_tasks: list[str] = []

    for task in queue.tasks:
        result = check_lineage(task, goals)
        if result.valid:
            valid_tasks.append(task.id)
        else:
            orphan_tasks.append(task.id)

    return DNAValidationResult(
        valid=len(orphan_tasks) == 0,
        orphan_tasks=orphan_tasks,
        valid_tasks=valid_tasks,
    )


def check_code_integration(
    task: TaskModel, project_root: Path
) -> tuple[bool, list[str], str]:
    """Check if task's code is integrated into execution path.

    Verifies that new/modified symbols are reachable from entry points
    (cli.py, api.py, execution.py, daemon/service.py).

    Args:
        task: The task to check.
        project_root: Root path of the project.

    Returns:
        Tuple of (valid, orphan_symbols, message).
        - valid: True if all symbols are integrated.
        - orphan_symbols: List of "symbol in file" strings for orphans.
        - message: Descriptive message about the result.
    """
    from orchestrator.verification.integration import IntegrationVerifier

    # Get files from task
    files = task.files if task.files else []
    if task.target_file and task.target_file not in files:
        files = [task.target_file] + files

    if not files:
        return True, [], "No files to check for integration"

    # Convert to Path objects
    file_paths = [
        Path(f) if Path(f).is_absolute() else project_root / f
        for f in files
    ]

    # Filter to Python files only (integration check is Python-specific)
    py_files = [f for f in file_paths if f.suffix == ".py" and f.exists()]

    if not py_files:
        return True, [], "No Python files to check for integration"

    verifier = IntegrationVerifier(project_root)
    result = verifier.verify_integration(py_files)

    if result.success:
        connected_count = len(result.connected)
        return True, [], f"All {connected_count} symbols integrated into execution path"

    # Format orphan list
    orphan_list = [f"{o['symbol']} in {o['file']}" for o in result.orphans]
    return (
        False,
        orphan_list,
        f"DNA integration failed: {len(orphan_list)} orphan symbols not reachable from entry points",
    )


def check_task_before_merge(
    task_id: str,
    queue_path: str,
    northstar_path: str,
    project_root: Optional[str] = None,
) -> MergeGateResult:
    """Check if a specific task can be merged (DNA gate).

    Performs two checks:
    1. Lineage check: Task traces to NorthStar goal
    2. Integration check: Code is reachable from entry points (if project_root provided)

    Args:
        task_id: The task ID to check.
        queue_path: Path to queue.json file.
        northstar_path: Path to NORTHSTAR.md file.
        project_root: Optional project root for integration check. If provided,
            enables integration verification to ensure code is wired into
            the system (reachable from cli.py, api.py, execution.py, etc.).

    Returns:
        MergeGateResult indicating approval status.

    Raises:
        TaskNotFoundError: If task_id is not in the queue.
        NorthStarError: If NorthStar file cannot be parsed.
    """
    start_time = time.time()
    logger.info(f"DNA check starting for task '{task_id}'")

    # Parse NorthStar goals
    goals = parse_northstar(northstar_path)
    logger.debug(f"Parsed {len(goals)} goals from NorthStar")

    # Load queue and find task
    queue_file = Path(queue_path)
    if not queue_file.exists():
        raise ValueError(f"Queue file not found: {queue_path}")

    queue_data = json.loads(queue_file.read_text())
    queue = QueueModel(**queue_data)

    task = None
    for t in queue.tasks:
        if t.id == task_id:
            task = t
            break

    if task is None:
        raise TaskNotFoundError(f"Task '{task_id}' not found in queue")

    # PHASE 1: Check lineage (goal traceability)
    lineage = check_lineage(task, goals)

    if not lineage.valid:
        duration = time.time() - start_time
        metrics = _get_dna_metrics()
        if metrics:
            metrics.record_dna_check(
                task_id=task_id,
                check_type="merge_gate",
                passed=False,
                duration_secs=duration,
                drift_reason=f"lineage failed: {lineage.message}",
            )
        logger.warning(f"DNA check BLOCKED task '{task_id}': lineage failed - {lineage.message}")
        return MergeGateResult(
            approved=False,
            reason=f"DNA drift detected - orphan task: {lineage.message}",
            lineage_valid=False,
            integration_valid=True,  # Not checked
        )

    # PHASE 2: Check code integration (if project_root provided)
    if project_root:
        logger.debug(f"Running integration check for task '{task_id}'")
        valid, orphans, msg = check_code_integration(task, Path(project_root))
        if not valid:
            duration = time.time() - start_time
            metrics = _get_dna_metrics()
            if metrics:
                metrics.record_dna_check(
                    task_id=task_id,
                    check_type="merge_gate",
                    passed=False,
                    duration_secs=duration,
                    drift_reason=f"integration failed: {msg}",
                )
            logger.warning(f"DNA check BLOCKED task '{task_id}': integration failed - {msg}")
            return MergeGateResult(
                approved=False,
                reason=(
                    f"DNA integration failed: Task '{task_id}' created orphan symbols "
                    f"not reachable from any entry point. Orphans: {orphans}. "
                    "Add import to cli.py, api.py, execution.py, or daemon/service.py"
                ),
                lineage_valid=True,
                integration_valid=False,
                orphan_symbols=orphans,
            )

    # Both checks passed - record success
    duration = time.time() - start_time
    metrics = _get_dna_metrics()
    if metrics:
        metrics.record_dna_check(
            task_id=task_id,
            check_type="merge_gate",
            passed=True,
            duration_secs=duration,
            matched_goal=lineage.matched_goal,
        )
    logger.info(f"DNA check PASSED for task '{task_id}': {lineage.matched_goal}")
    return MergeGateResult(
        approved=True,
        reason=f"Merge approved: {lineage.message}",
        lineage_valid=True,
        integration_valid=True,
    )


def main() -> int:
    """CLI entry point for DNA validation.

    Returns:
        Exit code: 0 if all tasks valid, 1 if orphans found.
    """
    parser = argparse.ArgumentParser(
        description="Validate queue tasks against NorthStar goals (DNA drift check)"
    )
    parser.add_argument(
        "--queue",
        required=True,
        help="Path to queue.json file",
    )
    parser.add_argument(
        "--northstar",
        required=True,
        help="Path to NORTHSTAR.md file",
    )

    args = parser.parse_args()

    try:
        result = validate_queue_dna(args.queue, args.northstar)

        print("=" * 60)
        print("DNA DRIFT CHECK REPORT")
        print("=" * 60)
        print(f"Queue: {args.queue}")
        print(f"NorthStar: {args.northstar}")
        print("-" * 60)
        print(f"Valid tasks: {len(result.valid_tasks)}")
        print(f"Orphan tasks: {len(result.orphan_tasks)}")
        print("-" * 60)

        if result.valid:
            print("STATUS: PASS - All tasks trace to NorthStar goals")
            return 0
        else:
            print("STATUS: FAIL - Orphan tasks detected!")
            print("\nOrphan tasks (no NorthStar lineage):")
            for task_id in result.orphan_tasks:
                print(f"  - {task_id}")
            return 1

    except NorthStarError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
