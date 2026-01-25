"""Self-containment validator for H-Claude tasks.

Ensures tasks are actionable without external document reads.

Validation rules:
1. File paths are absolute or relative to worktree root
2. Domain terms in acceptance criteria are defined inline (not just linked)
3. External doc references include relevant excerpt (not just a link)

This validator can be used standalone or as part of the Atomizer pipeline.
"""

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


class IssueSeverity(str, Enum):
    """Severity levels for validation issues."""

    ERROR = "error"      # Must be fixed before task can execute
    WARNING = "warning"  # Should be fixed, but task may work
    INFO = "info"        # Suggestion for improvement


@dataclass
class SelfContainmentIssue:
    """A single self-containment validation issue.

    Attributes:
        field: Which task field has the issue (e.g., 'target_file', 'constraints')
        severity: How serious the issue is
        message: Human-readable description
        suggestion: How to fix the issue
    """
    field: str
    severity: IssueSeverity
    message: str
    suggestion: str = ""


@dataclass
class SelfContainmentResult:
    """Result of self-containment validation for a task.

    Attributes:
        task_id: ID of the validated task
        valid: Whether task passed validation (no errors)
        issues: List of issues found
        error_count: Number of ERROR severity issues
        warning_count: Number of WARNING severity issues
        info_count: Number of INFO severity issues
    """
    task_id: str
    valid: bool
    issues: list[SelfContainmentIssue] = field(default_factory=list)
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0


@dataclass
class BatchValidationResult:
    """Result of validating multiple tasks.

    Attributes:
        valid: Whether all tasks passed (no errors in any task)
        task_results: Individual results per task
        total_errors: Sum of errors across all tasks
        total_warnings: Sum of warnings across all tasks
        total_infos: Sum of infos across all tasks
    """
    valid: bool
    task_results: list[SelfContainmentResult] = field(default_factory=list)
    total_errors: int = 0
    total_warnings: int = 0
    total_infos: int = 0


# Domain terms that should be defined inline
DOMAIN_TERM_PATTERNS = [
    r"\b([A-Z][a-z]+[A-Z][a-zA-Z]*)\b",  # CamelCase terms (e.g., NorthStar, TddCycle)
    r"\b([A-Z]{2,})\b",                    # Pure ACRONYMS (e.g., ADR, TDD)
    r"\b([A-Z]{2,}[a-z][A-Z]?)\b",        # Mixed acronyms (e.g., SSoT, DoR, DoD)
]

# Patterns that indicate external references without excerpts
EXTERNAL_REF_PATTERNS = [
    r"see\s+\[([^\]]+)\]\(([^)]+)\)",       # Markdown link "see [text](url)"
    r"refer\s+to\s+\[([^\]]+)\]\(([^)]+)\)", # "refer to [text](url)"
    r"as\s+per\s+\[([^\]]+)\]\(([^)]+)\)",   # "as per [text](url)"
    r"defined\s+in\s+\[([^\]]+)\]\(([^)]+)\)", # "defined in [text](url)"
    r"following\s+\[([^\]]+)\]\(([^)]+)\)",  # "following [text](url)"
]

# Common domain terms that should be defined if used
COMMON_DOMAIN_TERMS = {
    "SSoT": "Single Source of Truth",
    "ADR": "Architecture Decision Record",
    "TDD": "Test-Driven Development",
    "DoR": "Definition of Ready",
    "DoD": "Definition of Done",
    "NORTHSTAR": "Project goals and requirements document",
    "DNA": "Traceability back to NORTHSTAR",
}

# File path patterns
RELATIVE_PATH_INDICATORS = [
    r"^\./",                # Starts with ./
    r"^\.\./",             # Starts with ../
    r"^[a-zA-Z_][^/]*\/",  # Starts with folder name (no leading /)
]

ABSOLUTE_PATH_INDICATORS = [
    r"^/",                  # Unix absolute path
    r"^~",                  # Home directory expansion
    r"^[A-Za-z]:\\",       # Windows absolute path
]


