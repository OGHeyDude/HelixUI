# TDD Cycle state machine for Red/Green/Refactor flow.

"""
This module provides the TDDCycle class which orchestrates the TDD
execution flow inside a worktree:
- RED: Generate and verify a failing test
- GREEN: Generate minimal implementation to pass the test
- REFACTOR: Optional cleanup pass

The cycle enforces strict state transitions and tracks history
for debugging and reporting.

TDDCycleExecutor handles the actual execution:
- Dispatches to ModelDispatcher for code generation
- Writes generated code to files
- Runs tests via TestRunner (deprecated) or agent-driven execution (ADR-019)
- Manages state transitions

NOTE on Test Execution (ADR-019 Transition):
The test runners (PytestRunner, VitestRunner, get_runner) are DEPRECATED
per ADR-019. The target architecture is agent-driven test execution with
system-level verification via exit codes.

Current state (Phase 1 of migration):
- Runners still used as fallback mechanism
- Emit deprecation warnings when invoked
- Will be removed in Phase 3/4 of migration

See ADR-019 "Migration from ADR-014" section for the full migration plan.
"""

import logging
import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional, TYPE_CHECKING, List

if TYPE_CHECKING:
    from orchestrator.dispatcher import ModelDispatcher
    from orchestrator.models.context import ContextPacket, VerificationSpec
    from orchestrator.runners.base import TestRunner
    from orchestrator.retry_policy import RetryPolicy
    from orchestrator.worktree import WorktreeManager

from orchestrator.utils import check_file_size
from orchestrator.resilience.ladder import EscalationLadder, StepType

# DEPRECATED imports per ADR-019 - kept for backward compatibility during transition
# These will emit DeprecationWarning when used. Target: remove in Phase 3/4.
from orchestrator.runners.factory import get_runner  # noqa: F401 - deprecated
from orchestrator.runners.base import TestStatus

# Import for pattern resolution (used in TDDCycleExecutor)
from orchestrator.context_enricher import ContextEnricher

# Import ScoutAgent for ADR-021 required_context queries
from orchestrator.scout import ScoutAgent

# Import TDD Strategy Router for ADR-010
from orchestrator.tdd_strategy import (
    TDDStrategyRouter,
    get_strategy_prompt_modifier,
)
from orchestrator.models.queue import TDDStrategy

logger = logging.getLogger(__name__)


class CycleState(str, Enum):
    """TDD cycle states."""

    INIT = "init"
    RED = "red"
    GREEN = "green"
    REFACTOR = "refactor"
    DONE = "done"
    FAILED = "failed"


class InvalidTransitionError(Exception):
    """Raised when an invalid state transition is attempted."""
    pass


class FileTooLargeError(Exception):
    """Raised when a file exceeds size limits."""
    pass


class InvalidTestError(Exception):
    """Raised when a test passes in RED phase (invalid test)."""

    pass


class NeedsRetryError(Exception):
    """Raised when GREEN phase fails and needs retry."""

    pass


class DispatchError(Exception):
    """Raised when model dispatch fails."""

    pass


class TDDCycleError(Exception):
    """Raised when a generic TDD cycle error occurs (e.g. code extraction failed)."""
    pass


class CollectionError(Exception):
    """Raised when test runner cannot collect/import the test file.

    This indicates the test file has syntax errors, import errors,
    or other issues preventing it from even running. Distinct from
    test failures (assertions that fail).
    """

    pass


def is_import_error(error_message: str) -> bool:
    """Check if a CollectionError is caused by import issues.

    Args:
        error_message: The error message from CollectionError.

    Returns:
        True if the error is an ImportError or ModuleNotFoundError.
    """
    import_error_indicators = [
        "ImportError",
        "ModuleNotFoundError",
        "No module named",
        "cannot import name",
        "attempted relative import",
    ]
    return any(indicator in error_message for indicator in import_error_indicators)


def is_syntax_error(error_message: str) -> bool:
    """Check if a CollectionError is caused by syntax issues.

    Args:
        error_message: The error message from CollectionError.

    Returns:
        True if the error is a SyntaxError, IndentationError, or similar.
    """
    syntax_error_indicators = [
        # Python errors
        "SyntaxError",
        "SYNTAX ERROR",
        "IndentationError",
        "TabError",
        "invalid syntax",
        "unexpected EOF",
        "unmatched ')'",
        "unmatched ']'",
        "unmatched '}'",
        "missing ':'",
        "expected ':'",
        # TypeScript/ESBuild errors (vitest uses esbuild for transform)
        "Transform failed",
        'Expected ";"',
        'Expected ")"',
        'Expected "}"',
        'Expected "]"',
        "Unexpected token",
        "Cannot find module",
        "has no exported member",
        "is not a module",
        "Unterminated string",
        "Unterminated template",
        # JavaScript ReferenceError (missing imports in vitest)
        "is not defined",
        "ReferenceError",
    ]
    return any(indicator in error_message for indicator in syntax_error_indicators)


class MaxRetriesExceeded(Exception):
    """Raised when max retry attempts are exhausted.

    Attributes:
        retry_count: Number of retry attempts made.
        error_history: List of errors from each attempt.
    """

    def __init__(self, retry_count: int, error_history: list[str]) -> None:
        self.retry_count = retry_count
        self.error_history = error_history
        super().__init__(
            f"Max retries ({retry_count}) exceeded. "
            f"Last error: {error_history[-1] if error_history else 'unknown'}"
        )


class EscalateToUserError(Exception):
    """Raised when escalation ladder reaches ASK step.

    This signals that the TDD cycle needs human intervention.
    """

    def __init__(self, task_id: str, error_history: list[str]) -> None:
        self.task_id = task_id
        self.error_history = error_history
        super().__init__(
            f"Task {task_id} requires user intervention. "
            f"Errors: {'; '.join(error_history[-3:])}"
        )


@dataclass
class RedResult:
    """Result of the RED phase. 

    Attributes:
        test_path: Path to the generated test file.
        test_output: Output from running the test.
        test_failed: Whether the test correctly failed.
    """

    test_path: str
    test_output: str
    test_failed: bool


@dataclass
class GreenResult:
    """Result of the GREEN phase.

    Attributes:
        impl_path: Path to the implementation file.
        test_output: Output from running the test.
        test_passed: Whether the test passed.
    """

    impl_path: str
    test_output: str
    test_passed: bool

    retry_count: int = 0

@dataclass
class RefactorResult:
    """Result of the REFACTOR phase.

    Attributes:
        impl_path: Path to the refactored implementation.
        test_output: Output from running the test.
        test_passed: Whether tests still pass.
        reverted: Whether changes were reverted.
    """

    impl_path: str
    test_output: str
    test_passed: bool
    reverted: bool = False


@dataclass
class CycleResult:
    """Overall result of a TDD cycle.

    Attributes:
        state: Final state of the cycle.
        red_result: Result from RED phase.
        green_result: Result from GREEN phase.
        refactor_result: Result from REFACTOR phase (if run).
        retry_count: Number of GREEN phase retries.
        failure_reason: Reason for failure (if FAILED).
    """

    state: CycleState
    red_result: Optional[RedResult] = None
    green_result: Optional[GreenResult] = None
    refactor_result: Optional[RefactorResult] = None
    retry_count: int = 0
    failure_reason: Optional[str] = None


