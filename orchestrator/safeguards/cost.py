"""
Cost Circuit Breaker for ADR-015 Self-Healing Pipeline.

Prevents runaway costs from stuck tasks by enforcing tiered token budgets.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from typing import Any


class HasCostTracking(Protocol):
    """Protocol for objects that track token cost."""

    token_cost: float
    max_token_budget: float

    def add_token_cost(self, cost: float) -> None:
        """Add cost to the running total."""
        ...


@dataclass
class CostCheckResult:
    """Result of a cost budget check."""

    exceeded: bool
    reason: str | None = None
    recommendation: str | None = None


class CostCircuitBreaker:
    """
    Stop task if token budget exceeded.

    From ADR-015:
    - Tiered budgets by task complexity
    - Check before each DEV or REVIEW state
    - Route to BLOCKED if exceeded
    """

    # Budget tiers by task complexity (USD)
    BUDGET_TIERS: dict[str, float] = {
        "trivial": 0.50,    # Single-line fixes, config changes
        "standard": 1.50,   # Typical feature work
        "complex": 3.00,    # Multi-file, architectural changes
    }

    # Token cost rates (realistic estimates)
    # Based on typical LLM pricing
    PROMPT_RATE: float = 0.000003      # $0.003 per 1K tokens
    COMPLETION_RATE: float = 0.000015  # $0.015 per 1K tokens

    def check(self, ctx: HasCostTracking) -> CostCheckResult:
        """
        Check if token budget has been exceeded.

        Args:
            ctx: Context object with token_cost and max_token_budget attributes

        Returns:
            CostCheckResult with exceeded status and details
        """
        if ctx.token_cost >= ctx.max_token_budget:
            return CostCheckResult(
                exceeded=True,
                reason=(
                    f"Token budget exceeded: ${ctx.token_cost:.2f} >= "
                    f"${ctx.max_token_budget:.2f}"
                ),
                recommendation="BLOCK for human review",
            )
        return CostCheckResult(exceeded=False)

    def record_cost(self, ctx: HasCostTracking, response: Any) -> None:
        """
        Record cost from a proxy/LLM response.

        Calculates cost from token counts using realistic rates.

        Args:
            ctx: Context object to record cost to
            response: Response object with prompt_tokens and completion_tokens
        """
        prompt_tokens = getattr(response, "prompt_tokens", 0)
        completion_tokens = getattr(response, "completion_tokens", 0)

        prompt_cost = prompt_tokens * self.PROMPT_RATE
        completion_cost = completion_tokens * self.COMPLETION_RATE
        total_cost = prompt_cost + completion_cost

        ctx.add_token_cost(total_cost)

    @classmethod
    def get_budget_for_complexity(cls, complexity: str) -> float:
        """
        Get the budget tier for a given task complexity.

        Args:
            complexity: One of 'trivial', 'standard', 'complex'

        Returns:
            Budget in USD for the complexity tier
        """
        return cls.BUDGET_TIERS.get(complexity, cls.BUDGET_TIERS["standard"])
