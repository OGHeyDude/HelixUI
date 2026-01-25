"""H-Conductor: TDD-driven AI orchestration toolkit.

CLI entry point for the orchestrator. Processes tasks from queue.json
using the TDD pipeline.

Usage:
    python main.py --queue queue.json
    python main.py --queue queue.json --dry-run
    python main.py --queue queue.json --single

Exit codes:
    0 - All tasks completed successfully
    1 - Some tasks failed (partial success)
    2 - Fatal error (exception)
"""

import argparse
import logging
import os
import sys
from typing import Any, Optional

from orchestrator.worktree import WorktreeManager, startup_recovery
from orchestrator.dispatcher import ModelDispatcher
from orchestrator.qa_agent import QAAgent
from orchestrator.memory_agent import MemoryAgent
from orchestrator.logging_config import setup_logging
from orchestrator.execution import (
    TaskPipeline,
    AdaptivePipeline,
    ExecutionResult,
    execution_loop,
    parallel_execution_loop,
    ParallelExecutionConfig,
)
from orchestrator.tdd_cycle import TDDFullCycleRunner
from orchestrator.task_selector import TaskSelector
from orchestrator.queue_manager import QueueManager
from orchestrator.observability import MetricsCollector, Watchdog

logger = logging.getLogger(__name__)


def create_pipeline(
    config: dict[str, Any],
    metrics: Optional[MetricsCollector] = None,
    watchdog: Optional[Watchdog] = None,
) -> AdaptivePipeline:
    """Create an AdaptivePipeline with all components configured (ADR-015).

    Args:
        config: Configuration dictionary containing:
            - repo_path: Path to git repository
            - queue_path: Path to queue.json
            - northstar_path: Path to NORTHSTAR.md
            - context_path: Path to context.yaml
        metrics: Optional MetricsCollector for observability.
        watchdog: Optional Watchdog for stuck task detection.

    Returns:
        Configured AdaptivePipeline instance with self-healing capabilities.
    """
    repo_path = config.get("repo_path", os.getcwd())

    # Create components
    worktree_manager = WorktreeManager(repo_path)
    # Use longer timeout for TDD operations with large files
    dispatcher = ModelDispatcher(timeout=180.0)
    qa_agent = QAAgent(dispatcher)
    memory_agent = MemoryAgent(dispatcher)

    def tdd_runner_factory(
        worktree_manager: WorktreeManager,
        dispatcher: ModelDispatcher,
    ) -> TDDFullCycleRunner:
        return TDDFullCycleRunner(
            worktree_manager=worktree_manager,
            dispatcher=dispatcher,
            queue_path=config.get("queue_path"),
            northstar_path=config.get("northstar_path"),
        )

    # ADR-015: Use AdaptivePipeline for self-healing execution
    pipeline = AdaptivePipeline(
        worktree_manager=worktree_manager,
        dispatcher=dispatcher,
        qa_agent=qa_agent,
        memory_agent=memory_agent,
        tdd_runner_factory=tdd_runner_factory,
        queue_path=config.get("queue_path"),
        northstar_path=config.get("northstar_path"),
        config=config,
        metrics=metrics,
        watchdog=watchdog,
        skip_qa=config.get("skip_qa", False),
        skip_dna=config.get("skip_dna", False),
        skip_verify=config.get("skip_verify", False),
    )

    return pipeline


