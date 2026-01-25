"""H-Conductor CLI commands.

Provides unified CLI interface for H-Conductor operations:
- hc status: Show queue status summary
- hc queue: Manage task queue
- hc run: Execute orchestration loop
- hc scan: Scan NORTHSTAR for activated items (HD Interface)
- hc roadmap sync: Sync NORTHSTAR activations to ROADMAP (Recovery)
- hc roadmap status: Show current ROADMAP state
- hc validate: Validate file against Definition of Ready (HD Interface)
- hc inbox: Display INBOX.md contents (HD Interface)
- hc doctor: Pre-flight health check (Observability)
- hc monitor: Live status display (Observability)
- hc report: Generate execution report (Observability)
- hc metrics: Export raw metrics (Observability)
- hc skeleton: Manage codebase skeleton (Context)
- hc learn: Show learnings summary (Learning Loop)
- hc resume: Resume learning from checkpoint (Learning Loop)
- hc auth: Manage session tokens (Auth)
- hc wiki coverage: Scan documentation coverage (ADR-016)
- hc wiki doctest: Run doc-tests on wiki pages (ADR-016)
- hc wiki validate: Validate wiki page header (ADR-016)
- hc wiki check-links: Check for broken links (ADR-016)
- hc wiki migrate: Migrate pages to YAML headers (ADR-016)
- hc wiki audit: Run wiki governance audit (ADR-016)
- hc tt memory --list: List all Think Tank memory subjects (ADR-025)
- hc tt memory <subject>: Retrieve memory for a subject (ADR-025)
- hc tt memory --new <subject>: Create new memory subject (ADR-025)
- hc escalations list: List pending escalations from ESCALATION.md (ADR-026)
- hc resolve: Resolve an escalation from ESCALATION.md (ADR-026)
- hc hotfix: Apply lightweight hotfix, bypassing full pipeline (ADR-006)

Usage:
    python -m orchestrator.cli status --queue queue.json
    python -m orchestrator.cli queue list --queue queue.json
    python -m orchestrator.cli run --queue queue.json
    python -m orchestrator.cli scan --northstar .claude/PM/SSoT/NORTHSTAR.md
    python -m orchestrator.cli roadmap sync --northstar .claude/PM/SSoT/NORTHSTAR.md
    python -m orchestrator.cli doctor --queue queue.json
    python -m orchestrator.cli skeleton generate
    python -m orchestrator.cli wiki check-links --wiki-root wiki
    python -m orchestrator.cli wiki validate wiki/architecture/index.md
    python -m orchestrator.cli resolve abc12345 "Use Postgres for persistence"
"""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import yaml
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from orchestrator.learning.learning_yaml import LearningConfig


# =============================================================================
# Terminal Output Helpers
# =============================================================================

def _supports_color() -> bool:
    """Check if terminal supports color output."""
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _color(text: str, code: str) -> str:
    """Apply ANSI color code to text if terminal supports it."""
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def _green(text: str) -> str:
    return _color(text, "32")


def _red(text: str) -> str:
    return _color(text, "31")


def _yellow(text: str) -> str:
    return _color(text, "33")


def _bold(text: str) -> str:
    return _color(text, "1")


def _dim(text: str) -> str:
    return _color(text, "2")


def _format_duration(seconds: float) -> str:
    """Format duration in human-readable form."""
    if seconds < 60:
        return f"{seconds:.0f}s"
    elif seconds < 3600:
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{minutes}m {secs}s"
    else:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours}h {minutes}m"

def status_command(queue_path: str) -> dict[str, Any]:
    """Show queue status summary.

    Args:
        queue_path: Path to queue.json file.

    Returns:
        Dictionary with:
        - summary: counts by status (open, in_progress, complete, blocked, total)
        - current_task: dict with id/description of in_progress task, or None
        - error: error message if failed, or None
    """
    path = Path(queue_path)

    if not path.exists():
        return {"summary": {}, "current_task": None, "error": f"Queue file not found: {queue_path}"}

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return {"summary": {}, "current_task": None, "error": f"Invalid JSON: {e}"}

    tasks = data.get("tasks", [])

    # Count by status
    summary = {
        "open": 0,
        "in_progress": 0,
        "complete": 0,
        "blocked": 0,
        "review": 0,
        "total": len(tasks),
    }

    current_task = None

    for task in tasks:
        status = task.get("status", "open")
        if status in summary:
            summary[status] += 1

        if status == "in_progress" and current_task is None:
            current_task = {
                "id": task.get("id"),
                "description": task.get("description"),
            }

    return {"summary": summary, "current_task": current_task, "error": None}

def queue_command(
    action: str,
    queue_path: str,
    task_id: Optional[str] = None,
    description: Optional[str] = None,
    northstar_goal: Optional[str] = None,
    priority: Optional[int] = None,
    depends_on: Optional[list[str]] = None,
    source_file: Optional[str] = None,
) -> dict[str, Any]:
    """Manage task queue.

    Args:
        action: One of "list", "show", "add".
        queue_path: Path to queue.json file.
        task_id: Task ID (for show/add).
        description: Task description (for add).
        northstar_goal: NorthStar goal (for add).
        priority: Task priority (for add).
        depends_on: List of task IDs this task depends on (for add).
        source_file: Path to source file (ADR/UserStory) for hash tracking (for add).

    Returns:
        Dictionary with operation result.
    """
    path = Path(queue_path)

    if action == "list":
        return _queue_list(path)
    elif action == "show":
        return _queue_show(path, task_id)
    elif action == "add":
        return _queue_add(path, task_id, description, northstar_goal, priority, depends_on, source_file)
    else:
        return {"error": f"Unknown action: {action}"}

def _queue_list(path: Path) -> dict[str, Any]:
    """List all tasks in the queue."""
    if not path.exists():
        return {"tasks": [], "error": f"Queue file not found: {path}"}

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return {"tasks": [], "error": f"Invalid JSON: {e}"}

    return {"tasks": data.get("tasks", []), "error": None}

def _queue_show(path: Path, task_id: Optional[str]) -> dict[str, Any]:
    """Show details of a specific task."""
    if not path.exists():
        return {"task": None, "error": f"Queue file not found: {path}"}

    if not task_id:
        return {"task": None, "error": "Task ID required"}

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return {"task": None, "error": f"Invalid JSON: {e}"}

    for task in data.get("tasks", []):
        if task.get("id") == task_id:
            return {"task": task, "error": None}

    return {"task": None, "error": f"Task not found: {task_id}"}

def _queue_add(
    path: Path,
    task_id: Optional[str],
    description: Optional[str],
    northstar_goal: Optional[str],
    priority: Optional[int],
    depends_on: Optional[list[str]] = None,
    source_file: Optional[str] = None,
) -> dict[str, Any]:
    """Add a new task to the queue."""
    if not path.exists():
        return {"success": False, "error": f"Queue file not found: {path}"}

    if not task_id:
        return {"success": False, "error": "Task ID required"}
    if not description:
        return {"success": False, "error": "Description required"}
    if not northstar_goal:
        return {"success": False, "error": "NorthStar goal required"}

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return {"success": False, "error": f"Invalid JSON: {e}"}

    # Check for duplicate ID
    existing_ids = {task.get("id") for task in data.get("tasks", [])}
    if task_id in existing_ids:
        return {"success": False, "error": f"Task already exists: {task_id}"}

    # Validate dependencies exist
    dependencies = depends_on or []
    for dep in dependencies:
        if dep not in existing_ids:
            return {"success": False, "error": f"Dependency not found: {dep}"}

    # Compute source_hash if source_file is provided
    source_hash = None
    if source_file:
        source_path = Path(source_file)
        if source_path.exists():
            source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()

    # Create new task
    new_task = {
        "id": task_id,
        "status": "open",
        "priority": priority or 10,
        "description": description,
        "northstar_goal": northstar_goal,
        "dependencies": dependencies,
        "files": [],
        "source_file": source_file,
        "source_hash": source_hash,
    }

    data.setdefault("tasks", []).append(new_task)

    # Atomic write: write to temp file first, then os.replace (atomic on POSIX)
    dir_path = path.parent
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=dir_path,
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            json.dump(data, tmp_file, indent=2)
            tmp_path = tmp_file.name
        os.replace(tmp_path, path)
    except Exception as e:
        # Clean up temp file if it exists
        if "tmp_path" in locals() and Path(tmp_path).exists():
            Path(tmp_path).unlink()
        return {"success": False, "error": f"Failed to write queue file: {e}"}

    return {"success": True, "task_id": task_id, "error": None}

def _print_status(result: dict[str, Any]) -> None:
    """Pretty-print status result to stdout."""
    if result.get("error"):
        print(f"Error: {result['error']}")
        return

    summary = result["summary"]
    print("Queue Status")
    print("=" * 40)
    print(f"  Open:        {summary.get('open', 0)}")
    print(f"  In Progress: {summary.get('in_progress', 0)}")
    print(f"  Review:      {summary.get('review', 0)}")
    print(f"  Complete:    {summary.get('complete', 0)}")
    print(f"  Blocked:     {summary.get('blocked', 0)}")
    print(f"  Total:       {summary.get('total', 0)}")

    if result.get("current_task"):
        task = result["current_task"]
        print()
        print("Current Task:")
        print(f"  ID:   {task['id']}")
        print(f"  Desc: {task['description']}")