class TDDCycle:
    """TDD cycle state machine.

    Manages the Red/Green/Refactor flow with strict state transitions.
    Tracks history for debugging and reporting.

    Example:
        cycle = TDDCycle()
        cycle.start_red()
        # ... generate and run test ...
        cycle.complete_red(test_failed=True)
        # ... generate implementation ...
        cycle.complete_green(test_passed=True)
        cycle.skip_refactor()  # or complete_refactor()
    """

    def __init__(self) -> None:
        """Initialize TDDCycle in INIT state."""
        self._state = CycleState.INIT
        self._history: list[CycleState] = [CycleState.INIT]
        self._failure_reason: Optional[str] = None
        self._red_result: Optional[RedResult] = None
        self._green_result: Optional[GreenResult] = None
        self._refactor_result: Optional[RefactorResult] = None
        self._retry_count = 0

    @property
    def state(self) -> CycleState:
        """Current state of the cycle."""
        return self._state

    def _transition(self, new_state: CycleState) -> None:
        """Perform a state transition and record in history."""
        logger.info(f"TDDCycle: {self._state} -> {new_state}")
        self._state = new_state
        self._history.append(new_state)

    def _require_state(self, *allowed_states: CycleState) -> None:
        """Raise InvalidTransitionError if not in allowed state."""
        if self._state not in allowed_states:
            raise InvalidTransitionError(
                f"Cannot perform this action from state {self._state}. "
                f"Allowed states: {', '.join(s.value for s in allowed_states)}"
            )

    def start_red(self) -> None:
        """Start the RED phase (generate failing test).

        Raises:
            InvalidTransitionError: If not in INIT state.
        """
        self._require_state(CycleState.INIT)
        self._transition(CycleState.RED)

    def complete_red(self, test_failed: bool) -> None:
        """Complete the RED phase.

        Args:
            test_failed: Whether the generated test fails (expected: True).

        Raises:
            InvalidTransitionError: If not in RED state.
            InvalidTestError: If test_failed is False (test doesn't test anything).
        """
        self._require_state(CycleState.RED)

        if not test_failed:
            raise InvalidTestError(
                "Test passed in RED phase - the test doesn't test anything. "
                "A valid TDD test must fail before implementation exists."
            )

        self._transition(CycleState.GREEN)

    def complete_green(self, test_passed: bool) -> None:
        """Complete the GREEN phase.

        Args:
            test_passed: Whether the test now passes (expected: True).

        Raises:
            InvalidTransitionError: If not in GREEN state.
            NeedsRetryError: If test_passed is False (implementation failed).
        """
        self._require_state(CycleState.GREEN)

        if not test_passed:
            raise NeedsRetryError(
                "Test still fails in GREEN phase - implementation incomplete. "
                "Retry or escalate."
            )

        self._transition(CycleState.REFACTOR)

    def skip_refactor(self) -> None:
        """Skip the REFACTOR phase and go directly to DONE.

        Raises:
            InvalidTransitionError: If not in REFACTOR state.
        """
        self._require_state(CycleState.REFACTOR)
        self._transition(CycleState.DONE)

    def complete_refactor(self, test_passed: bool) -> None:
        """Complete the REFACTOR phase.

        Args:
            test_passed: Whether tests still pass after refactoring.

        Raises:
            InvalidTransitionError: If not in REFACTOR state.

        Note:
            If test_passed is False, changes should be reverted externally
            and this method still transitions to DONE (with refactor skipped).
        """
        self._require_state(CycleState.REFACTOR)
        self._transition(CycleState.DONE)

    def mark_failed(self, reason: str) -> None:
        """Mark the cycle as FAILED.

        Args:
            reason: Description of why the cycle failed.

        Note:
            Can be called from RED, GREEN, or REFACTOR states.
        """
        self._require_state(CycleState.RED, CycleState.GREEN, CycleState.REFACTOR)
        self._failure_reason = reason
        self._transition(CycleState.FAILED)

    def get_history(self) -> list[CycleState]:
        """Get the state transition history.

        Returns:
            List of states in order of transitions.
        """
        return self._history.copy()

    def get_result(self) -> CycleResult:
        """Get the overall cycle result.

        Returns:
            CycleResult with all phase results and metadata.
        """
        return CycleResult(
            state=self._state,
            red_result=self._red_result,
            green_result=self._green_result,
            refactor_result=self._refactor_result,
            retry_count=self._retry_count,
            failure_reason=self._failure_reason,
        )

    def set_red_result(self, result: RedResult) -> None:
        """Store the RED phase result."""
        self._red_result = result

    def set_green_result(self, result: GreenResult) -> None:
        """Store the GREEN phase result."""
        self._green_result = result

    def set_refactor_result(self, result: RefactorResult) -> None:
        """Store the REFACTOR phase result."""
        self._refactor_result = result

    def increment_retry(self) -> int:
        """Increment and return the retry count."""
        self._retry_count += 1
        return self._retry_count