class SelfContainmentValidator:
    """Ensure tasks are actionable without external document reads.

    This validator checks that:
    1. File paths are explicit (absolute or worktree-relative)
    2. Domain terms are defined inline, not just referenced
    3. External doc links include relevant excerpts

    Example usage:
        validator = SelfContainmentValidator()
        result = validator.validate(task_dict)
        if not result.valid:
            for issue in result.issues:
                print(f"{issue.severity}: {issue.message}")
    """

    def __init__(
        self,
        known_terms: Optional[dict[str, str]] = None,
        worktree_root: Optional[Path] = None,
    ):
        """Initialize validator with optional configuration.

        Args:
            known_terms: Additional domain terms that should be defined inline.
                         Maps term to expected definition.
            worktree_root: Root path for validating relative file paths.
        """
        self.known_terms = {**COMMON_DOMAIN_TERMS, **(known_terms or {})}
        self.worktree_root = worktree_root

    def validate(self, task: dict) -> SelfContainmentResult:
        """Validate a task for self-containment.

        Args:
            task: Task dictionary with fields like id, description,
                  target_file, context, constraints, etc.

        Returns:
            SelfContainmentResult with validation outcome and issues
        """
        task_id = task.get("id", "UNKNOWN")
        issues: list[SelfContainmentIssue] = []

        # Run all checks
        issues.extend(self.check_file_paths(task))
        issues.extend(self.check_domain_terms(task))
        issues.extend(self.check_external_refs(task))

        # Count by severity
        error_count = sum(1 for i in issues if i.severity == IssueSeverity.ERROR)
        warning_count = sum(1 for i in issues if i.severity == IssueSeverity.WARNING)
        info_count = sum(1 for i in issues if i.severity == IssueSeverity.INFO)

        return SelfContainmentResult(
            task_id=task_id,
            valid=error_count == 0,
            issues=issues,
            error_count=error_count,
            warning_count=warning_count,
            info_count=info_count,
        )

    def validate_batch(self, tasks: list[dict]) -> BatchValidationResult:
        """Validate multiple tasks.

        Args:
            tasks: List of task dictionaries

        Returns:
            BatchValidationResult with aggregated outcomes
        """
        results = [self.validate(task) for task in tasks]

        total_errors = sum(r.error_count for r in results)
        total_warnings = sum(r.warning_count for r in results)
        total_infos = sum(r.info_count for r in results)

        return BatchValidationResult(
            valid=total_errors == 0,
            task_results=results,
            total_errors=total_errors,
            total_warnings=total_warnings,
            total_infos=total_infos,
        )

    def check_file_paths(self, task: dict) -> list[SelfContainmentIssue]:
        """Verify file paths are absolute or relative to worktree root.

        Checks:
        - target_file is specified and explicit
        - source_file (if present) is explicit
        - Pattern refs use file paths, not just symbols

        Args:
            task: Task dictionary

        Returns:
            List of file path issues
        """
        issues = []

        # Check target_file
        target_file = task.get("target_file", "")
        if target_file:
            path_issue = self._validate_file_path(target_file, "target_file")
            if path_issue:
                issues.append(path_issue)
        else:
            issues.append(SelfContainmentIssue(
                field="target_file",
                severity=IssueSeverity.ERROR,
                message="target_file is required for self-contained execution",
                suggestion="Specify an explicit file path like 'orchestrator/planning/module.py'",
            ))

        # Check source_file if present
        source_file = task.get("source_file", "")
        if source_file:
            path_issue = self._validate_file_path(source_file, "source_file")
            if path_issue:
                issues.append(path_issue)

        # Check context.pattern_refs if present
        context = task.get("context", {})
        if context and isinstance(context, dict):
            pattern_refs = context.get("pattern_refs", [])
            for i, ref in enumerate(pattern_refs):
                if isinstance(ref, str):
                    # Extract file path from pattern ref (e.g., "file.py#def:func")
                    file_part = ref.split("#")[0] if "#" in ref else ref
                    if file_part:
                        path_issue = self._validate_file_path(
                            file_part, f"context.pattern_refs[{i}]"
                        )
                        if path_issue:
                            # Pattern refs are warnings, not errors (they're hints)
                            path_issue.severity = IssueSeverity.WARNING
                            issues.append(path_issue)

        return issues

    def _validate_file_path(self, path: str, field_name: str) -> Optional[SelfContainmentIssue]:
        """Validate a single file path.

        Args:
            path: File path to validate
            field_name: Name of field for error messages

        Returns:
            Issue if path is problematic, None if OK
        """
        # Check for absolute or worktree-relative paths
        is_absolute = any(re.match(p, path) for p in ABSOLUTE_PATH_INDICATORS)
        is_relative = any(re.match(p, path) for p in RELATIVE_PATH_INDICATORS)

        # Check for implicit paths (just filename without any path structure)
        has_path_separator = "/" in path or "\\" in path

        if not (is_absolute or is_relative or has_path_separator):
            return SelfContainmentIssue(
                field=field_name,
                severity=IssueSeverity.WARNING,
                message=f"File path '{path}' appears to be just a filename without path context",
                suggestion="Use explicit path like 'orchestrator/planning/file.py' or './file.py'",
            )

        # If worktree_root is set, validate relative paths exist
        if self.worktree_root and not is_absolute:
            # Normalize relative paths
            clean_path = path.lstrip("./")
            full_path = self.worktree_root / clean_path

            # Note: We don't error on missing files since they may be created
            # Just info for awareness
            if not full_path.exists() and not full_path.parent.exists():
                return SelfContainmentIssue(
                    field=field_name,
                    severity=IssueSeverity.INFO,
                    message=f"Parent directory for '{path}' does not exist",
                    suggestion="Ensure directory exists or add directory creation to task dependencies",
                )

        return None

    def check_domain_terms(self, task: dict) -> list[SelfContainmentIssue]:
        """Check that domain terms in acceptance criteria are defined inline.

        Domain terms should be explained when used, not just assumed known.
        This makes tasks self-contained for execution agents.

        Args:
            task: Task dictionary

        Returns:
            List of domain term issues
        """
        issues = []

        # Fields to check for domain terms
        text_fields = [
            ("description", task.get("description", "")),
            ("goal", task.get("goal", "")),
        ]

        # Check constraints
        context = task.get("context", {})
        if context and isinstance(context, dict):
            constraints = context.get("constraints", [])
            for i, constraint in enumerate(constraints):
                if isinstance(constraint, str):
                    text_fields.append((f"context.constraints[{i}]", constraint))

        # Find undefined domain terms
        for field_name, text in text_fields:
            if not text:
                continue

            undefined_terms = self._find_undefined_terms(text)
            for term in undefined_terms:
                # Check if term is defined elsewhere in the task
                if not self._is_term_defined_in_task(term, task):
                    issues.append(SelfContainmentIssue(
                        field=field_name,
                        severity=IssueSeverity.WARNING,
                        message=f"Domain term '{term}' used without inline definition",
                        suggestion=f"Add definition: '{term}' means {self.known_terms.get(term, '[explain what it means]')}",
                    ))

        return issues

    def _find_undefined_terms(self, text: str) -> list[str]:
        """Find potential domain terms that need definition.

        Args:
            text: Text to scan

        Returns:
            List of undefined terms found
        """
        terms = set()

        # Find CamelCase and ACRONYM terms
        for pattern in DOMAIN_TERM_PATTERNS:
            matches = re.findall(pattern, text)
            terms.update(matches)

        # Filter to known terms that need definition
        undefined = []
        for term in terms:
            if term in self.known_terms:
                undefined.append(term)

        return sorted(undefined)

    def _is_term_defined_in_task(self, term: str, task: dict) -> bool:
        """Check if a term is defined somewhere in the task.

        Looks for patterns like:
        - "term (definition)"
        - "term: definition"
        - "term - definition"

        Args:
            term: Term to check
            task: Full task dict

        Returns:
            True if term appears to be defined
        """
        # Build all text content
        all_text = []
        all_text.append(task.get("description", ""))
        all_text.append(task.get("goal", ""))

        context = task.get("context", {})
        if context and isinstance(context, dict):
            for constraint in context.get("constraints", []):
                if isinstance(constraint, str):
                    all_text.append(constraint)

        combined = " ".join(all_text)

        # Check for definition patterns
        # Note: Patterns should require substantial definition text (10+ chars after term)
        definition_patterns = [
            rf"{term}\s*\(([^)]+)\)",       # term (definition)
            rf"{term}\s*:\s*(\S.{{10,}})",  # term: definition (min 10 chars)
            rf"{term}\s*-\s*(\S.{{10,}})",  # term - definition (min 10 chars)
            rf"{term}\s+means?\s+\S.{{8,}}", # term means ... (min 8 chars after)
            rf"{term}\s+is\s+(a|an|the|short|defined|known|called)\s", # term is a/an/the/etc
        ]

        for pattern in definition_patterns:
            if re.search(pattern, combined, re.IGNORECASE):
                return True

        return False

    def check_external_refs(self, task: dict) -> list[SelfContainmentIssue]:
        """Ensure external doc references include relevant excerpt.

        When a task references an external document, it should include
        the relevant portion inline so the executor doesn't need to
        read the external doc.

        Args:
            task: Task dictionary

        Returns:
            List of external reference issues
        """
        issues = []

        # Fields to check for external references
        text_fields = [
            ("description", task.get("description", "")),
            ("goal", task.get("goal", "")),
        ]

        context = task.get("context", {})
        if context and isinstance(context, dict):
            constraints = context.get("constraints", [])
            for i, constraint in enumerate(constraints):
                if isinstance(constraint, str):
                    text_fields.append((f"context.constraints[{i}]", constraint))

        # Check for bare external references
        for field_name, text in text_fields:
            if not text:
                continue

            for pattern in EXTERNAL_REF_PATTERNS:
                matches = re.findall(pattern, text, re.IGNORECASE)
                for match in matches:
                    link_text, link_url = match if len(match) == 2 else (match[0], "")

                    # Check if there's substantial context around the link
                    # (i.e., not just "see [doc](url)" but actual content)
                    context_check = self._has_inline_excerpt(text, link_text)

                    if not context_check:
                        issues.append(SelfContainmentIssue(
                            field=field_name,
                            severity=IssueSeverity.WARNING,
                            message=f"External reference '[{link_text}]' lacks inline excerpt",
                            suggestion=(
                                f"Include the relevant content from {link_url or link_text} "
                                "directly in the task, e.g., 'Per ADR-001: <exact requirement here>'"
                            ),
                        ))

        return issues

    def _has_inline_excerpt(self, text: str, link_text: str) -> bool:
        """Check if there's inline content associated with a link.

        Args:
            text: Full text containing the link
            link_text: The link text to check context for

        Returns:
            True if there appears to be inline content
        """
        # Patterns that indicate inline excerpt
        excerpt_patterns = [
            rf"per\s+\[{re.escape(link_text)}\][^:]*:\s*['\"]?([^'\"]+)",  # per [X]: "content"
            rf"\[{re.escape(link_text)}\][^:]*states?:?\s*['\"]?([^'\"]+)", # [X] states: "content"
            rf"from\s+\[{re.escape(link_text)}\]:\s*([^\n]+)",  # from [X]: content
        ]

        for pattern in excerpt_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return True

        # Check for quote blocks following the reference
        quote_pattern = rf"\[{re.escape(link_text)}\][^\n]*\n\s*>([^\n]+)"
        if re.search(quote_pattern, text, re.IGNORECASE):
            return True

        return False