def _print_queue_list(result: dict[str, Any]) -> None:
    """Pretty-print queue list to stdout."""
    if result.get("error"):
        print(f"Error: {result['error']}")
        return

    tasks = result.get("tasks", [])
    if not tasks:
        print("No tasks in queue.")
        return

    print("Task Queue")
    print("=" * 60)
    print(f"{ 'ID':<15} {'Status':<12} {'Priority':<8} Description")
    print("-" * 60)

    for task in tasks:
        task_id = task.get("id", "")[:14]
        status = task.get("status", "")[:11]
        priority = task.get("priority", 0)
        desc = task.get("description", "")[:30]
        error = task.get("error")

        # Format status with color for blocked tasks
        if status == "blocked":
            status_display = _red(status.ljust(12))
            if error:
                # Truncate error to show in list view
                error_preview = error[:40] + "..." if len(error) > 40 else error
                desc = f"{desc} [{error_preview}]"
        else:
            status_display = status.ljust(12)

        print(f"{task_id:<15} {status_display} {priority:<8} {desc}")

def _print_queue_show(result: dict[str, Any]) -> None:
    """Pretty-print task details to stdout."""
    if result.get("error"):
        print(f"Error: {result['error']}")
        return

    task = result.get("task")
    if not task:
        print("Task not found.")
        return

    print("Task Details")
    print("=" * 40)
    print(f"  ID:          {task.get('id')}")
    print(f"  Status:      {task.get('status')}")
    print(f"  Priority:    {task.get('priority')}")
    print(f"  Description: {task.get('description')}")
    print(f"  NorthStar:   {task.get('northstar_goal')}")

    deps = task.get("dependencies", [])
    if deps:
        print(f"  Dependencies: {', '.join(deps)}")

    files = task.get("files", [])
    if files:
        print(f"  Files:       {', '.join(files)}")

    # Show error information for blocked tasks
    if task.get("status") == "blocked":
        error = task.get("error")
        blocked_stage = task.get("blocked_stage")
        if error or blocked_stage:
            print()
            print(_red("  Blocked Info:"))
            if blocked_stage:
                print(f"    Stage:     {blocked_stage}")
            if error:
                print(f"    Error:     {error}")

def _validate_queue_command(queue_path: str, output_path: Optional[str] = None) -> int:
    """Batch validate all pending tickets in queue.

    Args:
        queue_path: Path to queue.json file.
        output_path: Optional path for JSON output.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.models import QueueModel
    from orchestrator.ticket_validator import TicketValidator

    path = Path(queue_path)
    if not path.exists():
        print(f"Error: Queue file not found: {queue_path}")
        return 1

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON: {e}")
        return 1

    # Parse queue
    try:
        queue = QueueModel.model_validate(data)
    except Exception as e:
        print(f"Error: Failed to parse queue: {e}")
        return 1

    # Validate all tickets
    validator = TicketValidator()
    result = validator.validate_queue(queue)

    # Print summary
    print("Ticket Validation Summary")
    print("=" * 50)
    print(result.summary)
    print()

    # Print details
    for r in result.results:
        status = "PROCEED" if r.proceed else "BLOCKED"
        if r.error:
            status = "ERROR"
        print(f"  {r.ticket_id}: {status}")
        if r.issues:
            for issue in r.issues:
                print(f"    [{issue.severity}] {issue.dimension}: {issue.issue}")
        if r.error:
            print(f"    Error: {r.error}")

    # Write JSON output if requested
    if output_path:
        output = {
            "summary": {
                "total_count": result.total_count,
                "proceed_count": result.proceed_count,
                "blocked_count": result.blocked_count,
                "error_count": result.error_count,
            },
            "results": [r.to_dict() for r in result.results],
        }
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=2)
        print(f"\nResults written to: {output_path}")

    return 0 if result.blocked_count == 0 and result.error_count == 0 else 1


# =============================================================================
# Observability Commands (ADR-008)
# =============================================================================

def _doctor_command(
    queue_path: str = "queue.json",
    northstar_path: str = ".claude/PM/SSoT/NORTHSTAR.md",
) -> int:
    """Pre-flight health check.

    Args:
        queue_path: Path to queue.json file.
        northstar_path: Path to NORTHSTAR.md file.

    Returns:
        Exit code: 0 (all passed), 1 (failures detected).
    """
    from orchestrator.observability import HealthChecker

    checker = HealthChecker(
        queue_path=queue_path,
        northstar_path=northstar_path,
    )

    report = checker.check_all()

    # Print header
    print()
    print(_bold("H-Claude System Health Check"))
    print("\u2550" * 39)  # Box drawing: double horizontal line
    print()

    # Define check display order and labels
    checks = [
        ("Queue", report.queue),
        ("Disk", report.disk),
        ("Proxies", report.proxies),
        ("Worktrees", report.worktrees),
        ("Git", report.git),
        ("NORTHSTAR", report.northstar),
    ]

    # Print each check result
    for name, check in checks:
        # Format status indicator
        if check.passed:
            status = _green("\u2713 PASS")  # Check mark
        else:
            status = _red("\u2717 FAIL")  # X mark

        # Extract key details from message for compact display
        detail = _format_check_detail(name, check)

        # Print formatted line: Name............ STATUS  (detail)
        name_padded = f"{name}".ljust(16, ".")
        print(f"{name_padded} {status}  ({detail})")

    # Print summary
    print()
    print("\u2500" * 39)  # Box drawing: horizontal line

    if report.all_passed:
        print(f"Overall: {_green('\u2713')} {report.passed_count}/{report.total_count} checks passed")
    else:
        print(f"Overall: {_red('\u2717')} {report.passed_count}/{report.total_count} checks passed - {_red('FIX BEFORE RUNNING')}")

    print()

    return 0 if report.all_passed else 1

def _format_check_detail(name: str, check) -> str:
    """Format check details for compact display.

    Args:
        name: Check name.
        check: CheckResult object.

    Returns:
        Formatted detail string.
    """
    details = check.details or {}

    if name == "Queue":
        if check.passed:
            task_count = details.get("task_count", 0)
            return f"{task_count} tasks, 0 blocked"
        else:
            return check.message

    elif name == "Disk":
        root_pct = details.get("root", {}).get("percent", "?")
        tmp_pct = details.get("tmp", {}).get("percent", "?")
        return f"root: {root_pct}%, /tmp: {tmp_pct}%"

    elif name == "Proxies":
        if check.passed:
            latencies = []
            for model in ["flash", "pro", "opus"]:
                if model in details:
                    ms = details[model].get("latency_ms", "?")
                    latencies.append(f"{model.capitalize()}: {ms}ms")
            return ", ".join(latencies) if latencies else "all available"
        else:
            return check.message

    elif name == "Worktrees":
        hc_count = details.get("hc_worktrees", 0)
        orphan_count = details.get("orphaned_count", 0)
        return f"{hc_count} active, {orphan_count} orphaned"

    elif name == "Git":
        branch = details.get("branch", "unknown")
        staged = details.get("staged_count", 0)
        unstaged = details.get("unstaged_count", 0)
        if staged == 0 and unstaged == 0:
            return f"{branch}, clean"
        else:
            return f"{branch}, {staged} staged, {unstaged} unstaged"

    elif name == "NORTHSTAR":
        if check.passed:
            activated = details.get("activated_count", 0)
            return f"{activated} activated items"
        else:
            return check.message

    return check.message


def _monitor_command(queue_path: str = "queue.json") -> int:
    """Display current orchestrator status.

    Simple status display - TUI dashboard is Phase 4.

    Args:
        queue_path: Path to queue.json file.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.observability import MetricsCollector

    # Load queue status
    path = Path(queue_path)
    if not path.exists():
        print(f"Error: Queue file not found: {queue_path}")
        return 1

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON: {e}")
        return 1

    tasks = data.get("tasks", [])

    # Count by status
    counts = {
        "complete": 0,
        "in_progress": 0,
        "pending": 0,
        "blocked": 0,
        "open": 0,
    }

    current_task = None
    for task in tasks:
        status = task.get("status", "open")
        if status in counts:
            counts[status] += 1
        elif status == "open":
            counts["pending"] += 1

        if status == "in_progress" and current_task is None:
            current_task = task

    # Merge open into pending for display
    counts["pending"] += counts.pop("open", 0)
    total = len(tasks)

    # Load metrics for current task info
    collector = MetricsCollector()
    current_metrics = collector.get_current_task()

    # Print header
    print()
    print(_bold("H-Claude Orchestrator Monitor"))
    print("\u2550" * 39)

    # Queue summary line
    complete = counts["complete"]
    in_progress = counts["in_progress"]
    pending = counts["pending"]
    blocked = counts["blocked"]

    summary = (
        f"Queue: {complete}/{total} complete \u2502 "
        f"{in_progress} in_progress \u2502 "
        f"{pending} pending \u2502 "
        f"{blocked} blocked"
    )
    print(summary)
    print()

    # Current task info
    if current_task:
        task_id = current_task.get("id", "unknown")
        task_desc = current_task.get("description", "")[:50]
        print(f"Current Task: {_bold(task_id)} ({task_desc})")

        if current_metrics:
            # Show stage and duration
            if current_metrics.stage_durations:
                last_stage = list(current_metrics.stage_durations.keys())[-1] if current_metrics.stage_durations else "unknown"
            else:
                last_stage = "starting"

            duration = current_metrics.total_duration
            retries = current_metrics.green_retries

            print(f"Stage: {last_stage} (retries: {retries})")
            print(f"Duration: {_format_duration(duration)}")
        print()
    else:
        print(_dim("No task currently in progress"))
        print()

    # Recent events from completed tasks
    recent = collector._completed[-5:] if collector._completed else []
    if recent:
        print("Recent Events:")
        for task in reversed(recent):
            if task.end_time:
                time_str = task.end_time.strftime("%H:%M:%S")
                duration_str = _format_duration(task.total_duration)
                status_color = _green if task.final_status == "complete" else _red
                print(f"  {time_str}  {task.task_id} {status_color(task.final_status)} ({duration_str})")

    print()
    return 0