class TDDCycleExecutor:
    """Executes TDD cycle phases with actual code generation.

    Handles:
    - Dispatching to ModelDispatcher for code generation (Flash)
    - Writing generated code to files
    - Running tests with appropriate TestRunner
    - Extracting code from model responses

    Example:
        executor = TDDCycleExecutor(dispatcher, working_dir="/tmp/worktree")
        red_result = executor.execute_red("Test add function", "add.py")
        green_result = executor.execute_green(red_result)
    """

    def __init__(
        self,
        dispatcher: "ModelDispatcher",
        working_dir: str,
        pytest_runner: Optional["TestRunner"] = None,
        task: Optional[Any] = None,
        context_packet: Optional["ContextPacket"] = None,
    ) -> None:
        """Initialize TDDCycleExecutor.

        ADR-019 Transition: This executor is migrating from hardcoded test runners
        (pytest, vitest) to language-agnostic verification via ContextPacket.verification.
        The context_packet parameter enables specification of verification commands
        for any language/framework without executor modifications.

        Args:
            dispatcher: ModelDispatcher for sending requests to Flash.
            working_dir: Directory to write generated files.
            pytest_runner: Optional default TestRunner instance (named for backward compatibility).
            task: Optional TaskModel for accessing context (constraints, pattern_refs, etc.).
            context_packet: Optional ContextPacket with verification spec (ADR-019).
        """
        self.dispatcher = dispatcher
        self.working_dir = Path(working_dir)
        self.working_dir.mkdir(parents=True, exist_ok=True)
        self._task = task  # Store task for context access (constraints, etc.)
        self._context_packet = context_packet  # ADR-019: Verification spec

        # Allow pytest_runner to be None - runner will be auto-detected at runtime.
        # NOTE (ADR-019): get_runner() is DEPRECATED. During the transition period,
        # it serves as a fallback. The target is agent-driven execution with
        # system-level verification. See ADR-019 "Migration from ADR-014".
        self.pytest_runner = pytest_runner

        # ADR-021: Initialize ScoutAgent for required_context queries
        self._scout_agent: Optional[ScoutAgent] = None

        # ADR-010: Initialize TDD Strategy Router
        self._strategy_router = TDDStrategyRouter(working_dir)

    def _get_scout_agent(self) -> Optional[ScoutAgent]:
        """Get or create ScoutAgent instance (lazy initialization).

        Per ADR-021: ScoutAgent provides intelligent codebase queries
        for required_context resolution before TDD stages.

        Returns:
            ScoutAgent instance if available, None if ripgrep not installed.
        """
        if self._scout_agent is None:
            self._scout_agent = ScoutAgent(
                working_dir=str(self.working_dir),
                timeout=30.0,
                max_results_per_pattern=20,
            )
        return self._scout_agent if self._scout_agent.is_available() else None

    def _get_verification_spec(self) -> Optional["VerificationSpec"]:
        """Get verification specification from ContextPacket (ADR-019).

        Returns verification spec if available in context packet, otherwise None.
        When None, executor falls back to legacy get_runner() behavior during
        the ADR-019 migration transition period.

        Returns:
            VerificationSpec if present in context packet, None otherwise.
        """
        if self._context_packet is None:
            return None
        return self._context_packet.verification

    def _query_required_context(self) -> str:
        """Query required_context from task using ScoutAgent (ADR-021).

        Per ADR-021 Section D:
        1. Before TDD stage, executor checks `context.required_context`
        2. If present, invoke Scout with each query
        3. Inject results into TDD worker's context

        Returns:
            Formatted string with scout query results, or empty string.
        """
        if not self._task:
            return ""

        task_context = getattr(self._task, 'context', None)
        if not task_context:
            return ""

        # Handle both dict and object context
        if isinstance(task_context, dict):
            required_context = task_context.get('required_context', [])
        else:
            required_context = getattr(task_context, 'required_context', [])

        if not required_context:
            return ""

        scout = self._get_scout_agent()
        if not scout:
            logger.warning("ScoutAgent not available (ripgrep missing), skipping required_context queries")
            return ""

        results = []
        for query in required_context:
            if not isinstance(query, str) or not query.strip():
                continue

            try:
                logger.info(f"ScoutAgent querying required_context: {query[:50]}...")
                report = scout.query(query)

                if report.total_matches > 0:
                    results.append(f"### Scout Query: {query}\n")
                    results.append(f"{report.summary}\n")

                    # Include top match details (limited for context size)
                    for result in report.results[:3]:
                        results.append(f"\n**{result.file_path}**:")
                        for match in result.matches[:5]:
                            results.append(f"  L{match.line}: {match.content[:100]}")
                    results.append("\n")
                else:
                    logger.debug(f"No matches for required_context query: {query}")

            except Exception as e:
                logger.warning(f"ScoutAgent query failed for '{query[:30]}...': {e}")
                continue

        if results:
            logger.info(f"ScoutAgent resolved {len(results)} required_context queries")
            return "\n## Required Context (ADR-021)\n\n" + "\n".join(results)

        return ""

    def _get_constraints(self) -> str:
        """Extract constraints from task context if available.

        Returns:
            Formatted string with constraints as bullet points, or empty string.
        """
        if not self._task:
            return ""

        task_context = getattr(self._task, 'context', None)
        if not task_context:
            return ""

        # Handle both dict and object context
        if isinstance(task_context, dict):
            constraint_list = task_context.get('constraints', [])
        else:
            constraint_list = getattr(task_context, 'constraints', [])

        if not constraint_list:
            return ""

        return "\n".join(f"- {c}" for c in constraint_list)

    def _get_modification_anchor(self) -> str:
        """Extract modification_anchor from task context for WIRE tasks.

        Per ADR-XXX (Execution Gap Enforcement): WIRE tasks need to know
        where to insert code in existing files. The Atomizer provides
        modification_anchor with target location details.

        Returns:
            Formatted string with modification anchor details, or empty string.
        """
        if not self._task:
            return ""

        task_context = getattr(self._task, 'context', None)
        if not task_context:
            return ""

        # Handle both dict and object context
        if isinstance(task_context, dict):
            anchor = task_context.get('modification_anchor')
        else:
            anchor = getattr(task_context, 'modification_anchor', None)

        if not anchor:
            return ""

        # Build formatted anchor description
        if isinstance(anchor, dict):
            target_file = anchor.get('target_file', 'N/A')
            search_text = anchor.get('search_text', 'N/A')
            is_approximate = anchor.get('is_approximate', True)
            action = anchor.get('action', 'append_after')
            content_desc = anchor.get('content_description', 'N/A')
        else:
            # Object-style access
            target_file = getattr(anchor, 'target_file', 'N/A')
            search_text = getattr(anchor, 'search_text', 'N/A')
            is_approximate = getattr(anchor, 'is_approximate', True)
            action = getattr(anchor, 'action', 'append_after')
            content_desc = getattr(anchor, 'content_description', 'N/A')

        return f"""## Modification Anchor (WIRE Task)
- Target file: {target_file}
- Search text: `{search_text}`
- Exact match: {not is_approximate}
- Action: {action}
- Content: {content_desc}"""

    def _get_strategy(self) -> TDDStrategy:
        """Extract TDD strategy from task if available (ADR-010).

        Returns:
            TDDStrategy from task, defaulting to BASELINE.
        """
        if not self._task:
            return TDDStrategy.BASELINE

        strategy = getattr(self._task, 'strategy', None)
        if strategy is None:
            return TDDStrategy.BASELINE

        # Handle string or enum
        if isinstance(strategy, str):
            try:
                return TDDStrategy(strategy)
            except ValueError:
                logger.warning(f"Unknown strategy '{strategy}', using BASELINE")
                return TDDStrategy.BASELINE

        return strategy

    def _get_strategy_hints(self, target_file: str, task_description: str) -> tuple[str, str]:
        """Get strategy name and hints for prompt injection (ADR-010).

        Args:
            target_file: Target file path for AUTO resolution.
            task_description: Task description for AUTO resolution.

        Returns:
            Tuple of (strategy_name, strategy_hints_text).
        """
        strategy = self._get_strategy()
        hints = self._strategy_router.get_hints(
            strategy,
            self._strategy_router.build_context(target_file, task_description)
            if strategy == TDDStrategy.AUTO else None
        )
        return hints.strategy.value, hints.prompt_modifier

    def _get_enriched_context(self, target_file: str, task_description: str = "") -> str:
        """Get enriched context per ADR-000 (Software Factory Constitution).

        Per ADR-000: "Never ask an agent to code without showing it the map."
        Context enrichment provides:
        - SSoT context (SKELETON, ROADMAP, NORTHSTAR, ADRs)
        - Import definitions
        - Test fixtures
        - Related code via Scout (ADR-021)
        - Required context queries via ScoutAgent (ADR-021)

        Controlled by CONTEXT_ENRICHMENT_ENABLED env var (default: true per ADR-000).
        """
        # Per ADR-000: Default to enabled - context is valuable, not waste
        if os.environ.get("CONTEXT_ENRICHMENT_ENABLED", "true").lower() != "true":
            return ""

        context_parts = []

        # ADR-021: Query required_context using ScoutAgent BEFORE standard enrichment
        try:
            required_context = self._query_required_context()
            if required_context:
                context_parts.append(required_context)
        except Exception as e:
            logger.warning(f"Required context query failed: {e}")

        # ADR-000: Rich context via ContextBuilder (SSoT documents)
        try:
            from orchestrator.context.builder import build_tdd_context

            context_packet = build_tdd_context(
                working_dir=self.working_dir,
                task_description=task_description,
                target_file=target_file,
                phase=self.current_phase or "TDD",
            )
            if context_packet.token_estimate > 0:
                rich_context = context_packet.to_prompt()
                logger.info(
                    f"ADR-000 context built: ~{context_packet.token_estimate} tokens "
                    f"(SKELETON/ROADMAP/NORTHSTAR) for {target_file}"
                )
                context_parts.append(rich_context)
        except Exception as e:
            logger.warning(f"ADR-000 ContextBuilder failed: {e}")

        # Standard context enrichment (local file context)
        try:
            from orchestrator.context_enricher import ContextEnricher

            enricher = ContextEnricher(
                working_dir=self.working_dir,
                skeleton_path=self.working_dir / ".claude/PM/SSoT/SKELETON.yaml",
            )
            context = enricher.enrich(target_file, task_description=task_description)
            if context:
                logger.info(f"Context enriched: {len(context)} chars for {target_file}")
                context_parts.append(context)
        except Exception as e:
            logger.warning(f"Context enrichment failed for {target_file}: {e}")

        return "\n\n".join(context_parts)

    def _resolve_pattern_refs(self, pattern_refs: list[str]) -> str:
        """Resolve symbol anchors to actual code snippets.

        Converts pattern_refs from task context (symbol anchors like
        "file.py#def:function_name") into actual code snippets that
        can be passed to TDD workers as reference patterns.

        Args:
            pattern_refs: List of symbol anchors to resolve.

        Returns:
            Formatted string with resolved code snippets, or empty string.
        """
        if not pattern_refs:
            return ""

        enricher = ContextEnricher(self.working_dir)

        snippets: list[str] = []
        for anchor in pattern_refs:
            try:
                file_path, start_line, end_line = enricher.resolve_symbol(anchor)
                # Read the actual code
                full_path = self.working_dir / file_path
                if full_path.exists():
                    lines = full_path.read_text(encoding="utf-8").splitlines()
                    code = "\n".join(lines[start_line - 1 : end_line])
                    snippets.append(f"# From {anchor}\n{code}")
                    logger.debug(f"Resolved pattern_ref {anchor}: lines {start_line}-{end_line}")
            except ValueError as e:
                # Invalid anchor format or symbol not found
                logger.warning(f"Could not resolve pattern_ref {anchor}: {e}")
            except FileNotFoundError as e:
                # File doesn't exist
                logger.warning(f"Could not resolve pattern_ref {anchor}: {e}")
            except Exception as e:
                # Catch any unexpected errors to avoid breaking TDD flow
                logger.warning(f"Unexpected error resolving pattern_ref {anchor}: {e}")

        if snippets:
            logger.info(f"Resolved {len(snippets)}/{len(pattern_refs)} pattern_refs")

        return "\n\n".join(snippets)

    def _scaffold_python_package(self, target_file: str) -> None:
        """Ensure parent directories contain __init__.py to allow imports.

        When creating a new Python file in a package that doesn't exist yet,
        Python requires __init__.py files in each parent directory for imports
        to work. This method auto-scaffolds those files.

        Args:
            target_file: Relative path to the target file (e.g., "orchestrator/scout/types.py")
        """
        if not target_file.endswith(".py"):
            return

        path = Path(target_file)
        # Get the full path within worktree
        full_path = self.working_dir / path
        current_dir = full_path.parent

        # Walk up from file's parent to worktree root, creating __init__.py files
        while current_dir != self.working_dir:
            # Safety: don't go above worktree
            if self.working_dir not in current_dir.parents and current_dir != self.working_dir:
                # Check if we've gone too far (outside worktree)
                try:
                    current_dir.relative_to(self.working_dir)
                except ValueError:
                    break

            # Create directory if needed
            if not current_dir.exists():
                current_dir.mkdir(parents=True, exist_ok=True)
                logger.debug(f"Created directory: {current_dir}")

            # Create __init__.py if missing
            init_file = current_dir / "__init__.py"
            if not init_file.exists():
                init_file.touch()
                logger.info(f"Auto-scaffolded package file: {init_file.relative_to(self.working_dir)}")

            current_dir = current_dir.parent

    def _create_typescript_stub(self, target_file: str) -> bool:
        """Create a minimal TypeScript/React stub for Vite import resolution.

        When running tests in RED phase for greenfield TypeScript files,
        Vite needs the target file to exist for import resolution to work,
        even with dynamic imports. This creates a minimal stub that allows
        tests to be collected and fail on assertions (proper TDD RED state).

        Args:
            target_file: Relative path to the target file (e.g., "ui/components/Foo.tsx")

        Returns:
            True if stub was created, False if file already exists or not applicable.
        """
        if not any(target_file.endswith(ext) for ext in (".ts", ".tsx", ".js", ".jsx")):
            return False

        target_path = self.working_dir / target_file
        if target_path.exists():
            return False  # Don't overwrite existing files

        # Create parent directories
        target_path.parent.mkdir(parents=True, exist_ok=True)

        # Determine stub content based on file type
        if target_file.endswith(".tsx"):
            # React component stub - exports a component that renders nothing useful
            # This allows tests to import and fail on assertions
            stub_content = '''// TDD RED phase stub - will be replaced in GREEN phase
import React from 'react';

export default function Stub() {
  return <div data-testid="tdd-stub">TDD stub - implementation pending</div>;
}
'''
        elif target_file.endswith(".ts"):
            # TypeScript module stub
            stub_content = '''// TDD RED phase stub - will be replaced in GREEN phase
export {};
'''
        else:
            # JavaScript stub
            stub_content = '''// TDD RED phase stub - will be replaced in GREEN phase
module.exports = {};
'''

        target_path.write_text(stub_content)
        logger.info(f"Created TypeScript stub for RED phase: {target_file}")
        return True

    def _extract_code(self, response: str, file_ext: str = ".py") -> str:
        """Extract code from model response.

        Args:
            response: Raw model response potentially containing markdown.
            file_ext: File extension to help with language detection in markdown.

        Returns:
            Extracted code.
        """
        # First, strip the JSON result block that TDD worker outputs at the end
        # The worker prompt asks for ```json {...} ``` at the end of response
        # But sometimes models output it without proper fencing as: json\n{...}
        # This causes extraction to include the JSON in the code

        # Strip fenced JSON block containing TDD result (```json ... ```)
        response = re.sub(r'```json\s*\n\s*\{[\s\S]*?"phase"[\s\S]*?\}\s*```', '', response)
        # Strip unfenced JSON block (model error: json\n{...} without fences)
        # Match from "json" followed by { containing "phase" to the closing }
        response = re.sub(r'\njson\s*\n\s*\{[\s\S]*?"phase"[\s\S]*?\}(?=\s*$|\s*```)', '', response)
        # Strip any trailing JSON object containing "phase" key (bare JSON at end)
        response = re.sub(r'\n\s*\{\s*\n\s*"phase"[\s\S]*?\}\s*$', '', response)

        # Map extension to markdown language hints (multiple possible hints per extension)
        lang_map = {
            ".py": ["python", "py"],
            ".ts": ["typescript", "ts"],
            ".tsx": ["tsx", "typescript"],
            ".js": ["javascript", "js"],
            ".jsx": ["jsx", "javascript"],
        }
        # Build regex alternation for all possible language hints
        lang_hints = lang_map.get(file_ext, [])
        lang = "|".join(lang_hints) if lang_hints else ""

        # Try to extract from markdown code blocks with specific language
        if lang:
            # Note: use simple non-capturing group for language and don't require newline before code
            # Using concatenation to avoid f-string doubling issues in some environments
            code_pattern = r"```(?:" + lang + r")?\s*\n?(.*?)```"
            matches = re.findall(code_pattern, response, re.DOTALL | re.IGNORECASE)
            if matches:
                return "\n\n".join(m.strip() for m in matches if m.strip()).strip()

        # Fallback to any code block
        code_pattern = r"```(?:\w+)?\s*\n?(.*?)```"
        matches = re.findall(code_pattern, response, re.DOTALL)
        if matches:
            return "\n\n".join(m.strip() for m in matches if m.strip()).strip()

        # No code blocks found - return empty string to signal extraction failure
        # Do NOT return raw response text, as it may be explanatory prose
        logger.warning(f"No code blocks found in response (length={len(response)})")
        return ""

    def _parse_tdd_metadata(self, response: str) -> dict | None:
        """Extract TDD worker JSON metadata from response.

        The TDD worker prompt specifies a JSON output block with phase,
        status, and wiring_check fields. This method extracts that metadata
        for enforcement checks.

        Args:
            response: Raw model response containing JSON block.

        Returns:
            Parsed dict with phase, status, wiring_check if found, else None.
        """
        import json

        # Patterns to match TDD worker JSON output
        patterns = [
            # Standard fenced JSON block with "phase" key
            r'```json\s*\n\s*(\{[\s\S]*?"phase"[\s\S]*?\})\s*```',
            # Bare JSON at end of response
            r'\n\s*(\{\s*\n\s*"phase"[\s\S]*?\})\s*$',
        ]

        for pattern in patterns:
            match = re.search(pattern, response)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    logger.debug(f"JSON decode failed for pattern: {pattern[:30]}...")
                    continue

        logger.debug("No TDD metadata JSON found in response")
        return None

    def _derive_test_filename(self, target_file: str) -> str:
        """Derive test filename from target filename.

        Args:
            target_file: Implementation file path (e.g., "ui/app/api/health/route.ts").

        Returns:
            Test filepath in same directory (e.g., "ui/app/api/health/route.test.ts").
        """
        path = Path(target_file)
        parent = path.parent
        base = path.stem
        ext = path.suffix

        if ext in [".py"]:
            test_name = "test_" + base + ext
        elif ext in [".ts", ".tsx", ".js", ".jsx"]:
            # Vitest convention is often .test.ts or .spec.ts
            test_name = base + ".test" + ext
        else:
            test_name = "test_" + base + ext

        # Preserve directory structure - test file goes alongside implementation
        if parent and str(parent) != ".":
            return str(parent / test_name)
        return test_name

    def execute_red(
        self,
        task_description: str,
        target_file: str,
        test_filename: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        previous_error: Optional[str] = None,
        pattern_refs: Optional[list[str]] = None,
    ) -> RedResult:
        """Execute the RED phase: generate and verify a failing test.

        Args:
            task_description: Description of what to test.
            target_file: Target implementation file (for naming).
            test_filename: Optional override for test filename.
            timeout_seconds: Optional timeout override.
            previous_error: Error from previous RED attempt (for retry).
            pattern_refs: Symbol anchors to resolve as code pattern examples.

        Returns:
            RedResult with test path and output.

        Raises:
            DispatchError: If model dispatch fails.
            InvalidTestError: If generated test passes (invalid test).
        """
        logger.info(f"Executing RED phase for: {task_description}")

        # Check for existing code
        target_path = self.working_dir / target_file
        if target_path.exists():
            ok, msg = check_file_size(target_path)
            if not ok:
                raise FileTooLargeError(msg)
            if msg:
                logger.warning(msg)
            code = target_path.read_text()
        else:
            code = "# New file - no existing code"

        # Auto-scaffold Python package structure for target file
        # This ensures imports work even if package doesn't exist yet
        self._scaffold_python_package(target_file)

        # Dispatch to Flash for test generation
        # Get enriched context per ADR-000 (Software Factory Constitution)
        enriched_context = self._get_enriched_context(target_file, task_description)

        # Resolve pattern_refs to actual code snippets
        pattern_examples = self._resolve_pattern_refs(pattern_refs or [])

        # ADR-010: Get strategy hints for prompt injection
        strategy_name, strategy_hints = self._get_strategy_hints(target_file, task_description)

        prompt_vars = {
            "task_description": task_description,
            "target_file": target_file,
            "phase": "red",
            "strategy": strategy_name,
            "strategy_hints": strategy_hints,
            "constraints": self._get_constraints(),
            "code": code,
            "test_results": "No tests run yet - this is the initial RED phase",
            "previous_error": previous_error or "",
            "enriched_context": enriched_context,
            "pattern_examples": pattern_examples,
        }

        # Pass task_id for metrics tracking
        task_id = getattr(self._task, 'id', None) if self._task else None
        dispatch_result = self.dispatcher.send_request("tdd_worker", prompt_vars, task_id=task_id)

        if not dispatch_result.success:
            raise DispatchError(
                f"Failed to generate test: {dispatch_result.error}"
            )

        # Extract and write test code
        test_file = test_filename or self._derive_test_filename(target_file)
        test_code = self._extract_code(dispatch_result.response, Path(test_file).suffix)

        # Validate extraction succeeded
        if not test_code:
            raise TDDCycleError(
                "RED phase: No code blocks found in model response. "
                "Model may have returned explanation text instead of code."
            )

        test_path = self.working_dir / test_file

        # Ensure parent directories exist
        test_path.parent.mkdir(parents=True, exist_ok=True)

        test_path.write_text(test_code)
        logger.info(f"Wrote test to: {test_path}")

        # Create stub for TypeScript/React files to allow Vite import resolution in RED phase
        # This prevents CollectionError from Vite failing to resolve dynamic imports
        if self._create_typescript_stub(target_file):
            logger.info(f"Created TypeScript stub for: {target_file}")

        # QUICK WIN: Validate Python syntax BEFORE running pytest (catches 80% of errors)
        if Path(test_path).suffix == ".py":
            try:
                compile(test_code, str(test_path), 'exec')
                logger.debug(f"Syntax validation passed for {test_path}")
            except SyntaxError as e:
                error_detail = f"SYNTAX ERROR at line {e.lineno}: {e.msg}\n"
                if e.text:
                    error_detail += f"Code: {e.text.strip()}\n"
                    if e.offset:
                        error_detail += f"{' ' * (e.offset - 1)}^\n"
                error_detail += (
                    "\nYour test has invalid Python syntax. Common issues:\n"
                    "- Missing colon after function/class definitions\n"
                    "- Unmatched parentheses, brackets, or quotes\n"
                    "- Invalid indentation (use 4 spaces per level)\n"
                    "Fix the syntax error before proceeding."
                )
                logger.warning(f"Syntax validation failed: {error_detail}")
                raise CollectionError(error_detail)

        # Validate test quality BEFORE running pytest (saves time on invalid tests)
        if Path(test_path).suffix == ".py":
            from orchestrator.validate_test import validate
            validation_result = validate(str(test_path), target_file)
            if not validation_result.valid:
                # Build clear error message for retry feedback
                error_details = "; ".join(validation_result.errors)
                raise InvalidTestError(
                    f"Test validation failed BEFORE pytest: {error_details}\n"
                    f"EVERY test function MUST have at least one 'assert' statement. "
                    f"Do NOT use 'pass' or empty test bodies."
                )

        # Run the test - it should FAIL (but not ERROR)


        verification_spec = self._get_verification_spec()


        if verification_spec:


            test_result = self.run_verification_command(


                str(test_path),


                verification_spec,


                timeout_seconds=timeout_seconds or 300


            )


        else:


            runner = self.pytest_runner or get_runner(str(test_path), self.working_dir)


            test_result = runner.run_tests(str(test_path), timeout_seconds=timeout_seconds)

        test_output = test_result.stdout + test_result.stderr

        # CRITICAL: Distinguish ERROR from FAILED
        # ERROR = test couldn't run (import/syntax/collection error) - ABORT
        # FAILED = test ran but assertion failed - VALID for RED phase
        if test_result.status == TestStatus.ERROR:
            error_msg = test_result.get_collection_error_message()
            raise CollectionError(
                f"Test file has errors and cannot run: {error_msg}\n"
                f"Output: {test_output[:500]}"
            )
        
        if test_result.status == TestStatus.TIMEOUT:
            raise CollectionError(
                f"Test execution timed out: {test_result.error_message}\n"
                f"Output: {test_output[:500]}"
            )

        test_failed = test_result.status == TestStatus.FAILED

        if not test_failed:
            raise InvalidTestError(
                f"Test passed in RED phase - invalid test. "
                f"Test output: {test_output[:500]}"
            )

        # NOTE: Test quality validation now happens BEFORE pytest runs (see above)
        # This saves a pytest execution on empty/trivial tests

        return RedResult(
            test_path=str(test_path),
            test_output=test_output,
            test_failed=True,
        )

    def execute_red_with_retry(
        self,
        task_description: str,
        target_file: str,
        test_filename: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        max_retries: int = 3,
        pattern_refs: Optional[list[str]] = None,
    ) -> RedResult:
        """Execute RED phase with retry on validation failure.

        Retries when tests fail validation (empty tests, no assertions, etc.)
        with error feedback to help the model generate valid tests.

        Args:
            task_description: Description of what to test.
            target_file: Target implementation file.
            test_filename: Optional override for test filename.
            timeout_seconds: Optional timeout override.
            max_retries: Maximum retry attempts for invalid tests.
            pattern_refs: Symbol anchors to resolve as code pattern examples.

        Returns:
            RedResult on success.

        Raises:
            InvalidTestError: If all retries fail with invalid tests.
            DispatchError: If model dispatch fails.
            CollectionError: If test has syntax errors.
        """
        previous_error: Optional[str] = None
        last_error: Optional[Exception] = None

        for attempt in range(max_retries + 1):
            try:
                return self.execute_red(
                    task_description=task_description,
                    target_file=target_file,
                    test_filename=test_filename,
                    timeout_seconds=timeout_seconds,
                    previous_error=previous_error,
                    pattern_refs=pattern_refs,
                )
            except InvalidTestError as e:
                last_error = e
                error_msg = str(e)
                # QUIET MODE: Log intermediate retries to Python logger only.
                # INBOX is reserved for final blocked state (see execution.py).
                logger.warning(f"RED phase attempt {attempt + 1}/{max_retries + 1} failed (InvalidTestError): {error_msg}")

                if attempt < max_retries:
                    # Provide feedback for next attempt with prominent formatting
                    previous_error = (
                        f"{'='*60}\n"
                        f"CRITICAL ERROR: YOUR TEST WAS REJECTED\n"
                        f"{'='*60}\n\n"
                        f"Reason: {error_msg}\n\n"
                        f"MANDATORY REQUIREMENTS FOR VALID TESTS:\n"
                        f"----------------------------------------\n"
                        f"1. EVERY test function MUST have at least one 'assert' statement\n"
                        f"2. Do NOT use 'pass' or empty test bodies\n"
                        f"3. Do NOT use placeholder comments like '# TODO'\n"
                        f"4. Do NOT use trivial assertions like 'assert True'\n"
                        f"5. Do NOT use 'assert 1 == 1' or other constant comparisons\n\n"
                        f"CORRECT EXAMPLE:\n"
                        f"----------------\n"
                        f"def test_add_numbers():\n"
                        f"    result = add(2, 3)\n"
                        f"    assert result == 5  # <-- REAL assertion on function output\n\n"
                        f"WRONG EXAMPLES (will be rejected):\n"
                        f"-----------------------------------\n"
                        f"def test_empty():     # NO - empty body\n"
                        f"    pass\n\n"
                        f"def test_trivial():   # NO - trivial assertion\n"
                        f"    assert True\n\n"
                        f"Generate a test with a REAL assertion that calls the function and checks its output."
                    )
                    # Small backoff
                    time.sleep(0.5)

            except CollectionError as e:
                # Handle import errors specifically - these are recoverable in RED phase
                error_msg = str(e)
                last_error = e
                logger.warning(f"RED phase attempt {attempt + 1}/{max_retries + 1} failed (CollectionError): {error_msg[:200]}")

                if attempt < max_retries and is_import_error(error_msg):
                    # Provide specific guidance for import errors
                    previous_error = (
                        f"CRITICAL: Your test had an IMPORT ERROR and could not be collected by pytest:\n"
                        f"{error_msg[:500]}\n\n"
                        f"In RED phase, the module you're testing may NOT exist yet - this is expected TDD behavior.\n"
                        f"Your test must be COLLECTABLE by pytest even if the import fails at runtime.\n\n"
                        f"FIX: Use try/except around imports OR pytest.importorskip:\n\n"
                        f"VALID import pattern (module may not exist):\n"
                        f"```python\n"
                        f"import pytest\n\n"
                        f"# Option 1: pytest.importorskip - skips if module missing\n"
                        f"module = pytest.importorskip('{target_file.replace('.py', '')}')\n\n"
                        f"# Option 2: Try/except with clear failure\n"
                        f"try:\n"
                        f"    from {target_file.replace('.py', '')} import my_function\n"
                        f"except ImportError:\n"
                        f"    my_function = None\n\n"
                        f"def test_my_function():\n"
                        f"    if my_function is None:\n"
                        f"        pytest.fail('Module not implemented yet')\n"
                        f"    assert my_function(2, 3) == 5\n"
                        f"```\n\n"
                        f"INVALID (causes CollectionError - WILL BE REJECTED):\n"
                        f"```python\n"
                        f"from {target_file.replace('.py', '')} import my_function  # Crashes during collection!\n"
                        f"```\n\n"
                        f"Generate a test that handles missing modules gracefully."
                    )
                    # Small backoff
                    time.sleep(0.5)
                elif attempt < max_retries and is_syntax_error(error_msg):
                    # Provide language-specific guidance for syntax errors
                    is_ts = target_file.endswith(('.ts', '.tsx'))
                    if is_ts:
                        previous_error = (
                            f"{'='*60}\n"
                            f"CRITICAL: TYPESCRIPT SYNTAX ERROR IN YOUR TEST\n"
                            f"{'='*60}\n\n"
                            f"{error_msg[:600]}\n\n"
                            f"COMMON TYPESCRIPT TEST MISTAKES TO FIX:\n"
                            f"1. Type annotations in wrong places - don't use 'const x: Type' inside expect()\n"
                            f"2. Object literals need proper syntax - use {{ key: value }}, NOT {{ key: Type }}\n"
                            f"3. Expected values should be plain JS - expect(obj).toEqual({{ status: 'ok' }})\n"
                            f"4. Import statements at top of file - import {{ describe, it, expect }} from 'vitest'\n"
                            f"5. Async/await - use 'async () =>' for async tests, await promises\n\n"
                            f"VALID VITEST TYPESCRIPT EXAMPLE:\n"
                            f"```typescript\n"
                            f"import {{ describe, it, expect, vi }} from 'vitest';\n\n"
                            f"describe('MyComponent', () => {{\n"
                            f"  it('should work correctly', async () => {{\n"
                            f"    const result = await myFunction();\n"
                            f"    expect(result).toEqual({{ status: 'success', value: 42 }});\n"
                            f"  }});\n"
                            f"}});\n"
                            f"```\n\n"
                            f"Generate syntactically valid TypeScript with vitest."
                        )
                    else:
                        previous_error = (
                            f"{'='*60}\n"
                            f"CRITICAL: PYTHON SYNTAX ERROR IN YOUR TEST\n"
                            f"{'='*60}\n\n"
                            f"{error_msg[:600]}\n\n"
                            f"COMMON SYNTAX MISTAKES TO FIX:\n"
                            f"1. Missing colon after function definition: def test_foo():\n"
                            f"2. Unmatched parentheses/brackets: ( [ {{ must close }} ] )\n"
                            f"3. Unclosed strings: 'string' or \"string\"\n"
                            f"4. Invalid indentation: Use 4 spaces per level, consistently\n"
                            f"5. Incomplete statements: Don't end lines with \\\n\n"
                            f"VALID SYNTAX EXAMPLE:\n"
                            f"```python\n"
                            f"import pytest\n\n"
                            f"def test_example():\n"
                            f"    result = function(arg)\n"
                            f"    assert result == expected, 'Description'\n"
                            f"```\n\n"
                            f"Generate syntactically valid Python code."
                        )
                    # Small backoff
                    time.sleep(0.5)
                elif attempt >= max_retries:
                    # Re-raise if not retryable or retries exhausted
                    raise

        # All retries exhausted
        if isinstance(last_error, CollectionError):
            raise last_error
        raise last_error or InvalidTestError("RED phase failed after all retries")

    def execute_green(
        self,
        red_result: RedResult,
        target_file: str,
        previous_error: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        pattern_refs: Optional[list[str]] = None,
    ) -> GreenResult:
        """Execute the GREEN phase: generate minimal implementation.

        Args:
            red_result: Result from RED phase with test path and output.
            target_file: Target implementation file.
            previous_error: Error from previous GREEN attempt (for retry).
            timeout_seconds: Optional timeout override.
            pattern_refs: Symbol anchors to resolve as code pattern examples.

        Returns:
            GreenResult with impl path and test output.

        Raises:
            DispatchError: If model dispatch fails.
            NeedsRetryError: If test still fails after implementation.
        """
        logger.info(f"Executing GREEN phase for: {target_file}")

        # Read the test file content
        test_path = Path(red_result.test_path)
        ok, msg = check_file_size(test_path)
        if not ok:
            raise FileTooLargeError(msg)
        if msg:
            logger.warning(msg)
        test_content = test_path.read_text()

        # Check for existing code
        target_path = self.working_dir / target_file
        if target_path.exists():
            ok, msg = check_file_size(target_path)
            if not ok:
                raise FileTooLargeError(msg)
            if msg:
                logger.warning(msg)
            code = target_path.read_text()
        else:
            code = "# New file - no existing code"

        # Auto-scaffold Python package structure for target file
        # Defensive: also scaffold in GREEN in case RED was skipped/reused
        self._scaffold_python_package(target_file)

        # Build prompt with test context
        # Get enriched context per ADR-000 (pass test content as task context)
        enriched_context = self._get_enriched_context(target_file, f"Implement code for: {target_file}")

        # Resolve pattern_refs to actual code snippets
        pattern_examples = self._resolve_pattern_refs(pattern_refs or [])

        # ADR-010: Get strategy hints for prompt injection
        strategy_name, strategy_hints = self._get_strategy_hints(target_file, f"Implement: {target_file}")

        prompt_vars = {
            "task_description": "Implement minimal code to pass this test:\n\n" + test_content,
            "target_file": target_file,
            "phase": "green",
            "strategy": strategy_name,
            "strategy_hints": strategy_hints,
            "constraints": self._get_constraints(),
            "modification_anchor": self._get_modification_anchor(),  # WIRE task context
            "code": code,
            "test_results": red_result.test_output,
            "previous_error": previous_error or "",  # Always include, default empty
            "enriched_context": enriched_context,
            "pattern_examples": pattern_examples,
        }

        # Pass task_id for metrics tracking
        task_id = getattr(self._task, 'id', None) if self._task else None
        dispatch_result = self.dispatcher.send_request("tdd_worker", prompt_vars, task_id=task_id)

        if not dispatch_result.success:
            raise DispatchError(
                f"Failed to generate implementation: {dispatch_result.error}"
            )

        # Extract and write implementation code
        impl_code = self._extract_code(dispatch_result.response, Path(target_file).suffix)

        # Validate extraction succeeded
        if not impl_code:
            raise TDDCycleError(
                "GREEN phase: No code blocks found in model response. "
                "Model may have returned explanation text instead of code."
            )

        impl_path = self.working_dir / target_file

        # Ensure parent directories exist
        impl_path.parent.mkdir(parents=True, exist_ok=True)

        impl_path.write_text(impl_code)
        logger.info(f"Wrote implementation to: {impl_path}")

        # Run the test - it should PASS


        verification_spec = self._get_verification_spec()


        if verification_spec:


            test_result = self.run_verification_command(


                red_result.test_path,


                verification_spec,


                timeout_seconds=timeout_seconds or 300


            )


        else:


            runner = self.pytest_runner or get_runner(red_result.test_path, self.working_dir)


            test_result = runner.run_tests(red_result.test_path, timeout_seconds=timeout_seconds)

        test_passed = test_result.status == TestStatus.PASSED
        test_output = test_result.stdout + test_result.stderr

        if not test_passed:
            # Prefer parsed error_message (e.g., extracted failure assertions) over raw output
            error_info = test_result.error_message or test_output[:500]
            raise NeedsRetryError(
                f"Test still fails in GREEN phase ({test_result.status}). Errors:\n{error_info}"
            )

        # Wiring check enforcement: Tests passed, but is the implementation wired correctly?
        # Per TDD worker prompt: wiring_check.success MUST be true for GREEN phase completion
        tdd_metadata = self._parse_tdd_metadata(dispatch_result.response)
        if tdd_metadata:
            wiring_check = tdd_metadata.get('wiring_check', {})
            if isinstance(wiring_check, dict) and wiring_check.get('success') is False:
                error_msg = wiring_check.get('error') or 'Wiring check failed'
                logger.warning(f"GREEN phase: wiring_check.success=false: {error_msg}")
                raise NeedsRetryError(
                    f"GREEN phase: Tests passed but WIRING CHECK FAILED.\n"
                    f"Error: {error_msg}\n"
                    f"The implementation is not properly integrated.\n"
                    f"Ensure all imports resolve and no mocks are hiding wiring problems."
                )

        return GreenResult(
            impl_path=str(impl_path),
            test_output=test_output,
            test_passed=True,
        )

    def execute_refactor(
        self,
        green_result: GreenResult,
        test_path: str,
        timeout_seconds: Optional[int] = None,
    ) -> RefactorResult:
        """Execute the REFACTOR phase: optional cleanup.

        Args:
            green_result: Result from GREEN phase.
            test_path: Path to the test file.
            timeout_seconds: Optional timeout override.

        Returns:
            RefactorResult with refactored code and test status.
        """
        logger.info(f"Executing REFACTOR phase for: {green_result.impl_path}")

        # Read current implementation
        impl_path = Path(green_result.impl_path)
        ok, msg = check_file_size(impl_path)
        if not ok:
            raise FileTooLargeError(msg)
        if msg:
            logger.warning(msg)
        impl_content = impl_path.read_text()

        ok, msg = check_file_size(test_path)
        if not ok:
            raise FileTooLargeError(msg)
        if msg:
            logger.warning(msg)
        test_content = Path(test_path).read_text()

        # Dispatch for refactoring
        # Get enriched context per ADR-000 (use impl_path for refactor phase)
        enriched_context = self._get_enriched_context(str(impl_path), "Refactor implementation")

        # ADR-010: Get strategy hints for prompt injection
        strategy_name, strategy_hints = self._get_strategy_hints(str(impl_path), "Refactor implementation")

        prompt_vars = {
            "task_description": "Refactor this implementation while keeping tests passing.",
            "target_file": impl_path.name,
            "phase": "refactor",
            "strategy": strategy_name,
            "strategy_hints": strategy_hints,
            "constraints": self._get_constraints(),
            "pattern_examples": "",  # No pattern examples needed for refactor
            "code": impl_content,
            "test_results": "Tests passed. Ready for refactor.\n\n" + test_content,
            "previous_error": "",  # No previous error in REFACTOR phase
            "enriched_context": enriched_context,
        }

        # Pass task_id for metrics tracking
        task_id = getattr(self._task, 'id', None) if self._task else None
        dispatch_result = self.dispatcher.send_request("tdd_worker", prompt_vars, task_id=task_id)

        if not dispatch_result.success:
            # Refactor is optional - skip on failure
            logger.warning(f"Refactor dispatch failed: {dispatch_result.error}")
            return RefactorResult(
                impl_path=green_result.impl_path,
                test_output="Refactor skipped due to dispatch failure",
                test_passed=True,
                reverted=False,
            )

        # Save original for potential revert
        original_code = impl_content
        refactored_code = self._extract_code(dispatch_result.response, impl_path.suffix)

        # Skip refactor if no code extracted
        if not refactored_code:
            logger.warning("REFACTOR phase: No code blocks found in response, skipping refactor")
            return RefactorResult(
                impl_path=green_result.impl_path,
                test_output="Refactor skipped due to empty code extraction",
                test_passed=True,
                reverted=False,
            )

        # Write refactored code
        impl_path.write_text(refactored_code)

        # Run tests to verify


        verification_spec = self._get_verification_spec()


        if verification_spec:


            test_result = self.run_verification_command(


                test_path,


                verification_spec,


                timeout_seconds=timeout_seconds or 300


            )


        else:


            runner = self.pytest_runner or get_runner(test_path, self.working_dir)


            test_result = runner.run_tests(test_path, timeout_seconds=timeout_seconds)

        test_passed = test_result.status == TestStatus.PASSED
        test_output = test_result.stdout + test_result.stderr

        if not test_passed:
            # Revert on test failure
            logger.warning(f"Refactor broke tests ({test_result.status}) - reverting")
            impl_path.write_text(original_code)
            return RefactorResult(
                impl_path=str(impl_path),
                test_output=test_output,
                test_passed=False,
                reverted=True,
            )

        return RefactorResult(
            impl_path=str(impl_path),
            test_output=test_output,
            test_passed=True,
            reverted=False,
        )

    def run_verification_command(
        self,
        test_path: str,
        verification_spec: "VerificationSpec",
        timeout_seconds: int = 300,
    ) -> "TestResult":
        """Run verification via shell command per ADR-019.

        Executes verification_spec.command with test_path as argument,
        maps exit code to TestStatus, and returns TestResult.

        Args:
            test_path: Path to test file or directory to verify.
            verification_spec: Verification specification with command and exit codes.
            timeout_seconds: Command timeout in seconds (default 300).

        Returns:
            TestResult with status based on exit code, stdout, and stderr.

        Raises:
            subprocess.TimeoutExpired: If command exceeds timeout.
        """
        from orchestrator.runners.base import TestResult, TestStatus
        from orchestrator.models.context import VerificationSpec

        # Check if chain verification is specified
        if verification_spec and hasattr(verification_spec, 'chain') and verification_spec.chain:
            from orchestrator.verification.chained import ChainedVerifier
            verifier = ChainedVerifier(verification_spec.chain, cwd=str(self.working_dir))
            chain_result = verifier.run()
            return TestResult(
                status=TestStatus.PASSED if chain_result.success else TestStatus.FAILED,
                passed=len([r for r in chain_result.results if r.success]),
                failed=1 if not chain_result.success else 0,
                stdout=chain_result.results[-1].stdout if chain_result.results else '',
                stderr=chain_result.results[-1].stderr if chain_result.results else '',
                exit_code=chain_result.results[-1].exit_code if chain_result.results else -1,
            )

        # Build command from verification_spec.command + test_path
        # verification_spec.command is the full command (e.g., "pytest", "npm test")
        command_parts = verification_spec.command.split()
        command_parts.append(test_path)

        logger.info(
            f"Running verification command: {' '.join(command_parts)} "
            f"(timeout={timeout_seconds}s, expected_exit={verification_spec.success_exit_code})"
        )

        try:
            result = subprocess.run(
                command_parts,
                cwd=str(self.working_dir),
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
            )

            stdout = result.stdout
            stderr = result.stderr
            exit_code = result.returncode

            # Map exit code to TestStatus
            if exit_code == verification_spec.success_exit_code:
                status = TestStatus.PASSED
            else:
                status = TestStatus.FAILED

            logger.info(
                f"Verification command completed: exit_code={exit_code}, status={status}"
            )

            return TestResult(
                status=status,
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
            )

        except subprocess.TimeoutExpired as e:
            logger.warning(f"Verification command timed out after {timeout_seconds}s")
            return TestResult(
                status=TestStatus.TIMEOUT,
                stdout=e.stdout.decode() if e.stdout else "",
                stderr=e.stderr.decode() if e.stderr else "",
                exit_code=-1,
                error_message=f"Command timed out after {timeout_seconds}s",
            )

        except Exception as e:
            logger.error(f"Verification command failed: {e}")
            return TestResult(
                status=TestStatus.ERROR,
                stdout="",
                stderr=str(e),
                exit_code=-1,
                error_message=f"Command execution error: {e}",
            )

    def execute_green_with_retry(
        self,
        red_result: RedResult,
        target_file: str,
        retry_policy: "RetryPolicy",
        task_id: Optional[str] = None,
        search_enabled: bool = True,
        timeout_seconds: Optional[int] = None,
        previous_error: Optional[str] = None,
        pattern_refs: Optional[list[str]] = None,
    ) -> GreenResult:
        """Execute GREEN phase with Escalation Ladder (Retry -> Search -> Ask -> Exhausted).

        Args:
            red_result: Result from RED phase.
            target_file: Target implementation file.
            retry_policy: RetryPolicy instance for managing retries.
            task_id: Optional task ID for escalation context.
            search_enabled: Whether to enable search escalation step.
            timeout_seconds: Optional timeout override.
            previous_error: ADR-015: Optional error from previous attempt (e.g., QA rejection)
                to provide initial context for the first implementation attempt.
            pattern_refs: Symbol anchors to resolve as code pattern examples.

        Returns:
            GreenResult on successful implementation.
        """
        # Initialize escalation ladder
        ladder = EscalationLadder(
            max_retries=retry_policy.max_attempts,
            search_enabled=search_enabled,
        )

        # ADR-015: Start with provided error context (e.g., from QA rejection)
        current_error: Optional[str] = previous_error
        error_history: list[str] = []
        if previous_error:
            error_history.append(f"Initial context: {previous_error}")
        retry_count = 0

        while ladder.current_step != StepType.EXHAUSTED:
            strategy = ladder.get_strategy()

            if strategy == StepType.RETRY:
                try:
                    result = self.execute_green(
                        red_result,
                        target_file,
                        previous_error=current_error,
                        timeout_seconds=timeout_seconds,
                        pattern_refs=pattern_refs,
                    )
                    result.retry_count = retry_count
                    return result

                except NeedsRetryError as e:
                    current_error = str(e)
                    error_history.append(current_error)
                    retry_count += 1
                    ladder.fail()

                    # QUIET MODE: Log intermediate retries to Python logger only.
                    # INBOX is reserved for final blocked state (see execution.py).
                    # This keeps INBOX clean for HD-actionable items.
                    logger.warning(
                        f"GREEN phase retry {retry_count}/{retry_policy.max_attempts} - {current_error[:100]}"
                    )

                    # Backoff before next attempt
                    delay = retry_policy.get_backoff_delay()
                    if delay > 0 and ladder.current_step == StepType.RETRY:
                        logger.info(f"Backing off for {delay:.1f}s before retry")
                        time.sleep(delay)

            elif strategy == StepType.SEARCH:
                logger.info(f"Escalation: SEARCH - looking for similar patterns...")
                try:
                    search_context = f"SEARCH CONTEXT: {current_error or 'No prior error'}. Look for similar implementations in the codebase."
                    result = self.execute_green(
                        red_result,
                        target_file,
                        previous_error=search_context,
                        timeout_seconds=timeout_seconds,
                        pattern_refs=pattern_refs,
                    )
                    result.retry_count = retry_count
                    return result
                except NeedsRetryError as e:
                    current_error = str(e)
                    error_history.append("SEARCH failed: " + current_error)
                    ladder.fail()
                    logger.info("Search escalation failed, moving to ASK")

            elif strategy == StepType.ASK:
                logger.warning(f"Escalation: ASK - task requires user intervention")
                raise EscalateToUserError(
                    task_id=task_id or "unknown",
                    error_history=error_history,
                )

        # Exhausted all strategies
        raise MaxRetriesExceeded(
            retry_count=retry_count,
            error_history=error_history,
        )


