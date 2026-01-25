import logging
from typing import Tuple, Optional, List
from pathlib import Path
from orchestrator.models.verification import ClaimSet, ClaimResult
from orchestrator.verification.verifier_agent import VerifierAgent
from orchestrator.verification.checklist import ChecklistGenerator
from orchestrator.verification.metrics import RealityTracker, RealityMetricResult
from orchestrator.verification.rejection import VerificationRejection
from orchestrator.verification.integration import IntegrationVerifier, IntegrationResult
# ADR-020: Central verification routing for different verification types
from orchestrator.verification.verifier import (
    route_verification,
    VALID_VERIFICATION_TYPES,
    to_claim_result,
)

logger = logging.getLogger(__name__)

class VerifyStage:
    '''Unified verification stage per ADR-017.
    
    Replaces:
    - stage_verify_artifacts() - basic file/syntax checks
    - stage_run_verification() - arbitrary verification commands
    
    New approach:
    1. Extract claims from TDD result and task spec
    2. Generate checklist
    3. Run VerifierAgent to verify each claim
    4. Calculate Reality Metric
    5. Return PASS/WARN/BLOCK based on thresholds
    '''
    
    def __init__(
        self,
        workdir: str = '.',
        metrics_path: str = '.claude/metrics.json',
        pass_threshold: float = 0.95,
        warn_threshold: float = 0.80,
    ):
        self.workdir = workdir
        self.verifier = VerifierAgent(workdir=workdir)
        self.checklist_gen = ChecklistGenerator()
        self.reality_tracker = RealityTracker(metrics_path=metrics_path)
        self.pass_threshold = pass_threshold
        self.warn_threshold = warn_threshold

    def run(
        self,
        task_id: str,
        tdd_result: Optional[object] = None,
        task_spec: Optional[object] = None,
        timeout: int = 120,
    ) -> Tuple[bool, Optional[str], RealityMetricResult, List[ClaimResult]]:
        '''Run the verification stage. 
        
        Returns:
            Tuple of (success, error_message, reality_metric, results)
            - success: True if verdict is PASS or WARN
            - error_message: Error details if BLOCK
            - reality_metric: The calculated metric
            - results: List of individual claim results
        '''
        # 1. Build ClaimSet from available sources
        claim_set = self._build_claims(task_id, tdd_result, task_spec)
        
        if not claim_set.claims:
            logger.warning(f'No claims to verify for task {task_id}')
            metric = RealityMetricResult(
                score=1.0, total_claims=0, verified=0, failed=0,
                unable_to_verify=0, verdict='PASS'
            )
            return True, None, metric, []
        
        # 2. Generate checklist (for logging/debugging)
        checklist = self.checklist_gen.generate(claim_set)
        logger.debug(f'Verification checklist:\n{checklist}')
        
        # 3. Run verifier
        logger.info(f'Verifying {len(claim_set.claims)} claims for task {task_id}')
        results = self.verifier.verify_claims(claim_set, timeout=timeout)
        
        # 4. Calculate Reality Metric
        metric = self.reality_tracker.calculate(results)
        
        # 5. Record metric
        self.reality_tracker.record(task_id, metric)
        
        # 6. Log results
        self._log_results(task_id, results, metric)
        
        # 7. Determine success based on verdict
        if metric.verdict == 'BLOCK':
            failed_count = sum(1 for r in results if not r.success)
            error_msg = f'Reality Metric BLOCK ({metric.percentage:.1f}%): {failed_count} claims failed'
            return False, error_msg, metric, results
        
        return True, None, metric, results

    def _build_claims(
        self,
        task_id: str,
        tdd_result: Optional[object],
        task_spec: Optional[object],
    ) -> ClaimSet:
        '''Build ClaimSet from TDD result and task spec.'''
        claims = []
        
        if tdd_result:
            tdd_claims = ClaimSet.from_tdd_result(tdd_result, task_id)
            claims.extend(tdd_claims.claims)
        
        if task_spec:
            spec_claims = ClaimSet.from_task_spec(task_spec)
            claims.extend(spec_claims.claims)
        
        return ClaimSet(claims=claims, source_task=task_id)

    def _log_results(
        self,
        task_id: str,
        results: List[ClaimResult],
        metric: RealityMetricResult,
    ) -> None:
        '''Log verification results.'''
        logger.info(f'Verification complete for {task_id}:')
        logger.info(f'  Score: {metric.percentage:.1f}% ({metric.verdict})')
        logger.info(f'  Claims: {metric.total_claims} total, {metric.verified} verified, {metric.failed} failed')
        
        for result in results:
            status_icon = '✓' if result.success else '✗'
            logger.debug(f'  {status_icon} {result.claim.description}')