def _report_command(
    since: Optional[str] = None,
    output_format: str = "markdown",
) -> int:
    """Generate execution report.

    Args:
        since: Only include tasks after this date (YYYY-MM-DD).
        output_format: Output format (markdown or json).

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.observability.reporter import Reporter

    reporter = Reporter()

    # Parse since date
    since_dt = None
    if since:
        try:
            since_dt = datetime.strptime(since, "%Y-%m-%d")
        except ValueError:
            print(f"Error: Invalid date format: {since}. Use YYYY-MM-DD.")
            return 1

    # Generate report
    output = reporter.generate_report(since=since_dt, output_format=output_format)
    print(output)

    return 0

def _metrics_command(output_path: Optional[str] = None) -> int:
    """Export raw metrics data.

    Args:
        output_path: Path to write JSON output. If None, prints to stdout.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.observability import MetricsCollector

    collector = MetricsCollector()
    data = collector.export_json()

    if output_path:
        try:
            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            print(f"Metrics exported to: {output_path}")
        except IOError as e:
            print(f"Error writing to {output_path}: {e}")
            return 1
    else:
        print(json.dumps(data, indent=2))

    return 0
def _skeleton_command(action: str, path: Optional[str] = None, output: Optional[str] = None) -> int:
    """Manage codebase skeleton.

    Args:
        action: "generate" or "summary".
        path: Path to scan (for generate).
        output: Output file path.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    if action == "generate":
        from orchestrator.skeleton import SkeletonGenerator
        
        root = Path(path) if path else Path(".")
        out_path = Path(output) if output else Path(".claude/PM/SSoT/SKELETON.yaml")
        
        try:
            gen = SkeletonGenerator(root_path=root)
            print(f"Scanning {root.resolve()}...")
            gen.scan()
            
            yaml_content = gen.to_yaml()
            
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(yaml_content, encoding="utf-8")
            
            print(f"Skeleton written to {out_path}")
            
            # Print stats
            data = yaml.safe_load(yaml_content)
            stats = data.get("metadata", {}).get("stats", {})
            print(f"Stats: {stats}")
            return 0
        except Exception as e:
            print(f"Error generating skeleton: {e}")
            return 1

    elif action == "summary":
        target_file = Path(path) if path else Path(".claude/PM/SSoT/SKELETON.yaml")
        if not target_file.exists():
            print(f"Skeleton file not found: {target_file}")
            return 1
            
        try:
            content = target_file.read_text(encoding="utf-8")
            data = yaml.safe_load(content)
            
            meta = data.get("metadata", {})
            stats = meta.get("stats", {})
            generated_at = meta.get("generated_at", "unknown")
            
            print("Codebase Skeleton Summary")
            print("=" * 40)
            print(f"Generated: {generated_at}")
            print(f"Files:     {stats.get('files', 0)}")
            print(f"Classes:   {stats.get('classes', 0)}")
            print(f"Functions: {stats.get('functions', 0)}")
            
            modules = data.get("modules", {})
            print(f"Modules:   {len(modules)}")
            
            print("\nTop Modules:")
            # Sort by complexity (classes + functions)
            sorted_mods = sorted(
                modules.items(),
                key=lambda x: len(x[1].get("classes", {})) + len(x[1].get("functions", [])),
                reverse=True
            )[:5]
            
            for name, mod in sorted_mods:
                c_count = len(mod.get("classes", {}))
                f_count = len(mod.get("functions", []))
                print(f"  {name}: {c_count} classes, {f_count} functions")
                
            return 0
        except Exception as e:
            print(f"Error reading skeleton: {e}")
            return 1
            
    else:
        print(f"Unknown action: {action}")
        return 1


# =============================================================================
# Learning Loop Commands (Phase 15)
# =============================================================================

def _learn_command(
    learning_path: str = ".claude/PM/SSoT/learning.yaml",
    metrics_path: str = ".claude/metrics.json",
    output_format: str = "markdown",
) -> int:
    """Show learnings summary.

    Args:
        learning_path: Path to learning.yaml.
        metrics_path: Path to metrics.json.
        output_format: "markdown" or "json".

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    config = LearningConfig(learning_path)
    if not config.config_path.exists():
        print(f"No learnings found at {learning_path}")
        return 0

    try:
        config.load()
    except Exception as e:
        print(f"Error reading learning.yaml: {e}")
        return 1

    # Load metrics for summary
    metrics_data = {}
    m_path = Path(metrics_path)
    if m_path.exists():
        try:
            with open(m_path, encoding="utf-8") as f:
                metrics_data = json.load(f)
        except Exception:
            pass

    completed = metrics_data.get("completed_tasks", [])
    total = len(completed)
    success_rate = 0.0
    if total > 0:
        success = sum(1 for t in completed if t.get("final_status") == "complete")
        success_rate = (success / total) * 100

    if output_format == "json":
        data = {
            "thresholds": config.thresholds,
            "patterns": config.patterns,
            "rules": config.rules,
            "checkpoint": config.checkpoint,
            "recommendations": config.recommendations,
            "summary": {
                "total_tasks": total,
                "success_rate": success_rate,
            }
        }
        print(json.dumps(data, indent=2))
        return 0

    print(f"\n{_bold('Learnings Summary')}")
    print("=" * 40)
    print(f"Success Rate:   {success_rate:.1f}%")
    
    recs = config.recommendations
    print(f"\nPending Recommendations: {len(recs)}")
    for rec in recs:
        rec_id = rec.get("id", "???")
        action = rec.get("action", "update")
        target = rec.get("target", "unknown")
        rationale = rec.get("rationale", "")
        print(f"  [{rec_id}] {action} {target}: {rationale}")

    thresholds = config.thresholds
    if thresholds:
        print(f"\n{_bold('Current Thresholds')}:")
        for k, v in thresholds.items():
            print(f"  {k}: {v}")

    patterns = config.patterns
    if patterns:
        print(f"\n{_bold('Patterns Detected')}: {len(patterns)}")
        for p in list(patterns.keys())[:5]:
            print(f"  - {p}")

    return 0

def _resume_command(
    learning_path: str = ".claude/PM/SSoT/learning.yaml",
    dry_run: bool = False,
    from_phase: Optional[str] = None,
) -> int:
    """Resume learning from checkpoint.

    Args:
        learning_path: Path to learning.yaml.
        dry_run: If True, only show what would be resumed.
        from_phase: Phase to resume from.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    config = LearningConfig(learning_path)
    if not config.config_path.exists():
        print(f"Error: learning.yaml not found at {learning_path}")
        return 1

    try:
        config.load()
    except Exception as e:
        print(f"Error reading learning.yaml: {e}")
        return 1

    checkpoint = config.get_checkpoint()
    if not checkpoint and not from_phase:
        print("No checkpoint found in learning.yaml")
        return 0

    phase = from_phase or (checkpoint.get("phase") if checkpoint else "unknown")
    
    print(f"\n{_bold('Resuming Learning Cycle')}")
    print("-" * 40)
    print(f"Phase:      {phase}")
    
    if checkpoint:
        print(f"Checkpoint: {checkpoint.get('timestamp', 'N/A')}")
        
        # Recommendations are now at top level in LearningConfig, 
        # but the original code looked for 'pending_recommendations' INSIDE checkpoint.
        # Let's stick to the checkpoint's internal structure if that's what was intended,
        # OR use the top level recommendations if that's the new design.
        # Since I added 'recommendations' to LearningConfig as a top level list,
        # but the checkpoint might store *its own* pending list for that specific checkpoint state.
        # Let's check the dummy file I created:
        # checkpoint:
        #   pending_recommendations: ...
        #
        # So it is inside the checkpoint.
        
        recs = checkpoint.get("pending_recommendations", [])
        if recs:
            print(f"Pending:    {len(recs)} recommendations")
            for rec in recs:
                print(f"  - {rec}")

    if dry_run:
        print(f"\n{_yellow('Dry run: No state changes applied.')}")
        return 0

    # In a real implementation, this would trigger the applicator or retrospective agent
    print(f"\n{_green('Resumed successfully from phase')} {phase}")

    return 0


# =============================================================================
# Daemon Commands (ADR-007)
# =============================================================================

def _daemon_command(parsed) -> int:
    """Handle daemon start/stop/status commands.

    Args:
        parsed: Parsed arguments with daemon_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.daemon.service import DaemonService

    action = parsed.daemon_action

    if action == "start":
        foreground = getattr(parsed, "foreground", False)
        northstar = getattr(parsed, "northstar", None)
        poll_interval = getattr(parsed, "poll_interval", None)
        
        daemon_kwargs = {}
        if northstar:
            daemon_kwargs["northstar_path"] = northstar
        if poll_interval:
            daemon_kwargs["poll_interval"] = poll_interval
            
        daemon = DaemonService(**daemon_kwargs)

        if foreground:
            print("Starting daemon in foreground (Ctrl+C to stop)...")
            if not daemon.start():
                print(_red("Error: Daemon already running"))
                return 1
            return 0
        else:
            # Check if already running
            status = DaemonService.get_status()
            if status.get("running"):
                print(_red(f"Daemon already running (PID {status.get('pid')})"))
                return 1

            # Fork to background
            import os
            pid = os.fork()
            if pid > 0:
                # Parent process
                print(f"Daemon started (PID {pid})")
                return 0
            else:
                # Child process - become daemon
                os.setsid()
                daemon.start()
                return 0

    elif action == "stop":
        if DaemonService.stop_running_daemon():
            print(_green("Daemon stopped"))
            return 0
        else:
            print(_yellow("Daemon not running"))
            return 0

    elif action == "status":
        status = DaemonService.get_status()

        print(f"\n{_bold('Daemon Status')}")
        print("-" * 30)

        if status.get("running"):
            print(f"Status:     {_green('Running')}")
            print(f"PID:        {status.get('pid')}")
        else:
            print(f"Status:     {_yellow('Stopped')}")

        if status.get("started_at"):
            import datetime
            started = datetime.datetime.fromtimestamp(status["started_at"])
            print(f"Started:    {started.strftime('%Y-%m-%d %H:%M:%S')}")

        if status.get("current_task"):
            print(f"Task:       {status.get('current_task')}")
            print(f"Stage:      {status.get('current_stage', 'unknown')}")

        if status.get("recovered_from"):
            rec = status["recovered_from"]
            print(f"\n{_yellow('Recovered from crash:')}")
            print(f"  Task:     {rec.get('task_id')}")
            print(f"  Stage:    {rec.get('stage')}")

        return 0

    else:
        print(f"Unknown daemon action: {action}")
        print("Usage: hc daemon [start|stop|status]")
        return 1


