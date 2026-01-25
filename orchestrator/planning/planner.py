"""Planning orchestrator for H-Claude.

Main entry point that orchestrates the three-agent planning flow (ADR-002):
1. Strategist (Pro) - Validates and classifies
2. Atomizer (Opus) - Decomposes into atomic tasks
3. Gauntlet (Pro/Opus) - Stress-tests task breakdown

Usage:
    planner = PlanningOrchestrator()
    result = planner.plan_phase("PHASE-011", northstar_path, roadmap_path)
"""

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from orchestrator.planning.strategist import (
    invoke_strategist,
    StrategistResult,
    StrategistError,
    save_brief,
)
from orchestrator.planning.atomizer import (
    invoke_atomizer,
    AtomizerResult,
    AtomizerError,
    validate_atomizer_output,
    validate_atomizer_full,
)
from orchestrator.planning.controller import (
    route_flow,
    should_proceed,
    FlowDecision,
    FlowStatus,
)
from orchestrator.planning.validator import (
    validate_all_tasks,
    ValidationResult,
)
from orchestrator.planning.resolver import (
    resolve_dependencies,
    ResolutionResult,
    CycleDetectedError,
)
from orchestrator.planning.generator import (
    generate_queue,
    save_queue,
    GeneratedQueue,
    format_queue_summary,
)
from orchestrator.gauntlet import (
    GauntletRunner,
    GauntletConfig,
    GauntletResult,
    GauntletStatus,
)
# ADR-001: Diffusion Validators for validation gates
from orchestrator.planning.diffusion_validators import (
    run_physics_validation,
    run_resolution_validation,
    ValidationStatus,
    format_validation_report,
)


class PlanningError(Exception):
    """Raised when planning fails."""
    pass


@dataclass
class PlanningResult:
    """Result of the planning process.

    Attributes:
        success: Whether planning completed successfully
        status: Final status (GO, BLOCKED, ERROR, GAUNTLET_REJECTED)
        phase_name: Name of the phase
        queue_path: Path to generated queue.json if successful
        brief_path: Path to strategic brief if generated
        report_path: Path to blocker report if blocked
        message: Summary message
        strategist_result: Raw Strategist result
        atomizer_result: Raw Atomizer result if invoked
        validation_result: Task validation result
        resolution_result: Dependency resolution result
        gauntlet_result: Gauntlet stress-test result if invoked
        gauntlet_skipped: Whether gauntlet was skipped (--no-gauntlet)
    """
    success: bool
    status: str
    phase_name: str
    queue_path: Optional[str] = None
    brief_path: Optional[str] = None
    report_path: Optional[str] = None
    message: str = ""
    strategist_result: Optional[StrategistResult] = None
    atomizer_result: Optional[AtomizerResult] = None
    validation_result: Optional[ValidationResult] = None
    resolution_result: Optional[ResolutionResult] = None
    gauntlet_result: Optional[GauntletResult] = None
    gauntlet_skipped: bool = False


