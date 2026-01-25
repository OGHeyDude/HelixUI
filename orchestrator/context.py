"""IterationContext for Self-Healing Pipeline.

ADR-015: Tracks accumulated context across task attempts to inform retries.
Supports:
- Error history with signatures for regression detection
- Strategy tracking (direct -> search -> simplify -> replan)
- Cost control with tiered budgets
- State persistence for crash recovery
- Feedback prompt building for agents

PHASE-015: Self-Healing Pipeline Phase 1
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from orchestrator.models import TaskModel

logger = logging.getLogger(__name__)


@dataclass
class TDDError:
    """Record of a TDD failure.

    Attributes:
        attempt: Attempt number when error occurred.
        error: Full error message.
        phase: TDD phase (red/green/refactor).
        timestamp: When error occurred.
        signature: Normalized error signature for regression detection.
    """
    attempt: int
    error: str
    phase: str
    timestamp: datetime
    signature: str


@dataclass
class QARejection:
    """Record of a QA rejection.

    Attributes:
        attempt: Attempt number when rejection occurred.
        issues: List of specific issues identified.
        category: Rejection category (logic|style|security|ambiguity|performance).
        timestamp: When rejection occurred.
    """
    attempt: int
    issues: list[str]
    category: str
    timestamp: datetime


@dataclass
class CodeReference:
    """Reference to similar code in codebase.

    Attributes:
        file: Path to the file.
        line: Line number.
        description: Full description or code snippet.
        summary: Condensed signature/summary for context pruning.
    """
    file: str
    line: int
    description: str
    summary: str = ""


@dataclass
class IterationContext:
    """Accumulated context across task attempts.

    ADR-015 specification implementation. Tracks history, strategies,
    costs, and provides persistence for crash recovery.

    Budget tiers (from ADR-015):
    - trivial: $0.50
    - standard: $1.50
    - complex: $3.00
    """

    task: "TaskModel"
    attempt_number: int = 0
    max_attempts: int = 5

    # Error history
    tdd_errors: list[TDDError] = field(default_factory=list)
    qa_rejections: list[QARejection] = field(default_factory=list)

    # Strategy tracking
    strategies_tried: list[str] = field(default_factory=list)
    current_strategy: str = "direct"  # direct -> search -> simplify -> replan

    # SSoT references found
    relevant_adrs: list[str] = field(default_factory=list)
    relevant_specs: list[str] = field(default_factory=list)
    similar_code: list[CodeReference] = field(default_factory=list)

    # Feedback for next attempt
    feedback_for_dev: str | None = None

    # Preventing Ping-Pong Loops
    history_summary: str = ""  # Compressed summary of all attempts
    error_signatures: set[str] = field(default_factory=set)  # Track unique error patterns

    # Cost Control (tiered by task complexity)
    token_cost: float = 0.0  # Accumulated token cost for this task
    max_token_budget: float = 0.50  # USD - default for trivial tasks
    # Budget tiers: trivial=$0.50, standard=$1.50, complex=$3.00

    # Global State Transition Limit (Zombie Prevention)
    total_transitions: int = 0
    max_total_transitions: int = 15  # Hard cap regardless of per-phase attempts

    # State Persistence
    checkpoint_path: Path | None = None  # .claude/context/task_[ID].json
    last_checkpoint: datetime | None = None
    current_state: str = "PLAN"  # For recovery

    # Block reason (set when blocked)
    block_reason: str | None = None
    needs_user_input: bool = False

    def add_tdd_error(self, error: str, phase: str) -> None:
        """Record a TDD error with signature extraction.

        Args:
            error: The full error message.
            phase: TDD phase (red/green/refactor).
        """
        signature = self._extract_error_signature(error)
        self.error_signatures.add(signature)

        self.tdd_errors.append(TDDError(
            attempt=self.attempt_number,
            error=error,
            phase=phase,
            timestamp=datetime.now(),
            signature=signature
        ))
        self._update_history_summary()

    def add_qa_rejection(self, issues: list[str], category: str) -> None:
        """Record a QA rejection with signature extraction.

        Args:
            issues: List of specific issues identified.
            category: Rejection category (logic|style|security|ambiguity|performance).
        """
        # Extract signatures for regression detection
        for issue in issues:
            self.error_signatures.add(self._extract_error_signature(issue))

        self.qa_rejections.append(QARejection(
            attempt=self.attempt_number,
            issues=issues,
            category=category,
            timestamp=datetime.now()
        ))
        self._update_history_summary()

    def _extract_error_signature(self, error: str) -> str:
        """Extract a normalized signature from an error message.

        Normalizes by:
        - Lowercasing
        - Removing line numbers
        - Removing file paths with line numbers
        - Taking first 100 chars

        Args:
            error: The error message to normalize.

        Returns:
            Normalized signature string.
        """
        normalized = error.lower()
        normalized = re.sub(r'line \d+', 'line N', normalized)
        normalized = re.sub(r':[0-9]+:', ':N:', normalized)
        normalized = re.sub(r'\s+', ' ', normalized)  # Collapse whitespace
        return normalized[:100].strip()

    def _update_history_summary(self) -> None:
        """Update compressed history summary after each attempt.

        Keeps last 5 entries to prevent context explosion.
        """
        lines = []
        for err in self.tdd_errors:
            error_short = err.error[:50].replace('\n', ' ')
            lines.append(f"Attempt {err.attempt}: TDD {err.phase} failed - {error_short}...")
        for rej in self.qa_rejections:
            issues_short = "; ".join(rej.issues)[:50]
            lines.append(f"Attempt {rej.attempt}: QA rejected ({rej.category}) - {issues_short}...")
        self.history_summary = "\n".join(lines[-5:])  # Keep last 5 entries

    def detect_regression(self, new_error: str) -> bool:
        """Check if this error is similar to a previous one.

        Used for ping-pong detection - if we're seeing the same
        error again, we're likely stuck in a loop.

        Args:
            new_error: The new error message to check.

        Returns:
            True if this error matches a previous signature.
        """
        new_sig = self._extract_error_signature(new_error)
        return new_sig in self.error_signatures

    def check_cost_budget(self) -> bool:
        """Check if within token budget.

        Returns:
            True if within budget, False if exceeded.
        """
        return self.token_cost < self.max_token_budget

    def check_transition_limit(self) -> bool:
        """Check if within state transition limit.

        Zombie prevention - stops runaway loops.

        Returns:
            True if within limit, False if exceeded.
        """
        return self.total_transitions < self.max_total_transitions

    def record_transition(self, from_state: str, to_state: str) -> None:
        """Track state transitions for zombie detection.

        Args:
            from_state: The state we're leaving.
            to_state: The state we're entering.
        """
        self.total_transitions += 1
        logger.debug(f"Transition {self.total_transitions}: {from_state} -> {to_state}")

    def add_token_cost(self, cost: float) -> None:
        """Track token cost for budget enforcement.

        Args:
            cost: Cost in USD to add.
        """
        self.token_cost += cost

    def build_feedback_prompt(self) -> str:
        """Generate feedback for the next DEV attempt.

        Structure:
        1. Current Failure (detailed)
        2. History Summary (concise - what was tried before)
        3. Constraints (what NOT to change)
        4. References (ADRs, similar code)

        Returns:
            Formatted feedback prompt string.
        """
        parts = []

        # 1. Current failure (detailed)
        if self.qa_rejections:
            last = self.qa_rejections[-1]
            parts.append(f"CURRENT FAILURE - QA REJECTION ({last.category}):")
            for issue in last.issues:
                parts.append(f"  - {issue}")

        if self.tdd_errors:
            last = self.tdd_errors[-1]
            parts.append(f"CURRENT FAILURE - TDD ERROR ({last.phase} phase):")
            parts.append(f"  {last.error}")

        # 2. History summary (prevent ping-pong)
        if self.history_summary:
            parts.append("\nPREVIOUS ATTEMPTS (do NOT repeat these mistakes):")
            parts.append(self.history_summary)

        # 3. Constraints
        parts.append("\nCONSTRAINTS:")
        parts.append("  - Do NOT reduce functional scope or remove features")
        parts.append("  - Do NOT change the public API signature")
        parts.append("  - Fix the issue while preserving all requirements")

        # 4. References (pruned to fit context window)
        if self.relevant_adrs:
            parts.append("\nRELEVANT ADRs (consult for guidance):")
            for adr in self._prune_context(self.relevant_adrs, max_chars=500):
                parts.append(f"  - {adr}")

        if self.similar_code:
            parts.append("\nSIMILAR PATTERNS IN CODEBASE:")
            for ref in self._prune_code_refs(self.similar_code[:3], max_chars=300):
                parts.append(f"  - {ref.file}:{ref.line} - {ref.summary}")

        return "\n".join(parts)

    def _prune_context(self, items: list[str], max_chars: int) -> list[str]:
        """Prune context items to fit token budget.

        Only pass snippets/summaries, not full files.

        Args:
            items: List of context strings.
            max_chars: Maximum total characters allowed.

        Returns:
            Pruned list of items.
        """
        pruned = []
        total = 0
        for item in items:
            if total + len(item) > max_chars:
                break
            pruned.append(item)
            total += len(item)
        return pruned

    def _prune_code_refs(self, refs: list[CodeReference], max_chars: int) -> list[CodeReference]:
        """Prune code references to signatures only.

        Args:
            refs: List of code references.
            max_chars: Maximum chars for descriptions.

        Returns:
            Pruned list with shortened summaries.
        """
        pruned = []
        for ref in refs:
            summary = ref.description[:100] if len(ref.description) > 100 else ref.description
            pruned.append(CodeReference(
                file=ref.file,
                line=ref.line,
                description=ref.description[:100],
                summary=summary
            ))
        return pruned

    # === Persistence Methods ===

    def save_checkpoint(self) -> None:
        """Persist state to disk for crash recovery.

        Creates checkpoint at .claude/context/task_[ID].json.
        Also appends to metrics.json for Retrospective Agent (ADR-023).
        """
        if not self.checkpoint_path:
            self.checkpoint_path = Path(f".claude/context/task_{self.task.id}.json")

        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.last_checkpoint = datetime.now()

        state = {
            "task_id": self.task.id,
            "attempt_number": self.attempt_number,
            "current_state": self.current_state,
            "strategies_tried": self.strategies_tried,
            "current_strategy": self.current_strategy,
            "history_summary": self.history_summary,
            "error_signatures": list(self.error_signatures),
            "token_cost": self.token_cost,
            "max_token_budget": self.max_token_budget,
            "total_transitions": self.total_transitions,
            "last_checkpoint": self.last_checkpoint.isoformat(),
            "tdd_errors": [
                {
                    "attempt": e.attempt,
                    "error": e.error,
                    "phase": e.phase,
                    "timestamp": e.timestamp.isoformat(),
                    "signature": e.signature
                }
                for e in self.tdd_errors
            ],
            "qa_rejections": [
                {
                    "attempt": r.attempt,
                    "issues": r.issues,
                    "category": r.category,
                    "timestamp": r.timestamp.isoformat()
                }
                for r in self.qa_rejections
            ],
            "relevant_adrs": self.relevant_adrs,
            "relevant_specs": self.relevant_specs,
            "feedback_for_dev": self.feedback_for_dev,
            "block_reason": self.block_reason,
            "needs_user_input": self.needs_user_input,
        }

        try:
            self.checkpoint_path.write_text(json.dumps(state, indent=2))
            logger.debug(f"Checkpoint saved: {self.checkpoint_path}")
        except Exception as e:
            logger.warning(f"Failed to save checkpoint: {e}")

        # Dual-write: append to metrics.json for Retrospective Agent
        self._append_to_metrics()

    def _append_to_metrics(self) -> None:
        """Append transition data to metrics.json for Retrospective Agent (ADR-023).

        Even if Orchestrator crashes, Retrospective Agent has partial data.
        """
        metrics_path = Path(".claude/metrics.json")

        try:
            metrics_path.parent.mkdir(parents=True, exist_ok=True)

            entry = {
                "task_id": self.task.id,
                "timestamp": datetime.now().isoformat(),
                "state": self.current_state,
                "attempt": self.attempt_number,
                "transitions": self.total_transitions,
                "strategies_tried": self.strategies_tried,
                "error_count": len(self.tdd_errors) + len(self.qa_rejections),
                "token_cost": self.token_cost
            }

            # Read existing entries
            entries = []
            if metrics_path.exists():
                try:
                    content = metrics_path.read_text()
                    if content.strip():
                        entries = json.loads(content)
                except json.JSONDecodeError:
                    entries = []

            entries.append(entry)

            # Keep last 1000 entries to prevent unbounded growth
            if len(entries) > 1000:
                entries = entries[-1000:]

            metrics_path.write_text(json.dumps(entries, indent=2))

        except Exception as e:
            logger.warning(f"Failed to append to metrics: {e}")

    @classmethod
    def load_checkpoint(cls, task: "TaskModel") -> "IterationContext | None":
        """Load state from disk if exists.

        Args:
            task: The TaskModel to load context for.

        Returns:
            IterationContext if checkpoint exists, None otherwise.
        """
        path = Path(f".claude/context/task_{task.id}.json")
        if not path.exists():
            return None

        try:
            data = json.loads(path.read_text())

            ctx = cls(task=task)
            ctx.attempt_number = data.get("attempt_number", 0)
            ctx.current_state = data.get("current_state", "PLAN")
            ctx.strategies_tried = data.get("strategies_tried", [])
            ctx.current_strategy = data.get("current_strategy", "direct")
            ctx.history_summary = data.get("history_summary", "")
            ctx.error_signatures = set(data.get("error_signatures", []))
            ctx.token_cost = data.get("token_cost", 0.0)
            ctx.max_token_budget = data.get("max_token_budget", 0.50)
            ctx.total_transitions = data.get("total_transitions", 0)
            ctx.checkpoint_path = path
            ctx.relevant_adrs = data.get("relevant_adrs", [])
            ctx.relevant_specs = data.get("relevant_specs", [])
            ctx.feedback_for_dev = data.get("feedback_for_dev")
            ctx.block_reason = data.get("block_reason")
            ctx.needs_user_input = data.get("needs_user_input", False)

            # Reconstruct TDD errors
            for err_data in data.get("tdd_errors", []):
                ctx.tdd_errors.append(TDDError(
                    attempt=err_data["attempt"],
                    error=err_data["error"],
                    phase=err_data["phase"],
                    timestamp=datetime.fromisoformat(err_data["timestamp"]),
                    signature=err_data["signature"]
                ))

            # Reconstruct QA rejections
            for rej_data in data.get("qa_rejections", []):
                ctx.qa_rejections.append(QARejection(
                    attempt=rej_data["attempt"],
                    issues=rej_data["issues"],
                    category=rej_data["category"],
                    timestamp=datetime.fromisoformat(rej_data["timestamp"])
                ))

            # Parse last_checkpoint
            if data.get("last_checkpoint"):
                ctx.last_checkpoint = datetime.fromisoformat(data["last_checkpoint"])

            logger.info(f"Loaded checkpoint for task {task.id}: state={ctx.current_state}, attempt={ctx.attempt_number}")
            return ctx

        except Exception as e:
            logger.warning(f"Failed to load checkpoint: {e}")
            return None

    def clear_checkpoint(self) -> None:
        """Remove checkpoint after successful completion."""
        if self.checkpoint_path and self.checkpoint_path.exists():
            try:
                self.checkpoint_path.unlink()
                logger.debug(f"Checkpoint cleared: {self.checkpoint_path}")
            except Exception as e:
                logger.warning(f"Failed to clear checkpoint: {e}")


# Budget tier constants for external use
BUDGET_TRIVIAL = 0.50
BUDGET_STANDARD = 1.50
BUDGET_COMPLEX = 3.00


def get_budget_for_complexity(complexity: str) -> float:
    """Get token budget based on task complexity.

    Args:
        complexity: Task complexity level (trivial/standard/complex).

    Returns:
        Budget in USD.
    """
    if complexity == "trivial":
        return BUDGET_TRIVIAL
    elif complexity == "standard":
        return BUDGET_STANDARD
    else:
        return BUDGET_COMPLEX