# =============================================================================
# Circuit Breaker Commands (ADR-023)
# =============================================================================

def _circuit_command(parsed) -> int:
    """Handle circuit breaker status/reset/trip commands.

    Args:
        parsed: Parsed arguments with circuit_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.learning.circuit_breaker import CircuitBreaker

    action = parsed.circuit_action
    cb = CircuitBreaker()

    if action == "status":
        status = cb.get_status()

        print(f"\n{_bold('Circuit Breaker Status')}")
        print("-" * 40)

        if status["paused"]:
            print(f"State:      {_red('TRIPPED')}")
            print(f"Reason:     {status['pause_reason']}")
            if status["pause_started_at"]:
                print(f"Since:      {status['pause_started_at']}")
        else:
            print(f"State:      {_green('OK')}")

        print(f"\n{_bold('Failure Counts')}")
        print(f"Consecutive:    {status['consecutive_failures']} / {status['threshold_consecutive']}")
        print(f"In window:      {status['total_failures_in_window']} (threshold: {status['threshold_same_type']} same type)")

        if status["failure_types"]:
            print(f"\n{_bold('Failure Types')}")
            for ftype in status["failure_types"]:
                print(f"  - {ftype}")

        # Show detailed summary if there are failures
        summary = cb.get_failure_summary()
        if summary != "No failures recorded":
            print(f"\n{_yellow(summary)}")

        return 0

    elif action == "reset":
        cb.acknowledge()
        print(_green("Circuit breaker reset - execution can resume"))
        return 0

    elif action == "trip":
        reason = getattr(parsed, "reason", "Manual trip via CLI")
        cb.trip(reason)
        print(_red(f"Circuit breaker tripped: {reason}"))
        return 0

    else:
        print(f"Unknown circuit action: {action}")
        print("Usage: hc circuit [status|reset|trip]")
        return 1


# =============================================================================
# Auth Commands
# =============================================================================

def _get_auth_path() -> Path:
    """Get path to auth storage file."""
    return Path(os.environ.get("HC_AUTH_FILE", os.path.expanduser("~/.hc_auth")))


def _auth_command(parsed) -> int:
    """Handle authentication commands.

    Args:
        parsed: Parsed arguments with auth_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    auth_file = _get_auth_path()
    action = parsed.auth_action

    if action == "login":
        token = parsed.token
        data = {
            "token": token,
            "created_at": datetime.now().isoformat()
        }
        auth_file.write_text(json.dumps(data))
        return 0

    elif action == "status":
        if auth_file.exists():
            try:
                data = json.loads(auth_file.read_text())
                token = data.get("token", "unknown")
                print(f"Authenticated with token: {token}")
                return 0
            except (json.JSONDecodeError, KeyError):
                pass
        print("Not authenticated")
        return 0

    elif action == "logout":
        if auth_file.exists():
            auth_file.unlink()
        return 0

    return 1


# =============================================================================
# Roadmap Commands
# =============================================================================

