"""TDD Resilience Gate for progressive retry strategies.

Implements the strategy progression from ADR-015:
- direct (attempts 1-2): Direct fix based on error
- search (attempt 3): Search codebase for similar patterns
- simplify (attempt 4): Simplify approach (EXPERIMENTAL - requires human approval)
- replan (attempt 5+): Return to PLAN state

Reference: ADR-015-self-healing-pipeline.md
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from orchestrator.context import IterationContext, CodeReference


@dataclass
class RetryStrategy:
    """Strategy for a retry attempt."""

    name: str  # direct, search, simplify, replan
    prompt_modifier: str | None = None
    examples: list | None = None  # List of CodeReference
    search_codebase: bool = False
    route_to: str | None = None  # DEV, PLAN
    reason: str | None = None
    requires_spec_check: bool = False
    requires_human_approval: bool = False
    experimental: bool = False


class TDDResilienceGate:
    """Progressive retry strategies for TDD failures.

    Escalates strategy based on attempt number to exhaust options
    before blocking.
    """

    STRATEGIES = ["direct", "search", "simplify", "replan"]

    # Prompt modifiers for each strategy
    DIRECT_PROMPT = "Fix the following error directly:"

    SEARCH_PROMPT = "Use these similar patterns as reference:"

    SIMPLIFY_PROMPT = """\
Previous approaches failed. Simplify the IMPLEMENTATION (not the requirements):
- Use simpler code patterns
- Reduce internal complexity
- Break into smaller functions

CONSTRAINTS (do NOT violate):
- Do NOT reduce functional scope or remove features
- Do NOT change the public API or interface
- All original requirements MUST still be met"""

    def get_strategy(self, ctx: "IterationContext") -> RetryStrategy:
        """Determine strategy based on attempt number.

        Strategy progression:
        - Attempts 1-2: direct
        - Attempt 3: search (with codebase search for similar patterns)
        - Attempt 4: simplify (EXPERIMENTAL - requires human approval)
        - Attempt 5+: replan (route back to PLAN state)

        Args:
            ctx: Current iteration context

        Returns:
            RetryStrategy for the current attempt
        """
        if ctx.attempt_number <= 2:
            return RetryStrategy(
                name="direct",
                prompt_modifier=self.DIRECT_PROMPT,
                search_codebase=False,
            )

        if ctx.attempt_number == 3:
            # Search for similar patterns in codebase
            similar = self._find_similar_code(ctx)
            return RetryStrategy(
                name="search",
                prompt_modifier=self.SEARCH_PROMPT,
                examples=similar,
                search_codebase=True,
            )

        if ctx.attempt_number == 4:
            # EXPERIMENTAL: Simplify requires human approval in Phase 1
            # Risk: Models under pressure may "fix" by deleting features
            return RetryStrategy(
                name="simplify",
                prompt_modifier=self.SIMPLIFY_PROMPT,
                search_codebase=False,
                requires_spec_check=True,  # Post-simplification validation
                requires_human_approval=True,  # PHASE 1: Manual gate
                experimental=True,  # Flag for metrics tracking
            )

        # Attempt 5+: replan
        return RetryStrategy(
            name="replan",
            prompt_modifier=None,
            route_to="PLAN",
            reason="Implementation approach may be fundamentally wrong",
        )

    def _find_similar_code(self, ctx: "IterationContext") -> list:
        """Search codebase for similar patterns.

        Extracts key concepts from the task description and searches
        the codebase for related code.

        Args:
            ctx: Current iteration context

        Returns:
            List of CodeReference objects with similar patterns
        """
        # Extract key concepts from task
        concepts = self._extract_concepts(ctx.task.description)

        results = []

        # Search in files mentioned in task
        for file_path in ctx.task.files[:5]:  # Limit to 5 files
            matches = self._search_file_for_patterns(file_path, concepts)
            results.extend(matches)

        # Return top 10 matches
        return results[:10]

    def _extract_concepts(self, description: str) -> list[str]:
        """Extract key programming concepts from task description.

        Args:
            description: Task description text

        Returns:
            List of concept keywords for searching
        """
        # Programming-related keywords to look for
        concept_indicators = [
            "function", "class", "method", "interface", "type",
            "module", "component", "service", "handler", "controller",
            "model", "view", "route", "endpoint", "api",
            "test", "spec", "fixture", "mock", "stub",
            "validate", "parse", "format", "transform", "convert",
            "create", "update", "delete", "read", "query",
            "async", "await", "promise", "callback", "event",
            "error", "exception", "handle", "catch", "throw",
        ]

        words = description.lower().split()
        concepts = []

        for word in words:
            cleaned = word.strip("'\"()[]{}:;,.")
            if cleaned in concept_indicators or len(cleaned) > 5:
                concepts.append(cleaned)

        return list(set(concepts))[:10]  # Limit to 10 concepts

    def _search_file_for_patterns(
        self, file_path: str, concepts: list[str]
    ) -> list:
        """Search a file for patterns matching concepts.

        Args:
            file_path: Path to file to search
            concepts: List of concept keywords

        Returns:
            List of matching code references
        """
        from pathlib import Path

        try:
            path = Path(file_path)
            if not path.exists() or not path.is_file():
                return []

            content = path.read_text()
            lines = content.split("\n")

            matches = []
            for i, line in enumerate(lines):
                line_lower = line.lower()
                if any(concept in line_lower for concept in concepts):
                    # Create a simple reference (full CodeReference not needed here)
                    matches.append({
                        "file": str(path),
                        "line": i + 1,
                        "content": line.strip()[:100],
                    })

            return matches[:3]  # Max 3 matches per file

        except OSError:
            return []