def main(args: Optional[list[str]] = None) -> int:
    """CLI entry point for H-Conductor.

    Args:
        args: Command line arguments (uses sys.argv if None).

    Returns:
        Exit code: 0 (success), 1 (partial), 2 (error).
    """
    parser = argparse.ArgumentParser(
        description="H-Conductor: TDD-driven AI orchestration toolkit",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exit codes:
  0  All tasks completed successfully
  1  Some tasks failed (partial success)
  2  Fatal error (exception)

Examples:
  python main.py --queue queue.json
  python main.py --queue queue.json --single
  python main.py --queue queue.json --dry-run
""",
    )

    parser.add_argument(
        "--queue",
        required=True,
        help="Path to queue.json file",
    )

    parser.add_argument(
        "--config",
        help="Path to config file (optional)",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without executing",
    )

    parser.add_argument(
        "--single",
        action="store_true",
        help="Execute single task and exit",
    )

    parser.add_argument(
        "--northstar",
        default=".claude/PM/SSoT/NORTHSTAR.md",
        help="Path to NORTHSTAR.md file",
    )

    parser.add_argument(
        "--context",
        default=".claude/context.yaml",
        help="Path to context.yaml file",
    )

    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging",
    )

    parser.add_argument(
        "--no-strict-tickets",
        dest="strict_tickets",
        action="store_false",
        default=True,
        help="Allow execution despite HIGH severity validation issues (not recommended)",
    )

    parser.add_argument(
        "--skip-ticket-validation",
        action="store_true",
        help="Skip ticket validation entirely",
    )

    parser.add_argument(
        "--parallel",
        action="store_true",
        help="Enable parallel task execution (ADR-011). Executes independent tasks concurrently.",
    )

    parser.add_argument(
        "--max-workers",
        type=int,
        default=3,
        help="Maximum parallel workers when --parallel is enabled (default: 3)",
    )

    parsed = parser.parse_args(args)

    # Setup logging - set env var for verbose mode
    if parsed.verbose:
        os.environ["LOG_LEVEL"] = "DEBUG"
    setup_logging()

    logger.info("H-Conductor starting...")

    # Build config
    config = {
        "repo_path": os.getcwd(),
        "queue_path": parsed.queue,
        "northstar_path": parsed.northstar,
        "context_path": parsed.context,
        "inbox_path": ".claude/PM/INBOX.md",  # HD Interface communication
        "validate_tickets": not parsed.skip_ticket_validation,
        "strict_tickets": parsed.strict_tickets,
        # ADR-011: Parallel execution configuration
        "enable_parallel_execution": parsed.parallel,
        "max_parallel_workers": parsed.max_workers,
    }

    # Dry run mode - just show what would happen
    if parsed.dry_run:
        logger.info("=== DRY RUN MODE ===")

        try:
            queue_manager = QueueManager(parsed.queue)
            queue = queue_manager.load()
            selector = TaskSelector()

            logger.info(f"Queue file: {parsed.queue}")
            logger.info(f"Total tasks: {len(queue.tasks)}")

            task = selector.get_next_task(queue)
            if task:
                logger.info(f"Next task: {task.id} - {task.description}")
            else:
                logger.info("No ready tasks")

            return 0

        except Exception as e:
            logger.error(f"Dry run failed: {e}")
            return 2

    # Execute tasks
    metrics: Optional[MetricsCollector] = None
    watchdog: Optional[Watchdog] = None

    try:
        # Startup recovery
        startup_recovery(config["repo_path"])

        # Initialize observability (ADR-008)
        metrics = MetricsCollector(metrics_path=".claude/metrics.json")
        watchdog = Watchdog(
            inbox_path=config.get("inbox_path", ".claude/PM/INBOX.md"),
            project_root=config["repo_path"],
        )
        logger.info("Observability initialized: MetricsCollector + Watchdog")

        # Create pipeline with observability
        pipeline = create_pipeline(config, metrics=metrics, watchdog=watchdog)

        # Run execution loop
        max_tasks = 1 if parsed.single else None

        # ADR-011: Choose execution mode based on --parallel flag
        if config.get("enable_parallel_execution", False):
            logger.info("=" * 60)
            logger.info("PARALLEL EXECUTION MODE (ADR-011)")
            logger.info(f"Max workers: {config.get('max_parallel_workers', 3)}")
            logger.info("=" * 60)

            parallel_config = ParallelExecutionConfig(
                enabled=True,
                max_workers=config.get("max_parallel_workers", 3),
            )

            try:
                results = parallel_execution_loop(
                    queue_path=parsed.queue,
                    config=config,
                    pipeline=pipeline,
                    max_tasks=max_tasks,
                    parallel_config=parallel_config,
                )
            except Exception as e:
                # Fallback to sequential execution on parallel failure
                logger.warning(
                    f"Parallel execution failed: {e}. Falling back to sequential."
                )
                results = execution_loop(
                    queue_path=parsed.queue,
                    config=config,
                    pipeline=pipeline,
                    max_tasks=max_tasks,
                )
        else:
            # Default: Sequential execution (backward compatible)
            results = execution_loop(
                queue_path=parsed.queue,
                config=config,
                pipeline=pipeline,
                max_tasks=max_tasks,
            )

        # Report results
        success_count = sum(1 for r in results if r.success)
        fail_count = len(results) - success_count

        logger.info("=" * 60)
        logger.info("EXECUTION COMPLETE")
        logger.info("=" * 60)
        logger.info(f"Tasks processed: {len(results)}")
        logger.info(f"  Successful: {success_count}")
        logger.info(f"  Failed: {fail_count}")

        for result in results:
            status = "OK" if result.success else "FAIL"
            logger.info(f"  [{status}] {result.task_id}: {result.stage_reached}")
            if result.error:
                logger.info(f"        Error: {result.error}")

        # Determine exit code
        if fail_count == 0:
            return 0
        elif success_count > 0:
            return 1  # Partial success
        else:
            return 1  # All failed

    except FileNotFoundError as e:
        logger.error(f"File not found: {e}")
        return 2
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
        return 2
    finally:
        # Flush metrics on completion (success or failure)
        if metrics:
            metrics.flush()
            logger.info("Metrics flushed to .claude/metrics.json")


if __name__ == "__main__":
    sys.exit(main())