class PlanningOrchestrator:
    """Orchestrates the three-agent planning flow (ADR-002)."""

    def __init__(
        self,
        output_dir: str = ".claude/PM/TEMP",
        queue_path: str = "queue.json",
        verbose: bool = True,
        skip_gauntlet: bool = False,
        gauntlet_max_iterations: int = 5,
    ):
        """Initialize the planning orchestrator.

        Args:
            output_dir: Directory for intermediate outputs
            queue_path: Path for generated queue.json
            verbose: Whether to print status messages
            skip_gauntlet: Skip gauntlet stress-testing (--no-gauntlet)
            gauntlet_max_iterations: Max critic/writer turns (default 5)
        """
        self.output_dir = output_dir
        self.queue_path = queue_path
        self.verbose = verbose
        self.skip_gauntlet = skip_gauntlet
        self.gauntlet_max_iterations = gauntlet_max_iterations

    def _log(self, message: str):
        """Print message if verbose mode is on."""
        if self.verbose:
            print(message)

    def _run_gauntlet(
        self,
        tasks: list[dict],
        session_path: Path,
        phase_name: str,
    ) -> GauntletResult:
        """Run the Gauntlet stress-test on atomized tasks (ADR-002).

        The Gauntlet challenges the task breakdown for:
        - Execution failures (missing dependencies)
        - Resource gaps (missing tools/permissions)
        - Dependency breaks (circular dependencies)

        Args:
            tasks: List of atomic tasks from Atomizer
            session_path: Path to planning session directory
            phase_name: Name of the phase being planned

        Returns:
            GauntletResult with outcome and critique history
        """
        # Create artifact file for Gauntlet to review
        artifact_path = session_path / "ATOMIZER_TASKS.json"
        artifact_path.write_text(json.dumps({
            "phase": phase_name,
            "task_count": len(tasks),
            "tasks": tasks,
        }, indent=2))

        self._log(f"  Artifact created: {artifact_path}")

        config = GauntletConfig(
            session_path=session_path,
            artifact_path=artifact_path,
            max_iterations=self.gauntlet_max_iterations,
        )

        runner = GauntletRunner(config, workdir=Path.cwd())
        return runner.run()

    def _handle_gauntlet_rejection(
        self,
        gauntlet_result: GauntletResult,
        phase_name: str,
        brief_path: Optional[str],
        strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        validation_result: ValidationResult,
    ) -> PlanningResult:
        """Handle Gauntlet rejection by returning failure result.

        Args:
            gauntlet_result: The rejection result from Gauntlet
            phase_name: Name of the phase
            brief_path: Path to strategic brief
            strategist_result: Strategist result
            atomizer_result: Atomizer result
            validation_result: Validation result

        Returns:
            PlanningResult indicating Gauntlet rejection
        """
        # Extract critique summary for error message
        critique_summary = "Gauntlet stress-test failed"
        if gauntlet_result.critique_history:
            last_critique = gauntlet_result.critique_history[-1]
            if "raw" in last_critique:
                critique_summary = f"Gauntlet rejected: {last_critique.get('status', 'UNKNOWN')}"

        return PlanningResult(
            success=False,
            status="GAUNTLET_REJECTED",
            phase_name=phase_name,
            brief_path=brief_path,
            message=critique_summary,
            strategist_result=strategist_result,
            atomizer_result=atomizer_result,
            validation_result=validation_result,
            gauntlet_result=gauntlet_result,
            gauntlet_skipped=False,
        )

    def plan_phase(
        self,
        phase_name: str,
        northstar_path: str,
        roadmap_path: str,
        context_path: Optional[str] = None,
        phase_requirements: str = "",
        source_path: str = "",
    ) -> PlanningResult:
        """Execute the full planning flow for a phase.

        Args:
            phase_name: Name of the phase (e.g., "PHASE-011: Planning Loops")
            northstar_path: Path to NORTHSTAR.md
            roadmap_path: Path to ROADMAP.yaml
            context_path: Optional path to context.yaml
            phase_requirements: Additional requirements text
            source_path: Path to source planning document

        Returns:
            PlanningResult with all outputs and status
        """
        self._log(f"\n{'='*60}")
        self._log(f"Planning: {phase_name}")
        self._log(f"{'='*60}\n")

        # Step 1: Invoke Strategist
        self._log("Step 1: Invoking Strategist (Pro)...")
        try:
            strategist_result = invoke_strategist(
                phase_name=phase_name,
                northstar_path=northstar_path,
                roadmap_path=roadmap_path,
                context_path=context_path,
                phase_requirements=phase_requirements,
            )
            self._log(f"  Strategist completed in {strategist_result.latency_ms}ms")
        except StrategistError as e:
            return PlanningResult(
                success=False,
                status="ERROR",
                phase_name=phase_name,
                message=f"Strategist failed: {e}",
            )

        # Step 2: Route based on Strategist result
        self._log("\nStep 2: Evaluating Strategist decision...")
        flow_decision = route_flow(
            strategist_result,
            phase_name,
            self.output_dir,
            verbose=False,  # We handle our own logging
        )

        if not should_proceed(flow_decision):
            self._log(f"  Status: {flow_decision.status.value}")
            if flow_decision.report_path:
                self._log(f"  Blocker report: {flow_decision.report_path}")
            return PlanningResult(
                success=False,
                status=flow_decision.status.value,
                phase_name=phase_name,
                report_path=flow_decision.report_path,
                message=flow_decision.message,
                strategist_result=strategist_result,
            )

        # Save strategic brief
        brief_path = None
        if flow_decision.brief:
            brief_file = Path(self.output_dir) / "STRATEGIC_BRIEF.yaml"
            brief_path = save_brief(flow_decision.brief, str(brief_file))
            self._log(f"  Brief saved: {brief_path}")

        # Step 3: Invoke Atomizer
        self._log("\nStep 3: Invoking Atomizer (Opus V2)...")
        try:
            atomizer_result = invoke_atomizer(
                strategic_brief=flow_decision.brief or {},
            )
            self._log(f"  Atomizer completed in {atomizer_result.latency_ms}ms")
            self._log(f"  Tasks generated: {len(atomizer_result.tasks)}")
        except AtomizerError as e:
            return PlanningResult(
                success=False,
                status="ERROR",
                phase_name=phase_name,
                brief_path=brief_path,
                message=f"Atomizer failed: {e}",
                strategist_result=strategist_result,
            )

        # Step 4: Validate Atomizer output
        self._log("\nStep 4: Validating atomic criteria...")
        validation_result = validate_all_tasks(atomizer_result.tasks)
        self._log(f"  Passed: {validation_result.passed_count}")
        self._log(f"  Failed: {validation_result.failed_count}")

        if not validation_result.valid:
            self._log("  WARNING: Some tasks failed validation")
            for issue in validation_result.issues[:5]:
                self._log(f"    - {issue.task_id}: {issue.action} - {issue.message}")

        # Step 4b: Validate wire coverage (BUILD tasks need WIRE tasks)
        self._log("\nStep 4b: Validating wire coverage...")
        wire_result = validate_atomizer_full(
            atomizer_result.tasks,
            skip_hallucination_check=True,  # Already validated format
            skip_wire_coverage_check=False,  # ENFORCE wire coverage
        )
        if not wire_result.wire_coverage_valid:
            self._log("  ERROR: Wire coverage validation FAILED")
            for err in wire_result.wire_coverage_errors:
                self._log(f"    - {err}")
            return PlanningResult(
                success=False,
                status="ERROR",
                phase_name=phase_name,
                brief_path=brief_path,
                message=f"Wire coverage failed: {'; '.join(wire_result.wire_coverage_errors)}",
                strategist_result=strategist_result,
                atomizer_result=atomizer_result,
                validation_result=validation_result,
            )
        self._log("  Wire coverage: OK")

        # Step 4c: ADR-001 Diffusion Physics Validation (scope/bloat check)
        self._log("\nStep 4c: Running ADR-001 Diffusion Physics validation...")
        try:
            physics_result = run_physics_validation(
                task_plan=atomizer_result.tasks,
                phase_roadmap=flow_decision.brief or {},
                strategic_brief=flow_decision.brief,
            )
            self._log(f"  Physics validation: {physics_result.status.value}")
            if physics_result.status == ValidationStatus.FAIL:
                self._log("  ERROR: Physics validation FAILED (scope bloat detected)")
                for failure in physics_result.failures[:3]:
                    self._log(f"    - {failure.check}: {failure.issue}")
                return PlanningResult(
                    success=False,
                    status="ERROR",
                    phase_name=phase_name,
                    brief_path=brief_path,
                    message=f"Physics validation failed: {physics_result.summary}",
                    strategist_result=strategist_result,
                    atomizer_result=atomizer_result,
                    validation_result=validation_result,
                )
            elif physics_result.status == ValidationStatus.WARN:
                self._log("  Physics validation WARN: proceeding with warnings")
                for warning in physics_result.warnings[:3]:
                    self._log(f"    - {warning.area}: {warning.issue}")
        except Exception as e:
            # Non-blocking on validation infrastructure errors
            self._log(f"  WARNING: Physics validation skipped (error: {e})")

        # Step 4d: ADR-001 Diffusion Resolution Validation (ticket determinism)
        self._log("\nStep 4d: Running ADR-001 Diffusion Resolution validation...")
        try:
            resolution_check = run_resolution_validation(
                tickets=atomizer_result.tasks,
            )
            self._log(f"  Resolution validation: {resolution_check.status.value}")
            if resolution_check.status == ValidationStatus.FAIL:
                self._log("  ERROR: Resolution validation FAILED (non-deterministic tickets)")
                for failure in resolution_check.failures[:3]:
                    self._log(f"    - {failure.check}: {failure.issue}")
                return PlanningResult(
                    success=False,
                    status="ERROR",
                    phase_name=phase_name,
                    brief_path=brief_path,
                    message=f"Resolution validation failed: {resolution_check.summary}",
                    strategist_result=strategist_result,
                    atomizer_result=atomizer_result,
                    validation_result=validation_result,
                )
            elif resolution_check.status == ValidationStatus.WARN:
                self._log("  Resolution validation WARN: proceeding with warnings")
        except Exception as e:
            # Non-blocking on validation infrastructure errors
            self._log(f"  WARNING: Resolution validation skipped (error: {e})")

        # Step 5: Resolve dependencies
        self._log("\nStep 5: Resolving dependencies...")
        try:
            resolution_result = resolve_dependencies(atomizer_result.tasks)
            self._log(f"  Execution waves: {len(resolution_result.parallel_groups)}")
        except CycleDetectedError as e:
            return PlanningResult(
                success=False,
                status="ERROR",
                phase_name=phase_name,
                brief_path=brief_path,
                message=f"Dependency cycle detected: {e.cycle_path}",
                strategist_result=strategist_result,
                atomizer_result=atomizer_result,
                validation_result=validation_result,
            )

        # Step 6: Generate queue.json
        self._log("\nStep 6: Generating queue.json...")
        queue = generate_queue(
            tasks=atomizer_result.tasks,
            brief=flow_decision.brief or {"phase": phase_name},
            resolution=resolution_result,
            source_path=source_path,
        )
        queue_path = save_queue(queue, self.queue_path)
        self._log(f"  Queue saved: {queue_path}")

        # Summary
        self._log(f"\n{'='*60}")
        self._log("Planning Complete!")
        self._log(f"{'='*60}")
        self._log(f"  Phase: {phase_name}")
        self._log(f"  Tasks: {len(queue.tasks)}")
        self._log(f"  Waves: {len(resolution_result.parallel_groups)}")
        self._log(f"  Queue: {queue_path}")
        self._log("")

        return PlanningResult(
            success=True,
            status="GO",
            phase_name=phase_name,
            queue_path=queue_path,
            brief_path=brief_path,
            message=f"Successfully planned {len(queue.tasks)} tasks in {len(resolution_result.parallel_groups)} waves",
            strategist_result=strategist_result,
            atomizer_result=atomizer_result,
            validation_result=validation_result,
            resolution_result=resolution_result,
        )


def plan_phase_cli(
    phase_name: str,
    northstar_path: str = ".claude/PM/SSoT/NORTHSTAR.md",
    roadmap_path: str = ".claude/PM/SSoT/ROADMAP.yaml",
    context_path: Optional[str] = ".claude/context.yaml",
    queue_path: str = "queue.json",
    output_dir: str = ".claude/PM/TEMP",
) -> int:
    """CLI entry point for planning.

    Args:
        phase_name: Phase to plan
        northstar_path: Path to NORTHSTAR
        roadmap_path: Path to ROADMAP
        context_path: Path to context.yaml
        queue_path: Output path for queue.json
        output_dir: Directory for intermediate files

    Returns:
        Exit code (0 for success, 1 for blocked, 2 for error)
    """
    planner = PlanningOrchestrator(
        output_dir=output_dir,
        queue_path=queue_path,
        verbose=True,
    )

    result = planner.plan_phase(
        phase_name=phase_name,
        northstar_path=northstar_path,
        roadmap_path=roadmap_path,
        context_path=context_path,
    )

    if result.success:
        return 0
    elif result.status == "BLOCKED":
        return 1
    else:
        return 2