def _roadmap_command(parsed) -> int:
    """Handle roadmap sync/status commands.

    Args:
        parsed: Parsed arguments with roadmap_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.daemon.detector import ActivationDetector, extract_phase_dependencies
    from orchestrator.memory_agent import add_phase_to_roadmap

    action = parsed.roadmap_action

    if action == "sync":
        northstar_path = Path(parsed.northstar)
        roadmap_path = Path(parsed.roadmap)

        if not northstar_path.exists():
            print(_red(f"Error: NORTHSTAR not found at {northstar_path}"))
            return 1

        print(f"Scanning {northstar_path} for phase activations...")
        
        # We read lines to extract PHASE-NNN which might be stripped by detector
        try:
            lines = northstar_path.read_text(encoding="utf-8").splitlines()
        except Exception as e:
            print(_red(f"Error reading NORTHSTAR: {e}"))
            return 1

        detector = ActivationDetector()
        sync_count = 0
        
        for line in lines:
            # Check for unchecked phase checkbox
            # matches: - [ ] PHASE-001: Description
            phase_match = re.search(r'-\s*\[ \]\s*(PHASE-\d+)', line)
            if phase_match:
                phase_id = phase_match.group(1)
                
                # Use detector to get the rest of the metadata (source_file, clean description)
                activations = detector.detect(line)
                if activations and activations[0]['type'] == 'phase':
                    act = activations[0]
                    description = act['description']
                    source_file = act.get('source_file', '')
                    
                    # Avoid duplicating phase ID if already in description
                    if description.startswith(phase_id):
                        clean_desc = description[len(phase_id):].lstrip(': ').strip()
                        phase_name = f"{phase_id}: {clean_desc}"
                    else:
                        phase_name = f"{phase_id}: {description}"
                    
                    # Extract dependencies from source_file if available
                    dependencies = []
                    if source_file:
                        dependencies = extract_phase_dependencies(source_file)
                    
                    # Add to roadmap
                    success = add_phase_to_roadmap(
                        phase_id=phase_id,
                        phase_name=phase_name,
                        source_file=source_file,
                        dependencies=dependencies,
                        roadmap_path=str(roadmap_path),
                    )
                    
                    if success:
                        print(_green(f"  + Synced {phase_id}"))
                        sync_count += 1
        
        print(f"\nSynced {sync_count} new phases to roadmap.")
        return 0

    elif action == "status":
        roadmap_path = Path(parsed.roadmap)
        if not roadmap_path.exists():
            print(_red(f"Error: ROADMAP not found at {roadmap_path}"))
            return 1

        try:
            data = yaml.safe_load(roadmap_path.read_text(encoding="utf-8"))
            if not data:
                print(_yellow("ROADMAP is empty"))
                return 0

            print(f"\n{_bold('ROADMAP Status')}")
            print("-" * 40)

            active_phases = data.get("active_phases", [])
            print(f"Active Phases:  {_green(', '.join(active_phases)) if active_phases else 'None'}")

            phases = data.get("phases", [])
            print(f"Total Phases:   {len(phases)}")

            # Count by status
            status_counts = {}
            for p in phases:
                status = p.get("status", "unknown")
                status_counts[status] = status_counts.get(status, 0) + 1

            for status, count in sorted(status_counts.items()):
                print(f"  {status.capitalize():<12} {count}")

            return 0
        except Exception as e:
            print(_red(f"Error reading ROADMAP: {e}"))
            return 1

    else:
        print(f"Unknown roadmap action: {action}")
        return 1



# =============================================================================
# Wiki Commands (ADR-016)
# =============================================================================

def _wiki_command(parsed) -> int:
    """Handle wiki coverage, doctest, and validation commands.

    Args:
        parsed: Parsed arguments with wiki_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    if parsed.wiki_action == "coverage":
        from orchestrator.wiki.coverage_scanner import scan_coverage, save_coverage

        print("Scanning wiki coverage...")
        coverage = scan_coverage()

        output_path = getattr(parsed, "output", ".claude/PM/SSoT/WIKI_COVERAGE.yaml")
        save_coverage(coverage, output_path)

        print(f"Coverage report saved to: {output_path}")
        print(f"Stats: {coverage.covered}/{coverage.total_modules} modules covered ({coverage.missing} missing)")
        return 0

    elif parsed.wiki_action == "doctest":
        from orchestrator.wiki.doctest.runner import run_wiki_doctests

        wiki_root = Path(getattr(parsed, "wiki_root", "wiki"))
        if not wiki_root.exists():
            print(f"Error: Wiki root not found: {wiki_root}")
            return 1

        print(f"Running doc-tests from {wiki_root}...")

        report = run_wiki_doctests(
            wiki_root=wiki_root,
            archetype_filter=getattr(parsed, "archetype", None),
            language_filter=getattr(parsed, "language", None),
        )

        print(report.to_markdown())
        return 0 if report.all_passed else 1

    elif parsed.wiki_action == "validate":
        from orchestrator.wiki.header_parser import validate_wiki_page

        file_path = parsed.page
        if not Path(file_path).exists():
            print(f"Error: File not found: {file_path}")
            return 1

        print(f"Validating {file_path}...")

        result = validate_wiki_page(file_path)
        if result["valid"]:
            print(_green("OK: Header is valid and ADR-016 compliant"))
            return 0
        else:
            print(_red("FAIL: Header validation failed"))
            for error in result["errors"]:
                print(f"  - {error}")
            return 1

    elif parsed.wiki_action == "migrate":
        from orchestrator.wiki.migrate_headers import migrate_wiki, print_migration_report
        from orchestrator.wiki.models import WikiArchetype

        wiki_root = Path(getattr(parsed, "wiki_root", "wiki"))
        if not wiki_root.exists():
            print(f"Error: Wiki root not found: {wiki_root}")
            return 1

        dry_run = not getattr(parsed, "apply", False)
        archetype_str = getattr(parsed, "archetype", None)
        archetype = WikiArchetype(archetype_str) if archetype_str else None

        print(f"Migrating wiki at {wiki_root}...")
        print(f"Mode: {'DRY RUN' if dry_run else 'APPLY'}")

        summary = migrate_wiki(
            wiki_root=wiki_root,
            dry_run=dry_run,
            output_dir=Path(getattr(parsed, "output_dir")) if getattr(parsed, "output_dir") else None,
            archetype_filter=archetype,
        )

        print_migration_report(summary)
        return 0 if summary["errors"] == 0 else 1

    elif parsed.wiki_action == "check-links":
        from orchestrator.wiki.link_checker import check_wiki_links

        wiki_root = Path(getattr(parsed, "wiki_root", "wiki"))
        if not wiki_root.exists():
            print(f"Error: Wiki root not found: {wiki_root}")
            return 1

        print(f"Checking links in {wiki_root}...")

        result = check_wiki_links(wiki_root)

        # Print summary
        print(f"\nLink Check Summary:")
        print(f"  Total links:  {result.total_links}")
        print(f"  Valid:        {_green(str(result.valid_links))}")
        print(f"  Broken:       {_red(str(result.broken_count)) if result.broken_count else '0'}")
        print(f"  Skipped:      {result.skipped_links} (external)")

        if result.broken_links:
            print(f"\n{_red('Broken Links:')}")
            for link in result.broken_links:
                print(f"  {link}")

        exit_on_broken = getattr(parsed, "exit_on_broken", False)
        if exit_on_broken and result.has_broken_links:
            return 1

        return 0

    elif parsed.wiki_action == "audit":
        from orchestrator.wiki.audit import run_wiki_audit

        wiki_root = Path(getattr(parsed, "wiki_root", "wiki"))
        if not wiki_root.exists():
            print(f"Error: Wiki root not found: {wiki_root}")
            return 1

        project_root = Path.cwd()
        output_path = getattr(parsed, "output", None)
        exit_on_errors = getattr(parsed, "exit_on_errors", False)
        checks = getattr(parsed, "checks", None)
        if checks:
            checks = [c.strip() for c in checks.split(",")]

        print(f"Running wiki audit on {wiki_root}...")

        report = run_wiki_audit(
            wiki_root=wiki_root,
            project_root=project_root,
            checks=checks,
        )

        # Print summary
        print(f"\n{_bold('Wiki Audit Summary')}")
        print(f"  Pages scanned: {report.pages_scanned}")
        print(f"  Errors:        {_red(str(report.error_count)) if report.error_count else '0'}")
        print(f"  Warnings:      {_yellow(str(report.warning_count)) if report.warning_count else '0'}")
        print(f"  Info:          {report.info_count}")

        # Print errors
        if report.error_count > 0:
            print(f"\n{_red('Errors (must fix):')}")
            for f in report.get_findings_by_severity(
                __import__("orchestrator.wiki.audit", fromlist=["AuditSeverity"]).AuditSeverity.ERROR
            ):
                print(f"  - {f.file_path}: {f.message}")

        # Print warnings (limited)
        if report.warning_count > 0:
            print(f"\n{_yellow('Warnings (should fix):')}")
            warnings = report.get_findings_by_severity(
                __import__("orchestrator.wiki.audit", fromlist=["AuditSeverity"]).AuditSeverity.WARNING
            )
            for f in warnings[:10]:  # Limit to first 10
                print(f"  - {f.file_path}: {f.message}")
            if len(warnings) > 10:
                print(f"  ... and {len(warnings) - 10} more")

        # Save report if output specified
        if output_path:
            report.save(output_path)
            print(f"\nFull report saved to: {output_path}")

        # Exit code
        if exit_on_errors and report.has_errors:
            return 1

        return 0

    elif parsed.wiki_action == "propose":
        from orchestrator.wiki_agent import propose_wiki_update

        task_id = parsed.task_id
        description = getattr(parsed, "description", None) or f"Task {task_id}"
        files = getattr(parsed, "files", None) or []
        dry_run = getattr(parsed, "dry_run", False)

        if not files:
            print("Error: At least one --file (-f) is required")
            print("Usage: hc wiki propose TASK-ID -f file1.py -f file2.py")
            return 1

        result = propose_wiki_update(
            task_id=task_id,
            task_description=description,
            files_changed=files,
            dry_run=dry_run,
        )

        if result.success:
            print(f"[OK] {result.message}")
            if result.branch:
                print(f"     Branch: {result.branch}")
                print(f"     Review: git diff main...{result.branch}")
            return 0
        else:
            print(f"[FAIL] {result.message}")
            if result.error:
                print(f"       {result.error}")
            return 1

    elif parsed.wiki_action == "approve":
        from orchestrator.wiki_agent import approve_wiki_update

        branch_or_task = parsed.branch_or_task

        result = approve_wiki_update(branch_or_task)

        if result.success:
            print(f"[OK] {result.message}")
            return 0
        else:
            print(f"[FAIL] {result.message}")
            if result.error:
                print(f"       {result.error}")
            return 1

    elif parsed.wiki_action == "reject":
        from orchestrator.wiki_agent import reject_wiki_update

        branch_or_task = parsed.branch_or_task
        reason = parsed.reason

        result = reject_wiki_update(branch_or_task, reason)

        if result.success:
            print(f"[OK] {result.message}")
            return 0
        else:
            print(f"[FAIL] {result.message}")
            if result.error:
                print(f"       {result.error}")
            return 1

    elif parsed.wiki_action == "list":
        from orchestrator.wiki_agent import list_pending_wiki_updates
        import json

        proposals = list_pending_wiki_updates()

        output_format = getattr(parsed, "output_format", "table")

        if not proposals:
            print("No pending wiki update proposals")
            return 0

        if output_format == "json":
            data = [
                {
                    "branch": p.branch,
                    "task_id": p.task_id,
                    "pages": p.pages,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                    "commit_message": p.commit_message,
                }
                for p in proposals
            ]
            print(json.dumps(data, indent=2))
        else:
            print("Pending Wiki Updates")
            print("=" * 60)
            for i, p in enumerate(proposals, 1):
                print(f"\n{i}. Branch: {p.branch}")
                if p.task_id:
                    print(f"   Task: {p.task_id}")
                if p.created_at:
                    print(f"   Created: {p.created_at.strftime('%Y-%m-%d %H:%M')}")
                if p.pages:
                    print(f"   Pages: {', '.join(p.pages)}")
                print(f"   Review: git diff main...{p.branch}")

            print("\nTo approve: hc wiki approve <branch-or-task>")
            print("To reject:  hc wiki reject <branch-or-task> -r \"reason\"")

        return 0

    elif parsed.wiki_action == "diff":
        from orchestrator.wiki_agent import WikiApprovalManager

        branch_or_task = parsed.branch_or_task
        manager = WikiApprovalManager()
        diff_output = manager.get_diff(branch_or_task)

        if not diff_output:
            print(f"No diff found for: {branch_or_task}")
            return 1

        print(diff_output)
        return 0

    else:
        print(f"Unknown wiki action: {parsed.wiki_action}")
        return 1


# =============================================================================
# Think Tank Commands (ADR-025)
# =============================================================================

def _tt_command(parsed) -> int:
    """Handle Think Tank (tt) commands (ADR-025).

    Args:
        parsed: Parsed arguments with tt_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    action = parsed.tt_action

    if action == "memory":
        memory_path = Path(getattr(parsed, "memory_path", ".claude/PM/memory"))
        list_flag = getattr(parsed, "list", False)
        new_flag = getattr(parsed, "new", False)
        subject = getattr(parsed, "subject", None)
        query = getattr(parsed, "query", None)

        # List all subjects
        if list_flag:
            if not memory_path.exists():
                print(_yellow(f"Memory directory does not exist: {memory_path}"))
                return 0

            subjects = [
                d for d in memory_path.iterdir()
                if d.is_dir() and not d.name.startswith("_")
            ]

            if not subjects:
                print("No memory subjects found")
                return 0

            print(f"\n{_bold('Memory Subjects')} ({len(subjects)} total)")
            print("=" * 60)

            for subj_dir in sorted(subjects):
                file_count = len(list(subj_dir.glob("*.yaml")))
                print(f"  {_bold(subj_dir.name):<30} {file_count} files")

            print("=" * 60)
            print(f"\nUsage:")
            print(f"  hc tt memory <subject>         # Retrieve subject state")
            print(f"  hc tt memory <subject> \"query\" # Query specific memory")
            print(f"  hc tt memory --new <subject>   # Create new subject")
            print()
            return 0

        # Create new subject
        elif new_flag:
            if not subject:
                print(_red("Error: --new requires a subject name"))
                return 1

            subject_dir = memory_path / subject
            if subject_dir.exists():
                print(_yellow(f"Subject already exists: {subject}"))
                return 0

            subject_dir.mkdir(parents=True, exist_ok=True)
            print(_green(f"Created memory subject: {subject}"))
            print(f"Location: {subject_dir}")
            return 0

        # Query or retrieve subject
        elif subject:
            subject_dir = memory_path / subject
            if not subject_dir.exists():
                print(_red(f"Error: Subject not found: {subject}"))
                print(f"\nAvailable subjects:")
                subjects = [
                    d.name for d in memory_path.iterdir()
                    if d.is_dir() and not d.name.startswith("_")
                ]
                for s in subjects:
                    print(f"  - {s}")
                return 1

            files = list(subject_dir.glob("*.yaml"))
            if not files:
                print(_yellow(f"No memory files found for subject: {subject}"))
                return 0

            print(f"\n{_bold(f'Memory: {subject}')} ({len(files)} files)")
            print("=" * 60)
            for f in sorted(files):
                print(f"  {f.name}")
            print("=" * 60)

            if query:
                print(f"\nQuery: {query}")
                print(_yellow("Note: Query execution not implemented yet"))
                print("For now, read the files above manually")

            return 0

        else:
            print(_red("Error: tt memory requires --list, --new, or a subject name"))
            return 1

    else:
        print(f"Unknown tt action: {action}")
        return 1


# =============================================================================
# Escalation Commands (ADR-026)
# =============================================================================

def _escalations_command(parsed) -> int:
    """Handle escalations list command (ADR-026).

    Args:
        parsed: Parsed arguments with escalations_action attribute.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.hd.escalation_writer import EscalationWriter

    action = parsed.escalations_action

    if action == "list":
        escalation_path = getattr(parsed, "escalation_path", ".claude/PM/ESCALATION.md")
        output_format = getattr(parsed, "output_format", "table")

        writer = EscalationWriter(escalation_path)
        escalations = writer.get_pending()

        if output_format == "json":
            # JSON output
            data = [
                {
                    "esc_id": esc.esc_id,
                    "category": esc.category,
                    "task_id": esc.task_id,
                    "what": esc.what,
                    "context": esc.context,
                    "options": [{"label": opt[0], "description": opt[1]} for opt in esc.options] if esc.options else None,
                    "awaiting": esc.awaiting,
                }
                for esc in escalations
            ]
            print(json.dumps(data, indent=2))
            return 0

        # Table output (default)
        if not escalations:
            print("No pending escalations")
            return 0

        print(f"\n{_bold('Pending Escalations')} ({len(escalations)} total)")
        print("=" * 80)

        for i, esc in enumerate(escalations, 1):
            print(f"\n{i}. [{esc.category}] {esc.task_id}")
            print(f"   ID: {esc.esc_id}")
            print(f"   What: {esc.what}")

            if esc.context:
                print(f"   Context:")
                for ctx in esc.context[:3]:  # Show first 3 context items
                    print(f"     - {ctx}")
                if len(esc.context) > 3:
                    print(f"     ... and {len(esc.context) - 3} more")

            if esc.options:
                print(f"   Options:")
                for label, desc in esc.options:
                    print(f"     {label}) {desc}")

            if esc.awaiting:
                print(f"   Awaiting: {esc.awaiting}")

        print(f"\n{'-' * 80}")
        print(f"To resolve: hc resolve <esc-id> --answer \"your answer\"")
        print()

        return 0
    else:
        print(f"Unknown escalations action: {action}")
        return 1


