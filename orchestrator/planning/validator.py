"""Atomic criteria validator for H-Claude planning.

Validates Atomizer output against the 3 atomic criteria:
1. Single File: One implementation file + one test file max
2. Testable: Can be verified by running its test in isolation
3. Unambiguous: No decisions needed - all in Brief/ADRs

Invalid tasks are flagged with suggested actions:
- SPLIT: Task touches multiple files
- REORDER: Task depends on untested code
- BLOCK: Ambiguous (missing decision)
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


class ValidationError(Exception):
    """Raised when validation encounters an error."""
    pass


@dataclass
class ValidationIssue:
    """A single validation issue.

    Attributes:
        task_id: ID of the task with the issue
        criterion: Which criterion was violated (single_file, testable, unambiguous)
        action: Suggested action (SPLIT, REORDER, BLOCK)
        message: Human-readable description
    """
    task_id: str
    criterion: str
    action: str
    message: str


@dataclass
class ValidationResult:
    """Result of validating a task or set of tasks.

    Attributes:
        valid: Whether all tasks passed validation
        issues: List of validation issues found
        passed_count: Number of tasks that passed
        failed_count: Number of tasks that failed
    """
    valid: bool
    issues: list[ValidationIssue] = field(default_factory=list)
    passed_count: int = 0
    failed_count: int = 0


# Patterns that suggest multiple file changes
MULTI_FILE_PATTERNS = [
    r"and\s+\w+\.py",  # "create foo.py and bar.py"
    r",\s*\w+\.py",     # "foo.py, bar.py"
    r"across\s+\w+",    # "across multiple files"
    r"all\s+\w+\s+files",  # "all test files"
]

# Patterns that suggest ambiguity
AMBIGUITY_PATTERNS = [
    r"\bimprove\b",     # vague verb
    r"\benhance\b",     # vague verb
    r"\boptimize\b",    # without specifics
    r"\bretry\b.*\bif\b",  # conditional logic
    r"\bsomehow\b",
    r"\bmaybe\b",
    r"\bpossibly\b",
    r"\bcould\b\s+be",
    r"\bshould\b\s+we",  # question in description
    r"\?\s*$",          # ends with question mark
]

# File extensions that count as implementation files
IMPL_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs"}

# File extensions that count as test files
TEST_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs"}


def check_single_file_criterion(task: dict) -> Optional[ValidationIssue]:
    """Check if a task violates the single file criterion.

    Args:
        task: Task dict with id, description, target_file

    Returns:
        ValidationIssue if violated, None if passed
    """
    task_id = task.get("id", "UNKNOWN")
    description = task.get("description", "").lower()
    target_file = task.get("target_file", "")

    # Check for multi-file patterns in description
    for pattern in MULTI_FILE_PATTERNS:
        if re.search(pattern, description, re.IGNORECASE):
            return ValidationIssue(
                task_id=task_id,
                criterion="single_file",
                action="SPLIT",
                message=f"Description suggests multiple files: '{pattern}' detected",
            )

    # Check if target_file is missing
    if not target_file:
        return ValidationIssue(
            task_id=task_id,
            criterion="single_file",
            action="SPLIT",
            message="No target_file specified - task scope unclear",
        )

    # Check if target_file contains wildcards or patterns
    if "*" in target_file or "?" in target_file:
        return ValidationIssue(
            task_id=task_id,
            criterion="single_file",
            action="SPLIT",
            message=f"Target file contains pattern: {target_file}",
        )

    return None


def check_testable_criterion(task: dict, all_tasks: list[dict]) -> Optional[ValidationIssue]:
    """Check if a task violates the testable criterion.

    A task is testable if:
    - Its dependencies are in the task list
    - It can be verified in isolation

    Args:
        task: Task dict with id, dependencies
        all_tasks: All tasks for dependency checking

    Returns:
        ValidationIssue if violated, None if passed
    """
    task_id = task.get("id", "UNKNOWN")
    dependencies = task.get("dependencies", [])

    if not dependencies:
        return None  # No dependencies = testable

    # Build set of all task IDs
    all_ids = {t.get("id") for t in all_tasks}

    # Check if all dependencies exist
    missing = [dep for dep in dependencies if dep not in all_ids]
    if missing:
        return ValidationIssue(
            task_id=task_id,
            criterion="testable",
            action="REORDER",
            message=f"Missing dependencies: {', '.join(missing)}",
        )

    return None


def check_unambiguous_criterion(task: dict) -> Optional[ValidationIssue]:
    """Check if a task violates the unambiguous criterion.

    A task is unambiguous if:
    - Description is specific (no vague verbs)
    - Goal is clear
    - No questions in the description

    Args:
        task: Task dict with id, description, goal

    Returns:
        ValidationIssue if violated, None if passed
    """
    task_id = task.get("id", "UNKNOWN")
    description = task.get("description", "")
    goal = task.get("goal", "")

    # Check for ambiguity patterns in description
    for pattern in AMBIGUITY_PATTERNS:
        if re.search(pattern, description, re.IGNORECASE):
            return ValidationIssue(
                task_id=task_id,
                criterion="unambiguous",
                action="BLOCK",
                message=f"Ambiguous language in description: '{pattern}' pattern detected",
            )

    # Check for missing goal
    if not goal:
        return ValidationIssue(
            task_id=task_id,
            criterion="unambiguous",
            action="BLOCK",
            message="No goal specified - purpose unclear",
        )

    # Check for ambiguity in goal
    for pattern in AMBIGUITY_PATTERNS:
        if re.search(pattern, goal, re.IGNORECASE):
            return ValidationIssue(
                task_id=task_id,
                criterion="unambiguous",
                action="BLOCK",
                message=f"Ambiguous language in goal: '{pattern}' pattern detected",
            )

    return None


def validate_task(task: dict, all_tasks: list[dict]) -> ValidationResult:
    """Validate a single task against all 3 atomic criteria.

    Args:
        task: Task dict to validate
        all_tasks: All tasks for dependency checking

    Returns:
        ValidationResult with any issues found
    """
    issues = []

    # Check criterion 1: Single File
    issue = check_single_file_criterion(task)
    if issue:
        issues.append(issue)

    # Check criterion 2: Testable
    issue = check_testable_criterion(task, all_tasks)
    if issue:
        issues.append(issue)

    # Check criterion 3: Unambiguous
    issue = check_unambiguous_criterion(task)
    if issue:
        issues.append(issue)

    return ValidationResult(
        valid=len(issues) == 0,
        issues=issues,
        passed_count=1 if len(issues) == 0 else 0,
        failed_count=0 if len(issues) == 0 else 1,
    )


def validate_all_tasks(tasks: list[dict]) -> ValidationResult:
    """Validate all tasks against atomic criteria.

    Args:
        tasks: List of task dicts

    Returns:
        ValidationResult with aggregated issues
    """
    all_issues = []
    passed = 0
    failed = 0

    for task in tasks:
        result = validate_task(task, tasks)
        all_issues.extend(result.issues)
        passed += result.passed_count
        failed += result.failed_count

    return ValidationResult(
        valid=len(all_issues) == 0,
        issues=all_issues,
        passed_count=passed,
        failed_count=failed,
    )


def format_validation_report(result: ValidationResult) -> str:
    """Format validation result as human-readable report.

    Args:
        result: ValidationResult to format

    Returns:
        Formatted string report
    """
    lines = ["# Atomic Criteria Validation Report", ""]

    if result.valid:
        lines.append(f"**Status:** PASS")
        lines.append(f"**Tasks validated:** {result.passed_count}")
    else:
        lines.append(f"**Status:** FAIL")
        lines.append(f"**Passed:** {result.passed_count}")
        lines.append(f"**Failed:** {result.failed_count}")
        lines.append("")
        lines.append("## Issues Found")
        lines.append("")

        for issue in result.issues:
            lines.append(f"### {issue.task_id}")
            lines.append(f"- **Criterion:** {issue.criterion}")
            lines.append(f"- **Action:** {issue.action}")
            lines.append(f"- **Message:** {issue.message}")
            lines.append("")

    return "\n".join(lines)
