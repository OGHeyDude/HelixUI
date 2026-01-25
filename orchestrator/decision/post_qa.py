"""Post-QA Decision Agent for self-healing pipeline.

Analyzes QA rejections and determines the appropriate routing:
- RETRY: Send back to DEV with feedback
- REPLAN: Return to PLAN state for new approach
- BLOCK: Requires user input (genuine blocker)

Reference: ADR-015-self-healing-pipeline.md
"""

from dataclasses import dataclass, field
from glob import glob
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from orchestrator.context import IterationContext, QARejection


@dataclass
class Decision:
    """Result of a decision agent's analysis."""

    action: str  # RETRY, REPLAN, BLOCK
    feedback: str | None = None
    route_to: str | None = None  # DEV, PLAN
    reason: str | None = None
    needs_user_input: bool = False
    priority: str | None = None  # high, normal


class PostQADecisionAgent:
    """Agent that decides how to handle QA rejection.

    Classifies rejections by category and searches SSoT for guidance
    before routing to the appropriate next state.
    """

    # Rejection categories that can be retried
    RECOVERABLE_CATEGORIES = {"logic", "style", "performance"}

    def decide(self, ctx: "IterationContext", rejection: "QARejection") -> Decision:
        """Analyze rejection and determine routing.

        Args:
            ctx: Current iteration context with history
            rejection: The QA rejection to analyze

        Returns:
            Decision with routing action
        """
        # 1. Handle ambiguity - check SSoT first
        if rejection.category == "ambiguity":
            guidance = self._search_ssot(rejection.issues)
            if guidance:
                return Decision(
                    action="RETRY",
                    feedback=f"Found guidance in SSoT: {guidance}",
                    route_to="DEV",
                )
            else:
                return Decision(
                    action="BLOCK",
                    reason="Missing requirement not found in SSoT",
                    needs_user_input=True,
                )

        # 2. Handle security issues - critical priority
        if rejection.category == "security":
            if ctx.attempt_number >= ctx.max_attempts - 1:
                return Decision(
                    action="BLOCK",
                    reason="Security issue persists after focused retry",
                )
            return Decision(
                action="RETRY",
                feedback=f"CRITICAL SECURITY: {self._format_issues(rejection.issues)}",
                route_to="DEV",
                priority="high",
            )

        # 3. Handle recoverable categories (logic, style, performance)
        if rejection.category in self.RECOVERABLE_CATEGORIES:
            if ctx.attempt_number >= ctx.max_attempts:
                # Try re-planning before blocking
                if "replan" not in ctx.strategies_tried:
                    return Decision(
                        action="REPLAN",
                        reason="Implementation approach may be wrong",
                        route_to="PLAN",
                    )
                return Decision(
                    action="BLOCK",
                    reason=f"Max attempts ({ctx.max_attempts}) reached",
                )

            return Decision(
                action="RETRY",
                feedback=self._format_issues(rejection.issues),
                route_to="DEV",
            )

        # 4. Unknown category - conservative block
        return Decision(
            action="BLOCK",
            reason=f"Unknown rejection category: {rejection.category}",
        )

    def _search_ssot(self, issues: list[str]) -> str | None:
        """Search ADRs, specs, NORTHSTAR for guidance.

        Args:
            issues: List of issue descriptions from QA rejection

        Returns:
            Path to relevant SSoT document or None
        """
        keywords = self._extract_keywords(issues)
        if not keywords:
            return None

        # Search ADRs
        for adr_path in glob(".claude/PM/SSoT/ADRs/*.md"):
            try:
                content = Path(adr_path).read_text().lower()
                if any(kw in content for kw in keywords):
                    return adr_path
            except OSError:
                continue

        # Search user stories
        for story_path in glob(".claude/PM/SSoT/UserStories/*.md"):
            try:
                content = Path(story_path).read_text().lower()
                if any(kw in content for kw in keywords):
                    return story_path
            except OSError:
                continue

        return None

    def _extract_keywords(self, issues: list[str]) -> list[str]:
        """Extract searchable keywords from issue descriptions.

        Args:
            issues: List of issue descriptions

        Returns:
            List of lowercase keywords for searching
        """
        # Common stop words to ignore
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "may", "might", "must", "shall",
            "can", "need", "to", "of", "in", "for", "on", "with", "at",
            "by", "from", "as", "into", "through", "during", "before",
            "after", "above", "below", "between", "under", "again",
            "further", "then", "once", "here", "there", "when", "where",
            "why", "how", "all", "each", "few", "more", "most", "other",
            "some", "such", "no", "nor", "not", "only", "own", "same",
            "so", "than", "too", "very", "just", "but", "and", "or",
            "this", "that", "these", "those", "it", "its",
        }

        keywords = []
        for issue in issues:
            # Split and clean words
            words = issue.lower().replace(",", " ").replace(".", " ").split()
            for word in words:
                # Keep words that are meaningful (3+ chars, not stop words)
                cleaned = word.strip("'\"()[]{}:;")
                if len(cleaned) >= 3 and cleaned not in stop_words:
                    keywords.append(cleaned)

        return list(set(keywords))  # Deduplicate

    def _format_issues(self, issues: list[str]) -> str:
        """Format issue list for feedback prompt.

        Args:
            issues: List of issue descriptions

        Returns:
            Formatted string for agent prompt
        """
        if not issues:
            return "No specific issues provided"

        if len(issues) == 1:
            return issues[0]

        return "\n".join(f"- {issue}" for issue in issues)
