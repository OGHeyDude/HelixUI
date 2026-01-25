"""Phase completion suggestion for H-Claude planning.

After a phase completes, suggests the next phase to plan.
Keeps human in the loop for phase transitions.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml


class SuggestionError(Exception):
    """Raised when suggestion generation fails."""
    pass


@dataclass
class PhaseSuggestion:
    """Suggestion for next phase to plan.

    Attributes:
        current_phase: The phase that just completed
        next_phase: Suggested next phase ID
        next_phase_title: Title of the next phase
        command: Full command to run
        message: User-friendly message
    """
    current_phase: str
    next_phase: Optional[str]
    next_phase_title: Optional[str]
    command: Optional[str]
    message: str


def load_roadmap(roadmap_path: str) -> dict:
    """Load and parse ROADMAP.yaml.

    Args:
        roadmap_path: Path to ROADMAP.yaml

    Returns:
        Parsed roadmap dict

    Raises:
        SuggestionError: If roadmap cannot be loaded
    """
    path = Path(roadmap_path)
    if not path.exists():
        raise SuggestionError(f"ROADMAP not found: {roadmap_path}")

    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise SuggestionError(f"Invalid ROADMAP YAML: {e}")


def find_next_phase(roadmap: dict, current_phase_id: str) -> Optional[dict]:
    """Find the next phase after the current one.

    Logic:
    1. Find current phase in roadmap
    2. Look for next phase by sequence
    3. Check dependencies are met

    Args:
        roadmap: Parsed roadmap dict
        current_phase_id: ID of completed phase (e.g., "PHASE-010")

    Returns:
        Next phase dict or None if no next phase
    """
    phases = roadmap.get("phases", [])

    if not phases:
        return None

    # Find current phase index
    current_idx = None
    for i, phase in enumerate(phases):
        if phase.get("id") == current_phase_id:
            current_idx = i
            break

    if current_idx is None:
        return None

    # Look for next non-complete phase
    for i in range(current_idx + 1, len(phases)):
        phase = phases[i]
        status = phase.get("status", "pending")

        if status not in ("complete", "completed", "done"):
            # Check if dependencies are met
            deps = phase.get("dependencies", [])
            all_deps_met = True

            for dep in deps:
                dep_phase = next((p for p in phases if p.get("id") == dep), None)
                if dep_phase:
                    dep_status = dep_phase.get("status", "pending")
                    if dep_status not in ("complete", "completed", "done"):
                        all_deps_met = False
                        break

            if all_deps_met:
                return phase

    return None


def generate_suggestion(
    completed_phase: str,
    roadmap_path: str = ".claude/PM/SSoT/ROADMAP.yaml",
) -> PhaseSuggestion:
    """Generate suggestion for next phase after completion.

    Args:
        completed_phase: ID of the phase that just completed
        roadmap_path: Path to ROADMAP.yaml

    Returns:
        PhaseSuggestion with next steps
    """
    try:
        roadmap = load_roadmap(roadmap_path)
    except SuggestionError:
        return PhaseSuggestion(
            current_phase=completed_phase,
            next_phase=None,
            next_phase_title=None,
            command=None,
            message=f"Phase {completed_phase} complete. Could not load roadmap to suggest next phase.",
        )

    next_phase = find_next_phase(roadmap, completed_phase)

    if next_phase:
        phase_id = next_phase.get("id", "UNKNOWN")
        phase_title = next_phase.get("title", "")
        full_name = f"{phase_id}: {phase_title}" if phase_title else phase_id

        return PhaseSuggestion(
            current_phase=completed_phase,
            next_phase=phase_id,
            next_phase_title=phase_title,
            command=f"/think-tank --plan {phase_id}",
            message=f"Phase {completed_phase} complete.\n\nNext phase: {full_name}\n\nRun: /think-tank --plan {phase_id}",
        )
    else:
        return PhaseSuggestion(
            current_phase=completed_phase,
            next_phase=None,
            next_phase_title=None,
            command=None,
            message=f"Phase {completed_phase} complete.\n\nNo more phases pending in roadmap. Project may be complete!",
        )


def format_completion_message(suggestion: PhaseSuggestion) -> str:
    """Format a user-friendly completion message.

    Args:
        suggestion: PhaseSuggestion to format

    Returns:
        Formatted message string
    """
    lines = [
        "",
        "=" * 60,
        f"Phase {suggestion.current_phase} COMPLETE",
        "=" * 60,
        "",
    ]

    if suggestion.next_phase:
        lines.extend([
            f"Next phase ready: {suggestion.next_phase}",
            f"  Title: {suggestion.next_phase_title or '(untitled)'}",
            "",
            "To continue, run:",
            f"  {suggestion.command}",
            "",
        ])
    else:
        lines.extend([
            "No more phases pending.",
            "",
            "Options:",
            "  - Check ROADMAP.yaml for skipped phases",
            "  - Add new phases with /think-tank --roadmap",
            "  - Review completed work with /hc-glass",
            "",
        ])

    lines.append("=" * 60)
    lines.append("")

    return "\n".join(lines)


def print_completion_suggestion(
    completed_phase: str,
    roadmap_path: str = ".claude/PM/SSoT/ROADMAP.yaml",
) -> PhaseSuggestion:
    """Print completion message and return suggestion.

    Args:
        completed_phase: ID of completed phase
        roadmap_path: Path to ROADMAP.yaml

    Returns:
        PhaseSuggestion that was printed
    """
    suggestion = generate_suggestion(completed_phase, roadmap_path)
    print(format_completion_message(suggestion))
    return suggestion