def validate_task_self_containment(
    task: dict,
    known_terms: Optional[dict[str, str]] = None,
    worktree_root: Optional[Path] = None,
) -> SelfContainmentResult:
    """Convenience function to validate a single task.

    Args:
        task: Task dictionary
        known_terms: Additional domain terms
        worktree_root: Root path for file validation

    Returns:
        SelfContainmentResult
    """
    validator = SelfContainmentValidator(
        known_terms=known_terms,
        worktree_root=worktree_root,
    )
    return validator.validate(task)


def validate_tasks_self_containment(
    tasks: list[dict],
    known_terms: Optional[dict[str, str]] = None,
    worktree_root: Optional[Path] = None,
) -> BatchValidationResult:
    """Convenience function to validate multiple tasks.

    Args:
        tasks: List of task dictionaries
        known_terms: Additional domain terms
        worktree_root: Root path for file validation

    Returns:
        BatchValidationResult
    """
    validator = SelfContainmentValidator(
        known_terms=known_terms,
        worktree_root=worktree_root,
    )
    return validator.validate_batch(tasks)


def format_self_containment_report(result: BatchValidationResult | SelfContainmentResult) -> str:
    """Format validation result as human-readable report.

    Args:
        result: Validation result (single or batch)

    Returns:
        Formatted string report
    """
    lines = ["# Self-Containment Validation Report", ""]

    if isinstance(result, SelfContainmentResult):
        results = [result]
        total_errors = result.error_count
        total_warnings = result.warning_count
        total_infos = result.info_count
    else:
        results = result.task_results
        total_errors = result.total_errors
        total_warnings = result.total_warnings
        total_infos = result.total_infos

    # Summary
    status = "PASS" if (total_errors == 0) else "FAIL"
    lines.append(f"**Status:** {status}")
    lines.append(f"**Tasks checked:** {len(results)}")
    lines.append(f"**Errors:** {total_errors} | **Warnings:** {total_warnings} | **Info:** {total_infos}")
    lines.append("")

    # Per-task details if there are issues
    for task_result in results:
        if task_result.issues:
            lines.append(f"## Task: {task_result.task_id}")
            lines.append("")

            for issue in task_result.issues:
                severity_icon = {
                    IssueSeverity.ERROR: "[ERROR]",
                    IssueSeverity.WARNING: "[WARN]",
                    IssueSeverity.INFO: "[INFO]",
                }[issue.severity]

                lines.append(f"### {severity_icon} {issue.field}")
                lines.append(f"- **Issue:** {issue.message}")
                if issue.suggestion:
                    lines.append(f"- **Fix:** {issue.suggestion}")
                lines.append("")

    return "\n".join(lines)
