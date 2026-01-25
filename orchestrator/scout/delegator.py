"""Scout Delegator for query routing and escalation management.

Per ADR-021: Implements pre-flight routing and deep-scout escalation logic.

This module provides:
- Query complexity classification
- Model routing (Flash vs Pro)
- Escalation tracking and logging
- Budget management for recursive queries

Usage:
    delegator = ScoutDelegator()
    report = delegator.route_query("Why did we choose Arrow for dates?")
    print(f"Routed to: {report.metadata.get('model')}")
"""

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from orchestrator.scout.agent import ScoutAgent, ScoutAgentError
from orchestrator.scout.types import (
    ScoutReport,
    ScoutMode,
    QueryComplexity,
    RecursionBudget,
    ScoutConfig,
    EscalationEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class DelegationResult:
    """Result of a delegation decision."""
    report: ScoutReport
    model_used: str  # "flash" or "pro"
    was_escalated: bool
    depth: int
    elapsed_seconds: float
    escalation_events: list[EscalationEvent] = field(default_factory=list)


class ScoutDelegator:
    """Manages query routing and escalation for Scout agents.

    Per ADR-021: Routes queries based on complexity classification.
    - Simple queries -> Flash (port 2412)
    - Complex queries -> Pro (port 2411)
    - Tracks escalation events for monitoring

    Attributes:
        config: Scout configuration.
        working_dir: Base directory for searches.
        escalation_history: All escalation events from this session.
    """

    def __init__(
        self,
        working_dir: str = ".",
        config: Optional[ScoutConfig] = None,
    ):
        """Initialize the delegator.

        Args:
            working_dir: Base directory for codebase searches.
            config: Scout configuration. Defaults to ScoutConfig().
        """
        self.working_dir = Path(working_dir).resolve()
        self.config = config or ScoutConfig()
        self.escalation_history: list[EscalationEvent] = []
        self._query_count = 0
        self._escalation_count = 0

    def route_query(
        self,
        question: str,
        search_path: Optional[str] = None,
        force_mode: Optional[ScoutMode] = None,
        budget: Optional[RecursionBudget] = None,
    ) -> DelegationResult:
        """Route a query to the appropriate model.

        Per ADR-021 Phase 3: Pre-flight routing based on complexity.

        Args:
            question: Natural language question about the codebase.
            search_path: Optional subdirectory to search.
            force_mode: Optional mode override (bypass complexity classification).
            budget: Optional recursion budget. Creates new if not provided.

        Returns:
            DelegationResult with report, model info, and escalation data.
        """
        start_time = time.time()
        self._query_count += 1

        # Create budget if not provided
        if budget is None:
            budget = self.config.create_budget()

        # Classify query complexity
        complexity = self._classify_complexity(question)

        # Determine mode
        if force_mode:
            mode = force_mode
        else:
            mode = (
                ScoutMode.DEEP if complexity == QueryComplexity.COMPLEX
                else ScoutMode.LIGHT
            )

        logger.info(
            f"Routing query: complexity={complexity.value}, mode={mode.value}, "
            f"question={question[:50]}..."
        )

        # Create scout with appropriate configuration
        scout = ScoutAgent(
            working_dir=str(self.working_dir),
            config=self.config,
            budget=budget,
        )

        # Execute query
        report = scout.query(question, search_path, force_mode=mode)

        # Collect escalation events
        escalation_events = scout.escalation_log.copy()
        self.escalation_history.extend(escalation_events)

        was_escalated = len(escalation_events) > 0
        if was_escalated:
            self._escalation_count += 1

        elapsed = time.time() - start_time

        # Determine which model was actually used
        model_used = "pro" if was_escalated else "flash"

        return DelegationResult(
            report=report,
            model_used=model_used,
            was_escalated=was_escalated,
            depth=budget.current_depth,
            elapsed_seconds=elapsed,
            escalation_events=escalation_events,
        )

    def _classify_complexity(self, question: str) -> QueryComplexity:
        """Classify query complexity for routing.

        Per ADR-021 Section B: Pre-Flight Verification Router.

        Args:
            question: The natural language question.

        Returns:
            QueryComplexity.SIMPLE or QueryComplexity.COMPLEX
        """
        question_lower = question.lower()

        # Check for complexity keywords from config
        for keyword in self.config.complexity_keywords:
            if keyword in question_lower:
                logger.debug(f"Complex keyword detected: {keyword}")
                return QueryComplexity.COMPLEX

        # Check for multi-part queries
        if "and" in question_lower and "?" in question:
            logger.debug("Multi-part query detected")
            return QueryComplexity.COMPLEX

        # Check for deep analysis patterns
        deep_patterns = [
            "what is the relationship",
            "how does",
            "trace the",
            "find all dependencies",
            "compare",
            "explain the architecture",
        ]
        for pattern in deep_patterns:
            if pattern in question_lower:
                logger.debug(f"Deep pattern detected: {pattern}")
                return QueryComplexity.COMPLEX

        return QueryComplexity.SIMPLE

    def should_use_override(self, question: str) -> bool:
        """Check if query has override prefix (skip verification).

        Per ADR-021 Section B: User Override with ! prefix.

        Args:
            question: The raw question text.

        Returns:
            True if question starts with ! (skip verification).
        """
        return question.strip().startswith("!")

    def strip_override(self, question: str) -> str:
        """Remove override prefix from question.

        Args:
            question: The raw question text.

        Returns:
            Question with ! prefix removed.
        """
        stripped = question.strip()
        if stripped.startswith("!"):
            return stripped[1:].strip()
        return stripped

    def get_statistics(self) -> dict:
        """Get delegation statistics for monitoring.

        Returns:
            Dict with query count, escalation count, and rate.
        """
        return {
            "total_queries": self._query_count,
            "escalations": self._escalation_count,
            "escalation_rate": (
                self._escalation_count / self._query_count
                if self._query_count > 0
                else 0.0
            ),
            "total_escalation_events": len(self.escalation_history),
        }

    def reset_statistics(self) -> None:
        """Reset delegation statistics."""
        self._query_count = 0
        self._escalation_count = 0
        self.escalation_history.clear()


def classify_and_route(
    question: str,
    working_dir: str = ".",
    config: Optional[ScoutConfig] = None,
) -> DelegationResult:
    """Convenience function for one-off query routing.

    Args:
        question: Natural language question.
        working_dir: Base directory for searches.
        config: Optional scout configuration.

    Returns:
        DelegationResult with full routing information.
    """
    delegator = ScoutDelegator(working_dir=working_dir, config=config)

    # Check for override
    if delegator.should_use_override(question):
        question = delegator.strip_override(question)
        # Force LIGHT mode for override queries
        return delegator.route_query(question, force_mode=ScoutMode.LIGHT)

    return delegator.route_query(question)


def estimate_complexity(question: str) -> tuple[QueryComplexity, list[str]]:
    """Estimate query complexity without executing.

    Useful for pre-flight checks without full routing.

    Args:
        question: The natural language question.

    Returns:
        Tuple of (complexity, list of detected keywords/patterns).
    """
    config = ScoutConfig()
    question_lower = question.lower()
    detected = []

    # Check complexity keywords
    for keyword in config.complexity_keywords:
        if keyword in question_lower:
            detected.append(f"keyword:{keyword}")

    # Check deep patterns
    deep_patterns = [
        "what is the relationship",
        "how does",
        "trace the",
        "find all dependencies",
        "compare",
        "explain the architecture",
    ]
    for pattern in deep_patterns:
        if pattern in question_lower:
            detected.append(f"pattern:{pattern}")

    # Multi-part check
    if "and" in question_lower and "?" in question:
        detected.append("multi-part")

    complexity = (
        QueryComplexity.COMPLEX if detected
        else QueryComplexity.SIMPLE
    )

    return complexity, detected