def _run_task_verifications(
    ctx,
    worktree_path: Optional[Path] = None,
) -> Tuple[List[ClaimResult], List[str]]:
    """Run task-specific verifications using route_verification (ADR-020).

    Tasks can specify custom verification requirements in task.verification field.
    Supports: command, script, schema, lint, manual, llm verification types.

    Args:
        ctx: ExecutionContext with task spec
        worktree_path: Optional worktree path for command execution

    Returns:
        Tuple of (claim_results, error_messages)
    """
    results: List[ClaimResult] = []
    errors: List[str] = []

    task = getattr(ctx, 'task', None)
    if not task:
        return results, errors

    # Check for task.verification specifications (ADR-020)
    verifications = getattr(task, 'verification', None) or getattr(task, 'verifications', None)
    if not verifications:
        # Also check constraints for legacy format
        constraints = getattr(task, 'constraints', None) or {}
        if isinstance(constraints, dict):
            verifications = constraints.get('verification', [])

    if not verifications:
        return results, errors

    # Normalize to list
    if isinstance(verifications, dict):
        verifications = [verifications]
    elif not isinstance(verifications, list):
        verifications = []

    logger.info(f"Running {len(verifications)} task-specific verifications (ADR-020)")

    for v_spec in verifications:
        if not isinstance(v_spec, dict):
            continue

        v_type = v_spec.get('type', 'command')
        if v_type not in VALID_VERIFICATION_TYPES:
            logger.warning(f"Unknown verification type: {v_type}, skipping")
            continue

        try:
            # Route to appropriate verifier
            v_result = route_verification(
                verification_type=v_type,
                spec=v_spec,
                context={'task_id': task.id},
                worktree_path=worktree_path,
            )

            # Convert to ClaimResult for unified tracking
            description = v_spec.get('description') or v_spec.get('name') or f"{v_type} verification"
            claim_result = to_claim_result(v_result, description)
            results.append(claim_result)

            if not v_result.success:
                errors.append(f"{v_type}: {v_result.error_message}")
                logger.warning(f"Verification failed - {v_type}: {v_result.error_message}")
            else:
                logger.debug(f"Verification passed - {v_type}: {description}")

        except Exception as e:
            logger.error(f"Error running {v_type} verification: {e}")
            errors.append(f"{v_type}: {str(e)}")

    return results, errors


def stage_verify(
    ctx,
    tdd_result: Optional[object] = None,
) -> Tuple[bool, Optional[str], Optional[VerificationRejection]]:
    '''Pipeline-compatible wrapper for VerifyStage.

    Use this function as replacement for stage_verify_artifacts() in execution.py.

    ADR-020: Now includes task-specific verification routing via route_verification().

    Returns:
        Tuple of (success, error_message, rejection)
    '''
    # Handle None ctx gracefully
    if ctx is None:
        return True, None, None

    # Get worktree path for verifications
    worktree_path = getattr(ctx, 'worktree_path', None)
    if worktree_path:
        worktree_path = Path(worktree_path)

    stage = VerifyStage(
        workdir=str(worktree_path) if worktree_path else '.',
        metrics_path='.claude/metrics.json',
    )

    task_id = getattr(ctx, 'task', None).id if hasattr(ctx, 'task') and ctx.task else 'unknown'

    success, error, metric, results = stage.run(
        task_id=task_id,
        tdd_result=tdd_result,
        task_spec=getattr(ctx, 'task', None),
    )

    # ADR-020: Run task-specific verifications via route_verification
    task_verification_results, task_verification_errors = _run_task_verifications(
        ctx, worktree_path
    )
    if task_verification_results:
        results.extend(task_verification_results)
        # Recalculate metric with new results
        metric = stage.reality_tracker.calculate(results)
        stage.reality_tracker.record(task_id, metric)

    if task_verification_errors:
        # Append task verification errors to overall error
        combined_errors = task_verification_errors
        if error:
            combined_errors = [error] + combined_errors
        error = "; ".join(combined_errors)
        success = False  # Task verifications failed

    rejection = None
    if not success:
        failed_claims = [r.claim.description for r in results if not r.success]
        rejection = VerificationRejection(
            task_id=task_id,
            reason=error or "Unknown verification failure",
            failed_claims=failed_claims,
            reality_score=metric.score,
        )

    # Integration verification: check new code is wired into execution path
    integration_result = _run_integration_check(ctx, tdd_result)
    if integration_result and integration_result.orphans:
        orphan_symbols = [f"{o['symbol']} in {o['file']}" for o in integration_result.orphans]
        logger.warning(f"Integration check found orphan symbols (not blocking): {orphan_symbols}")

    return success, error, rejection


def _run_integration_check(
    ctx,
    tdd_result: Optional[object] = None,
) -> Optional[IntegrationResult]:
    """Run integration verification on changed files.

    Checks that new code is connected to execution path via imports/calls.
    Logs warnings for orphans but does not block (for now).

    Args:
        ctx: ExecutionContext with worktree_path and task
        tdd_result: Optional TDD result with changed files info

    Returns:
        IntegrationResult or None if check couldn't run
    """
    try:
        # Get project root from context
        worktree_path = getattr(ctx, 'worktree_path', None)
        if not worktree_path:
            config = getattr(ctx, 'config', {})
            worktree_path = config.get('project_root', '.')

        project_root = Path(worktree_path)

        # Collect changed files from task.files or tdd_result
        changed_files: List[Path] = []

        # Primary source: task.files
        task = getattr(ctx, 'task', None)
        if task and hasattr(task, 'files') and task.files:
            for f in task.files:
                file_path = Path(f)
                if not file_path.is_absolute():
                    file_path = project_root / f
                if file_path.suffix == '.py':
                    changed_files.append(file_path)

        # Secondary source: tdd_result.green_result.impl_path
        if tdd_result and not changed_files:
            green_result = getattr(tdd_result, 'green_result', None)
            if green_result:
                impl_path = getattr(green_result, 'impl_path', None)
                if impl_path:
                    file_path = Path(impl_path)
                    if file_path.suffix == '.py':
                        changed_files.append(file_path)

        if not changed_files:
            logger.debug("No Python files to check for integration")
            return None

        # Run integration verification
        verifier = IntegrationVerifier(project_root)
        result = verifier.verify_integration(changed_files)

        logger.info(
            f"Integration check: {len(result.connected)} connected, "
            f"{len(result.orphans)} orphans"
        )

        return result

    except Exception as e:
        logger.warning(f"Integration check failed (non-blocking): {e}")
        return None