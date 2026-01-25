"""Execution module for H-Conductor main loop.

This module provides the core execution components:
- ExecutionContext: Context passed through pipeline stages
- ExecutionResult: Result from task execution
- Stage functions: Individual pipeline stages
- TaskPipeline: Orchestrates stages for a single task
- execution_loop: Main loop that processes queue

PHASE-009: Main Loop Integration
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, TYPE_CHECKING

from orchestrator.models import TaskModel, TaskStatus, ExecutionRecord
from orchestrator.models.verification import ClaimResult
from orchestrator.task_selector import TaskSelector
from orchestrator.queue_manager import QueueManager
from orchestrator.hd import check_for_changes, on_task_complete, on_phase_complete, InboxWriter
from orchestrator.memory_agent import MemoryAgent
from orchestrator.wiki_agent import sync_after_merge, WikiSyncResult
from orchestrator.preflight import check_ripgrep
from orchestrator.disk_check import check_disk_space
from orchestrator.observability import MetricsCollector, Watchdog
from orchestrator.observability.events import (
    emit_execution_start,
    emit_execution_end,
    emit_stage_start,
    emit_stage_end,
    emit_tdd_retry,
    emit_error,
)
from orchestrator.verification import verify_task_artifacts, VerificationResult, run_verification_command, VerifyStage, stage_verify, VerificationRejection
from orchestrator.verification.verifier import route_verification, VALID_VERIFICATION_TYPES, to_claim_result
from orchestrator.planning.context_resolver import ContextResolver
# ADR-010: Brownfield Context Generator for risk-aware execution
from orchestrator.brownfield import BrownfieldContextGenerator

if TYPE_CHECKING:
    from orchestrator.dispatcher import ModelDispatcher
    from orchestrator.worktree import WorktreeManager, MergeResult
    from orchestrator.tdd_cycle import TDDFullCycleRunner, CycleResult
    from orchestrator.qa_agent import QAAgent, ReviewResult
    from orchestrator.memory_agent import MemoryAgent, MemoryUpdateResult
    from orchestrator.dna_check import MergeGateResult

logger = logging.getLogger(__name__)


class StageError(Exception):
    """Error during a pipeline stage execution."""

    pass


class ConfigurationError(Exception):
    """Raised when required pipeline configuration is missing without explicit skip flags."""

    pass


@dataclass
class ExecutionContext:
    """Context passed through the execution pipeline.

    Contains all data needed for pipeline stages to execute.

    Attributes:
        task: The task being executed.
        worktree_path: Path to the worktree (set after creation).
        branch_name: Git branch name for the task.
        dispatcher: ModelDispatcher for AI generation.
        config: Configuration dictionary.
        queue_path: Optional path to queue.json for DNA check.
        northstar_path: Optional path to NORTHSTAR.md for DNA check.
        worktree_manager: WorktreeManager instance.
        tdd_runner: TDDFullCycleRunner instance.
        qa_agent: QAAgent instance.
        memory_agent: MemoryAgent instance.
        metrics: MetricsCollector for observability (optional).
        watchdog: Watchdog for stuck task detection (optional).
    """

    task: TaskModel
    worktree_path: Optional[Path]
    branch_name: str
    dispatcher: "ModelDispatcher"
    config: dict[str, Any]
    queue_path: Optional[str] = None
    northstar_path: Optional[str] = None
    worktree_manager: Optional["WorktreeManager"] = None
    tdd_runner: Optional["TDDFullCycleRunner"] = None
    qa_agent: Optional["QAAgent"] = None
    memory_agent: Optional["MemoryAgent"] = None
    metrics: Optional["MetricsCollector"] = None
    watchdog: Optional["Watchdog"] = None
    # BMad Feature 2: Execution audit trail
    execution_record: Optional[ExecutionRecord] = None
    # Explicit skip flags for QA and DNA stages (fail-closed behavior)
    skip_qa: bool = False
    skip_dna: bool = False
    # ADR-019: Verification stage skip flag
    skip_verify: bool = False
    # ADR-006: Hotfix mode - lightweight bypass for trivial changes
    # When True: skips QA and DNA stages, enables faster emergency fixes
    hotfix_mode: bool = False
    # ADR-006: Hint injection - error context from previous attempts
    # Stores error messages to pass as hints to subsequent attempts
    hint_context: Optional[str] = None


@dataclass
class ExecutionResult:
    """Result of executing a task through the pipeline.

    Attributes:
        success: Whether the task completed successfully.
        task_id: ID of the executed task.
        stage_reached: Last stage that completed ('worktree', 'tdd', 'qa', 'dna', 'merge', 'memory', 'cleanup').
        error: Error message if failed.
        tdd_result: Result from TDD cycle (if reached).
        qa_result: Result from QA review (if reached).
        merge_result: Result from merge (if reached).
    """

    success: bool
    task_id: str
    stage_reached: str
    error: Optional[str] = None
    tdd_result: Optional["CycleResult"] = None
    qa_result: Optional["ReviewResult"] = None
    merge_result: Optional["MergeResult"] = None
    # BMad Feature 2: Execution audit trail
    execution_record: Optional[ExecutionRecord] = None



def stage_preflight_checks(
    ctx: ExecutionContext,
) -> tuple[bool, Optional[str]]:
    """Pipeline stage: Run preflight safety checks (ADR-021).

    Performs ripgrep availability check and disk space safety check.
    Should run FIRST before any disk-intensive operations.

    Args:
        ctx: Execution context.

    Returns:
        Tuple of (success, error_message).
    """
    try:
        # 1. Check ripgrep (ADR-021 prerequisite)
        if not check_ripgrep():
            error_msg = "ripgrep (rg) not found. Install for search performance."
            logger.error(error_msg)
            return False, error_msg
        # 2. Check disk space (Resource Safety rule)
        project_root = ctx.config.get("project_root", ".")
        try:
            check_disk_space(project_root)
        except Exception as e:
            error_msg = f"Disk safety check failed: {e}"
            logger.error(error_msg)
            return False, error_msg

        logger.info("Preflight checks passed")
        return True, None

    except Exception as e:
        logger.error(f"Preflight error: {e}")
        return False, f"Preflight error: {e}"
def stage_create_worktree(
    ctx: ExecutionContext,
    attempt: int = 1,
) -> tuple[Optional[ExecutionContext], Optional[str]]:
    """Pipeline stage: Create worktree for task isolation.

    Args:
        ctx: Execution context with worktree_manager.
        attempt: Attempt number for retry scenarios (default=1).

    Returns:
        Tuple of (updated_context, error).
        On success: (new_ctx with worktree_path, None)
        On failure: (None, error_message)
    """
    if ctx.worktree_manager is None:
        return None, "WorktreeManager not configured"

    try:
        # Cleanup any existing worktree/branch from previous attempts
        ctx.worktree_manager.cleanup(ctx.task.id, delete_branch=True)

        worktree_path = ctx.worktree_manager.create(task_id=ctx.task.id, attempt=attempt)

        # Create updated context with worktree path
        new_ctx = ExecutionContext(
            task=ctx.task,
            worktree_path=Path(worktree_path),
            branch_name=f"feature/{ctx.task.id}_attempt_{attempt}",
            dispatcher=ctx.dispatcher,
            config=ctx.config,
            queue_path=ctx.queue_path,
            northstar_path=ctx.northstar_path,
            worktree_manager=ctx.worktree_manager,
            tdd_runner=ctx.tdd_runner,
            qa_agent=ctx.qa_agent,
            memory_agent=ctx.memory_agent,
            metrics=ctx.metrics,
            watchdog=ctx.watchdog,
            skip_qa=ctx.skip_qa,
            skip_dna=ctx.skip_dna,
            skip_verify=ctx.skip_verify,
            hotfix_mode=ctx.hotfix_mode,
            hint_context=ctx.hint_context,
        )

        logger.info(f"Created worktree at {worktree_path} (attempt {attempt})")
        return new_ctx, None

    except Exception as e:
        logger.error(f"Failed to create worktree: {e}")
        return None, f"Disk/Worktree error: {e}"


def stage_run_seed_command(
    ctx: ExecutionContext,
) -> tuple[Optional[ExecutionContext], Optional[str]]:
    """Pipeline stage: Run seed_command in worktree before TDD.

    Supports Brownfield projects that need to sync dependencies,
    run build commands, or perform setup before TDD cycles.

    Args:
        ctx: Execution context with worktree_path and config.

    Returns:
        Tuple of (context, error).
        On success: (ctx, None) - context unchanged
        On failure: (ctx, error_message)
    """
    import subprocess

    seed_command = ctx.config.get("seed_command")
    if not seed_command:
        # No seed command configured - skip silently
        return ctx, None

    if not ctx.worktree_path:
        return ctx, "seed_command requires worktree_path"

    try:
        logger.info(f"Running seed_command in worktree: {seed_command}")
        result = subprocess.run(
            seed_command,
            shell=True,
            cwd=ctx.worktree_path,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout
        )

        if result.returncode != 0:
            error_msg = f"seed_command failed (exit {result.returncode}): {result.stderr[:500]}"
            logger.error(error_msg)
            return ctx, error_msg

        logger.info(f"seed_command completed successfully")
        return ctx, None

    except subprocess.TimeoutExpired:
        return ctx, "seed_command timed out (5 minute limit)"
    except Exception as e:
        logger.error(f"seed_command error: {e}")
        return ctx, f"seed_command error: {e}"


def stage_generate_brownfield_context(
    ctx: ExecutionContext,
) -> tuple[Optional[ExecutionContext], Optional[str]]:
    """Pipeline stage 1.6: Generate brownfield context for existing codebases (ADR-010).

    Analyzes the project to generate risk-aware context including:
    - Existing patterns (frameworks, naming conventions, file structure)
    - Integration boundaries (modules, services, APIs)
    - Don't-touch zones (critical paths, core infrastructure)
    - Backward compatibility requirements

    The output is a token-efficient context document that provides TDD
    agents with codebase intelligence for safe modification.

    This stage is non-blocking - failures are logged but don't fail the pipeline.

    Args:
        ctx: Execution context with worktree_path and config.

    Returns:
        Tuple of (context, None). Never returns error.
    """
    # Check if brownfield context generation is enabled
    if not ctx.config.get("enable_brownfield_context", False):
        logger.debug("Brownfield context generation disabled (enable_brownfield_context=False)")
        return ctx, None

    project_root = ctx.worktree_path or Path(ctx.config.get("project_root", "."))

    try:
        logger.info(f"Generating brownfield context for {project_root} (ADR-010)")

        # Generate brownfield context
        generator = BrownfieldContextGenerator(
            project_root=project_root,
            max_files=ctx.config.get("brownfield_max_files", 500),
        )
        bf_context = generator.analyze()

        # Export as markdown
        context_md = generator.export_markdown()

        # Save to worktree (if available) or project root
        output_path = project_root / ".claude" / "BROWNFIELD_CONTEXT.md"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(context_md)

        logger.info(
            f"Brownfield context generated: {bf_context.file_count} files analyzed, "
            f"{len(bf_context.patterns)} patterns, {len(bf_context.critical_paths)} critical paths"
        )

        # Store context reference in hint_context for TDD agents (ADR-010)
        # This allows TDD agents to access brownfield intelligence
        if bf_context.critical_paths:
            critical_paths_hint = "\n".join(
                f"- {cp.type.value}: {', '.join(cp.files[:3])}"
                for cp in bf_context.critical_paths[:5]
            )
            existing_hint = ctx.hint_context or ""
            ctx = ExecutionContext(
                task=ctx.task,
                worktree_path=ctx.worktree_path,
                branch_name=ctx.branch_name,
                dispatcher=ctx.dispatcher,
                config=ctx.config,
                queue_path=ctx.queue_path,
                northstar_path=ctx.northstar_path,
                worktree_manager=ctx.worktree_manager,
                tdd_runner=ctx.tdd_runner,
                qa_agent=ctx.qa_agent,
                memory_agent=ctx.memory_agent,
                metrics=ctx.metrics,
                watchdog=ctx.watchdog,
                execution_record=ctx.execution_record,
                skip_qa=ctx.skip_qa,
                skip_dna=ctx.skip_dna,
            skip_verify=ctx.skip_verify,
                hotfix_mode=ctx.hotfix_mode,
                hint_context=f"{existing_hint}\n[Brownfield] Critical paths detected:\n{critical_paths_hint}".strip(),
            )

        return ctx, None

    except Exception as e:
        # Non-blocking - log warning and continue
        logger.warning(f"Brownfield context generation failed (non-fatal): {e}")
        return ctx, None


def stage_run_tdd(
    ctx: ExecutionContext,
) -> tuple[Optional["CycleResult"], Optional[str]]:
    """Pipeline stage: Run TDD cycle (Red -> Green -> Refactor).

    Args:
        ctx: Execution context with tdd_runner.

    Returns:
        Tuple of (CycleResult, error).
        On success: (result, None)
        On failure: (None, error_message)
    """
    if ctx.tdd_runner is None:
        return None, "TDDRunner not configured"

    try:
        # Get target file from task - fail-fast if no files specified
        if not ctx.task.files:
            raise ValueError(f"Task {ctx.task.id} has no files specified")
        target_file = ctx.task.files[0]

        # Extract test filename if specified (convention: files[1] is test file)
        test_filename = None
        if len(ctx.task.files) > 1:
            candidate = ctx.task.files[1]
            # Check if it looks like a test file
            if "test_" in candidate or "_test" in candidate or ".test." in candidate:
                test_filename = candidate
                logger.info(f"Using explicit test path from task.files: {test_filename}")

        # Run TDD cycle (pass existing worktree if created by pipeline)
        ctx.tdd_runner.start_cycle(
            task_id=ctx.task.id,
            task_description=ctx.task.description,
            target_file=target_file,
            worktree_path=ctx.worktree_path,
            timeout=ctx.task.timeout,
            test_filename=test_filename,
            task=ctx.task,  # Pass task for context access (constraints, etc.)
        )

        ctx.tdd_runner.run_red_phase()
        ctx.tdd_runner.run_green_phase()
        
        # Record retries in metrics
        if ctx.metrics and ctx.tdd_runner._cycle:
            for _ in range(ctx.tdd_runner._cycle.get_result().retry_count):
                ctx.metrics.record_retry(ctx.task.id, "tdd_green")

        # Skip merge here - pipeline handles merge after QA
        result = ctx.tdd_runner.finish_cycle(skip_refactor=False, skip_merge=True)

        logger.info(f"TDD cycle complete for {ctx.task.id}")
        return result, None

    except Exception as e:
        logger.error(f"TDD cycle failed: {e}")
        
        # Record retries even on failure
        if ctx.metrics and ctx.tdd_runner and ctx.tdd_runner._cycle:
            for _ in range(ctx.tdd_runner._cycle.get_result().retry_count):
                ctx.metrics.record_retry(ctx.task.id, "tdd_green")

        # Abort cycle on error
        if ctx.tdd_runner:
            try:
                ctx.tdd_runner.abort_cycle()
            except Exception as abort_err:
                logger.debug(f"Error during TDD cycle abort (non-fatal): {abort_err}")
        return None, f"TDD failed after max retries: {e}"


def stage_qa_review(
    ctx: ExecutionContext,
    tdd_result: "CycleResult",
) -> tuple[Optional["ReviewResult"], Optional[str]]:
    """Pipeline stage: Run QA review on completed code.

    Performs multiple verification checks:
    1. Integration verification - ensures code is wired into execution path
    2. Regression testing - ensures existing tests still pass
    3. Code review - LLM-based quality review

    Args:
        ctx: Execution context with qa_agent.
        tdd_result: Result from TDD cycle.

    Returns:
        Tuple of (ReviewResult, error).
        On success: (result, None)
        On rejection: (result, error_message)
    """
    from orchestrator.qa_agent import ReviewResult, ReviewIssue, ReviewCategory

    # ADR-006: Hotfix mode skips QA for faster emergency fixes
    if ctx.hotfix_mode:
        logger.info("QA stage skipped: hotfix_mode enabled (ADR-006)")
        return None, None
    if ctx.skip_qa:
        logger.info("QA stage explicitly skipped via skip_qa flag")
        return None, None
    if ctx.qa_agent is None:
        raise ConfigurationError(
            "QA agent required for pipeline execution. "
            "Provide qa_agent parameter or set skip_qa=True to explicitly bypass."
        )

    try:
        # Collect issues from pre-checks
        pre_check_issues: list[ReviewIssue] = []

        # Get changed files for integration check
        changed_files = ctx.task.files if ctx.task.files else []
        if ctx.task.target_file and ctx.task.target_file not in changed_files:
            changed_files = [ctx.task.target_file] + list(changed_files)

        # PRE-CHECK 1: Integration verification (blocks orphan code)
        project_root = ctx.config.get("project_root")
        if project_root and changed_files:
            integration_result = _run_integration_verification(project_root, changed_files)
            if integration_result and not integration_result.success:
                orphan_desc = ", ".join(
                    f"{o['symbol']} in {o['file']}" for o in integration_result.orphans
                )
                pre_check_issues.append(
                    ReviewIssue(
                        severity="critical",
                        category=ReviewCategory.INTEGRATION,
                        description=f"Orphan code not wired into execution path: {orphan_desc}",
                        location=None,
                    )
                )
                logger.warning(f"Integration check failed: {len(integration_result.orphans)} orphans")

        # PRE-CHECK 2: Regression testing (blocks if existing tests fail)
        if project_root:
            regression_result = _run_regression_tests(project_root)
            if regression_result and not regression_result.success:
                failure_desc = ", ".join(regression_result.new_failures[:3])
                if len(regression_result.new_failures) > 3:
                    failure_desc += f" (+{len(regression_result.new_failures) - 3} more)"
                pre_check_issues.append(
                    ReviewIssue(
                        severity="critical",
                        category=ReviewCategory.REGRESSION,
                        description=f"Existing tests now failing: {failure_desc}",
                        location=None,
                    )
                )
                logger.warning(f"Regression check failed: {len(regression_result.new_failures)} failures")

        # If pre-checks found critical issues, return REJECTED immediately
        if pre_check_issues:
            summary = _format_precheck_summary(pre_check_issues)
            return ReviewResult(
                decision="REJECTED",
                summary=summary,
                issues=pre_check_issues,
                recommendations=["Fix integration issues before merge", "Ensure all tests pass"],
                passed_checks=[],
            ), f"QA REJECTED (pre-checks): {summary}"

        # MAIN REVIEW: LLM-based code review
        impl_path = tdd_result.green_result.impl_path if tdd_result.green_result else None
        if impl_path:
            code = Path(impl_path).read_text()
        else:
            code = ""

        test_results = ""
        if tdd_result.green_result:
            test_results = tdd_result.green_result.test_output

        result = ctx.qa_agent.review(
            task={"description": ctx.task.description},
            code=code,
            test_results=test_results,
        )

        if result.decision == "REJECTED":
            return result, f"QA REJECTED: {result.summary}"

        logger.info(f"QA review complete: {result.decision}")
        return result, None

    except Exception as e:
        logger.error(f"QA review failed: {e}")
        return None, f"QA review error: {e}"


def _run_integration_verification(
    project_root: str,
    changed_files: list[str],
) -> Optional["IntegrationResult"]:
    """Run integration verification on changed files.

    Args:
        project_root: Project root path.
        changed_files: List of changed file paths.

    Returns:
        IntegrationResult or None if check fails.
    """
    try:
        from orchestrator.verification.integration import IntegrationVerifier, IntegrationResult

        root = Path(project_root)
        file_paths = [
            Path(f) if Path(f).is_absolute() else root / f
            for f in changed_files
        ]

        # Filter to Python files only
        py_files = [f for f in file_paths if f.suffix == ".py" and f.exists()]
        if not py_files:
            return IntegrationResult(success=True, connected=[], orphans=[])

        verifier = IntegrationVerifier(root)
        return verifier.verify_integration(py_files)

    except Exception as e:
        logger.warning(f"Integration verification failed: {e}")
        return None


def _run_regression_tests(project_root: str) -> Optional["RegressionResult"]:
    """Run regression tests to detect new failures.

    Args:
        project_root: Project root path.

    Returns:
        RegressionResult or None if check fails.
    """
    try:
        from orchestrator.verification.regression import RegressionVerifier, RegressionResult

        root = Path(project_root)
        verifier = RegressionVerifier(root)
        return verifier.run_full_suite()

    except Exception as e:
        logger.warning(f"Regression testing failed: {e}")
        return None


def _format_precheck_summary(issues: list["ReviewIssue"]) -> str:
    """Format pre-check issues into a summary string.

    Args:
        issues: List of pre-check issues.

    Returns:
        Formatted summary string.
    """
    from orchestrator.qa_agent import ReviewCategory

    integration_issues = [i for i in issues if i.category == ReviewCategory.INTEGRATION]
    regression_issues = [i for i in issues if i.category == ReviewCategory.REGRESSION]

    parts = []
    if integration_issues:
        parts.append(f"Code not wired into execution path ({len(integration_issues)} orphans)")
    if regression_issues:
        parts.append(f"Existing tests now failing ({len(regression_issues)} regressions)")

    return "; ".join(parts) if parts else "Pre-check failures detected"


def stage_dna_check(
    ctx: ExecutionContext,
) -> tuple[Optional["MergeGateResult"], Optional[str]]:
    """Pipeline stage: Validate DNA traceability and code integration.

    Performs two checks:
    1. Lineage check: Task traces to NorthStar goal
    2. Integration check: Code is reachable from entry points (blocks orphans)

    Args:
        ctx: Execution context with queue_path and northstar_path.

    Returns:
        Tuple of (MergeGateResult, error).
        On success: (result, None)
        On drift/orphan: (result, error_message)
    """
    if ctx.skip_dna:
        logger.info("DNA stage explicitly skipped via skip_dna flag")
        return None, None
    if not ctx.queue_path or not ctx.northstar_path:
        raise ConfigurationError(
            "queue_path and northstar_path required for DNA traceability check. "
            "Provide both paths or set skip_dna=True to explicitly bypass."
        )

    try:
        from orchestrator.dna_check import check_task_before_merge

        # Get project root from config for integration check
        project_root = ctx.config.get("project_root")

        result = check_task_before_merge(
            ctx.task.id,
            ctx.queue_path,
            ctx.northstar_path,
            project_root=project_root,  # Enable integration verification
        )

        if not result.approved:
            # Differentiate error messages
            if not result.lineage_valid:
                return result, f"DNA drift detected: {result.reason}"
            elif not result.integration_valid:
                return result, f"DNA integration failed: {result.reason}"
            else:
                return result, f"DNA check failed: {result.reason}"

        logger.info(f"DNA check passed: {result.reason}")
        return result, None

    except Exception as e:
        logger.error(f"DNA check failed: {e}")
        return None, f"DNA check error: {e}"


def stage_merge(
    ctx: ExecutionContext,
) -> tuple[Optional["MergeResult"], Optional[str]]:
    """Pipeline stage: Merge worktree changes to main.

    Args:
        ctx: Execution context with worktree_manager.

    Returns:
        Tuple of (MergeResult, error).
        On success: (result, None)
        On conflict: (result, error_message)
    """
    if ctx.worktree_manager is None:
        return None, "WorktreeManager not configured"

    try:
        result = ctx.worktree_manager.merge(task_id=ctx.task.id)

        if not result.success:
            return result, f"Merge failed/conflict: {result.message}"

        logger.info(f"Merge complete: {result.message}")
        return result, None

    except Exception as e:
        logger.error(f"Merge failed: {e}")
        return None, f"Merge error: {e}"


def stage_update_memory(
    ctx: ExecutionContext,
) -> tuple[Optional["MemoryUpdateResult"], Optional[str]]:
    """Pipeline stage: Update context.yaml with task completion.

    This stage is non-blocking - failures are logged but don't fail the pipeline.
    Also regenerates SKELETON.yaml if code changed (ADR-012).

    Args:
        ctx: Execution context with memory_agent.

    Returns:
        Tuple of (MemoryUpdateResult, None).
        Never returns error (graceful degradation).
    """
    if ctx.memory_agent is None:
        logger.warning("Memory agent not configured, skipping update")
        return None, None

    try:
        context_path = ctx.config.get("context_path", ".claude/context.yaml")

        result = ctx.memory_agent.update_context(
            completed_tasks=[
                {"id": ctx.task.id, "description": ctx.task.description}
            ],
            context_path=context_path,
        )

        if result.success:
            logger.info(f"Memory updated: {len(result.actions_added)} actions added")
        else:
            logger.warning(f"Memory update failed: {result.error}")

        # Regenerate skeleton after successful merge (ADR-012)
        _regenerate_skeleton(ctx)

        return result, None

    except Exception as e:
        logger.warning(f"Memory update error (non-fatal): {e}")
        return None, None


def _regenerate_skeleton(ctx: ExecutionContext) -> None:
    """Regenerate SKELETON.yaml after successful merge (ADR-012).

    Non-blocking - failures are logged but don't fail the pipeline.
    Also updates context.yaml codebase stats.
    """
    try:
        from orchestrator.skeleton import SkeletonGenerator
        from pathlib import Path
        from datetime import date

        root_path = Path(ctx.config.get("project_root", "."))
        skeleton_path = root_path / ".claude" / "PM" / "SSoT" / "SKELETON.yaml"

        # Only regenerate if skeleton already exists (project uses skeleton)
        if not skeleton_path.exists():
            return

        gen = SkeletonGenerator(root_path)
        gen.scan()
        yaml_content = gen.to_yaml()

        skeleton_path.write_text(yaml_content)
        logger.info(
            f"Skeleton regenerated: {gen.file_count} files, "
            f"{gen.class_count} classes, {gen.function_count} functions"
        )

        # Update context.yaml codebase stats
        _update_context_codebase_stats(ctx, gen)

    except Exception as e:
        logger.warning(f"Skeleton regeneration failed (non-fatal): {e}")


def _update_context_codebase_stats(ctx: ExecutionContext, gen) -> None:
    """Update context.yaml with latest skeleton stats.

    Non-blocking - failures are logged but don't fail the pipeline.
    """
    try:
        from pathlib import Path
        from datetime import date
        import yaml

        context_path = Path(ctx.config.get("context_path", ".claude/context.yaml"))
        if not context_path.exists():
            return

        context = yaml.safe_load(context_path.read_text()) or {}

        # Update codebase section
        if "codebase" not in context:
            context["codebase"] = {}

        context["codebase"]["stats"] = {
            "files": gen.file_count,
            "classes": gen.class_count,
            "functions": gen.function_count,
        }
        context["codebase"]["last_regenerated"] = str(date.today())

        context_path.write_text(yaml.dump(context, default_flow_style=False, sort_keys=False))
        logger.debug("Updated context.yaml codebase stats")

    except Exception as e:
        logger.warning(f"Context codebase stats update failed (non-fatal): {e}")


def stage_wiki_sync(
    ctx: ExecutionContext,
    files_changed: list[str],
) -> tuple[Optional[WikiSyncResult], Optional[str]]:
    """Pipeline stage 6.5: Sync wiki after successful merge (ADR-009).

    Non-blocking - failures are logged but don't fail the pipeline.
    Proposes documentation updates based on code changes.

    Args:
        ctx: Execution context with task info.
        files_changed: List of files modified by the task.

    Returns:
        Tuple of (WikiSyncResult, None).
        Never returns error (graceful degradation).
    """
    try:
        # Check if wiki sync should be skipped (e.g., hotfix mode)
        skip_wiki = ctx.hotfix_mode or ctx.config.get("skip_wiki", False)

        project_root = ctx.config.get("project_root", ".")

        result = sync_after_merge(
            task_id=ctx.task.id,
            task_description=ctx.task.description,
            files_changed=files_changed,
            project_root=project_root,
            skip_wiki=skip_wiki,
        )

        if result.triggered:
            logger.info(
                f"Wiki sync triggered for {ctx.task.id}: "
                f"{len(result.pages_updated)} pages on branch {result.branch}"
            )
        else:
            logger.debug(f"Wiki sync skipped for {ctx.task.id}: {result.message}")

        return result, None

    except Exception as e:
        logger.warning(f"Wiki sync failed (non-fatal): {e}")
        return None, None


def stage_check_dependencies(
    ctx: ExecutionContext,
) -> tuple[Optional[ExecutionContext], Optional[str]]:
    """Pipeline stage: Verify dependency tasks are complete and artifacts valid.

    Three-phase check:
    1. First verify each dependency task has status COMPLETE
    2. Then verify files exist and pass syntax checks
    3. Validate producer/consumer contracts (ADR-018)

    This distinction is important for diagnosis:
    - "dep not done" = wait or re-sequence
    - "dep done but files missing" = real bug (hallucination/merge issue)
    - "contract invalid" = producer artifact missing or format mismatch

    Args:
        ctx: Execution context with task and config.

    Returns:
        Tuple of (context, error).
        On success: (ctx, None)
        On failure: (ctx, error_message with clear diagnosis)
    """
    if not ctx.task.dependencies:
        return ctx, None

    if not ctx.queue_path:
        logger.warning(f"Task {ctx.task.id} has dependencies but queue_path not set, skipping check")
        return ctx, None

    try:
        from orchestrator.queue_manager import QueueManager
        qm = QueueManager(ctx.queue_path)
        queue = qm.load()

        task_map = {t.id: t for t in queue.tasks}
        project_root = Path(ctx.config.get("project_root", "."))

        for dep_id in ctx.task.dependencies:
            dep_task = task_map.get(dep_id)
            if not dep_task:
                logger.error(f"Dependency '{dep_id}' not found in queue")
                return ctx, f"Dependency task '{dep_id}' not found in queue"

            # PHASE 1: Check if dependency task is COMPLETE
            logger.info(f"Checking dependency '{dep_id}' status: {dep_task.status.value}")

            if dep_task.status != TaskStatus.COMPLETE:
                # Clear error: dependency not done yet
                error_msg = (
                    f"Dependency task '{dep_id}' is not complete "
                    f"(status: {dep_task.status.value}). "
                    f"Wait for it to complete or check for blockers."
                )
                logger.warning(error_msg)
                return ctx, error_msg

            # PHASE 2: Dependency is COMPLETE - now verify files exist
            if not dep_task.files:
                logger.debug(f"Dependency '{dep_id}' has no files to verify, skipping")
                continue

            logger.info(f"Dependency '{dep_id}' is COMPLETE, verifying {len(dep_task.files)} artifact(s)")
            results = verify_task_artifacts(dep_task.files, project_root)

            failures = [r for r in results if not r.success]
            if failures:
                # This is a real bug: task marked complete but files missing
                error_details = "; ".join(
                    f"{r.file_path}: {r.error_type} - {r.error_message}"
                    for r in failures
                )
                error_msg = (
                    f"Dependency '{dep_id}' is marked COMPLETE but artifacts are "
                    f"missing or invalid (possible hallucination or merge issue): {error_details}"
                )
                logger.error(error_msg)
                return ctx, error_msg

            logger.info(f"Dependency '{dep_id}' artifacts verified successfully")

        logger.info(f"All {len(ctx.task.dependencies)} dependency check(s) passed for {ctx.task.id}")

        # PHASE 3: Validate producer/consumer contracts (ADR-018)
        # After dependency completion checks pass, verify contract artifacts exist
        resolver = ContextResolver(project_root)

        # Convert task to dict format for validate_contract
        task_dict = {
            "id": ctx.task.id,
            "description": ctx.task.description,
            "context": ctx.task.context if ctx.task.context is not None else {},
        }

        # Convert all tasks to dict format
        all_tasks_dicts = [
            {
                "id": t.id,
                "description": t.description,
                "files": t.files,
                "context": t.context if t.context is not None else {},
            }
            for t in queue.tasks
        ]

        contract_result = resolver.validate_contract(task_dict, all_tasks_dicts)

        # Log permission warnings (non-blocking)
        for warning in contract_result.permission_warnings:
            logger.warning(f"Contract permission warning: {warning}")

        if not contract_result.valid:
            # Build detailed error message
            error_parts = []
            if contract_result.missing_artifacts:
                error_parts.append(f"Missing artifacts: {', '.join(contract_result.missing_artifacts)}")
            if contract_result.format_mismatches:
                error_parts.append(f"Format mismatches: {', '.join(contract_result.format_mismatches)}")

            error_msg = f"Contract validation failed for task '{ctx.task.id}': {'; '.join(error_parts)}"
            logger.error(error_msg)
            return ctx, error_msg

        logger.info(f"Contract validation passed for {ctx.task.id}")
        return ctx, None

    except Exception as e:
        logger.error(f"Dependency check error: {e}")
        return ctx, f"Dependency check error: {e}"


def stage_resolve_context(
    ctx: ExecutionContext,
) -> tuple[ExecutionContext, Optional[str]]:
    """Pipeline stage: Resolve context packet for task before TDD execution.

    Uses ContextResolver to populate task.context with:
    - pattern_refs: Symbol anchors to existing code patterns (Brownfield)
    - contract: Producer/consumer specs between tasks (Greenfield)
    - verification: Test/lint commands for the target artifact
    - constraints: MUST/MUST NOT rules from task description

    Per ADR-018, this stage runs AFTER dependency check and BEFORE secrets validation.

    Args:
        ctx: Execution context with task and config.

    Returns:
        Tuple of (context, error).
        On success: (ctx with updated task.context, None)
        On failure: (ctx, error_message)
    """
    try:
        project_root = Path(ctx.config.get("project_root", "."))
        resolver = ContextResolver(project_root)

        # Extract task details for resolution
        task = ctx.task
        task_description = task.description
        target_file = task.files[0] if task.files else ""
        dependencies = task.dependencies or []

        # Build all_tasks list from queue if available
        all_tasks: list[dict] = []
        if ctx.queue_path:
            try:
                qm = QueueManager(ctx.queue_path)
                queue = qm.load()
                all_tasks = [t.model_dump() for t in queue.tasks]
            except Exception as e:
                logger.warning(f"Could not load queue for context resolution: {e}")

        # Resolve context
        logger.info(f"Resolving context for task {task.id}")
        context_packet = resolver.resolve(
            task_description=task_description,
            target_file=target_file,
            dependencies=dependencies,
            all_tasks=all_tasks,
        )

        # Convert ContextPacket dataclass to dict for storage in task.context
        context_dict: dict[str, Any] = {
            "pattern_refs": context_packet.pattern_refs,
            "dependencies": context_packet.dependencies,
            "constraints": context_packet.constraints,
        }

        # Add contract if present
        if context_packet.contract:
            contract_dict: dict[str, Any] = {}
            if context_packet.contract.produces:
                contract_dict["produces"] = {
                    "artifact": context_packet.contract.produces.artifact,
                    "format": context_packet.contract.produces.format,
                    "permissions": context_packet.contract.produces.permissions,
                }
                if context_packet.contract.produces.from_task:
                    contract_dict["produces"]["from_task"] = context_packet.contract.produces.from_task
            if context_packet.contract.consumes:
                contract_dict["consumes"] = {
                    "artifact": context_packet.contract.consumes.artifact,
                    "format": context_packet.contract.consumes.format,
                    "permissions": context_packet.contract.consumes.permissions,
                }
                if context_packet.contract.consumes.from_task:
                    contract_dict["consumes"]["from_task"] = context_packet.contract.consumes.from_task
            context_dict["contract"] = contract_dict

        # Add verification if present
        if context_packet.verification:
            context_dict["verification"] = {
                "type": context_packet.verification.type,
                "command": context_packet.verification.command,
                "success_exit_code": context_packet.verification.success_exit_code,
                "timeout_secs": context_packet.verification.timeout_secs,
            }
            if context_packet.verification.framework:
                context_dict["verification"]["framework"] = context_packet.verification.framework
            if context_packet.verification.file_pattern:
                context_dict["verification"]["file_pattern"] = context_packet.verification.file_pattern
            if context_packet.verification.location:
                context_dict["verification"]["location"] = context_packet.verification.location
            if context_packet.verification.schema_path:
                context_dict["verification"]["schema_path"] = context_packet.verification.schema_path
            if context_packet.verification.linter:
                context_dict["verification"]["linter"] = context_packet.verification.linter

        # Preserve existing secrets if already set (from planning stage)
        if task.context and "secrets" in task.context:
            context_dict["secrets"] = task.context["secrets"]

        # Update task context (task is mutable via reference)
        # Note: TaskModel.context is dict[str, Any] | None
        ctx.task.context = context_dict

        logger.info(
            f"Context resolved for {task.id}: "
            f"{len(context_packet.pattern_refs)} patterns, "
            f"{len(context_packet.constraints)} constraints"
        )
        return ctx, None

    except Exception as e:
        logger.error(f"Context resolution error: {e}")
        return ctx, f"Context resolution error: {e}"


def stage_validate_secrets(
    ctx: ExecutionContext,
    inbox_writer: Optional[InboxWriter] = None,
) -> tuple[Optional[ExecutionContext], Optional[str]]:
    """Pipeline stage: Validate secrets required by task are available.

    Checks task.context.secrets if present:
    - type=user_required: Verify env var exists, or block with INBOX request
    - type=internal: Verify producer task completed and file exists with permissions
    - type=generated: No validation needed (will be created during execution)

    Per ADR-018: Secrets validation blocks task execution if user_required
    secrets are missing, writing a request to INBOX for HD to action.

    Args:
        ctx: Execution context with task.
        inbox_writer: Optional InboxWriter for secret requests.

    Returns:
        Tuple of (context, error).
        On success: (ctx, None)
        On missing secret: (ctx, error_message)
    """
    import os
    import stat

    # Get context from task (if present)
    task_context = getattr(ctx.task, 'context', None)
    if not task_context:
        # No context packet - skip secrets validation
        return ctx, None

    # Handle dict or object
    if isinstance(task_context, dict):
        secrets_data = task_context.get('secrets')
    else:
        secrets_data = getattr(task_context, 'secrets', None)

    if not secrets_data:
        # No secrets specified - skip validation
        return ctx, None

    # Parse secrets spec
    if isinstance(secrets_data, dict):
        secret_type = secrets_data.get('type', 'internal')
        secret_source = secrets_data.get('source', '')
        secret_name = secrets_data.get('name', 'unknown')
        env_var = secrets_data.get('env_var')
        provided_by = secrets_data.get('provided_by')
        expected_permissions = secrets_data.get('permissions', '600')
        inbox_request = secrets_data.get('inbox_request', False)
    else:
        # Dataclass/object
        secret_type = getattr(secrets_data, 'type', 'internal')
        secret_source = getattr(secrets_data, 'source', '')
        secret_name = getattr(secrets_data, 'name', 'unknown')
        env_var = getattr(secrets_data, 'env_var', None)
        provided_by = getattr(secrets_data, 'provided_by', None)
        expected_permissions = getattr(secrets_data, 'permissions', '600')
        inbox_request = getattr(secrets_data, 'inbox_request', False)

    logger.info(f"Validating secret '{secret_name}' (type: {secret_type}) for task {ctx.task.id}")

    # Handle by secret type
    if secret_type == 'user_required':
        # Check if env var is set
        if env_var and os.environ.get(env_var):
            logger.info(f"Secret '{secret_name}' found in environment variable {env_var}")
            return ctx, None

        # Check if source file exists (e.g., .env loaded)
        if secret_source:
            source_path = Path(secret_source).expanduser()
            if source_path.exists():
                logger.info(f"Secret '{secret_name}' source file exists: {source_path}")
                return ctx, None

        # Secret not available - block and request via INBOX
        error_msg = f"Required secret '{secret_name}' not available"
        logger.warning(error_msg)

        if inbox_writer and (inbox_request or True):  # Always request for user_required
            inbox_writer.write_secret_request(
                task_id=ctx.task.id,
                secret_name=secret_name or 'Unknown Secret',
                env_var=env_var or f"{secret_name.upper().replace(' ', '_')}_SECRET",
                purpose=f"Required for task execution",
            )

        return ctx, f"Blocked: {error_msg}. Check INBOX.md for instructions."

    elif secret_type == 'internal':
        # Check if producer task provided the secret
        if not secret_source:
            logger.warning(f"Internal secret '{secret_name}' has no source path")
            return ctx, None  # Skip validation if no source specified

        source_path = Path(secret_source).expanduser()

        if not source_path.exists():
            error_msg = f"Internal secret '{secret_name}' file not found at {source_path}"
            if provided_by:
                error_msg += f" (should be provided by task {provided_by})"
            logger.error(error_msg)
            return ctx, error_msg

        # Check permissions (warning only, not blocking per ADR-018)
        try:
            file_stat = source_path.stat()
            actual_mode = stat.S_IMODE(file_stat.st_mode)
            expected_mode = int(expected_permissions, 8)

            if actual_mode != expected_mode:
                logger.warning(
                    f"Secret file {source_path} has permissions {oct(actual_mode)} "
                    f"(expected {oct(expected_mode)}). Consider restricting access."
                )
        except Exception as e:
            logger.warning(f"Could not check permissions for {source_path}: {e}")

        logger.info(f"Internal secret '{secret_name}' validated at {source_path}")
        return ctx, None

    elif secret_type == 'generated':
        # Generated secrets are created during execution - no pre-validation
        logger.debug(f"Generated secret '{secret_name}' - no pre-validation needed")
        return ctx, None

    else:
        logger.warning(f"Unknown secret type '{secret_type}' - skipping validation")
        return ctx, None


def stage_verify_artifacts(
    ctx: ExecutionContext,
) -> tuple[list[VerificationResult], Optional[str]]:
    """Pipeline stage: Verify task artifacts exist and have valid syntax.

    Runs after TDD to ensure generated files actually exist and are syntactically valid.
    Prevents hallucinated completions from being merged.

    Args:
        ctx: Execution context with task and worktree_path.

    Returns:
        Tuple of (list of VerificationResult, error).
        On success: (results, None)
        On failure: (results, error_message)
    """
    if not ctx.worktree_path:
        return [], "Worktree path not set"

    if not ctx.task.files:
        # No files specified - skip verification
        logger.warning(f"Task {ctx.task.id} has no files specified, skipping artifact verification")
        return [], None

    try:
        # Log verification details for debugging
        logger.info(f"Starting artifact verification for {ctx.task.id}")
        logger.debug(f"Worktree path: {ctx.worktree_path}")
        logger.debug(f"Files to verify: {ctx.task.files}")

        # List worktree contents for debugging if verification might fail
        from pathlib import Path
        worktree = Path(ctx.worktree_path)
        if worktree.exists():
            # Log top-level contents
            contents = list(worktree.iterdir())
            logger.debug(f"Worktree top-level contents: {[c.name for c in contents[:20]]}")

        results = verify_task_artifacts(ctx.task.files, ctx.worktree_path)

        # Check for any failures
        failures = [r for r in results if not r.success]
        if failures:
            # Enhanced error logging
            logger.error(f"Artifact verification failed for {ctx.task.id}")
            for f in failures:
                logger.error(f"  - {f.file_path}: {f.error_type}")
                logger.error(f"    {f.error_message}")

            error_details = "; ".join(
                f"{r.file_path}: {r.error_type} - {r.error_message}"
                for r in failures
            )
            return results, f"Artifact verification failed: {error_details}"

        logger.info(f"All {len(results)} artifacts verified for {ctx.task.id}")
        return results, None

    except Exception as e:
        logger.error(f"Artifact verification error: {e}", exc_info=True)
        return [], f"Artifact verification error: {e}"

 

def stage_run_verification(
    ctx: ExecutionContext,
) -> tuple[list[VerificationResult], Optional[str]]:
    """Pipeline stage: Run functional verification commands.

    Runs after DNA Check and before Merge to ensure the task meets functional
    requirements defined in the task context.

    Args:
        ctx: Execution context with task and worktree_path.

    Returns:
        Tuple of (list of VerificationResult, error).
    """
    if not ctx.worktree_path:
        return [], "Worktree path not set"

    if not ctx.task.context:
        return [], None

    verification_spec = ctx.task.context.get("verification")
    if not verification_spec:
        logger.info(f"Task {ctx.task.id} has no functional verification specified, skipping")
        return [], None

    # The verification_spec could be a dict or a VerificationSpec object
    if hasattr(verification_spec, "get"):
        verification_data = verification_spec
    elif hasattr(verification_spec, "command"):
        verification_data = {"command": verification_spec.command, "timeout_secs": getattr(verification_spec, "timeout_secs", 60)}
    else:
        verification_data = verification_spec

    command = verification_data.get("command") if isinstance(verification_data, dict) else getattr(verification_data, "command", None)
    if not command:
        logger.warning(f"Task {ctx.task.id} has verification context but no command, skipping")
        return [], None

    logger.info(f"Running functional verification for {ctx.task.id}: {command}")
    
    # We use a default timeout if not specified
    timeout = verification_data.get("timeout_secs", 60) if isinstance(verification_data, dict) else getattr(verification_data, "timeout_secs", 60)
    
    result = run_verification_command(command, ctx.worktree_path, timeout_secs=timeout)
    
    if not result.success:
        return [result], f"Functional verification failed: {result.error_message}"
        
    return [result], None

def stage_cleanup(ctx: ExecutionContext) -> None:
    """Pipeline stage: Clean up worktree (always runs).

    Args:
        ctx: Execution context with worktree_manager.
    """
    if ctx.worktree_manager is None:
        return

    try:
        ctx.worktree_manager.cleanup(task_id=ctx.task.id, delete_branch=True)
        logger.info(f"Cleanup complete for {ctx.task.id}")
    except Exception as e:
        logger.warning(f"Cleanup error (continuing): {e}")


class TaskPipeline:
    """Orchestrates pipeline stages for a single task.

    Runs stages in order (15 stages total):
    0. preflight - Safety checks (disk space, ripgrep)
    1. worktree - Create isolated worktree
    1.5 seed - Run seed_command (optional, Brownfield)
    1.6 brownfield - Generate context (optional, non-blocking)
    1.7 dependencies - Check dependency tasks (ADR-018)
    1.75 context - Resolve context packet (ADR-018)
    1.8 secrets - Validate secrets (ADR-018)
    2. tdd - Run TDD cycle (Red -> Green -> Refactor)
    2.5 verify_artifacts - Check files exist and are valid
    3. qa - QA review (optional, blocks on rejection)
    4. dna - DNA drift check (optional, blocks on drift)
    4.5 verification - Functional verification (ADR-017)
    5. merge - Merge to main
    6. memory - Update context.yaml (non-blocking)
    6.5 wiki_sync - Sync wiki (optional, non-blocking, ADR-009)
    7. cleanup - Always runs

    Observability (PHASE-012):
    - Metrics collected for each stage via MetricsCollector
    - Watchdog checks run after each stage

    Example:
        pipeline = TaskPipeline(worktree_manager, dispatcher)
        result = pipeline.execute(task)
    """

    def __init__(
        self,
        worktree_manager: "WorktreeManager",
        dispatcher: "ModelDispatcher",
        qa_agent: Optional["QAAgent"] = None,
        memory_agent: Optional["MemoryAgent"] = None,
        tdd_runner_factory: Optional[Callable[..., "TDDFullCycleRunner"]] = None,
        queue_path: Optional[str] = None,
        northstar_path: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
        metrics: Optional[MetricsCollector] = None,
        watchdog: Optional[Watchdog] = None,
        skip_qa: bool = False,
        skip_dna: bool = False,
        # ADR-019: Verification stage skip flag
        skip_verify: bool = False,
    ) -> None:
        """Initialize TaskPipeline.

        Args:
            worktree_manager: WorktreeManager for isolation.
            dispatcher: ModelDispatcher for AI generation.
            qa_agent: Optional QAAgent for code review.
            memory_agent: Optional MemoryAgent for context updates.
            tdd_runner_factory: Factory function to create TDDFullCycleRunner.
            queue_path: Optional path to queue.json for DNA check.
            northstar_path: Optional path to NORTHSTAR.md for DNA check.
            config: Optional configuration dict.
            metrics: Optional MetricsCollector for observability.
            watchdog: Optional Watchdog for stuck task detection.
            skip_qa: Explicitly skip QA stage (fail-closed behavior).
            skip_dna: Explicitly skip DNA stage (fail-closed behavior).
        """
        self.worktree_manager = worktree_manager
        self.dispatcher = dispatcher
        self.qa_agent = qa_agent
        self.memory_agent = memory_agent
        self.tdd_runner_factory = tdd_runner_factory
        self.queue_path = queue_path
        self.northstar_path = northstar_path
        self.config = config or {}
        self.metrics = metrics
        self.watchdog = watchdog
        self.skip_qa = skip_qa
        self.skip_dna = skip_dna
        self.skip_verify = skip_verify

    def _start_metrics(self, task_id: str) -> None:
        """Safely start task metrics collection."""
        if self.metrics:
            try:
                self.metrics.start_task(task_id)
            except Exception as e:
                logger.warning(f"Metrics start_task failed (non-fatal): {e}")

    def _start_stage_metrics(self, task_id: str, stage: str) -> datetime:
        """Safely start stage metrics and return start time."""
        stage_start = datetime.now()
        if self.metrics:
            try:
                self.metrics.start_stage(task_id, stage)
            except Exception as e:
                logger.warning(f"Metrics start_stage failed (non-fatal): {e}")
        # Emit stage start event for live UI
        emit_stage_start(task_id, stage)
        return stage_start

    def _end_stage_metrics(self, task_id: str, stage: str, duration: float = None, status: str = "success") -> None:
        """Safely end stage metrics."""
        if self.metrics:
            try:
                self.metrics.end_stage(task_id, stage)
            except Exception as e:
                logger.warning(f"Metrics end_stage failed (non-fatal): {e}")
        # Emit stage end event for live UI
        emit_stage_end(task_id, stage, status, duration=duration)

    def _end_task_metrics(
        self,
        task_id: str,
        status: str,
        blocked_stage: Optional[str] = None,
        blocked_reason: Optional[str] = None,
    ) -> None:
        """Safely end task metrics."""
        if self.metrics:
            try:
                self.metrics.end_task(
                    task_id, status,
                    blocked_stage=blocked_stage,
                    blocked_reason=blocked_reason
                )
            except Exception as e:
                logger.warning(f"Metrics end_task failed (non-fatal): {e}")

    def _record_retry(self, task_id: str, stage: str) -> None:
        """Safely record a retry."""
        if self.metrics:
            try:
                self.metrics.record_retry(task_id, stage)
            except Exception as e:
                logger.warning(f"Metrics record_retry failed (non-fatal): {e}")

    def _run_watchdog(
        self,
        task_id: str,
        stage: str,
        stage_start: datetime,
    ) -> None:
        """Safely run watchdog checks."""
        if self.watchdog:
            try:
                alerts = self.watchdog.run_checks(
                    current_task_id=task_id,
                    current_stage=stage,
                    stage_start=stage_start,
                )
                if alerts:
                    logger.warning(f"Watchdog alerts: {len(alerts)} issues detected")
            except Exception as e:
                logger.warning(f"Watchdog check failed (non-fatal): {e}")

    def _clear_watchdog_alerts(self, task_id: str) -> None:
        """Clear watchdog alert tracking for completed task."""
        if self.watchdog:
            try:
                self.watchdog.clear_task_alerts(task_id)
            except Exception as e:
                logger.warning(f"Watchdog clear failed (non-fatal): {e}")

    def execute(self, task: TaskModel) -> ExecutionResult:
        """Execute all pipeline stages for a task.

        Args:
            task: TaskModel to execute.

        Returns:
            ExecutionResult with success status and details.
        """
        ctx: Optional[ExecutionContext] = None
        tdd_result = None
        qa_result = None
        merge_result = None
        stage_reached = "init"
        error_msg = None
        stage_start = datetime.now()

        # BMad Feature 2: Create execution record for audit trail
        execution_record = ExecutionRecord(
            model=self.config.get("tdd_model", "HC-Flash"),
            started_at=datetime.now(),
        )

        # Start task-level metrics
        self._start_metrics(task.id)

        # Emit execution start event for live UI
        emit_execution_start(task.id, task.description)

        try:
            # Create initial context
            tdd_runner = None
            if self.tdd_runner_factory:
                tdd_runner = self.tdd_runner_factory(
                    worktree_manager=self.worktree_manager,
                    dispatcher=self.dispatcher,
                )

            ctx = ExecutionContext(
                task=task,
                worktree_path=None,
                branch_name="",
                dispatcher=self.dispatcher,
                config=self.config,
                queue_path=self.queue_path,
                northstar_path=self.northstar_path,
                worktree_manager=self.worktree_manager,
                tdd_runner=tdd_runner,
                qa_agent=self.qa_agent,
                memory_agent=self.memory_agent,
                metrics=self.metrics,
                watchdog=self.watchdog,
                execution_record=execution_record,
                skip_qa=self.skip_qa,
                skip_dna=self.skip_dna,
                skip_verify=self.skip_verify,
            )

            # Stage 0: Preflight checks
            stage_reached = "preflight"
            stage_start = self._start_stage_metrics(task.id, "preflight")
            success, error = stage_preflight_checks(ctx)
            self._end_stage_metrics(task.id, "preflight")
            self._run_watchdog(task.id, "preflight", stage_start)
            if not success:
                error_msg = error
                raise StageError(error)

            # Stage 1: Create worktree
            stage_reached = "worktree"
            stage_start = self._start_stage_metrics(task.id, "worktree")
            ctx, error = stage_create_worktree(ctx)
            self._end_stage_metrics(task.id, "worktree")
            self._run_watchdog(task.id, "worktree", stage_start)
            if error:
                error_msg = error
                raise StageError(error)

            # Stage 1.5: Run seed_command (optional, for Brownfield projects)
            stage_start = self._start_stage_metrics(task.id, "seed")
            ctx, error = stage_run_seed_command(ctx)
            self._end_stage_metrics(task.id, "seed")
            self._run_watchdog(task.id, "seed", stage_start)
            if error:
                stage_reached = "seed"
                error_msg = error
                raise StageError(error)

            # Stage 1.6: Generate Brownfield Context (ADR-010, non-blocking)
            stage_start = self._start_stage_metrics(task.id, "brownfield")
            ctx, _ = stage_generate_brownfield_context(ctx)
            self._end_stage_metrics(task.id, "brownfield")
            self._run_watchdog(task.id, "brownfield", stage_start)
            # Note: brownfield context generation is non-blocking, errors are logged

            # Stage 1.7: Check Dependencies
            stage_start = self._start_stage_metrics(task.id, "deps")
            ctx, error = stage_check_dependencies(ctx)
            self._end_stage_metrics(task.id, "deps")
            self._run_watchdog(task.id, "deps", stage_start)
            if error:
                stage_reached = "deps"
                error_msg = error
                raise StageError(error)

            # Stage 1.75: Resolve Context (ADR-018)
            stage_start = self._start_stage_metrics(task.id, "context")
            ctx, error = stage_resolve_context(ctx)
            self._end_stage_metrics(task.id, "context")
            self._run_watchdog(task.id, "context", stage_start)
            if error:
                stage_reached = "context"
                error_msg = error
                raise StageError(error)

            # Stage 1.8: Validate Secrets (ADR-018)
            stage_start = self._start_stage_metrics(task.id, "secrets")
            inbox_path = self.config.get("inbox_path", ".claude/PM/INBOX.md")
            inbox_writer = InboxWriter(inbox_path) if inbox_path else None
            ctx, error = stage_validate_secrets(ctx, inbox_writer)
            self._end_stage_metrics(task.id, "secrets")
            self._run_watchdog(task.id, "secrets", stage_start)
            if error:
                stage_reached = "secrets"
                error_msg = error
                raise StageError(error)

            # Stage 2: Run TDD
            stage_reached = "tdd"
            stage_start = self._start_stage_metrics(task.id, "tdd")
            tdd_result, error = stage_run_tdd(ctx)
            self._end_stage_metrics(task.id, "tdd")
            self._run_watchdog(task.id, "tdd", stage_start)
            if error:
                error_msg = error
                raise StageError(error)

            # Stage 2.5: Verify Artifacts (prevents hallucinated completions)
            if not ctx.skip_verify:
                stage_reached = "verify"
                stage_start = self._start_stage_metrics(task.id, "verify")
                success, error, _ = stage_verify(ctx, tdd_result=tdd_result)
                self._end_stage_metrics(task.id, "verify")
                self._run_watchdog(task.id, "verify", stage_start)
                if not success:
                    error_msg = error
                    raise StageError(error)
            else:
                logger.info("Verification stage skipped (skip_verify=True)")

            # Stage 3: QA Review (optional)
            if self.qa_agent and tdd_result:
                stage_reached = "qa"
                stage_start = self._start_stage_metrics(task.id, "qa")
                qa_result, error = stage_qa_review(ctx, tdd_result)
                self._end_stage_metrics(task.id, "qa")
                self._run_watchdog(task.id, "qa", stage_start)
                if error:
                    error_msg = error
                    raise StageError(error)

            # Stage 4: DNA Check (optional)
            if self.queue_path and self.northstar_path:
                stage_reached = "dna"
                stage_start = self._start_stage_metrics(task.id, "dna")
                _, error = stage_dna_check(ctx)
                self._end_stage_metrics(task.id, "dna")
                self._run_watchdog(task.id, "dna", stage_start)
                if error:
                    error_msg = error
                    raise StageError(error)

 
# Stage 4.5: Unified Verification (ADR-017)
            stage_reached = "verification"
            stage_start = self._start_stage_metrics(task.id, "verification")
            success, error, _ = stage_verify(ctx, tdd_result=tdd_result)
            self._end_stage_metrics(task.id, "verification")
            self._run_watchdog(task.id, "verification", stage_start)
            if not success:
                logger.warning(f"Verification stage: {error}")
                error_msg = error
                raise StageError(error)
            # Stage 5: Merge
            stage_reached = "merge"
            stage_start = self._start_stage_metrics(task.id, "merge")
            merge_result, error = stage_merge(ctx)
            self._end_stage_metrics(task.id, "merge")
 
            self._run_watchdog(task.id, "merge", stage_start)
            if error:
                error_msg = error
                raise StageError(error)

            # Stage 6: Update Memory (non-blocking)
            stage_reached = "memory"
            stage_start = self._start_stage_metrics(task.id, "memory")
            stage_update_memory(ctx)
            self._end_stage_metrics(task.id, "memory")
            self._run_watchdog(task.id, "memory", stage_start)

            # Stage 6.5: Wiki Sync (non-blocking, ADR-009)
            stage_reached = "wiki_sync"
            stage_start = self._start_stage_metrics(task.id, "wiki_sync")
            files_changed = task.files if task.files else []
            stage_wiki_sync(ctx, files_changed)
            self._end_stage_metrics(task.id, "wiki_sync")
            self._run_watchdog(task.id, "wiki_sync", stage_start)

            # Stage 7: Cleanup - metrics recorded in finally block
            stage_reached = "cleanup"

            # Record task success
            self._end_task_metrics(task.id, "complete")
            self._clear_watchdog_alerts(task.id)

            # BMad Feature 2: Finalize execution record
            execution_record.mark_complete()
            if ctx and ctx.worktree_path:
                execution_record.worktree_path = str(ctx.worktree_path)
                # Collect files touched from task.files if available
                if task.files:
                    for f in task.files:
                        execution_record.add_file(f)

            # Emit execution end event for live UI
            total_duration = (datetime.now() - execution_record.started_at).total_seconds()
            emit_execution_end(task.id, "complete", duration=total_duration)

            return ExecutionResult(
                success=True,
                task_id=task.id,
                stage_reached=stage_reached,
                tdd_result=tdd_result,
                qa_result=qa_result,
                merge_result=merge_result,
                execution_record=execution_record,
            )

        except StageError:
            # Record task failure
            self._end_task_metrics(
                task.id, "blocked",
                blocked_stage=stage_reached,
                blocked_reason=error_msg
            )
            self._clear_watchdog_alerts(task.id)

            # BMad Feature 2: Finalize execution record with error
            execution_record.mark_complete(notes=f"Blocked at stage: {stage_reached}. Error: {error_msg}")

            # Emit execution end event for live UI
            total_duration = (datetime.now() - execution_record.started_at).total_seconds()
            emit_execution_end(task.id, "blocked", duration=total_duration, error=error_msg)
            emit_error(task.id, stage_reached, error_msg or "Unknown error")
            if ctx and ctx.worktree_path:
                execution_record.worktree_path = str(ctx.worktree_path)

            return ExecutionResult(
                success=False,
                task_id=task.id,
                stage_reached=stage_reached,
                error=error_msg,
                tdd_result=tdd_result,
                qa_result=qa_result,
                execution_record=execution_record,
            )

        except Exception as e:
            logger.error(f"Unexpected pipeline error: {e}")
            # Record task failure
            self._end_task_metrics(
                task.id, "blocked",
                blocked_stage=stage_reached,
                blocked_reason=str(e)
            )
            self._clear_watchdog_alerts(task.id)

            # BMad Feature 2: Finalize execution record with error
            execution_record.mark_complete(notes=f"Unexpected error at stage: {stage_reached}. Error: {str(e)}")

            # Emit execution end event for live UI
            total_duration = (datetime.now() - execution_record.started_at).total_seconds()
            emit_execution_end(task.id, "error", duration=total_duration, error=str(e))
            emit_error(task.id, stage_reached, str(e), recoverable=False)

            return ExecutionResult(
                success=False,
                task_id=task.id,
                stage_reached=stage_reached,
                error=str(e),
                execution_record=execution_record,
            )

        finally:
            # Cleanup always runs - record cleanup stage metrics
            if ctx:
                cleanup_start = self._start_stage_metrics(task.id, "cleanup")
                stage_cleanup(ctx)
                self._end_stage_metrics(task.id, "cleanup")

    def execute_with_retry(
        self,
        task: TaskModel,
        max_attempts: int = 3,
    ) -> ExecutionResult:
        """ADR-015: Execute task with retry loop that passes QA feedback to TDD.

        This method implements the Phase 0 "Quick Wins" from ADR-015:
        - On QA rejection, pass structured feedback to next TDD attempt
        - On TDD failure, pass error context to next attempt
        - Returns blocked only after all attempts exhausted

        Args:
            task: TaskModel to execute.
            max_attempts: Maximum retry attempts (default: 3).

        Returns:
            ExecutionResult with success status and details.
        """
        from orchestrator.qa_agent import QAResult

        previous_error: Optional[str] = None
        last_result: Optional[ExecutionResult] = None

        for attempt in range(1, max_attempts + 1):
            logger.info(f"Executing task {task.id} (attempt {attempt}/{max_attempts})")

            # Create fresh context for each attempt
            ctx: Optional[ExecutionContext] = None
            tdd_result = None
            qa_result = None
            stage_reached = "init"

            try:
                # Create TDD runner
                tdd_runner = None
                if self.tdd_runner_factory:
                    tdd_runner = self.tdd_runner_factory(
                        worktree_manager=self.worktree_manager,
                        dispatcher=self.dispatcher,
                    )

                ctx = ExecutionContext(
                    task=task,
                    worktree_path=None,
                    branch_name="",
                    dispatcher=self.dispatcher,
                    config=self.config,
                    queue_path=self.queue_path,
                    northstar_path=self.northstar_path,
                    worktree_manager=self.worktree_manager,
                    tdd_runner=tdd_runner,
                    qa_agent=self.qa_agent,
                    memory_agent=self.memory_agent,
                    metrics=self.metrics,
                    watchdog=self.watchdog,
                    execution_record=None, # retry context handles record
                    skip_qa=self.skip_qa,
                    skip_dna=self.skip_dna,
                skip_verify=self.skip_verify,
                )

                # Stage 0: Preflight checks
                success, error = stage_preflight_checks(ctx)
                if not success:
                    raise StageError(error)

                # Stage 1: Create worktree
                stage_reached = "worktree"
                ctx, error = stage_create_worktree(ctx, attempt=attempt)
                if error:
                    raise StageError(error)

                # Stage 1.5: Run seed_command
                ctx, error = stage_run_seed_command(ctx)
                if error:
                    raise StageError(error)

                # Stage 1.6: Generate Brownfield Context (ADR-010, non-blocking)
                ctx, _ = stage_generate_brownfield_context(ctx)

                # Stage 1.7: Check Dependencies
                ctx, error = stage_check_dependencies(ctx)
                if error:
                    raise StageError(error)

                # Stage 1.75: Resolve Context (ADR-018)
                ctx, error = stage_resolve_context(ctx)
                if error:
                    stage_reached = "context"
                    raise StageError(error)

                # Stage 1.8: Validate Secrets (ADR-018)
                inbox_path = self.config.get("inbox_path", ".claude/PM/INBOX.md")
                inbox_writer = InboxWriter(inbox_path) if inbox_path else None
                ctx, error = stage_validate_secrets(ctx, inbox_writer)
                if error:
                    raise StageError(error)

                # Stage 2: Run TDD with previous error context
                stage_reached = "tdd"
                if ctx.tdd_runner is None:
                    raise StageError("TDDRunner not configured")

                # Get target file from task
                if not task.files:
                    raise StageError(f"Task {task.id} has no files specified")
                target_file = task.files[0]

                # Extract test filename if specified
                test_filename = None
                if len(task.files) > 1:
                    candidate = task.files[1]
                    if "test_" in candidate or "_test" in candidate or ".test." in candidate:
                        test_filename = candidate

                # Start TDD cycle
                ctx.tdd_runner.start_cycle(
                    task_id=task.id,
                    task_description=task.description,
                    target_file=target_file,
                    worktree_path=ctx.worktree_path,
                    timeout=task.timeout,
                    test_filename=test_filename,
                    task=task,  # Pass task for context access (constraints, etc.)
                )

                ctx.tdd_runner.run_red_phase()

                # ADR-015: Pass previous error (QA rejection) to GREEN phase
                ctx.tdd_runner.run_green_phase(previous_error=previous_error)

                # Finish TDD cycle
                tdd_result = ctx.tdd_runner.finish_cycle(skip_refactor=False, skip_merge=True)

                # Stage 2.5: Verify Artifacts
                if not ctx.skip_verify:
                    stage_reached = "verify"
                    success, error, _ = stage_verify(ctx, tdd_result=tdd_result)
                    if not success:
                        raise StageError(error)

                # Stage 3: QA Review with structured result
                if self.qa_agent and tdd_result:
                    stage_reached = "qa"

                    # Get code from implementation file
                    impl_path = tdd_result.green_result.impl_path if tdd_result.green_result else None
                    if impl_path:
                        code = Path(impl_path).read_text()
                    else:
                        code = ""

                    test_results = ""
                    if tdd_result.green_result:
                        test_results = tdd_result.green_result.test_output

                    # Use structured review for retry feedback
                    qa_structured = self.qa_agent.review_structured(
                        task={"description": task.description},
                        code=code,
                        test_results=test_results,
                    )

                    if qa_structured.decision == "REJECTED":
                        # Format rejection for next TDD attempt
                        previous_error = qa_structured.format_for_retry()
                        logger.info(
                            f"QA rejected (attempt {attempt}/{max_attempts}): {qa_structured.category}"
                        )

                        # Store result for return if this was last attempt
                        last_result = ExecutionResult(
                            success=False,
                            task_id=task.id,
                            stage_reached="qa",
                            error=f"QA REJECTED ({qa_structured.category}): {'; '.join(qa_structured.issues[:3])}",
                            tdd_result=tdd_result,
                            qa_result=qa_structured.review_result,
                        )

                        # Cleanup before next attempt
                        if ctx:
                            stage_cleanup(ctx)
                        continue  # Try again

                    qa_result = qa_structured.review_result

                # Stage 4: DNA Check
                if self.queue_path and self.northstar_path:
                    stage_reached = "dna"
                    _, error = stage_dna_check(ctx)
                    if error:
                        raise StageError(error)

                # Stage 4.5: Unified Verification (ADR-017)
                if not ctx.skip_verify:
                    stage_reached = "verification"
                    success, error, _ = stage_verify(ctx, tdd_result=tdd_result)
                    if not success:
                        raise StageError(error)

                # Stage 5: Merge
                stage_reached = "merge"
                merge_result, error = stage_merge(ctx)
                if error:
                    raise StageError(error)

                # Stage 6: Update Memory
                stage_reached = "memory"
                stage_update_memory(ctx)

                # Stage 6.5: Wiki Sync (non-blocking, ADR-009)
                stage_reached = "wiki_sync"
                files_changed = task.files if task.files else []
                stage_wiki_sync(ctx, files_changed)

                # Success!
                return ExecutionResult(
                    success=True,
                    task_id=task.id,
                    stage_reached="cleanup",
                    tdd_result=tdd_result,
                    qa_result=qa_result,
                    merge_result=merge_result,
                )

            except StageError as e:
                previous_error = str(e)
                logger.warning(f"Stage error (attempt {attempt}/{max_attempts}): {e}")

                last_result = ExecutionResult(
                    success=False,
                    task_id=task.id,
                    stage_reached=stage_reached,
                    error=str(e),
                    tdd_result=tdd_result,
                )

                # Cleanup before next attempt
                if ctx:
                    stage_cleanup(ctx)

                if attempt < max_attempts:
                    continue

            except Exception as e:
                logger.error(f"Unexpected error (attempt {attempt}/{max_attempts}): {e}")
                previous_error = str(e)

                last_result = ExecutionResult(
                    success=False,
                    task_id=task.id,
                    stage_reached=stage_reached,
                    error=str(e),
                )

                # Cleanup before next attempt
                if ctx:
                    stage_cleanup(ctx)

                if attempt < max_attempts:
                    continue

            finally:
                # Cleanup runs for each attempt
                if ctx and attempt == max_attempts:
                    stage_cleanup(ctx)

        # All attempts exhausted
        logger.error(f"Task {task.id} blocked after {max_attempts} attempts")
        return last_result or ExecutionResult(
            success=False,
            task_id=task.id,
            stage_reached="init",
            error=f"All {max_attempts} attempts failed: {previous_error}",
        )


# === ADR-015: Adaptive Pipeline State Machine ===


class AdaptivePipelineState:
    """State machine states for AdaptivePipeline."""

    PLAN = "PLAN"
    DEV = "DEV"
    REVIEW = "REVIEW"
    VERIFY = "VERIFY"
    DECIDE = "DECIDE"
    FINISH = "FINISH"
    BLOCKED = "BLOCKED"
    COMPLETE = "COMPLETE"


class AdaptivePipeline:
    """Self-healing pipeline with state machine execution (ADR-015).

    Implements the full ADR-015 state machine:
    - PLAN: Prepare task, load context
    - DEV: Run TDD cycle with strategy-informed feedback
    - REVIEW: QA review of code
    - DECIDE: Route based on failures (retry/search/simplify/replan)
    - FINISH: Merge and update memory
    - BLOCKED: Terminal failure (needs human intervention)
    - COMPLETE: Terminal success

    Features:
    - IterationContext tracking across attempts
    - Progressive strategies: direct → search → simplify → replan
    - Cost circuit breaker (tiered budgets)
    - Transition limits (zombie prevention)
    - SSoT search for guidance
    - Crash recovery via checkpoints

    Example:
        pipeline = AdaptivePipeline(
            worktree_manager=worktree,
            dispatcher=dispatcher,
            qa_agent=qa,
        )
        result = pipeline.execute(task)
    """

    def __init__(
        self,
        worktree_manager: "WorktreeManager",
        dispatcher: "ModelDispatcher",
        qa_agent: Optional["QAAgent"] = None,
        memory_agent: Optional["MemoryAgent"] = None,
        tdd_runner_factory: Optional[Callable[..., "TDDFullCycleRunner"]] = None,
        queue_path: Optional[str] = None,
        northstar_path: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
        metrics: Optional[MetricsCollector] = None,
        watchdog: Optional[Watchdog] = None,
        skip_qa: bool = False,
        skip_dna: bool = False,
        # ADR-019: Verification stage skip flag
        skip_verify: bool = False,
    ) -> None:
        """Initialize AdaptivePipeline.

        Args:
            worktree_manager: WorktreeManager for isolation.
            dispatcher: ModelDispatcher for AI generation.
            qa_agent: Optional QAAgent for code review.
            memory_agent: Optional MemoryAgent for context updates.
            tdd_runner_factory: Factory function to create TDDFullCycleRunner.
            queue_path: Optional path to queue.json for DNA check.
            northstar_path: Optional path to NORTHSTAR.md for DNA check.
            config: Optional configuration dict.
            metrics: Optional MetricsCollector for observability.
            watchdog: Optional Watchdog for stuck task detection.
            skip_qa: Explicitly skip QA stage (fail-closed behavior).
            skip_dna: Explicitly skip DNA stage (fail-closed behavior).
        """
        self.worktree_manager = worktree_manager
        self.dispatcher = dispatcher
        self.qa_agent = qa_agent
        self.memory_agent = memory_agent
        self.tdd_runner_factory = tdd_runner_factory
        self.queue_path = queue_path
        self.northstar_path = northstar_path
        self.config = config or {}
        self.metrics = metrics
        self.watchdog = watchdog
        self.skip_qa = skip_qa
        self.skip_dna = skip_dna

        # Initialize ADR-015 components
        self._init_adr015_components()

    def _init_adr015_components(self) -> None:
        """Initialize ADR-015 self-healing components."""
        from orchestrator.decision import (
            PostQADecisionAgent,
            TDDResilienceGate,
            RegressionDetector,
        )
        from orchestrator.safeguards import CostCircuitBreaker, SimplifyGuardrail
        from orchestrator.search import SSoTSearcher, SkeletonSearcher

        # Decision agents
        self.qa_decision_agent = PostQADecisionAgent()
        self.tdd_resilience = TDDResilienceGate()
        self.regression_detector = RegressionDetector()

        # Safeguards
        self.cost_breaker = CostCircuitBreaker()
        self.simplify_guard = SimplifyGuardrail()

        # SSoT Search
        ssot_root = Path(self.config.get("ssot_root", ".claude/PM/SSoT"))
        skeleton_path = ssot_root / "SKELETON.yaml"
        self.ssot_searcher = SSoTSearcher(ssot_root=ssot_root)
        self.skeleton_searcher = SkeletonSearcher(skeleton_path=skeleton_path)

    def execute(self, task: TaskModel) -> ExecutionResult:
        """Execute task through adaptive state machine.

        Args:
            task: TaskModel to execute.

        Returns:
            ExecutionResult with success status and details.
        """
        from orchestrator.context import IterationContext, get_budget_for_complexity

        # Try to load existing checkpoint for crash recovery
        iter_ctx = IterationContext.load_checkpoint(task)
        if iter_ctx:
            logger.info(
                f"Resuming from checkpoint: state={iter_ctx.current_state}, "
                f"attempt={iter_ctx.attempt_number}"
            )
            # Reset to PLAN if in a state that requires ExecutionContext
            # (ctx is not serialized, so we must recreate it)
            states_needing_ctx = {
                AdaptivePipelineState.DEV,
                AdaptivePipelineState.REVIEW,
                AdaptivePipelineState.VERIFY,
                AdaptivePipelineState.FINISH,
            }
            if iter_ctx.current_state in states_needing_ctx:
                logger.info(
                    f"Resetting to PLAN (state {iter_ctx.current_state} requires ctx)"
                )
                iter_ctx.current_state = AdaptivePipelineState.PLAN
        else:
            # Create fresh context
            iter_ctx = IterationContext(task=task)

            # Set budget based on task complexity
            complexity = self.config.get("task_complexity", "standard")
            iter_ctx.max_token_budget = get_budget_for_complexity(complexity)

        # State machine variables
        state = iter_ctx.current_state
        ctx: Optional[ExecutionContext] = None
        tdd_result = None
        qa_result = None
        merge_result = None
        last_error: Optional[str] = None

        # State machine loop
        while state not in (AdaptivePipelineState.BLOCKED, AdaptivePipelineState.COMPLETE):
            # Check global limits
            if not iter_ctx.check_transition_limit():
                logger.error(f"Task {task.id} exceeded transition limit")
                iter_ctx.block_reason = "Exceeded maximum state transitions (zombie prevention)"
                state = AdaptivePipelineState.BLOCKED
                break

            if not iter_ctx.check_cost_budget():
                logger.error(f"Task {task.id} exceeded cost budget")
                iter_ctx.block_reason = f"Exceeded cost budget (${iter_ctx.max_token_budget})"
                state = AdaptivePipelineState.BLOCKED
                break

            # Record transition
            old_state = state
            iter_ctx.current_state = state
            iter_ctx.save_checkpoint()

            if state == AdaptivePipelineState.PLAN:
                state, ctx = self._state_plan(task, iter_ctx)
                iter_ctx.record_transition(old_state, state)

            elif state == AdaptivePipelineState.DEV:
                state, tdd_result, last_error = self._state_dev(ctx, iter_ctx)
                iter_ctx.record_transition(old_state, state)

            elif state == AdaptivePipelineState.REVIEW:
                state, qa_result, last_error = self._state_review(ctx, iter_ctx, tdd_result)
                iter_ctx.record_transition(old_state, state)
                if state == AdaptivePipelineState.FINISH:
                    state = AdaptivePipelineState.VERIFY


            elif state == AdaptivePipelineState.VERIFY:
                state, verify_result, last_error = self._state_verify(ctx, iter_ctx, tdd_result)
                iter_ctx.record_transition(old_state, state)
            elif state == AdaptivePipelineState.DECIDE:
                state = self._state_decide(iter_ctx)
                iter_ctx.record_transition(old_state, state)

            elif state == AdaptivePipelineState.FINISH:
                state, merge_result, last_error = self._state_finish(ctx, iter_ctx, tdd_result=tdd_result)
                iter_ctx.record_transition(old_state, state)

        # Terminal state handling
        if state == AdaptivePipelineState.COMPLETE:
            iter_ctx.clear_checkpoint()
            return ExecutionResult(
                success=True,
                task_id=task.id,
                stage_reached="complete",
                tdd_result=tdd_result,
                qa_result=qa_result,
                merge_result=merge_result,
            )
        else:
            # BLOCKED
            iter_ctx.save_checkpoint()  # Preserve for manual recovery
            return ExecutionResult(
                success=False,
                task_id=task.id,
                stage_reached=iter_ctx.current_state.lower(),
                error=iter_ctx.block_reason or last_error,
                tdd_result=tdd_result,
                qa_result=qa_result,
            )

    def _state_plan(
        self,
        task: TaskModel,
        iter_ctx: "IterationContext",
    ) -> tuple[str, Optional[ExecutionContext]]:
        """PLAN state: Prepare task execution.

        Creates worktree, TDD runner, and execution context.

        Returns:
            Tuple of (next_state, ExecutionContext).
        """
        from orchestrator.context import IterationContext

        iter_ctx.attempt_number += 1
        logger.info(f"PLAN: Starting attempt {iter_ctx.attempt_number} for {task.id}")

        # Create TDD runner
        tdd_runner = None
        if self.tdd_runner_factory:
            tdd_runner = self.tdd_runner_factory(
                worktree_manager=self.worktree_manager,
                dispatcher=self.dispatcher,
            )

        # Create execution context
        ctx = ExecutionContext(
            task=task,
            worktree_path=None,
            branch_name="",
            dispatcher=self.dispatcher,
            config=self.config,
            queue_path=self.queue_path,
            northstar_path=self.northstar_path,
            worktree_manager=self.worktree_manager,
            tdd_runner=tdd_runner,
            qa_agent=self.qa_agent,
            memory_agent=self.memory_agent,
            metrics=self.metrics,
            watchdog=self.watchdog,
            skip_qa=self.skip_qa,
            skip_dna=self.skip_dna,
        )

        # Stage 0: Preflight checks
        success, error = stage_preflight_checks(ctx)
        if not success:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, None

        # Create worktree
        ctx, error = stage_create_worktree(ctx, attempt=iter_ctx.attempt_number)
        if error:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, None

        # Run seed command if configured
        ctx, error = stage_run_seed_command(ctx)
        if error:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, None

        # Generate brownfield context (ADR-010, non-blocking)
        ctx, _ = stage_generate_brownfield_context(ctx)

        # Check dependencies
        ctx, error = stage_check_dependencies(ctx)
        if error:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, None

        # Resolve context (ADR-018)
        ctx, error = stage_resolve_context(ctx)
        if error:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, None

        # Validate secrets (ADR-018)
        inbox_path = self.config.get("inbox_path", ".claude/PM/INBOX.md")
        inbox_writer = InboxWriter(inbox_path) if inbox_path else None
        ctx, error = stage_validate_secrets(ctx, inbox_writer)
        if error:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, None

        # If using "search" strategy, enrich context with SSoT
        if iter_ctx.current_strategy == "search":
            self._enrich_with_ssot(iter_ctx, task.description)

        return AdaptivePipelineState.DEV, ctx

    def _state_dev(
        self,
        ctx: Optional[ExecutionContext],
        iter_ctx: "IterationContext",
    ) -> tuple[str, Optional["CycleResult"], Optional[str]]:
        """DEV state: Run TDD cycle.

        Returns:
            Tuple of (next_state, CycleResult, error).
        """
        if ctx is None:
            return AdaptivePipelineState.BLOCKED, None, "No execution context"

        logger.info(f"DEV: Running TDD with strategy '{iter_ctx.current_strategy}'")

        # Build feedback prompt from iteration context
        feedback = iter_ctx.build_feedback_prompt() if iter_ctx.attempt_number > 1 else None

        try:
            # Run TDD with feedback
            tdd_result, error = self._run_tdd_with_feedback(ctx, feedback)

            if error:
                # Record error in context
                iter_ctx.add_tdd_error(error, phase="tdd")
                return AdaptivePipelineState.DECIDE, None, error

            # Verify artifacts (ADR-017)
            if not ctx.skip_verify:
                success, verify_error, rejection = stage_verify(ctx, tdd_result=tdd_result)
                if not success:
                    # ADR-015: Pass structured verification feedback to DECIDE/DEV
                    feedback = rejection.format_for_retry() if rejection else verify_error
                    iter_ctx.add_tdd_error(feedback, phase="verify")
                    return AdaptivePipelineState.DECIDE, None, verify_error

            return AdaptivePipelineState.REVIEW, tdd_result, None

        except Exception as e:
            error_msg = str(e)
            iter_ctx.add_tdd_error(error_msg, phase="tdd")
            return AdaptivePipelineState.DECIDE, None, error_msg

    def _run_tdd_with_feedback(
        self,
        ctx: ExecutionContext,
        feedback: Optional[str],
    ) -> tuple[Optional["CycleResult"], Optional[str]]:
        """Run TDD cycle with optional feedback from previous attempts."""
        if ctx.tdd_runner is None:
            return None, "TDDRunner not configured"

        task = ctx.task
        if not task.files:
            return None, f"Task {task.id} has no files specified"

        target_file = task.files[0]
        test_filename = None
        if len(task.files) > 1:
            candidate = task.files[1]
            if "test_" in candidate or "_test" in candidate or ".test." in candidate:
                test_filename = candidate

        try:
            ctx.tdd_runner.start_cycle(
                task_id=task.id,
                task_description=task.description,
                target_file=target_file,
                worktree_path=ctx.worktree_path,
                timeout=task.timeout,
                test_filename=test_filename,
                task=task,  # Pass task for context access (constraints, etc.)
            )

            ctx.tdd_runner.run_red_phase()
            ctx.tdd_runner.run_green_phase(previous_error=feedback)
            result = ctx.tdd_runner.finish_cycle(skip_refactor=False, skip_merge=True)

            return result, None

        except Exception as e:
            if ctx.tdd_runner:
                try:
                    ctx.tdd_runner.abort_cycle()
                except Exception:
                    pass
            return None, str(e)

    def _state_review(
        self,
        ctx: Optional[ExecutionContext],
        iter_ctx: "IterationContext",
        tdd_result: Optional["CycleResult"],
    ) -> tuple[str, Optional["ReviewResult"], Optional[str]]:
        """REVIEW state: QA review of code.

        Returns:
            Tuple of (next_state, ReviewResult, error).
        """
        if ctx is None or tdd_result is None:
            return AdaptivePipelineState.DECIDE, None, "Missing context or TDD result"

        if self.qa_agent is None:
            # Check if QA skip was explicitly requested
            if self.skip_qa:
                return AdaptivePipelineState.FINISH, None, None
            # No QA agent and no explicit skip - configuration error
            raise ConfigurationError(
                "QA agent required when skip_qa=False. Either provide qa_agent or set skip_qa=True."
            )

        logger.info(f"REVIEW: QA reviewing attempt {iter_ctx.attempt_number}")

        try:
            qa_result, error = stage_qa_review(ctx, tdd_result)

            if error:
                # Parse QA rejection for context
                self._record_qa_rejection(iter_ctx, error, qa_result)
                return AdaptivePipelineState.DECIDE, qa_result, error

            return AdaptivePipelineState.FINISH, qa_result, None

        except Exception as e:
            return AdaptivePipelineState.DECIDE, None, str(e)

    def _record_qa_rejection(
        self,
        iter_ctx: "IterationContext",
        error: str,
        qa_result: Optional["ReviewResult"],
    ) -> None:
        """Record QA rejection in iteration context."""
        issues = [error]
        category = "unknown"

        # Try to extract category from structured result
        if qa_result:
            # Use decision agent to classify
            from orchestrator.decision import Decision
            from orchestrator.context import QARejection

            from datetime import datetime

            rejection = QARejection(
                attempt=iter_ctx.attempt_number,
                issues=[error],
                category="unknown",
                timestamp=datetime.now(),
            )
            decision = self.qa_decision_agent.decide(iter_ctx, rejection)
            category = decision.name.lower() if hasattr(decision, "name") else "logic"

        iter_ctx.add_qa_rejection(issues=issues, category=category)

    def _state_decide(
        self,
        iter_ctx: "IterationContext",
    ) -> str:
        """DECIDE state: Route based on failure.

        Uses decision agents to determine next action:
        - RETRY with current strategy
        - RETRY with escalated strategy (search → simplify)
        - BLOCK if all strategies exhausted

        Returns:
            Next state (PLAN for retry, BLOCKED for terminal).
        """
        logger.info(f"DECIDE: Evaluating failure at attempt {iter_ctx.attempt_number}")

        # Check for regression (ping-pong)
        if iter_ctx.tdd_errors:
            last_error = iter_ctx.tdd_errors[-1].error
            if iter_ctx.detect_regression(last_error):
                logger.warning("Regression detected - escalating strategy")

        # Check attempt limits
        if iter_ctx.attempt_number >= iter_ctx.max_attempts:
            logger.error(f"Max attempts ({iter_ctx.max_attempts}) exhausted")
            iter_ctx.block_reason = f"Max attempts exhausted after {iter_ctx.attempt_number} tries"
            return AdaptivePipelineState.BLOCKED

        # Use TDD resilience gate for strategy progression
        strategy = self.tdd_resilience.get_strategy(iter_ctx)

        if strategy.name == "block":
            iter_ctx.block_reason = "All retry strategies exhausted"
            return AdaptivePipelineState.BLOCKED

        # Handle simplify strategy (requires human approval per ADR-015)
        if strategy.name == "simplify":
            if not self._check_simplify_approval(iter_ctx):
                iter_ctx.block_reason = "Simplify strategy requires human approval"
                iter_ctx.needs_user_input = True
                return AdaptivePipelineState.BLOCKED

        # Update strategy
        old_strategy = iter_ctx.current_strategy
        iter_ctx.current_strategy = strategy.name
        if strategy.name not in iter_ctx.strategies_tried:
            iter_ctx.strategies_tried.append(strategy.name)

        logger.info(f"Strategy: {old_strategy} → {strategy.name}")

        # Cleanup current worktree before retry
        # (New worktree created in PLAN state)

        return AdaptivePipelineState.PLAN

    def _check_simplify_approval(self, iter_ctx: "IterationContext") -> bool:
        """Check if simplify strategy has been approved.

        Per ADR-015, simplify is EXPERIMENTAL and requires human approval.
        """
        # Check for approval file or flag
        approval_path = Path(".claude/context/simplify_approved.flag")
        if approval_path.exists():
            return True

        # Create approval request for human
        from orchestrator.safeguards import create_approval_request

        request = create_approval_request(iter_ctx, iter_ctx.task)

        # Write to INBOX for HD
        self._write_simplify_request(request)
        return False

    def _write_simplify_request(self, request: str) -> None:
        """Write simplify approval request to INBOX."""
        try:
            inbox_path = Path(self.config.get("inbox_path", ".claude/PM/INBOX.md"))
            if inbox_path.exists():
                from orchestrator.hd import InboxWriter

                writer = InboxWriter(str(inbox_path))
                writer.log(
                    "APPROVAL_NEEDED",
                    "SIMPLIFY strategy approval requested",
                    f"{request}\nApprove via: touch .claude/context/simplify_approved.flag",
                )
        except Exception as e:
            logger.warning(f"Failed to write simplify request: {e}")

    def _enrich_with_ssot(self, iter_ctx: "IterationContext", description: str) -> None:
        """Enrich context with SSoT search results."""
        logger.info("Enriching context with SSoT search")

        try:
            # Extract keywords from error messages
            keywords = []
            for err in iter_ctx.tdd_errors[-3:]:
                extracted = self.ssot_searcher.extract_keywords(err.error)
                keywords.extend(extracted[:5])

            if not keywords:
                keywords = self.ssot_searcher.extract_keywords(description)[:10]

            # Search ADRs
            adr_results = self.ssot_searcher.search_adrs(keywords)
            iter_ctx.relevant_adrs = [r.path for r in adr_results[:3]]

            # Search for similar code patterns
            code_refs = self.skeleton_searcher.find_similar_patterns(description)
            iter_ctx.similar_code = code_refs[:3]

            logger.info(
                f"SSoT enrichment: {len(iter_ctx.relevant_adrs)} ADRs, "
                f"{len(iter_ctx.similar_code)} code refs"
            )

        except Exception as e:
            logger.warning(f"SSoT enrichment failed (non-fatal): {e}")

    def _state_verify(
        self, ctx: ExecutionContext, iter_ctx: "IterationContext", tdd_result
    ) -> tuple[str, Optional["VerifyResult"], Optional[str]]:
        """Verify claims with ground-truth checks."""
        from orchestrator.verification.ground_truth import GroundTruthVerifier
        from orchestrator.models.verification import VerifyResult, ClaimResult

        if not ctx or not ctx.worktree_path:
            return AdaptivePipelineState.FINISH, None, None

        # Validate worktree_path is a real path, not a Mock
        worktree_path = ctx.worktree_path
        if not isinstance(worktree_path, (str, Path)):
            return AdaptivePipelineState.FINISH, None, None

        verifier = GroundTruthVerifier(worktree_path=worktree_path)

        # Extract claims from TDD result and task
        claims = self._extract_verification_claims(tdd_result, ctx.task)

        if not claims:
            logger.info(f"Task {ctx.task.id}: No verification claims, skipping")
            return AdaptivePipelineState.FINISH, VerifyResult(
                success=True, reality_rate=1.0, results=[]
            ), None

        # Verify each claim
        results = []
        for claim in claims:
            result = verifier.verify(claim)
            results.append(result)
            logger.info(f"Claim {claim.description}: {'PASS' if result.success else 'FAIL'} ")

        # Calculate reality metric
        passed = sum(1 for r in results if r.success)
        total = len(results)
        reality_rate = passed / total if total > 0 else 1.0

        verify_result = VerifyResult(
            success=reality_rate >= 0.80,
            reality_rate=reality_rate,
            results=results
        )

        if not verify_result.success:
            iter_ctx.verification_failures = verify_result.failed_claims
            return AdaptivePipelineState.DECIDE, verify_result,                 f"Verification failed: {reality_rate:.0%} claims verified"

        return AdaptivePipelineState.FINISH, verify_result, None

    def _extract_verification_claims(self, tdd_result, task) -> list["VerifiableClaim"]:
        """Extract verification claims from TDD result and task."""
        from orchestrator.models.verification import VerifiableClaim
        claims = []

        # If TDD result has explicit claims, use them
        if hasattr(tdd_result, "verifiable_claims") and tdd_result.verifiable_claims:
            claims.extend(tdd_result.verifiable_claims)

        # Auto-generate claims from files
        if hasattr(tdd_result, "impl_file") and tdd_result.impl_file:
            claims.append(VerifiableClaim(
                claim_type="file_exists",
                description=f"Implementation file exists: {tdd_result.impl_file}",
                verification={"path": tdd_result.impl_file}
            ))

        if hasattr(tdd_result, "test_file") and tdd_result.test_file:
            claims.append(VerifiableClaim(
                claim_type="file_exists",
                description=f"Test file exists: {tdd_result.test_file}",
                verification={"path": tdd_result.test_file}
            ))
            claims.append(VerifiableClaim(
                claim_type="test_passes",
                description=f"Tests pass: {tdd_result.test_file}",
                verification={"command": f"pytest {tdd_result.test_file} -v", "cwd": "."}
            ))

        return claims

    def _state_finish(
        self,
        ctx: Optional[ExecutionContext],
        iter_ctx: "IterationContext",
        tdd_result: Optional["CycleResult"] = None,
    ) -> tuple[str, Optional["MergeResult"], Optional[str]]:
        """FINISH state: Merge and update memory.

        Returns:
            Tuple of (next_state, MergeResult, error).
        """
        if ctx is None:
            return AdaptivePipelineState.BLOCKED, None, "No execution context"

        logger.info(f"FINISH: Merging attempt {iter_ctx.attempt_number}")

        # DNA check
        if self.queue_path and self.northstar_path:
            _, error = stage_dna_check(ctx)
            if error:
                iter_ctx.block_reason = error
                return AdaptivePipelineState.BLOCKED, None, error

        # Stage 4.5: Unified Verification (ADR-017)
        if not ctx.skip_verify:
            success, error, rejection = stage_verify(ctx, tdd_result=tdd_result)
            if not success:
                # ADR-017: Verification failures route to DECIDE (not hard-BLOCK)
                logger.warning(f"Verification failed in FINISH state: {error}")
                feedback = rejection.format_for_retry() if rejection else error
                iter_ctx.add_tdd_error(feedback, phase="verify")
                return AdaptivePipelineState.DECIDE, None, error

        # Merge
        merge_result, error = stage_merge(ctx)
        if error:
            iter_ctx.block_reason = error
            return AdaptivePipelineState.BLOCKED, merge_result, error

        # Update memory (non-blocking)
        stage_update_memory(ctx)

        # Wiki sync (non-blocking, ADR-009)
        files_changed = ctx.task.files if ctx.task.files else []
        stage_wiki_sync(ctx, files_changed)

        # Cleanup
        stage_cleanup(ctx)

        return AdaptivePipelineState.COMPLETE, merge_result, None


def _get_phase_id_from_queue(queue_path: str) -> Optional[str]:
    """Extract phase ID from queue.json meta section.

    The queue.json file has a meta.phase field containing the phase ID
    (e.g., "PHASE-011") that was set during planning/atomization.

    Args:
        queue_path: Path to queue.json file.

    Returns:
        Phase ID string if found, None otherwise.
    """
    import json
    try:
        with open(queue_path, "r") as f:
            data = json.load(f)
        return data.get("meta", {}).get("phase")
    except (json.JSONDecodeError, FileNotFoundError, OSError) as e:
        logger.warning(f"Could not extract phase_id from queue: {e}")
        return None


def _update_roadmap_on_phase_complete(
    phase_id: str,
    roadmap_path: str,
) -> bool:
    """Update ROADMAP.yaml when a phase completes.

    ADR-007 Phase 2b: Wires update_roadmap_status() into execution flow.
    This ensures:
    - Phase status changes from "active/pending" to "complete"
    - active_phases list is updated (completed phase removed)
    - Dependent phases become active (if all their dependencies complete)
    - Changelog entry is added

    Args:
        phase_id: Phase ID (e.g., "PHASE-011").
        roadmap_path: Path to ROADMAP.yaml.

    Returns:
        True if ROADMAP was successfully updated, False otherwise.
    """
    try:
        # Note: update_roadmap_status doesn't use dispatcher, so None is safe
        memory_agent = MemoryAgent(dispatcher=None)  # type: ignore[arg-type]
        success = memory_agent.update_roadmap_status(
            phase_id=phase_id,
            new_status="complete",
            roadmap_path=roadmap_path,
        )
        if success:
            logger.info(f"ROADMAP updated: {phase_id} marked complete")
        else:
            logger.warning(f"ROADMAP update failed: phase {phase_id} not found")
        return success
    except Exception as e:
        logger.error(f"Failed to update ROADMAP for {phase_id}: {e}")
        return False


def _prune_completed_phase(queue_manager: QueueManager, phase_source: str) -> int:
    """Remove completed phase tasks from queue.json.

    Called after phase completion notification. Keeps queue.json lean -
    historical data lives in metrics.json.

    Args:
        queue_manager: QueueManager instance for atomic operations.
        phase_source: Source file identifying the phase (e.g., "ADRs/ADR-006.md").

    Returns:
        Number of tasks pruned.
    """
    try:
        queue = queue_manager.load()

        # Find all tasks belonging to this phase
        phase_tasks = [t for t in queue.tasks if t.source_file == phase_source]

        if not phase_tasks:
            logger.debug(f"No tasks found for phase source: {phase_source}")
            return 0

        # Check if ALL phase tasks are in a terminal state (complete or cancelled)
        terminal_statuses = {TaskStatus.COMPLETE, TaskStatus.CANCELLED}
        non_terminal = [t for t in phase_tasks if t.status not in terminal_statuses]

        if non_terminal:
            # Not all tasks are done - cannot prune yet
            logger.debug(
                f"Phase {phase_source} has {len(non_terminal)} non-terminal tasks, skipping prune"
            )
            return 0

        # All tasks are terminal - safe to prune
        task_ids_to_remove = {t.id for t in phase_tasks}
        remaining_tasks = [t for t in queue.tasks if t.id not in task_ids_to_remove]

        # Create updated queue and save atomically
        pruned_count = len(phase_tasks)
        queue.tasks = remaining_tasks
        queue_manager.save(queue)

        logger.info(
            f"Pruned {pruned_count} completed tasks for phase {phase_source} from queue.json"
        )
        return pruned_count

    except Exception as e:
        # Non-fatal - log warning but don't fail execution
        logger.warning(f"Failed to prune completed phase tasks (non-fatal): {e}")
        return 0


def execution_loop(
    queue_path: str,
    config: dict[str, Any],
    pipeline: Optional[TaskPipeline] = None,
    max_tasks: Optional[int] = None,
) -> list[ExecutionResult]:
    """Main execution loop that processes tasks from queue.

    Processes tasks until:
    - No more ready tasks
    - max_tasks limit reached
    - Interrupted

    Note: Caller (main.py) is responsible for calling startup_recovery() before
    invoking execution_loop if recovery is desired.

    Args:
        queue_path: Path to queue.json file.
        config: Configuration dictionary.
        pipeline: Optional TaskPipeline (for testing).
        max_tasks: Optional limit on tasks to process.

    Returns:
        List of ExecutionResult for each processed task.
    """
    queue_manager = QueueManager(queue_path)
    selector = TaskSelector(
        validate_tickets=config.get("validate_tickets", False),
        strict_tickets=config.get("strict_tickets", False),
    )

    # HD Interface: Initialize INBOX writer for HD communication
    inbox_path = config.get("inbox_path", ".claude/PM/INBOX.md")
    northstar_path = config.get("northstar_path")
    inbox_writer = InboxWriter(inbox_path) if inbox_path else None

    # HD Interface: Check for drift at startup
    if northstar_path and inbox_writer:
        queue = queue_manager.load()
        affected = check_for_changes(
            [t.model_dump() for t in queue.tasks],
            northstar_path,
            inbox_writer
        )
        if affected:
            logger.warning(f"HD drift detection: {len(affected)} tasks reset - {affected}")
            # Persist changes to queue file
            for task in queue.tasks:
                if task.id in affected:
                    queue_manager.update_task_status(task.id, TaskStatus.PENDING_REPLAN)

    results: list[ExecutionResult] = []
    tasks_processed = 0

    while True:
        if max_tasks and tasks_processed >= max_tasks:
            logger.info(f"Reached max_tasks limit: {max_tasks}")
            break

        # Load queue and select next task
        queue = queue_manager.load()
        task = selector.get_next_task(queue)

        if task is None:
            logger.info("No more ready tasks")
            break

        logger.info(f"Processing task: {task.id}")

        # Update status to in_progress
        queue_manager.update_task_status(task.id, TaskStatus.IN_PROGRESS)

        # Execute task
        if pipeline:
            result = pipeline.execute(task)
        else:
            # In production, create pipeline with real components
            result = ExecutionResult(
                success=False,
                task_id=task.id,
                stage_reached="init",
                error="Pipeline not configured",
            )

        results.append(result)
        tasks_processed += 1

        # Update final status
        if result.success:
            queue_manager.update_task_status(task.id, TaskStatus.COMPLETE)
            # HD Interface: Update NORTHSTAR checkbox and log to INBOX
            if northstar_path and inbox_writer:
                task_dict = {
                    "id": task.id,
                    "source_file": getattr(task, 'source_file', None)
                }
                on_task_complete(task_dict, northstar_path, inbox_writer)
        else:
            # Update task with error details for diagnosis
            queue_manager.update_task_with_error(
                task.id,
                TaskStatus.BLOCKED,
                error=result.error,
                blocked_stage=result.stage_reached,
            )
            # HD Interface: Log ERROR to INBOX for blocked tasks
            #
            # QUIET MODE PHILOSOPHY:
            # INBOX is for HD-actionable items only. We write ERROR here ONLY after
            # a task is FINALLY blocked (all retries exhausted in TDD cycle).
            # Intermediate retry failures are logged to Python logger (logger.warning)
            # in tdd_cycle.py, NOT to INBOX. This prevents flooding INBOX with noise
            # that HD cannot act upon during automatic retry attempts.
            #
            # Flow: TDD retry 1 fails → logger.warning (internal)
            #       TDD retry 2 fails → logger.warning (internal)
            #       TDD retry 3 fails → logger.warning (internal)
            #       All retries exhausted → task blocked → ERROR to INBOX (HD-actionable)
            if inbox_writer:
                inbox_writer.log(
                    "ERROR",
                    f"Task `{task.id}` blocked at stage `{result.stage_reached}`: {result.error}",
                    "Review error and retry, or escalate to user",
                    user_escalation=True,  # ADR-022: Blocked tasks need user attention
                )

    logger.info(f"Execution loop complete: {tasks_processed} tasks processed")

    # Check for phase completion and update NORTHSTAR checkbox + ROADMAP status
    if northstar_path and inbox_writer:
        queue = queue_manager.load()
        # Check if ALL tasks in the queue are complete
        all_complete = all(
            task.status == TaskStatus.COMPLETE
            for task in queue.tasks
        )
        if all_complete and queue.tasks:
            # Get the phase source file from the first task (all share same phase)
            phase_source = queue.tasks[0].source_file
            if phase_source and ("/ADRs/" in phase_source or phase_source.startswith("ADRs/")):
                on_phase_complete(phase_source, northstar_path, inbox_writer)
                logger.info(f"Phase complete: updated NORTHSTAR checkbox for {phase_source}")

                # ADR-007 Phase 2b: Update ROADMAP.yaml status
                phase_id = _get_phase_id_from_queue(queue_path)
                if phase_id:
                    roadmap_path = config.get("roadmap_path", ".claude/PM/SSoT/ROADMAP.yaml")
                    _update_roadmap_on_phase_complete(phase_id, roadmap_path)
                else:
                    logger.warning("Could not extract phase_id from queue - ROADMAP not updated")

                # Prune completed phase tasks from queue.json to keep it lean
                # Historical data is preserved in metrics.json
                pruned = _prune_completed_phase(queue_manager, phase_source)
                if pruned > 0:
                    logger.info(f"Pruned {pruned} completed tasks from queue.json")

    return results


# === ADR-011: Parallel Execution Support ===


@dataclass
class ParallelExecutionConfig:
    """Configuration for parallel task execution (ADR-011).

    Attributes:
        enabled: Whether parallel execution is enabled.
        max_workers: Maximum number of concurrent workers (default: 3).
        timeout_per_task: Default timeout per task in seconds (default: 600).
    """

    enabled: bool = False
    max_workers: int = 3
    timeout_per_task: int = 600


def parallel_execution_loop(
    queue_path: str,
    config: dict[str, Any],
    pipeline: Optional[TaskPipeline] = None,
    max_tasks: Optional[int] = None,
    parallel_config: Optional[ParallelExecutionConfig] = None,
) -> list[ExecutionResult]:
    """ADR-011: Parallel execution loop that respects task dependencies.

    Executes tasks in parallel when their dependencies are satisfied.
    Falls back to sequential execution when parallel_config.enabled is False
    or when all ready tasks have dependencies on in-progress tasks.

    Key Features:
    - Dependency-aware scheduling via DAG resolution
    - Thread-safe queue updates
    - Configurable max parallelism (default: 3)
    - Automatic fallback to sequential for edge cases

    Args:
        queue_path: Path to queue.json file.
        config: Configuration dictionary.
        pipeline: Optional TaskPipeline (for testing).
        max_tasks: Optional limit on tasks to process.
        parallel_config: Parallel execution configuration.

    Returns:
        List of ExecutionResult for each processed task.
    """
    import concurrent.futures
    from orchestrator.dag import DependencyGraph, CyclicDependencyError

    # Default to sequential if parallel not configured
    if parallel_config is None:
        parallel_config = ParallelExecutionConfig(enabled=False)

    if not parallel_config.enabled:
        logger.info("Parallel execution disabled, using sequential loop")
        return execution_loop(queue_path, config, pipeline, max_tasks)

    logger.info(
        f"Starting parallel execution loop (max_workers={parallel_config.max_workers})"
    )

    queue_manager = QueueManager(queue_path)

    # HD Interface: Initialize INBOX writer for HD communication
    inbox_path = config.get("inbox_path", ".claude/PM/INBOX.md")
    northstar_path = config.get("northstar_path")
    inbox_writer = InboxWriter(inbox_path) if inbox_path else None

    # HD Interface: Check for drift at startup
    if northstar_path and inbox_writer:
        queue = queue_manager.load()
        affected = check_for_changes(
            [t.model_dump() for t in queue.tasks],
            northstar_path,
            inbox_writer,
        )
        if affected:
            logger.warning(f"HD drift detection: {len(affected)} tasks reset - {affected}")
            for task in queue.tasks:
                if task.id in affected:
                    queue_manager.update_task_status(task.id, TaskStatus.PENDING_REPLAN)

    results: list[ExecutionResult] = []
    completed_ids: set[str] = set()
    in_progress_ids: set[str] = set()
    tasks_processed = 0

    def execute_task(task: TaskModel) -> ExecutionResult:
        """Execute a single task within a thread."""
        thread_name = f"worker-{task.id[:8]}"
        logger.info(f"[{thread_name}] Starting task: {task.id}")

        # Update status to in_progress (thread-safe per ADR-011)
        queue_manager.update_task_status(task.id, TaskStatus.IN_PROGRESS)

        if pipeline:
            result = pipeline.execute(task)
        else:
            result = ExecutionResult(
                success=False,
                task_id=task.id,
                stage_reached="init",
                error="Pipeline not configured",
            )

        logger.info(f"[{thread_name}] Completed task: {task.id} (success={result.success})")
        return result

    def handle_result(result: ExecutionResult, task: TaskModel) -> None:
        """Handle task completion, updating queue and NORTHSTAR."""
        nonlocal tasks_processed

        results.append(result)
        tasks_processed += 1
        in_progress_ids.discard(result.task_id)

        if result.success:
            completed_ids.add(result.task_id)
            queue_manager.update_task_status(result.task_id, TaskStatus.COMPLETE)

            # HD Interface: Update NORTHSTAR checkbox
            if northstar_path and inbox_writer:
                task_dict = {
                    "id": task.id,
                    "source_file": getattr(task, "source_file", None),
                }
                on_task_complete(task_dict, northstar_path, inbox_writer)
        else:
            queue_manager.update_task_with_error(
                result.task_id,
                TaskStatus.BLOCKED,
                error=result.error,
                blocked_stage=result.stage_reached,
            )
            if inbox_writer:
                inbox_writer.log(
                    "ERROR",
                    f"Task `{task.id}` blocked at stage `{result.stage_reached}`: {result.error}",
                    "Review error and retry, or escalate to user",
                    user_escalation=True,
                )

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=parallel_config.max_workers,
        thread_name_prefix="hc-parallel",
    ) as executor:
        futures: dict[concurrent.futures.Future, TaskModel] = {}

        while True:
            if max_tasks and tasks_processed >= max_tasks:
                logger.info(f"Reached max_tasks limit: {max_tasks}")
                break

            # Load fresh queue state
            queue = queue_manager.load()

            # Update completed_ids from queue (in case of external changes)
            for task in queue.tasks:
                if task.status == TaskStatus.COMPLETE:
                    completed_ids.add(task.id)

            # Build dependency graph
            try:
                open_tasks = [
                    t for t in queue.tasks
                    if t.status == TaskStatus.OPEN
                ]
                if not open_tasks:
                    # Wait for any in-flight tasks to complete
                    if futures:
                        done, _ = concurrent.futures.wait(
                            futures.keys(),
                            return_when=concurrent.futures.FIRST_COMPLETED,
                        )
                        for future in done:
                            task = futures.pop(future)
                            try:
                                result = future.result()
                                handle_result(result, task)
                            except Exception as e:
                                logger.error(f"Task {task.id} raised exception: {e}")
                                handle_result(
                                    ExecutionResult(
                                        success=False,
                                        task_id=task.id,
                                        stage_reached="parallel",
                                        error=str(e),
                                    ),
                                    task,
                                )
                        continue
                    else:
                        logger.info("No more ready tasks")
                        break

                dag = DependencyGraph(open_tasks)

            except CyclicDependencyError as e:
                logger.error(f"Circular dependency detected: {e}")
                if inbox_writer:
                    inbox_writer.log(
                        "ERROR",
                        f"Circular dependency in queue: {e}",
                        "Review task dependencies and remove cycles",
                        user_escalation=True,
                    )
                break

            # Get tasks ready to execute
            ready_ids = dag.get_ready_tasks(completed_ids, in_progress_ids)

            if not ready_ids:
                # No tasks ready, but some in progress - wait for completion
                if futures:
                    done, _ = concurrent.futures.wait(
                        futures.keys(),
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    for future in done:
                        task = futures.pop(future)
                        try:
                            result = future.result()
                            handle_result(result, task)
                        except Exception as e:
                            logger.error(f"Task {task.id} raised exception: {e}")
                            handle_result(
                                ExecutionResult(
                                    success=False,
                                    task_id=task.id,
                                    stage_reached="parallel",
                                    error=str(e),
                                ),
                                task,
                            )
                    continue
                else:
                    # Nothing ready and nothing in progress - deadlock or all done
                    logger.warning("No ready tasks and no tasks in progress")
                    break

            # Limit concurrent submissions
            slots_available = parallel_config.max_workers - len(futures)
            tasks_to_submit = ready_ids[:slots_available]

            task_map = {t.id: t for t in queue.tasks}
            for task_id in tasks_to_submit:
                task = task_map[task_id]
                in_progress_ids.add(task_id)
                future = executor.submit(execute_task, task)
                futures[future] = task
                logger.info(f"Submitted task {task_id} for parallel execution")

            # Wait for at least one to complete before next iteration
            if futures:
                done, _ = concurrent.futures.wait(
                    futures.keys(),
                    timeout=1.0,  # Short timeout to allow checking for new ready tasks
                    return_when=concurrent.futures.FIRST_COMPLETED,
                )
                for future in done:
                    task = futures.pop(future)
                    try:
                        result = future.result()
                        handle_result(result, task)
                    except Exception as e:
                        logger.error(f"Task {task.id} raised exception: {e}")
                        handle_result(
                            ExecutionResult(
                                success=False,
                                task_id=task.id,
                                stage_reached="parallel",
                                error=str(e),
                            ),
                            task,
                        )

        # Wait for any remaining in-flight tasks
        for future in concurrent.futures.as_completed(futures):
            task = futures[future]
            try:
                result = future.result()
                handle_result(result, task)
            except Exception as e:
                logger.error(f"Task {task.id} raised exception: {e}")
                handle_result(
                    ExecutionResult(
                        success=False,
                        task_id=task.id,
                        stage_reached="parallel",
                        error=str(e),
                    ),
                    task,
                )

    logger.info(f"Parallel execution loop complete: {tasks_processed} tasks processed")

    # Check for phase completion and update NORTHSTAR checkbox + ROADMAP status
    if northstar_path and inbox_writer:
        queue = queue_manager.load()
        all_complete = all(
            task.status == TaskStatus.COMPLETE for task in queue.tasks
        )
        if all_complete and queue.tasks:
            phase_source = queue.tasks[0].source_file
            if phase_source and (
                "/ADRs/" in phase_source or phase_source.startswith("ADRs/")
            ):
                on_phase_complete(phase_source, northstar_path, inbox_writer)
                logger.info(f"Phase complete: updated NORTHSTAR checkbox for {phase_source}")

                # ADR-007 Phase 2b: Update ROADMAP.yaml status
                phase_id = _get_phase_id_from_queue(queue_path)
                if phase_id:
                    roadmap_path = config.get("roadmap_path", ".claude/PM/SSoT/ROADMAP.yaml")
                    _update_roadmap_on_phase_complete(phase_id, roadmap_path)
                else:
                    logger.warning("Could not extract phase_id from queue - ROADMAP not updated")

                pruned = _prune_completed_phase(queue_manager, phase_source)
                if pruned > 0:
                    logger.info(f"Pruned {pruned} completed tasks from queue.json")

    return results
