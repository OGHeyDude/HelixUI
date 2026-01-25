"""
Simplify Guardrail for ADR-015 Self-Healing Pipeline.

EXPERIMENTAL - Phase 1: Human-in-the-Loop Required

Validates that simplification didn't reduce scope.

Risk: Models under pressure often "fix" by deleting features.
The SimplifyGuardrail relies on AI extracting requirements to validate code,
which creates an "AI checking AI" loop prone to false negatives.

Phase 1 Behavior:
1. When simplify strategy is reached, system creates HOTFIX item in NORTHSTAR
2. HD reviews and approves/rejects the simplification approach
3. Only after approval does the agent proceed
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from typing import Any


class HasTaskInfo(Protocol):
    """Protocol for context objects with task information."""

    @property
    def task(self) -> Any:
        """Return the task model."""
        ...


@dataclass
class ApprovalRequest:
    """Request for human approval of simplify strategy."""

    task_id: str
    task_description: str
    markdown: str
    requires_approval: bool = True


def create_approval_request(ctx: HasTaskInfo, task: Any | None = None) -> str:
    """
    Create a NORTHSTAR HOTFIX item for simplify strategy approval.

    Phase 1: Simplify strategy ALWAYS requires human approval.

    Args:
        ctx: Context object with task information
        task: Optional task override (uses ctx.task if not provided)

    Returns:
        Markdown string for NORTHSTAR checklist item
    """
    _task = task if task is not None else ctx.task
    task_id = getattr(_task, "id", "UNKNOWN")
    task_desc = getattr(_task, "description", "unknown task")

    # Truncate description for readability
    if len(task_desc) > 60:
        task_desc = task_desc[:57] + "..."

    return f"[ ] HOTFIX: Simplify logic for {task_id} - {task_desc}"


class SimplifyGuardrail:
    """
    Validates that simplification didn't reduce scope.

    From ADR-015:
    - Rule: Simplify can only change *implementation*, not *deliverable*
    - Post-simplification check runs before proceeding to QA
    - If validation fails, BLOCK with reason "Simplification violated scope constraints"

    EXPERIMENTAL in Phase 1:
    - requires_human_approval=True
    - Creates HOTFIX item for HD review
    """

    # Keywords that suggest functional requirements
    REQUIREMENT_KEYWORDS: list[str] = [
        "must",
        "shall",
        "should",
        "required",
        "accept",
        "return",
        "validate",
        "verify",
        "ensure",
        "handle",
        "support",
        "allow",
        "enable",
        "provide",
    ]

    # Patterns for extracting requirements from specs
    REQUIREMENT_PATTERNS: list[re.Pattern[str]] = [
        re.compile(r"- \[[ x]\] (.+)"),              # Checklist items
        re.compile(r"(?:Given|When|Then) (.+)"),     # Gherkin patterns
        re.compile(r"(?:Must|Shall|Should) (.+)", re.IGNORECASE),  # RFC-style
        re.compile(r"Acceptance [Cc]riteria:?\s*(.+)"),  # AC headers
    ]

    def validate(
        self,
        ctx: HasTaskInfo,
        original_spec: str,
        new_code: str,
    ) -> bool:
        """
        Check that all original requirements are still met.

        Args:
            ctx: Context object (for task reference)
            original_spec: The original specification/requirements
            new_code: The simplified code to validate

        Returns:
            True if all requirements appear satisfied, False otherwise
        """
        requirements = self._extract_requirements(original_spec)

        if not requirements:
            # No requirements extracted - conservative pass
            # (Human approval still required in Phase 1)
            return True

        for req in requirements:
            if not self._requirement_satisfied(req, new_code):
                return False

        return True

    def _extract_requirements(self, spec: str) -> list[str]:
        """
        Parse acceptance criteria from spec.

        Looks for:
        - "- [ ]" or "- [x]" checklist items
        - "Given/When/Then" Gherkin patterns
        - "Must/Shall/Should" RFC-style requirements

        Args:
            spec: The specification text to parse

        Returns:
            List of extracted requirement strings
        """
        requirements: list[str] = []

        for pattern in self.REQUIREMENT_PATTERNS:
            matches = pattern.findall(spec)
            requirements.extend(matches)

        # Also extract lines containing requirement keywords
        for line in spec.split("\n"):
            line = line.strip()
            if not line or line in requirements:
                continue

            line_lower = line.lower()
            if any(kw in line_lower for kw in self.REQUIREMENT_KEYWORDS):
                # Avoid duplicates
                if line not in requirements:
                    requirements.append(line)

        return requirements

    def _requirement_satisfied(self, req: str, code: str) -> bool:
        """
        Check if requirement appears to be implemented.

        Basic keyword matching + structural checks.
        This is intentionally conservative - false positives are safer
        than false negatives when validating scope.

        Args:
            req: The requirement string
            code: The code to check

        Returns:
            True if requirement appears satisfied
        """
        # Extract key terms from requirement (nouns, verbs)
        # Simple heuristic: words > 3 chars, not common words
        common_words = {
            "the", "and", "for", "are", "but", "not", "you", "all",
            "can", "had", "her", "was", "one", "our", "out", "has",
            "have", "been", "were", "will", "with", "that", "this",
            "from", "they", "when", "then", "given", "must", "shall",
            "should", "would", "could", "there", "their", "which",
        }

        words = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", req)
        key_terms = [
            w.lower() for w in words
            if len(w) > 3 and w.lower() not in common_words
        ]

        if not key_terms:
            # No key terms extracted - assume satisfied
            return True

        code_lower = code.lower()

        # Check if at least 50% of key terms appear in code
        matches = sum(1 for term in key_terms if term in code_lower)
        threshold = len(key_terms) * 0.5

        return matches >= threshold

    def get_scope_diff(
        self,
        original_spec: str,
        new_code: str,
    ) -> dict[str, list[str]]:
        """
        Get detailed diff of what requirements may be missing.

        Useful for human review during Phase 1.

        Args:
            original_spec: The original specification
            new_code: The simplified code

        Returns:
            Dict with 'satisfied' and 'potentially_missing' requirement lists
        """
        requirements = self._extract_requirements(original_spec)
        satisfied: list[str] = []
        potentially_missing: list[str] = []

        for req in requirements:
            if self._requirement_satisfied(req, new_code):
                satisfied.append(req)
            else:
                potentially_missing.append(req)

        return {
            "satisfied": satisfied,
            "potentially_missing": potentially_missing,
        }
