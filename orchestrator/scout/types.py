"""Scout types and data structures.

Per ADR-021: Types for recursion control, budget tracking, and routing.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import time


class ScoutMode(Enum):
    """Scout execution mode determines model routing."""
    LIGHT = "light"  # Flash (2412) - grep, glob, simple patterns
    DEEP = "deep"    # Pro (2411) - code probes, synthesis, recursion


class QueryComplexity(Enum):
    """Complexity classification for pre-flight routing."""
    SIMPLE = "simple"   # Fast path - grep sufficient
    COMPLEX = "complex" # Deep path - requires Pro reasoning


@dataclass
class RecursionBudget:
    """Global budget object for recursion safeguard (ADR-021 Section C).

    Passed down the recursion tree to prevent infinite agent spawning.
    """
    max_depth: int = 3          # Max recursion levels
    max_agents: int = 10        # Total sub-agents across all levels
    max_tokens: int = 50_000    # Total output tokens
    timeout_seconds: int = 120  # Wall-clock limit

    # Tracking counters
    agents_spawned: int = 0
    tokens_used: int = 0
    current_depth: int = 0
    start_time: float = field(default_factory=time.time)

    def can_spawn(self) -> bool:
        """Check if we can spawn another sub-agent."""
        return (
            self.agents_spawned < self.max_agents
            and self.current_depth < self.max_depth
            and not self.is_timeout()
        )

    def is_timeout(self) -> bool:
        """Check if wall-clock timeout exceeded."""
        return (time.time() - self.start_time) > self.timeout_seconds

    def is_exhausted(self) -> bool:
        """Check if any budget limit is reached."""
        return (
            self.agents_spawned >= self.max_agents
            or self.tokens_used >= self.max_tokens
            or self.is_timeout()
        )

    def spawn_child(self) -> "RecursionBudget":
        """Create a child budget for sub-agent with incremented depth."""
        return RecursionBudget(
            max_depth=self.max_depth,
            max_agents=self.max_agents,
            max_tokens=self.max_tokens,
            timeout_seconds=self.timeout_seconds,
            agents_spawned=self.agents_spawned + 1,
            tokens_used=self.tokens_used,
            current_depth=self.current_depth + 1,
            start_time=self.start_time,
        )

    def on_budget_exhausted(self) -> str:
        """Return truncation message when budget exhausted."""
        reasons = []
        if self.agents_spawned >= self.max_agents:
            reasons.append(f"max_agents={self.max_agents}")
        if self.tokens_used >= self.max_tokens:
            reasons.append(f"max_tokens={self.max_tokens}")
        if self.is_timeout():
            reasons.append(f"timeout={self.timeout_seconds}s")
        reason_str = ", ".join(reasons) if reasons else "unknown"
        return f"[TRUNCATED - Budget exhausted ({reason_str}). Returning best-effort answer.]"


@dataclass
class ScoutConfig:
    """Configuration for scout behavior."""
    # Routing thresholds
    complexity_keywords: list[str] = field(default_factory=lambda: [
        "why", "architecture", "decision", "feature", "adr",
        "how does", "explain", "analyze", "compare", "investigate"
    ])

    # Budget defaults
    default_max_depth: int = 3
    default_max_agents: int = 10
    default_timeout: int = 120

    # Model routing
    flash_port: int = 2412
    pro_port: int = 2411

    def create_budget(self) -> RecursionBudget:
        """Create a new budget with configured defaults."""
        return RecursionBudget(
            max_depth=self.default_max_depth,
            max_agents=self.default_max_agents,
            timeout_seconds=self.default_timeout,
        )


@dataclass
class EscalationEvent:
    """Record of an escalation to Pro model."""
    query: str
    reason: str
    depth: int
    timestamp: float = field(default_factory=time.time)


@dataclass
class ScoutMatch:
    """Represents a single match found during scouting."""
    line: int
    content: str
    context: list[str] = field(default_factory=list)


@dataclass
class ScoutResult:
    """Groups matches found within a specific file."""
    file_path: str
    matches: list[ScoutMatch] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScoutReport:
    """The final report aggregating all scout results for a specific goal."""
    goal: str
    results: list[ScoutResult] = field(default_factory=list)
    summary: str = ""

    @property
    def total_matches(self) -> int:
        """Returns the total number of matches across all file results."""
        return sum(len(result.matches) for result in self.results)