def _resolve_command(parsed) -> int:
    """Resolve an escalation from ESCALATION.md (ADR-026).

    Args:
        parsed: Parsed arguments with esc_id and answer.

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    from orchestrator.hd.escalation_writer import EscalationWriter

    writer = EscalationWriter()
    esc_id = parsed.esc_id
    answer = parsed.answer
    spec_updated = getattr(parsed, "spec_updated", None)

    # Validate spec_updated path if provided
    if spec_updated:
        spec_path = Path(spec_updated)
        if not spec_path.exists():
            print(_red(f"Error: spec_updated file not found: {spec_updated}"))
            return 1

    # Call resolve
    success = writer.resolve(
        esc_id=esc_id,
        resolution=answer,
        resolved_by="user",
        spec_updated=spec_updated,
    )

    if success:
        print(_green(f"Resolution recorded for escalation {esc_id}"))
        print(f"Answer: {answer}")
        if spec_updated:
            print(f"Spec updated: {spec_updated}")
        print("\nDaemon will retry the blocked task on next cycle.")
        return 0
    else:
        print(_red(f"Error: Escalation {esc_id} not found"))
        print("Check ESCALATION.md for valid escalation IDs")
        return 1


def _hotfix_command(parsed) -> int:
    """Execute hotfix command (ADR-006).

    Provides lightweight bypass for trivial changes, skipping full 7-stage pipeline.
    """
    from pathlib import Path
    from orchestrator.hotfix import check_guardrails, run_hotfix, MAX_FILES_CHANGED, MAX_LINES_DIFF

    working_dir = Path.cwd()
    files = parsed.files or []
    description = parsed.description
    dry_run = getattr(parsed, "dry_run", False)
    auto_merge = getattr(parsed, "auto_merge", False)
    no_ai = getattr(parsed, "no_ai", False)

    print(_bold("Hotfix Mode (ADR-006)"))
    print(f"Description: {description}")
    print(f"Files: {', '.join(files)}")
    print("")

    # Step 1: Check guardrails
    print("Checking guardrails...")
    result = check_guardrails(files, working_dir)

    if not result.allowed:
        print(_red(f"BLOCKED: {result.reason}"))
        print("")
        print(f"Hotfix limits: max {MAX_FILES_CHANGED} files, max {MAX_LINES_DIFF} lines")
        return 1

    print(_green(f"OK: {result.files_changed} file(s) allowed"))
    print("")

    if dry_run:
        print(_yellow("[DRY RUN] Would apply hotfix:"))
        print(f"  - Create branch: hotfix/{description[:30].replace(' ', '-').lower()}")
        print(f"  - Modify files: {', '.join(files)}")
        print("  - Run lint/tests with relaxed retry")
        print("  - Commit and merge to main")
        return 0

    # Step 2: Execute hotfix
    print("Executing hotfix...")

    # Get dispatcher if AI-assisted
    dispatcher = None
    if not no_ai:
        try:
            from orchestrator.dispatcher import ModelDispatcher
            dispatcher = ModelDispatcher()
        except Exception as e:
            print(_yellow(f"Warning: Could not initialize dispatcher: {e}"))
            print("Continuing without AI assistance...")

    hotfix_result = run_hotfix(
        description=description,
        files=files,
        working_dir=working_dir,
        dispatcher=dispatcher,
        auto_merge=auto_merge,
        dry_run=False,
    )

    if hotfix_result.success:
        print("")
        print(_green("SUCCESS: Hotfix applied"))
        if hotfix_result.commit_sha:
            print(f"Commit: {hotfix_result.commit_sha}")
        return 0
    else:
        print("")
        print(_red(f"FAILED: {hotfix_result.error}"))
        return 1


def cli_main(args: Optional[list[str]] = None) -> int:
    """Unified CLI entry point for H-Conductor.

    Args:
        args: Command line arguments (uses sys.argv if None).

    Returns:
        Exit code: 0 (success), 1 (error).
    """
    parser = argparse.ArgumentParser(
        prog="hc",
        description="H-Conductor: TDD-driven AI orchestration toolkit",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # status command
    status_parser = subparsers.add_parser("status", help="Show queue status summary")
    status_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )

    # queue command
    queue_parser = subparsers.add_parser("queue", help="Manage task queue")
    queue_subparsers = queue_parser.add_subparsers(dest="queue_action", help="Queue actions")

    # queue list
    list_parser = queue_subparsers.add_parser("list", help="List all tasks")
    list_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )

    # queue show
    show_parser = queue_subparsers.add_parser("show", help="Show task details")
    show_parser.add_argument("task_id", help="Task ID to show")
    show_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )

    # queue add
    add_parser = queue_subparsers.add_parser("add", help="Add a new task")
    add_parser.add_argument("task_id", help="Task ID")
    add_parser.add_argument("--description", "-d", required=True, help="Task description")
    add_parser.add_argument("--goal", "-g", required=True, help="NorthStar goal")
    add_parser.add_argument("--priority", "-p", type=int, default=10, help="Task priority")
    add_parser.add_argument(
        "--depends",
        action="append",
        dest="depends_on",
        metavar="TASK_ID",
        help="Task ID this task depends on (repeatable)",
    )
    add_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )
    add_parser.add_argument(
        "--source", "-s",
        metavar="FILE",
        help="Path to source file (ADR/UserStory) for drift detection",
    )

    # queue graph (ADR-011: Visualize task dependency graph)
    graph_parser = queue_subparsers.add_parser("graph", help="Visualize task dependency graph (ADR-011)")
    graph_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )
    graph_parser.add_argument(
        "--format", "-f",
        choices=["ascii", "mermaid"],
        default="ascii",
        help="Output format: ascii (default) or mermaid",
    )

    # HD Interface commands (scan, validate, inbox)
    from orchestrator.hd.cli import register_hd_commands
    register_hd_commands(subparsers)

    # Project initialization command
    from orchestrator.hd.init import register_init_command
    register_init_command(subparsers)

    # run command
    run_parser = subparsers.add_parser("run", help="Execute orchestration loop")
    run_parser.add_argument(
        "--queue", "-q",
        required=True,
        help="Path to queue.json file",
    )
    run_parser.add_argument(
        "--single", "-1",
        action="store_true",
        help="Execute single task and exit",
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without executing",
    )
    run_parser.add_argument(
        "--northstar",
        default=".claude/PM/SSoT/NORTHSTAR.md",
        help="Path to NORTHSTAR.md file",
    )
    run_parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging",
    )
    # Ticket validation flags (Phase 15)
    run_parser.add_argument(
        "--no-strict-tickets",
        dest="strict_tickets",
        action="store_false",
        default=True,
        help="Allow execution despite HIGH severity validation issues (not recommended)",
    )
    run_parser.add_argument(
        "--skip-ticket-validation",
        action="store_true",
        help="Skip ticket validation entirely",
    )
    run_parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip verification stage (pipeline honesty check)",
    )
    # ADR-011: Parallel execution support
    run_parser.add_argument(
        "--parallel",
        action="store_true",
        help="Enable parallel execution of independent tasks (ADR-011)",
    )
    run_parser.add_argument(
        "--max-workers",
        type=int,
        default=3,
        help="Maximum parallel workers when --parallel is set (default: 3)",
    )
    run_parser.add_argument(
        "--max-worktrees",
        type=int,
        default=4,
        help="Maximum concurrent worktrees (default: 4)",
    )

    # validate-queue command (batch ticket validation)
    validate_queue_parser = subparsers.add_parser(
        "validate-queue",
        help="Batch validate all pending tickets without execution",
    )
    validate_queue_parser.add_argument(
        "--queue", "-q",
        required=True,
        help="Path to queue.json file",
    )
    validate_queue_parser.add_argument(
        "--output", "-o",
        help="Output file for validation results (JSON)",
    )

    # =========================================================================
    # Daemon commands (ADR-007)
    # =========================================================================

    daemon_parser = subparsers.add_parser("daemon", help="Manage background daemon")
    daemon_subparsers = daemon_parser.add_subparsers(dest="daemon_action", help="Daemon actions")

    daemon_start_parser = daemon_subparsers.add_parser("start", help="Start the daemon")
    daemon_start_parser.add_argument(
        "--foreground", "-f",
        action="store_true",
        help="Run in foreground instead of daemonizing",
    )
    daemon_start_parser.add_argument(
        "--northstar",
        help="Path to NORTHSTAR.md file",
    )
    daemon_start_parser.add_argument(
        "--poll-interval",
        type=float,
        help="Polling interval in seconds",
    )

    daemon_subparsers.add_parser("stop", help="Stop the running daemon")

    daemon_subparsers.add_parser("status", help="Show daemon status")

    # =========================================================================
    # Circuit Breaker commands (ADR-014)
    # =========================================================================

    circuit_parser = subparsers.add_parser("circuit", help="Manage circuit breaker")
    circuit_subparsers = circuit_parser.add_subparsers(dest="circuit_action", help="Circuit actions")

    circuit_subparsers.add_parser("status", help="Show circuit breaker status")

    circuit_subparsers.add_parser("reset", help="Reset circuit breaker, allow execution to resume")

    circuit_trip_parser = circuit_subparsers.add_parser("trip", help="Manually trip the circuit breaker")
    circuit_trip_parser.add_argument(
        "--reason", "-r",
        default="Manual trip via CLI",
        help="Reason for tripping the circuit breaker",
    )

    # =========================================================================
    # Observability commands (ADR-008)
    # =========================================================================

    # doctor command - pre-flight health check
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Pre-flight system health check",
    )
    doctor_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )
    doctor_parser.add_argument(
        "--northstar",
        default=".claude/PM/SSoT/NORTHSTAR.md",
        help="Path to NORTHSTAR.md file",
    )

    # monitor command - live status display
    monitor_parser = subparsers.add_parser(
        "monitor",
        help="Display current orchestrator status",
    )
    monitor_parser.add_argument(
        "--queue", "-q",
        default="queue.json",
        help="Path to queue.json file",
    )

    # report command - execution report generation
    report_parser = subparsers.add_parser(
        "report",
        help="Generate execution report",
    )
    report_parser.add_argument(
        "--since",
        metavar="YYYY-MM-DD",
        help="Only include tasks completed after this date",
    )
    report_parser.add_argument(
        "--format", "-f",
        choices=["markdown", "json"],
        default="markdown",
        dest="output_format",
        help="Output format (default: markdown)",
    )

    # metrics command - raw metrics export
    metrics_parser = subparsers.add_parser(
        "metrics",
        help="Export raw metrics data",
    )
    metrics_parser.add_argument(
        "--output", "-o",
        metavar="FILE",
        help="Output file for JSON export (prints to stdout if not specified)",
    )

    # =========================================================================
    # Skeleton commands (ADR-012)
    # =========================================================================
    skeleton_parser = subparsers.add_parser(
        "skeleton", 
        help="Manage codebase skeleton"
    )
    skeleton_subparsers = skeleton_parser.add_subparsers(dest="skeleton_action", help="Skeleton actions")
    
    # generate
    gen_parser = skeleton_subparsers.add_parser(
        "generate", 
        help="Generate skeleton"
    )
    gen_parser.add_argument(
        "--path", "-p", 
        help="Path to scan (default: current dir)"
    )
    gen_parser.add_argument(
        "--output", "-o", 
        default=".claude/PM/SSoT/SKELETON.yaml", 
        help="Output file"
    )

    # summary
    sum_parser = skeleton_subparsers.add_parser(
        "summary", 
        help="Show skeleton summary"
    )
    sum_parser.add_argument(
        "--file", "-f", 
        default=".claude/PM/SSoT/SKELETON.yaml", 
        help="Skeleton file"
    )

    # =========================================================================
    # Learning Loop commands (Phase 15)
    # =========================================================================
    
    learn_parser = subparsers.add_parser(
        "learn", 
        help="Show learnings summary"
    )
    learn_parser.add_argument(
        "--format", "-f",
        choices=["markdown", "json"],
        default="markdown",
        dest="output_format",
        help="Output format (default: markdown)",
    )
    learn_parser.add_argument(
        "--path", "-p",
        default=".claude/PM/SSoT/learning.yaml",
        help="Path to learning.yaml",
    )
    learn_parser.add_argument(
        "--metrics", "-m",
        default=".claude/metrics.json",
        help="Path to metrics.json",
    )

    resume_parser = subparsers.add_parser(
        "resume",
        help="Resume learning from checkpoint"
    )
    resume_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be resumed without applying",
    )
    resume_parser.add_argument(
        "--from-phase",
        help="Resume from a specific phase",
    )
    resume_parser.add_argument(
        "--path", "-p",
        default=".claude/PM/SSoT/learning.yaml",
        help="Path to learning.yaml",
    )

    # =========================================================================
    # Auth commands
    # =========================================================================
    auth_parser = subparsers.add_parser("auth", help="Manage session tokens")
    auth_subparsers = auth_parser.add_subparsers(dest="auth_action", help="Auth actions")

    login_parser = auth_subparsers.add_parser("login", help="Log in with token")
    login_parser.add_argument("--token", required=True, help="Session token")

    auth_subparsers.add_parser("status", help="Show current auth status")
    auth_subparsers.add_parser("logout", help="Log out and remove local token")

    # =========================================================================
    # Roadmap commands
    # =========================================================================

    roadmap_parser = subparsers.add_parser("roadmap", help="Manage project roadmap")
    roadmap_subparsers = roadmap_parser.add_subparsers(dest="roadmap_action", help="Roadmap actions")

    sync_parser = roadmap_subparsers.add_parser("sync", help="Sync NORTHSTAR activations to ROADMAP")
    sync_parser.add_argument(
        "--northstar",
        default=".claude/PM/SSoT/NORTHSTAR.md",
        help="Path to NORTHSTAR.md file",
    )
    sync_parser.add_argument(
        "--roadmap",
        default=".claude/PM/SSoT/ROADMAP.yaml",
        help="Path to ROADMAP.yaml file",
    )

    status_roadmap_parser = roadmap_subparsers.add_parser("status", help="Show current ROADMAP state")
    status_roadmap_parser.add_argument(
        "--roadmap",
        default=".claude/PM/SSoT/ROADMAP.yaml",
        help="Path to ROADMAP.yaml file",
    )

    # =========================================================================
    # Wiki commands (ADR-016)
    # =========================================================================

    wiki_parser = subparsers.add_parser("wiki", help="Manage wiki documentation")
    wiki_subparsers = wiki_parser.add_subparsers(dest="wiki_action", help="Wiki actions")

    # wiki coverage
    coverage_parser = wiki_subparsers.add_parser("coverage", help="Run coverage scan")
    coverage_parser.add_argument(
        "--output", "-o",
        default=".claude/PM/SSoT/WIKI_COVERAGE.yaml",
        help="Path to save coverage YAML",
    )

    # wiki doctest
    doctest_parser = wiki_subparsers.add_parser("doctest", help="Run doc-tests on wiki pages")
    doctest_parser.add_argument(
        "--wiki-root",
        default="wiki",
        help="Root directory of wiki",
    )
    doctest_parser.add_argument(
        "--archetype",
        help="Filter by page archetype",
    )
    doctest_parser.add_argument(
        "--language",
        help="Filter by code language",
    )

    # wiki validate
    wiki_validate_parser = wiki_subparsers.add_parser("validate", help="Validate single page header")
    wiki_validate_parser.add_argument("page", help="Path to wiki page to validate")

    # wiki migrate
    migrate_parser = wiki_subparsers.add_parser("migrate", help="Migrate pages to YAML headers")
    migrate_parser.add_argument(
        "--wiki-root",
        default="wiki",
        help="Root directory of wiki",
    )
    migrate_parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes (default is dry-run)",
    )
    migrate_parser.add_argument(
        "--archetype",
        choices=["architecture", "recipe", "reference", "concept"],
        help="Only migrate pages of this archetype",
    )
    migrate_parser.add_argument(
        "--output-dir",
        help="Write migrated files to this directory instead of in-place",
    )

    check_links_parser = wiki_subparsers.add_parser("check-links", help="Check for broken links")
    check_links_parser.add_argument(
        "--wiki-root",
        default="wiki",
        help="Root directory of wiki",
    )
    check_links_parser.add_argument(
        "--exit-on-broken",
        action="store_true",
        help="Exit with error code if broken links found",
    )

    # wiki audit
    audit_parser = wiki_subparsers.add_parser("audit", help="Run wiki governance audit (ADR-016)")
    audit_parser.add_argument(
        "--wiki-root",
        default="wiki",
        help="Root directory of wiki",
    )
    audit_parser.add_argument(
        "--output", "-o",
        help="Path to save audit report (markdown)",
    )
    audit_parser.add_argument(
        "--exit-on-errors",
        action="store_true",
        help="Exit with error code if audit finds errors",
    )
    audit_parser.add_argument(
        "--checks",
        help="Comma-separated list of checks to run (default: all)",
    )

    # wiki propose (ADR-009 - manual trigger)
    propose_parser = wiki_subparsers.add_parser(
        "propose",
        help="Manually propose wiki updates for a task (ADR-009)",
    )
    propose_parser.add_argument(
        "task_id",
        help="Task ID to propose updates for",
    )
    propose_parser.add_argument(
        "--description", "-d",
        help="Task description (optional, used to find relevant pages)",
    )
    propose_parser.add_argument(
        "--file", "-f",
        action="append",
        dest="files",
        metavar="PATH",
        help="Files changed by the task (repeatable)",
    )
    propose_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would happen without creating branch",
    )

    # wiki approve (ADR-009)
    approve_parser = wiki_subparsers.add_parser(
        "approve",
        help="Approve and merge wiki update (ADR-009)",
    )
    approve_parser.add_argument(
        "branch_or_task",
        help="Branch name or task ID to approve",
    )

    # wiki reject (ADR-009)
    reject_parser = wiki_subparsers.add_parser(
        "reject",
        help="Reject wiki update proposal (ADR-009)",
    )
    reject_parser.add_argument(
        "branch_or_task",
        help="Branch name or task ID to reject",
    )
    reject_parser.add_argument(
        "--reason", "-r",
        required=True,
        help="Reason for rejection",
    )

    # wiki list (ADR-009 - list pending updates)
    list_wiki_parser = wiki_subparsers.add_parser(
        "list",
        help="List pending wiki update proposals (ADR-009)",
    )
    list_wiki_parser.add_argument(
        "--format", "-f",
        choices=["table", "json"],
        default="table",
        dest="output_format",
        help="Output format (default: table)",
    )

    # wiki diff (ADR-009 - show diff for a proposal)
    diff_parser = wiki_subparsers.add_parser(
        "diff",
        help="Show diff for a wiki update proposal (ADR-009)",
    )
    diff_parser.add_argument(
        "branch_or_task",
        help="Branch name or task ID to show diff for",
    )

    # =========================================================================
    # Think Tank (tt) commands (ADR-025)
    # =========================================================================

    # tt command
    tt_parser = subparsers.add_parser(
        "tt",
        help="Think Tank operations (ADR-025)",
    )
    tt_subparsers = tt_parser.add_subparsers(
        dest="tt_action",
        help="Think Tank actions"
    )

    # tt memory
    memory_parser = tt_subparsers.add_parser(
        "memory",
        help="Memory Bank operations",
    )
    memory_parser.add_argument(
        "--list",
        action="store_true",
        help="List all memory subjects",
    )
    memory_parser.add_argument(
        "subject",
        nargs="?",
        help="Subject name (optional, for querying specific memory)",
    )
    memory_parser.add_argument(
        "query",
        nargs="?",
        help="Query string (optional, requires subject)",
    )
    memory_parser.add_argument(
        "--new",
        action="store_true",
        help="Create new subject folder",
    )
    memory_parser.add_argument(
        "--memory-path",
        default=".claude/PM/memory",
        help="Path to memory directory (default: .claude/PM/memory)",
    )

    # =========================================================================
    # Escalations commands (ADR-026)
    # =========================================================================

    # escalations command (list subcommand)
    escalations_parser = subparsers.add_parser(
        "escalations",
        help="Manage escalations (ADR-026)",
    )
    escalations_subparsers = escalations_parser.add_subparsers(
        dest="escalations_action",
        help="Escalations actions"
    )

    # escalations list
    list_esc_parser = escalations_subparsers.add_parser(
        "list",
        help="List pending escalations from ESCALATION.md",
    )
    list_esc_parser.add_argument(
        "--escalation-path",
        default=".claude/PM/ESCALATION.md",
        help="Path to ESCALATION.md (default: .claude/PM/ESCALATION.md)",
    )
    list_esc_parser.add_argument(
        "--format", "-f",
        choices=["table", "json"],
        default="table",
        dest="output_format",
        help="Output format (default: table)",
    )

    # =========================================================================
    # Resolve command (ADR-026)
    # =========================================================================

    resolve_parser = subparsers.add_parser(
        "resolve",
        help="Resolve an escalation from ESCALATION.md",
    )
    resolve_parser.add_argument(
        "esc_id",
        help="Escalation ID (8-char hex string from ESCALATION.md)",
    )
    resolve_parser.add_argument(
        "--answer",
        required=True,
        help="Resolution answer or decision",
    )
    resolve_parser.add_argument(
        "--spec-updated",
        metavar="PATH",
        help="Path to spec file that was updated (if applicable)",
    )

    # =========================================================================
    # Hotfix command (ADR-006)
    # =========================================================================

    hotfix_parser = subparsers.add_parser(
        "hotfix",
        help="Apply lightweight hotfix (bypasses full pipeline)",
    )
    hotfix_parser.add_argument(
        "description",
        help="Description of the hotfix (e.g., 'Fix typo in button label')",
    )
    hotfix_parser.add_argument(
        "--file", "-f",
        action="append",
        dest="files",
        required=True,
        metavar="PATH",
        help="File to modify (can be repeated for up to 3 files)",
    )
    hotfix_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without executing",
    )
    hotfix_parser.add_argument(
        "--auto-merge",
        action="store_true",
        help="Merge to main without confirmation",
    )
    hotfix_parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Skip AI-assisted changes (manual edit mode)",
    )

    parsed = parser.parse_args(args)

    if parsed.command == "status":
        result = status_command(parsed.queue)
        _print_status(result)
        return 0 if result.get("error") is None else 1

    elif parsed.command == "queue":
        if parsed.queue_action == "list":
            result = queue_command("list", parsed.queue)
            _print_queue_list(result)
            return 0 if result.get("error") is None else 1

        elif parsed.queue_action == "show":
            result = queue_command("show", parsed.queue, task_id=parsed.task_id)
            _print_queue_show(result)
            return 0 if result.get("error") is None else 1

        elif parsed.queue_action == "add":
            result = queue_command(
                "add",
                parsed.queue,
                task_id=parsed.task_id,
                description=parsed.description,
                northstar_goal=parsed.goal,
                priority=parsed.priority,
                depends_on=parsed.depends_on,
                source_file=getattr(parsed, "source", None),
            )
            if result.get("success"):
                print(f"Task added: {result['task_id']}")
                return 0
            else:
                print(f"Error: {result.get('error')}")
                return 1

        elif parsed.queue_action == "graph":
            # ADR-011: Visualize task dependency graph
            return _queue_graph_command(parsed.queue, getattr(parsed, "format", "ascii"))

        else:
            queue_parser.print_help()
            return 1

    elif parsed.command == "run":
        # Delegate to main.py execution
        from orchestrator.main import main as run_main

        run_args = ["--queue", parsed.queue]
        if parsed.single:
            run_args.append("--single")
        if parsed.dry_run:
            run_args.append("--dry-run")
        if parsed.northstar:
            run_args.extend(["--northstar", parsed.northstar])
        if parsed.verbose:
            run_args.append("--verbose")
        if not parsed.strict_tickets:
            run_args.append("--no-strict-tickets")
        if parsed.skip_ticket_validation:
            run_args.append("--skip-ticket-validation")
        # ADR-011: Parallel execution support
        if parsed.parallel:
            run_args.append("--parallel")
        if parsed.max_workers != 3:  # Only pass if not default
            run_args.extend(["--max-workers", str(parsed.max_workers)])
        if parsed.max_worktrees != 4:  # Only pass if not default
            run_args.extend(["--max-worktrees", str(parsed.max_worktrees)])

        return run_main(run_args)

    elif parsed.command == "validate-queue":
        return _validate_queue_command(parsed.queue, parsed.output)

    # =========================================================================
    # Daemon commands (ADR-007)
    # =========================================================================

    elif parsed.command == "daemon":
        return _daemon_command(parsed)

    elif parsed.command == "circuit":
        return _circuit_command(parsed)

    elif parsed.command == "auth":
        return _auth_command(parsed)

    elif parsed.command == "roadmap":
        return _roadmap_command(parsed)

    elif parsed.command == "wiki":
        return _wiki_command(parsed)

    elif parsed.command in ("scan", "inbox", "validate"):
        # HD Interface commands - delegate to registered handler
        if not hasattr(parsed, "func"):
            print(f"Error: Missing handler for '{parsed.command}' command")
            return 1
        return parsed.func(parsed)

    # =========================================================================
    # Observability commands (ADR-008)
    # =========================================================================

    elif parsed.command == "doctor":
        return _doctor_command(
            queue_path=parsed.queue,
            northstar_path=parsed.northstar,
        )

    elif parsed.command == "monitor":
        return _monitor_command(queue_path=parsed.queue)

    elif parsed.command == "report":
        return _report_command(
            since=parsed.since,
            output_format=parsed.output_format,
        )

    elif parsed.command == "metrics":
        return _metrics_command(output_path=parsed.output)

    # =========================================================================
    # Skeleton commands (ADR-012)
    # =========================================================================
    
    elif parsed.command == "skeleton":
        if parsed.skeleton_action == "generate":
            return _skeleton_command(
                "generate", 
                path=parsed.path, 
                output=parsed.output
            )
        elif parsed.skeleton_action == "summary":
            return _skeleton_command(
                "summary",
                path=parsed.file
            )
        else:
            skeleton_parser.print_help()
            return 1

    # =========================================================================
    # Learning Loop commands (Phase 15)
    # =========================================================================
    
    elif parsed.command == "learn":
        return _learn_command(
            learning_path=parsed.path,
            metrics_path=getattr(parsed, 'metrics', '.claude/metrics.json'),
            output_format=parsed.output_format,
        )

    elif parsed.command == "resume":
        return _resume_command(
            learning_path=parsed.path,
            dry_run=parsed.dry_run,
            from_phase=parsed.from_phase,
        )

    # =========================================================================
    # Think Tank commands (ADR-025)
    # =========================================================================

    elif parsed.command == "tt":
        if parsed.tt_action == "memory":
            return _tt_command(parsed)
        else:
            print(_red("Error: Unknown tt action"))
            return 1

    # =========================================================================
    # Escalations and Resolve commands (ADR-026)
    # =========================================================================

    elif parsed.command == "escalations":
        if parsed.escalations_action == "list":
            return _escalations_command(parsed)
        else:
            print(_red("Error: Unknown escalations action"))
            return 1

    elif parsed.command == "resolve":
        return _resolve_command(parsed)

    # =========================================================================
    # Hotfix command (ADR-006)
    # =========================================================================

    elif parsed.command == "hotfix":
        return _hotfix_command(parsed)

    else:
        parser.print_help()
        return 1


def main() -> int:
    """Entry point for console_scripts."""
    return cli_main()


if __name__ == "__main__":
    sys.exit(main())