class TDDFullCycleRunner:
    """Runs a complete TDD cycle within a worktree."""

    def __init__(
        self,
        worktree_manager: "WorktreeManager",
        dispatcher: "ModelDispatcher",
        pytest_runner: Optional["TestRunner"] = None,
        retry_policy: Optional["RetryPolicy"] = None,
        queue_path: Optional[str] = None,
        northstar_path: Optional[str] = None,
    ) -> None:
        """Initialize TDDFullCycleRunner."""
        self.worktree_manager = worktree_manager
        self.dispatcher = dispatcher
        self.pytest_runner = pytest_runner
        self.retry_policy = retry_policy
        self.queue_path = queue_path
        self.northstar_path = northstar_path

        self._cycle: Optional[TDDCycle] = None
        self._executor: Optional[TDDCycleExecutor] = None
        self._task_id: Optional[str] = None
        self._task: Optional[Any] = None  # TaskModel for context access
        self._task_description: Optional[str] = None
        self._target_file: Optional[str] = None
        self._test_filename: Optional[str] = None
        self._worktree_path: Optional[str] = None
        self._red_result: Optional[RedResult] = None
        self._green_result: Optional[GreenResult] = None
        self._timeout: Optional[int] = None

    def start_cycle(
        self,
        task_id: str,
        task_description: str,
        target_file: str,
        attempt: int = 1,
        worktree_path: Optional[str] = None,
        timeout: Optional[int] = None,
        test_filename: Optional[str] = None,
        task: Optional[Any] = None,
    ) -> None:
        """Start a new TDD cycle.

        Args:
            task_id: Unique task identifier.
            task_description: Description of what to implement.
            target_file: Target implementation file path.
            attempt: Retry attempt number (for worktree naming).
            worktree_path: Optional existing worktree to use.
            timeout: Optional timeout in seconds.
            test_filename: Optional override for test filename.
            task: Optional TaskModel for accessing context (constraints, etc.).
        """
        self._task_id = task_id
        self._task = task
        self._target_file = target_file
        self._test_filename = test_filename
        self._task_description = task_description
        self._timeout = timeout

        # Use existing worktree or create new one
        if worktree_path:
            self._worktree_path = worktree_path
            logger.info("Using existing worktree at %s", worktree_path)
        else:
            self._worktree_path = self.worktree_manager.create(
                task_id=task_id,
                attempt=attempt,
            )

        # Initialize executor with worktree as working dir
        self._executor = TDDCycleExecutor(
            dispatcher=self.dispatcher,
            working_dir=self._worktree_path,
            pytest_runner=self.pytest_runner,
            task=task,  # Pass task for context access (constraints, etc.)
        )

        # Initialize state machine
        self._cycle = TDDCycle()
        self._cycle.start_red()

        logger.info("Started TDD cycle for task '%s' in %s", task_id, self._worktree_path)

    def run_red_phase(self) -> RedResult:
        """Run the RED phase: generate and validate failing test."""
        if not self._executor or not self._cycle:
            raise RuntimeError("Must call start_cycle() first")
        if self._task_description is None:
            raise RuntimeError("Must call start_cycle() first")

        result = self._executor.execute_red_with_retry(
            task_description=self._task_description,
            target_file=self._target_file,
            test_filename=self._test_filename,
            timeout_seconds=self._timeout,
            max_retries=3,
        )

        self._red_result = result
        self._cycle.complete_red(test_failed=result.test_failed)

        logger.info("RED phase complete: %s", result.test_path)
        return result

    def run_green_phase(self, previous_error: Optional[str] = None) -> GreenResult:
        """Run the GREEN phase: generate implementation with retry.

        Args:
            previous_error: ADR-015: Optional error from previous attempt (e.g., QA rejection)
                to provide context for the implementation. This enables the self-healing
                pipeline to pass QA feedback to TDD retries.

        Returns:
            GreenResult with implementation details.
        """
        if not self._executor or not self._cycle or not self._red_result:
            raise RuntimeError("Must call run_red_phase() first")

        # Use provided policy or create default
        policy = self.retry_policy
        if policy is None:
            from orchestrator.retry_policy import RetryPolicy
            policy = RetryPolicy(max_attempts=5)

        try:
            result = self._executor.execute_green_with_retry(
                red_result=self._red_result,
                target_file=self._target_file,
                retry_policy=policy,
                task_id=self._task_id,
                timeout_seconds=self._timeout,
                previous_error=previous_error,  # ADR-015: Pass QA feedback to TDD
            )

            self._green_result = result
            
            # Propagate retries to state machine
            for _ in range(result.retry_count):
                self._cycle.increment_retry()
                
            self._cycle.complete_green(test_passed=result.test_passed)
        except MaxRetriesExceeded as e:
            # Even on failure, record the retries made
            if self._cycle:
                for _ in range(e.retry_count):
                    self._cycle.increment_retry()
            raise

        logger.info("GREEN phase complete: %s", result.impl_path)
        return result

    def finish_cycle(
        self,
        skip_refactor: bool = False,
        skip_merge: bool = False,
        target_branch: str = "main",
    ) -> CycleResult:
        """Finish the cycle: optional refactor, optional merge."""
        if not self._executor or not self._cycle or not self._green_result:
            raise RuntimeError("Must call run_green_phase() first")

        refactor_result = None
        if not skip_refactor:
            refactor_result = self._executor.execute_refactor(
                green_result=self._green_result,
                test_path=self._red_result.test_path,
                timeout_seconds=self._timeout,
            )
            self._cycle.complete_refactor(test_passed=refactor_result.test_passed)
        else:
            self._cycle.skip_refactor()

        # Store results
        self._cycle.set_red_result(self._red_result)
        self._cycle.set_green_result(self._green_result)
        if refactor_result:
            self._cycle.set_refactor_result(refactor_result)

        # Optionally merge to main (skip if pipeline handles merge separately)
        if not skip_merge:
            merge_kwargs = {
                "task_id": self._task_id,
                "target_branch": target_branch,
            }
            if self.queue_path and self.northstar_path:
                merge_kwargs["dna_check"] = True
                merge_kwargs["queue_path"] = self.queue_path
                merge_kwargs["northstar_path"] = self.northstar_path

            merge_result = self.worktree_manager.merge(**merge_kwargs)

            if not merge_result.success:
                logger.warning("Merge failed: %s", merge_result.message)

        logger.info("TDD cycle complete for task '%s'", self._task_id)
        return self._cycle.get_result()

    def abort_cycle(self) -> None:
        """Abort the cycle and cleanup worktree."""
        if self._task_id and self.worktree_manager:
            self.worktree_manager.cleanup(task_id=self._task_id)
            logger.info("Aborted TDD cycle for task '%s'", self._task_id)

        self._cycle = None
        self._executor = None
        self._red_result = None
        self._green_result = None
