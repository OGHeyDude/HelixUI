"""GO/BLOCKED flow controller for H-Claude planning.

Routes planning flow based on Strategist output:
- GO -> Proceed to Atomizer
- BLOCKED -> Print report, request user input
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

from orchestrator.planning.strategist import StrategistResult
from orchestrator.planning.atomizer import AtomizerResult


class FlowStatus(Enum):
    """Status of the planning flow."""
    GO = "GO"
    BLOCKED = "BLOCKED"
    ERROR = "ERROR"


@dataclass
class FlowDecision:
    """Decision from the flow controller.

    Attributes:
        status: GO, BLOCKED, or ERROR
        proceed_to_atomizer: Whether to proceed with Atomizer
        message: Status message for user
        report_path: Path to blocker report if BLOCKED
        brief: Strategic brief if GO
    """
    status: FlowStatus
    proceed_to_atomizer: bool
    message: str
    report_path: Optional[str] = None
    brief: Optional[dict] = None


def evaluate_strategist_result(
    result: StrategistResult,
    output_dir: str = ".claude/PM/TEMP",
) -> FlowDecision:
    """Evaluate Strategist result and decide flow direction.

    Args:
        result: StrategistResult from strategist invocation
        output_dir: Directory for output files

    Returns:
        FlowDecision with routing information
    """
    if result.status == "GO":
        return FlowDecision(
            status=FlowStatus.GO,
            proceed_to_atomizer=True,
            message=f"Phase validated. Proceeding to task decomposition. ({result.latency_ms}ms)",
            brief=result.brief,
        )

    elif result.status == "BLOCKED":
        # Save blocker report
        report_path = None
        if result.report:
            report_file = Path(output_dir) / "BLOCKER_REPORT.md"
            report_file.parent.mkdir(parents=True, exist_ok=True)
            report_file.write_text(result.report)
            report_path = str(report_file)

        return FlowDecision(
            status=FlowStatus.BLOCKED,
            proceed_to_atomizer=False,
            message="Phase blocked. User input required.",
            report_path=report_path,
        )

    else:
        return FlowDecision(
            status=FlowStatus.ERROR,
            proceed_to_atomizer=False,
            message=f"Unknown Strategist status: {result.status}",
        )


def format_blocker_message(decision: FlowDecision) -> str:
    """Format a user-friendly message for blocked phases.

    Args:
        decision: FlowDecision with BLOCKED status

    Returns:
        Formatted message string
    """
    lines = [
        "=" * 60,
        "PHASE BLOCKED - User Input Required",
        "=" * 60,
        "",
    ]

    if decision.report_path:
        lines.append(f"Blocker report saved to: {decision.report_path}")
        lines.append("")
        lines.append("Review the report and answer the questions, then re-run:")
        lines.append("  /think-tank --plan <PHASE-ID>")
    else:
        lines.append("The Strategist identified issues that need resolution.")
        lines.append("Check the output for details.")

    lines.append("")
    lines.append("=" * 60)

    return "\n".join(lines)


def format_go_message(decision: FlowDecision, phase_name: str) -> str:
    """Format a user-friendly message for GO status.

    Args:
        decision: FlowDecision with GO status
        phase_name: Name of the phase

    Returns:
        Formatted message string
    """
    lines = [
        "=" * 60,
        f"PHASE VALIDATED: {phase_name}",
        "=" * 60,
        "",
        decision.message,
        "",
    ]

    if decision.brief:
        # Show key info from brief
        risks = decision.brief.get("risks", [])
        decisions = decision.brief.get("decisions_made", [])

        if risks:
            lines.append(f"Risks identified: {len(risks)}")
            for risk in risks[:3]:
                lines.append(f"  - [{risk.get('severity', 'UNKNOWN')}] {risk.get('description', '')[:50]}")

        if decisions:
            lines.append(f"Technical decisions made: {len(decisions)}")

        lines.append("")

    lines.append("Proceeding to Atomizer for task decomposition...")
    lines.append("=" * 60)

    return "\n".join(lines)


def route_flow(
    strategist_result: StrategistResult,
    phase_name: str,
    output_dir: str = ".claude/PM/TEMP",
    verbose: bool = True,
) -> FlowDecision:
    """Main routing function for the planning flow.

    Args:
        strategist_result: Result from Strategist invocation
        phase_name: Name of the phase being planned
        output_dir: Directory for output files
        verbose: Whether to print status messages

    Returns:
        FlowDecision with routing information
    """
    decision = evaluate_strategist_result(strategist_result, output_dir)

    if verbose:
        if decision.status == FlowStatus.GO:
            print(format_go_message(decision, phase_name))
        elif decision.status == FlowStatus.BLOCKED:
            print(format_blocker_message(decision))
        else:
            print(f"ERROR: {decision.message}")

    return decision


def should_proceed(decision: FlowDecision) -> bool:
    """Check if the flow should proceed to Atomizer.

    Args:
        decision: FlowDecision to check

    Returns:
        True if should proceed, False otherwise
    """
    return decision.status == FlowStatus.GO and decision.proceed_to_atomizer
