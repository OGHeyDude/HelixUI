"""Queue.json generator for H-Claude planning.

Formats validated Atomizer output into the queue.json structure
expected by the Orchestrator.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from orchestrator.planning.resolver import ResolutionResult


class GeneratorError(Exception):
    """Raised when queue generation fails."""
    pass


@dataclass
class QueueMeta:
    """Metadata for generated queue.

    Attributes:
        phase: Phase identifier (e.g., "PHASE-011")
        title: Phase title
        created: ISO timestamp
        source: Path to source document
    """
    phase: str
    title: str
    created: str
    source: str


@dataclass
class GeneratedQueue:
    """Result of queue generation.

    Attributes:
        meta: Queue metadata
        tasks: List of task dicts
        json_content: Serialized JSON string
    """
    meta: QueueMeta
    tasks: list[dict]
    json_content: str


def extract_phase_info(brief: dict) -> tuple[str, str]:
    """Extract phase ID and title from strategic brief.

    Args:
        brief: Strategic brief dict

    Returns:
        Tuple of (phase_id, phase_title)
    """
    phase_str = brief.get("phase", "UNKNOWN")

    # Parse "PHASE-011: Planning Loops" format
    if ":" in phase_str:
        parts = phase_str.split(":", 1)
        phase_id = parts[0].strip()
        title = parts[1].strip()
    else:
        phase_id = phase_str
        title = phase_str

    return phase_id, title


def normalize_task(task: dict, phase_id: str) -> dict:
    """Normalize a task dict to standard format.

    Ensures all required fields are present with defaults.

    Args:
        task: Raw task dict
        phase_id: Phase ID for prefix validation

    Returns:
        Normalized task dict
    """
    task_id = task.get("id", "")

    # Ensure ID has proper prefix if missing
    if task_id and not task_id.startswith(("T-", "PL-", "BF-", "UI-", "DEP-")):
        task_id = f"T-{task_id}"

    return {
        "id": task_id,
        "description": task.get("description", ""),
        "goal": task.get("goal", ""),
        "northstar_goal": task.get("northstar_goal", task.get("goal", "")),
        "source_file": task.get("source_file", ""),
        "target_file": task.get("target_file", ""),
        "dependencies": task.get("dependencies", []),
        "status": task.get("status", "open"),
        "priority": task.get("priority", 2),
    }


def reorder_by_resolution(
    tasks: list[dict],
    resolution: ResolutionResult,
) -> list[dict]:
    """Reorder tasks according to dependency resolution.

    Args:
        tasks: List of task dicts
        resolution: Dependency resolution result

    Returns:
        Tasks reordered by execution order
    """
    task_lookup = {t.get("id"): t for t in tasks}

    reordered = []
    for task_id in resolution.execution_order:
        if task_id in task_lookup:
            reordered.append(task_lookup[task_id])

    # Append any tasks not in resolution (shouldn't happen)
    seen = set(resolution.execution_order)
    for task in tasks:
        if task.get("id") not in seen:
            reordered.append(task)

    return reordered


def generate_queue(
    tasks: list[dict],
    brief: dict,
    resolution: Optional[ResolutionResult] = None,
    source_path: str = "",
) -> GeneratedQueue:
    """Generate queue.json content from tasks.

    Args:
        tasks: List of task dicts from Atomizer
        brief: Strategic brief dict
        resolution: Optional dependency resolution for ordering
        source_path: Path to source document

    Returns:
        GeneratedQueue with formatted content
    """
    # Extract phase info
    phase_id, title = extract_phase_info(brief)

    # Create metadata
    meta = QueueMeta(
        phase=phase_id,
        title=title,
        created=datetime.now().strftime("%Y-%m-%d"),
        source=source_path or brief.get("source", ""),
    )

    # Normalize tasks
    normalized = [normalize_task(t, phase_id) for t in tasks]

    # Reorder if resolution provided
    if resolution:
        normalized = reorder_by_resolution(normalized, resolution)

    # Build queue structure
    queue_dict = {
        "meta": {
            "phase": meta.phase,
            "title": meta.title,
            "created": meta.created,
            "source": meta.source,
        },
        "tasks": normalized,
    }

    # Serialize to JSON
    json_content = json.dumps(queue_dict, indent=2)

    return GeneratedQueue(
        meta=meta,
        tasks=normalized,
        json_content=json_content,
    )


def save_queue(queue: GeneratedQueue, output_path: str) -> str:
    """Save generated queue to file.

    Args:
        queue: GeneratedQueue to save
        output_path: Path for output file

    Returns:
        Path to saved file
    """
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(queue.json_content)
    return str(output)


def merge_with_existing(
    new_queue: GeneratedQueue,
    existing_path: str,
) -> GeneratedQueue:
    """Merge new queue with existing queue.json.

    Preserves completed/in-progress tasks from existing queue.

    Args:
        new_queue: Newly generated queue
        existing_path: Path to existing queue.json

    Returns:
        Merged GeneratedQueue
    """
    existing = Path(existing_path)
    if not existing.exists():
        return new_queue

    try:
        existing_data = json.loads(existing.read_text())
    except json.JSONDecodeError:
        return new_queue

    existing_tasks = existing_data.get("tasks", [])

    # Build lookup of existing task statuses
    status_lookup = {}
    for task in existing_tasks:
        task_id = task.get("id")
        status = task.get("status", "open")
        if task_id and status in ("complete", "in_progress"):
            status_lookup[task_id] = status

    # Update new tasks with preserved statuses
    merged_tasks = []
    for task in new_queue.tasks:
        task_id = task.get("id")
        if task_id in status_lookup:
            task["status"] = status_lookup[task_id]
        merged_tasks.append(task)

    # Re-serialize
    queue_dict = {
        "meta": {
            "phase": new_queue.meta.phase,
            "title": new_queue.meta.title,
            "created": new_queue.meta.created,
            "source": new_queue.meta.source,
        },
        "tasks": merged_tasks,
    }

    return GeneratedQueue(
        meta=new_queue.meta,
        tasks=merged_tasks,
        json_content=json.dumps(queue_dict, indent=2),
    )


def format_queue_summary(queue: GeneratedQueue) -> str:
    """Format queue as human-readable summary.

    Args:
        queue: GeneratedQueue to format

    Returns:
        Formatted summary string
    """
    lines = [
        f"# Queue: {queue.meta.phase}",
        f"**Title:** {queue.meta.title}",
        f"**Created:** {queue.meta.created}",
        f"**Source:** {queue.meta.source}",
        "",
        f"## Tasks ({len(queue.tasks)})",
        "",
    ]

    # Group by status
    by_status: dict[str, list[dict]] = {}
    for task in queue.tasks:
        status = task.get("status", "open")
        if status not in by_status:
            by_status[status] = []
        by_status[status].append(task)

    for status in ["open", "in_progress", "complete", "blocked"]:
        tasks = by_status.get(status, [])
        if tasks:
            lines.append(f"### {status.upper()} ({len(tasks)})")
            for task in tasks:
                deps = task.get("dependencies", [])
                dep_str = f" [depends: {', '.join(deps)}]" if deps else ""
                lines.append(f"- {task.get('id')}: {task.get('description')}{dep_str}")
            lines.append("")

    return "\n".join(lines)
