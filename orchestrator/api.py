"""FastAPI wrapper for headless orchestrator per ADR-013.

BOS-006: Minimal FastAPI app for localhost v1.
T-002: Bearer token authentication via HC_AUTH_TOKEN env var.
"""

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, BackgroundTasks, HTTPException, Depends, Query, Header
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

# SSE support - try sse-starlette, fall back to manual implementation
try:
    from sse_starlette.sse import EventSourceResponse
    SSE_AVAILABLE = True
except ImportError:
    SSE_AVAILABLE = False
    EventSourceResponse = None  # Will use manual SSE

from orchestrator.headless.summary import SummaryManager, generate_execution_id
from orchestrator.headless.locking import NorthstarLock
from orchestrator.hd.inbox_writer import InboxWriter
from orchestrator.queue_manager import QueueManager, QueueManagerRegistry
from orchestrator.auth import (
    AuthError,
    get_configured_token,
    verify_token as auth_verify_token,
)
from orchestrator.backup import (
    backup_project,
    list_backups,
    restore_project,
    BackupError,
)
from orchestrator.observability.events import (
    subscribe,
    get_recent_events,
    ExecutionEvent,
)

logger = logging.getLogger(__name__)

# Security - Bearer token auth per T-002
security = HTTPBearer(auto_error=False)

# Constants for file paths
QUEUE_PATH = Path(".claude/queue.json")
METRICS_PATH = Path(".claude/metrics.json")
INBOX_PATH = Path(".claude/PM/INBOX.md")
NORTHSTAR_PATH = Path(".claude/PM/SSoT/NORTHSTAR.md")
HEARTBEAT_PATH = Path("daemon-heartbeat.json")

# Task prefix mapping for phase detection
TASK_PREFIX_TO_PHASE = {
    "BOS": "PHASE-013",
    "DAEMON": "PHASE-014",
    "LEARN": "PHASE-015",
    "UI": "PHASE-016",
    "T": "PHASE-016",
}


async def verify_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> Optional[str]:
    """
    Dependency to verify Bearer token using auth.py module.

    Behavior:
    - If HC_AUTH_TOKEN env var is NOT set: Allow passthrough (optional auth)
    - If HC_AUTH_TOKEN IS set: Require valid Bearer token, return 401 on failure

    Returns:
        The token string if authenticated, None if auth is disabled (passthrough).

    Raises:
        HTTPException(401): If auth is enabled but token is missing/invalid.
    """
    configured_token = get_configured_token()

    # Optional auth: if no token configured, allow passthrough
    if configured_token is None:
        return None

    # Auth is enabled - token is required
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Authorization header required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Verify the token using auth.py
    try:
        if auth_verify_token(credentials.credentials):
            return credentials.credentials
        else:
            raise HTTPException(
                status_code=401,
                detail="Invalid token",
                headers={"WWW-Authenticate": "Bearer"},
            )
    except AuthError as e:
        # This shouldn't happen since we already checked configured_token,
        # but handle gracefully
        logger.error(f"Auth error: {e.code} - {e.message}")
        raise HTTPException(
            status_code=401,
            detail=e.message,
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_queue_manager(
    x_project_root: str = Header(..., description="Project root directory path")
) -> QueueManager:
    """Dependency to get QueueManager instance for a project.

    Uses X-Project-Root header to resolve the correct QueueManager instance
    from the registry. Each project gets its own isolated instance.

    Args:
        x_project_root: Project root directory path from header.

    Returns:
        QueueManager instance for the specified project.

    Raises:
        HTTPException 400: If X-Project-Root header is missing.
        HTTPException 400: If project root path is invalid.
    """
    if not x_project_root:
        raise HTTPException(
            status_code=400,
            detail="X-Project-Root header is required"
        )

    project_path = Path(x_project_root)
    if not project_path.exists():
        raise HTTPException(
            status_code=400,
            detail=f"Project root does not exist: {x_project_root}"
        )

    return QueueManagerRegistry.get_instance(x_project_root)


def get_optional_queue_manager(
    x_project_root: Optional[str] = Header(None, description="Project root directory path")
) -> Optional[QueueManager]:
    """Dependency to optionally get QueueManager instance.

    Like get_queue_manager but returns None if header not provided.
    Useful for endpoints that can work with or without project context.

    Args:
        x_project_root: Optional project root directory path from header.

    Returns:
        QueueManager instance if header provided, None otherwise.

    Raises:
        HTTPException 400: If header provided but path is invalid.
    """
    if not x_project_root:
        return None

    project_path = Path(x_project_root)
    if not project_path.exists():
        raise HTTPException(
            status_code=400,
            detail=f"Project root does not exist: {x_project_root}"
        )

    return QueueManagerRegistry.get_instance(x_project_root)

# FastAPI app instance
app = FastAPI(
    title="H-Conductor API",
    description="Headless orchestrator REST API per ADR-013",
    version="0.1.0",
)

# Global state for execution tracking
_current_execution_id: Optional[str] = None
_current_task_id: Optional[str] = None
_is_running: bool = False
_progress: float = 0.0

class RunRequest(BaseModel):
    queue_path: str = "queue.json"
    dry_run: bool = False

class RunResponse(BaseModel):
    execution_id: str
    message: str

class StatusResponse(BaseModel):
    status: str
    execution_id: Optional[str] = None
    current_task: Optional[str] = None
    progress: float = 0.0

class HealthResponse(BaseModel):
    healthy: bool
    checks: dict

class InboxMessage(BaseModel):
    category: str
    time: str
    date: str
    task_id: Optional[str] = None
    message: str

class InboxResponse(BaseModel):
    messages: List[InboxMessage]
    total: int

class ArchivedPhase(BaseModel):
    phase: str
    total_tasks: int
    completed: int
    blocked: int
    success_rate: float
    avg_duration: float

class ArchiveResponse(BaseModel):
    archived_phases: List[ArchivedPhase]

class StageBreakdown(BaseModel):
    tdd: float = 0.0
    qa: float = 0.0
    other: float = 0.0

class PhaseMetrics(BaseModel):
    total_tasks: int
    completed: int
    blocked: int
    in_progress: int
    open: int
    success_rate: float
    avg_duration: float
    total_retries: int
    stage_breakdown: StageBreakdown

class TodayMetrics(BaseModel):
    completed: int
    blocked: int
    total_retries: int

class MetricsResponse(BaseModel):
    current_phase: Optional[str]
    phases: Dict[str, PhaseMetrics]
    today: TodayMetrics

class AckResponse(BaseModel):
    success: bool
    archived: bool

class RealitySummaryResponse(BaseModel):
    average_score: Optional[float] = None
    average_percentage: Optional[float] = None
    last_n: int

class RealityHistoryResponse(BaseModel):
    metrics: List[Dict[str, Any]]
    count: int
    showing: int
    error: Optional[str] = None


# Backup/Restore models (T-006)
class BackupRequest(BaseModel):
    """Request to create a project backup."""
    backup_dir: str = ".claude/backups"


class BackupResponse(BaseModel):
    """Response from creating a backup."""
    success: bool
    backup_path: str
    message: str


class BackupInfo(BaseModel):
    """Information about a single backup file."""
    path: str
    filename: str
    size_bytes: int
    created: str


class BackupsListResponse(BaseModel):
    """Response from listing available backups."""
    backups: List[BackupInfo]
    total: int


class RestoreRequest(BaseModel):
    """Request to restore a project from backup."""
    backup_path: str
    target_dir: Optional[str] = None  # If None, restores to project root


class RestoreResponse(BaseModel):
    """Response from restoring a backup."""
    success: bool
    restored_path: str
    message: str


class SchemaResponse(BaseModel):
    """Response containing a JSON schema."""
    model_name: str
    schema_: Dict[str, Any]

def _load_json_file(path: Path, required: bool = True) -> Optional[Dict[str, Any]]:
    """Helper to load JSON from a file with error handling."""
    if not path.exists():
        if required:
            raise HTTPException(status_code=404, detail=f"File {path.name} not found")
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=500, detail=f"Invalid JSON in {path.name}: {e}")

def _get_phase_from_task_id(task_id: str) -> str:
    """Extract phase name from task_id prefix."""
    prefix_match = re.match(r"^([A-Z]+)-\d+", task_id)
    if prefix_match:
        prefix = prefix_match.group(1)
        return TASK_PREFIX_TO_PHASE.get(prefix, f"UNKNOWN-{prefix}")
    return "UNKNOWN"

def _parse_inbox(content: str) -> List[InboxMessage]:
    """Parse INBOX.md content into structured messages."""
    messages = []
    current_date = ""

    header_pattern = re.compile(r"^### \[(\w+)\]\s*(\d{1,2}:\d{2})?")
    date_pattern = re.compile(r"^## (\d{4}-\d{2}-\d{2})")
    task_pattern = re.compile(r"Task [`']?(\S+?)[`']?\s+")

    sections = content.split('\n')
    i = 0
    while i < len(sections):
        line = sections[i].strip()
        date_match = date_pattern.match(line)
        if date_match:
            current_date = date_match.group(1)
            i += 1
            continue

        header_match = header_pattern.match(line)
        if header_match:
            category, time = header_match.groups()
            time = time or ""
            
            body_lines = []
            i += 1
            while i < len(sections):
                next_line = sections[i]
                if next_line.startswith("### [") or next_line.startswith("## "):
                    break
                if next_line.strip():
                    body_lines.append(next_line)
                i += 1

            message_text = '\n'.join(body_lines)
            task_match = task_pattern.search(message_text)
            
            messages.append(InboxMessage(
                category=category,
                time=time,
                date=current_date,
                task_id=task_match.group(1) if task_match else None,
                message=message_text[:500] if len(message_text) > 500 else message_text
            ))
        else:
            i += 1
    return messages

def _compute_stage_breakdown(stage_durations: dict) -> StageBreakdown:
    """Compute stage breakdown as percentages."""
    tdd_time = stage_durations.get("tdd", 0)
    qa_time = stage_durations.get("qa", 0)
    other_time = sum(v for k, v in stage_durations.items() if k not in ("tdd", "qa"))
    
    total = tdd_time + qa_time + other_time
    if total <= 0:
        return StageBreakdown()

    return StageBreakdown(
        tdd=round((tdd_time / total) * 100, 1),
        qa=round((qa_time / total) * 100, 1),
        other=round((other_time / total) * 100, 1),
    )

def _aggregate_phases_from_metrics(metrics_data: dict) -> List[ArchivedPhase]:
    """Aggregate completed tasks by phase from metrics data."""
    completed_tasks = metrics_data.get("completed_tasks", [])
    phase_map: Dict[str, Dict] = {}

    for task in completed_tasks:
        phase = _get_phase_from_task_id(task.get("task_id", ""))
        data = phase_map.setdefault(phase, {"total": 0, "completed": 0, "blocked": 0, "durations": []})
        
        data["total"] += 1
        status = task.get("final_status", "")
        if status == "complete":
            data["completed"] += 1
        elif status == "blocked":
            data["blocked"] += 1

        duration = task.get("total_duration", 0)
        if duration > 0:
            data["durations"].append(duration)

    result = []
    for phase, data in sorted(phase_map.items()):
        total = data["total"]
        finished = data["completed"] + data["blocked"]
        success_rate = (data["completed"] / finished * 100) if finished > 0 else 0.0
        avg_dur = sum(data["durations"]) / len(data["durations"]) if data["durations"] else 0.0
        
        result.append(ArchivedPhase(
            phase=phase,
            total_tasks=total,
            completed=data["completed"],
            blocked=data["blocked"],
            success_rate=round(success_rate, 1),
            avg_duration=round(avg_dur, 1)
        ))
    return result

def _aggregate_metrics_by_phase(metrics_data: dict, queue_data: Optional[dict]) -> MetricsResponse:
    """Aggregate execution metrics grouped by phase."""
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    phase_stats: Dict[str, Dict] = {}

    def get_stats(phase: str):
        return phase_stats.setdefault(phase, {
            "completed": 0, "blocked": 0, "in_progress": 0, "open": 0,
            "durations": [], "retries": 0, "stage_durations": {"tdd": 0.0, "qa": 0.0, "other": 0.0}
        })

    all_completed = metrics_data.get("completed_tasks", [])
    task_id_to_final_task: Dict[str, Dict] = {}
    task_id_to_retries: Dict[str, int] = {}

    for task in all_completed:
        tid = task.get("task_id", "")
        task_id_to_retries[tid] = task_id_to_retries.get(tid, 0) + task.get("green_retries", 0)
        
        existing = task_id_to_final_task.get(tid)
        if not existing or task.get("start_time", "") > existing.get("start_time", ""):
            task_id_to_final_task[tid] = task

    today_completed = 0
    today_blocked = 0
    today_retries = 0

    for tid, task in task_id_to_final_task.items():
        phase = _get_phase_from_task_id(tid)
        stats = get_stats(phase)
        
        status = task.get("final_status", "")
        if status == "complete": stats["completed"] += 1
        elif status == "blocked": stats["blocked"] += 1
        
        retries = task_id_to_retries[tid]
        stats["retries"] += retries
        
        duration = task.get("total_duration", 0)
        if duration > 0: stats["durations"].append(duration)
        
        for s, t in task.get("stage_durations", {}).items():
            key = s if s in ("tdd", "qa") else "other"
            stats["stage_durations"][key] += t

        if task.get("start_time", "").startswith(today_str):
            if status == "complete": today_completed += 1
            elif status == "blocked": today_blocked += 1
            today_retries += retries

    current_phase = None
    for task in metrics_data.get("in_progress_tasks", []):
        phase = _get_phase_from_task_id(task.get("task_id", ""))
        get_stats(phase)["in_progress"] += 1
        current_phase = phase

    if queue_data:
        for task in queue_data.get("tasks", []):
            tid = task.get("task_id") or task.get("id", "")
            phase = _get_phase_from_task_id(tid)
            status = task.get("status", "")
            if status == "open": get_stats(phase)["open"] += 1
            elif status == "in_progress":
                get_stats(phase)["in_progress"] += 1
                current_phase = phase

    if not current_phase and all_completed:
        current_phase = _get_phase_from_task_id(all_completed[-1].get("task_id", ""))

    phases = {
        phase: PhaseMetrics(
            total_tasks=s["completed"] + s["blocked"] + s["in_progress"] + s["open"],
            completed=s["completed"],
            blocked=s["blocked"],
            in_progress=s["in_progress"],
            open=s["open"],
            success_rate=round((s["completed"] / (s["completed"] + s["blocked"]) * 100), 1) if (s["completed"] + s["blocked"]) > 0 else 0.0,
            avg_duration=round(sum(s["durations"]) / len(s["durations"]), 1) if s["durations"] else 0.0,
            total_retries=s["retries"],
            stage_breakdown=_compute_stage_breakdown(s["stage_durations"])
        ) for phase, s in phase_stats.items()
    }

    return MetricsResponse(
        current_phase=current_phase,
        phases=phases,
        today=TodayMetrics(completed=today_completed, blocked=today_blocked, total_retries=today_retries)
    )

def _run_execution_async(project_root: str, queue_path: str, dry_run: bool) -> None:
    """Background task to run orchestrator execution.

    Args:
        project_root: Project root directory for context.
        queue_path: Path to queue file (relative or absolute).
        dry_run: If True, simulate execution without changes.
    """
    global _is_running, _current_execution_id, _current_task_id, _progress
    try:
        _is_running = True
        sm = SummaryManager()
        _current_execution_id = sm.start_execution()
        # Use registry to get project-specific QueueManager instance
        qm = QueueManagerRegistry.get_instance(project_root)
        qm.load()
        _progress = 100.0
    except Exception as e:
        logger.error(f"Execution failed: {e}")
    finally:
        _is_running = False
        _current_task_id = None


@app.post("/api/run", response_model=RunResponse)
async def api_run(
    request: RunRequest,
    background_tasks: BackgroundTasks,
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Start orchestrator execution for a project.

    Requires X-Project-Root header to identify the project context.
    """
    global _is_running, _current_execution_id
    if _is_running:
        raise HTTPException(status_code=409, detail=f"Execution already running: {_current_execution_id}")

    lock = NorthstarLock()
    if lock.is_locked():
        raise HTTPException(status_code=409, detail=f"Lock held by execution {lock.get_lock_info().get('execution_id', 'unknown')}")

    _current_execution_id = generate_execution_id()
    project_root = str(queue_manager.project_root)
    background_tasks.add_task(_run_execution_async, project_root, request.queue_path, request.dry_run)
    return RunResponse(execution_id=_current_execution_id, message="Execution started")

@app.get("/api/status", response_model=StatusResponse)
async def api_status(_token: str = Depends(verify_token)):
    return StatusResponse(status="running" if _is_running else "idle", execution_id=_current_execution_id, current_task=_current_task_id, progress=_progress)

@app.get("/api/summary")
async def api_summary(_token: str = Depends(verify_token)):
    summary = SummaryManager().read_summary()
    if summary is None:
        raise HTTPException(status_code=404, detail="No summary.json found")
    return summary

@app.get("/api/health", response_model=HealthResponse)
async def api_health(
    queue_manager: Optional[QueueManager] = Depends(get_optional_queue_manager),
):
    """Health check endpoint.

    Optionally accepts X-Project-Root header for project-specific checks.
    Without header, uses default paths relative to current directory.
    """
    if queue_manager:
        # Project-specific health check
        project_root = queue_manager.project_root
        queue_path = project_root / ".claude" / "queue.json"
        northstar_path = project_root / ".claude" / "PM" / "SSoT" / "NORTHSTAR.md"
        checks = {
            "queue_exists": queue_path.exists(),
            "northstar_exists": northstar_path.exists(),
            "no_stale_lock": not NorthstarLock().is_locked(),
            "project_root": str(project_root),
        }
    else:
        # Default health check (backward compatible)
        checks = {
            "queue_exists": QUEUE_PATH.exists(),
            "northstar_exists": NORTHSTAR_PATH.exists(),
            "no_stale_lock": not NorthstarLock().is_locked()
        }
    return HealthResponse(healthy=all(v for k, v in checks.items() if k != "project_root"), checks=checks)

@app.get("/api/queue")
async def api_queue(
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get queue data for a project.

    Requires X-Project-Root header to identify the project context.
    """
    try:
        queue = queue_manager.load()
        return queue.model_dump(mode="json")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Queue file not found")

@app.get("/api/inbox", response_model=InboxResponse)
async def api_inbox(
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get inbox messages for a project.

    Requires X-Project-Root header to identify the project context.
    """
    inbox_path = queue_manager.project_root / ".claude" / "PM" / "INBOX.md"
    if not inbox_path.exists():
        return InboxResponse(messages=[], total=0)
    messages = _parse_inbox(inbox_path.read_text())
    return InboxResponse(messages=messages, total=len(messages))

@app.post("/api/inbox/{msg_id}/ack", response_model=AckResponse)
async def api_inbox_ack(
    msg_id: str,
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Acknowledge and archive an inbox message.

    Requires X-Project-Root header to identify the project context.
    """
    inbox_path = queue_manager.project_root / ".claude" / "PM" / "INBOX.md"
    if not inbox_path.exists():
        raise HTTPException(status_code=404, detail="INBOX.md not found")
    if InboxWriter(str(inbox_path)).archive_message(msg_id):
        return AckResponse(success=True, archived=True)
    raise HTTPException(status_code=404, detail=f"Message '{msg_id}' not found")

@app.get("/api/queue/archive", response_model=ArchiveResponse)
async def api_queue_archive(
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get archived queue data for a project.

    Requires X-Project-Root header to identify the project context.
    """
    metrics_path = queue_manager.project_root / ".claude" / "metrics.json"
    metrics = _load_json_file(metrics_path, required=False)
    return ArchiveResponse(archived_phases=_aggregate_phases_from_metrics(metrics) if metrics else [])

@app.get("/api/metrics", response_model=MetricsResponse)
async def api_metrics(
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get aggregated metrics for a project.

    Requires X-Project-Root header to identify the project context.
    """
    metrics_path = queue_manager.project_root / ".claude" / "metrics.json"
    queue_path = queue_manager.project_root / ".claude" / "queue.json"
    metrics = _load_json_file(metrics_path, required=False)
    if not metrics:
        return MetricsResponse(current_phase=None, phases={}, today=TodayMetrics(completed=0, blocked=0, total_retries=0))
    queue = _load_json_file(queue_path, required=False)
    return _aggregate_metrics_by_phase(metrics, queue)

@app.get("/api/reality", response_model=RealitySummaryResponse)
async def api_get_reality(
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get current reality metric summary for a project.

    Requires X-Project-Root header to identify the project context.
    """
    from orchestrator.verification.metrics import RealityTracker

    metrics_path = queue_manager.project_root / ".claude" / "metrics.json"
    tracker = RealityTracker(metrics_path=str(metrics_path))
    average = tracker.get_average(last_n=10)

    return RealitySummaryResponse(
        average_score=average,
        average_percentage=average * 100 if average else None,
        last_n=10,
    )


@app.get("/api/reality/history", response_model=RealityHistoryResponse)
async def api_get_reality_history(
    limit: int = Query(50, description="Maximum number of history items to return"),
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get historical reality metrics for a project.

    Requires X-Project-Root header to identify the project context.
    """
    metrics_path = queue_manager.project_root / ".claude" / "metrics.json"
    if not metrics_path.exists():
        return RealityHistoryResponse(metrics=[], count=0, showing=0)

    try:
        data = json.loads(metrics_path.read_text())
        metrics = data.get("reality_metrics", [])
        return RealityHistoryResponse(
            metrics=metrics[-limit:] if limit else metrics,
            count=len(metrics),
            showing=min(limit, len(metrics)) if limit else len(metrics),
        )
    except json.JSONDecodeError:
        return RealityHistoryResponse(
            metrics=[], count=0, showing=0, error="Invalid metrics file"
        )

@app.get("/api/observability/heartbeat")
async def api_get_heartbeat(
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Get daemon heartbeat for a project.

    Requires X-Project-Root header to identify the project context.
    """
    heartbeat_path = queue_manager.project_root / "daemon-heartbeat.json"
    return _load_json_file(heartbeat_path)

@app.get("/api/observability/metrics")
async def api_get_observability_metrics(
    queue_manager: QueueManager = Depends(get_queue_manager),
    limit: Optional[int] = Query(None, description="Maximum number of items to return"),
    offset: int = Query(0, description="Number of items to skip"),
    since: Optional[str] = Query(None, description="ISO timestamp to filter tasks after"),
    _token: str = Depends(verify_token),
):
    """Expose raw metrics.json with optional filtering and pagination.

    Requires X-Project-Root header to identify the project context.
    """
    metrics_path = queue_manager.project_root / ".claude" / "metrics.json"
    metrics = _load_json_file(metrics_path, required=False)
    if not metrics:
        return {"completed_tasks": [], "in_progress_tasks": []}

    tasks = metrics.get("completed_tasks", [])

    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            tasks = [
                t for t in tasks 
                if datetime.fromisoformat(t["timestamp"].replace("Z", "+00:00")) > since_dt
            ]
        except (ValueError, KeyError, TypeError):
            pass

    # Apply pagination
    if limit is not None:
        tasks = tasks[offset : offset + limit]
    else:
        tasks = tasks[offset:]

    metrics["completed_tasks"] = tasks
    return metrics

@app.get("/status", response_class=HTMLResponse)
async def status_page():
    status = await api_status(None)
    color = "green" if status.status == "idle" else "orange"
    return f"""
    <!DOCTYPE html><html><head><title>H-Conductor Status</title><meta http-equiv="refresh" content="5">
    <style>body {{ font-family: system-ui, sans-serif; padding: 20px; max-width: 800px; margin: 0 auto; }}
    .status {{ display: inline-block; padding: 5px 15px; border-radius: 4px; color: white; background: {color}; }}
    .progress-bar {{ width: 100%; height: 20px; background: #ddd; border-radius: 4px; overflow: hidden; }}
    pre {{ background: #f5f5f5; padding: 15px; border-radius: 4px; overflow-x: auto; }}</style></head>
    <body><h1>H-Conductor Status</h1><p>Status: <span class="status">{status.status.upper()}</span></p>
    <p>Execution ID: {status.execution_id or 'None'}</p><p>Current Task: {status.current_task or 'None'}</p>
    <p>Progress: {status.progress:.1f}%</p><div class="progress-bar"><div style="width: {status.progress}%; height: 20px; background: #4CAF50;"></div></div>
    <p><small>Auto-refreshes every 5 seconds</small></p></body></html>
    """


# =============================================================================
# BACKUP/RESTORE ENDPOINTS (T-006)
# =============================================================================


@app.post("/api/backup", response_model=BackupResponse)
async def api_backup(
    request: BackupRequest,
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Create a backup of the project.

    Creates a timestamped tar.gz archive of the project, excluding common
    non-essential directories like .git, node_modules, __pycache__, and .venv.

    Requires X-Project-Root header to identify the project context.

    Args:
        request: BackupRequest with optional backup_dir path (relative or absolute).

    Returns:
        BackupResponse with success status and backup file path.
    """
    project_root = queue_manager.project_root

    # Resolve backup directory (relative paths are relative to project root)
    backup_dir = request.backup_dir
    if not Path(backup_dir).is_absolute():
        backup_dir = str(project_root / backup_dir)

    try:
        backup_path = backup_project(str(project_root), backup_dir)
        return BackupResponse(
            success=True,
            backup_path=backup_path,
            message=f"Backup created successfully at {backup_path}",
        )
    except BackupError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Backup failed: {e.message}",
        )


@app.get("/api/backups", response_model=BackupsListResponse)
async def api_list_backups(
    backup_dir: str = Query(".claude/backups", description="Directory to scan for backups"),
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """List available backup files for a project.

    Scans the specified backup directory for .tar.gz files and returns
    information about each backup.

    Requires X-Project-Root header to identify the project context.

    Args:
        backup_dir: Directory to scan for backups (relative or absolute).

    Returns:
        BackupsListResponse with list of backup info and total count.
    """
    project_root = queue_manager.project_root

    # Resolve backup directory (relative paths are relative to project root)
    if not Path(backup_dir).is_absolute():
        backup_dir = str(project_root / backup_dir)

    try:
        backups = list_backups(backup_dir)
        backup_infos = [
            BackupInfo(
                path=b["path"],
                filename=b["filename"],
                size_bytes=b["size_bytes"],
                created=b["created"],
            )
            for b in backups
        ]
        return BackupsListResponse(backups=backup_infos, total=len(backup_infos))
    except BackupError as e:
        # Return empty list if backup directory doesn't exist
        if "does not exist" in str(e):
            return BackupsListResponse(backups=[], total=0)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to list backups: {e.message}",
        )


@app.post("/api/restore", response_model=RestoreResponse)
async def api_restore(
    request: RestoreRequest,
    queue_manager: QueueManager = Depends(get_queue_manager),
    _token: str = Depends(verify_token),
):
    """Restore a project from a backup archive.

    Extracts the contents of a tar.gz backup archive to the specified target
    directory. If the target directory already exists, it is backed up first
    to prevent data loss.

    Requires X-Project-Root header to identify the project context.

    Args:
        request: RestoreRequest with backup_path and optional target_dir.

    Returns:
        RestoreResponse with success status and restored path.
    """
    project_root = queue_manager.project_root

    # Resolve backup path (relative paths are relative to project root)
    backup_path = request.backup_path
    if not Path(backup_path).is_absolute():
        backup_path = str(project_root / backup_path)

    # Resolve target directory (default to project root)
    target_dir = request.target_dir
    if target_dir is None:
        target_dir = str(project_root)
    elif not Path(target_dir).is_absolute():
        target_dir = str(project_root / target_dir)

    try:
        restored_path = restore_project(backup_path, target_dir)
        return RestoreResponse(
            success=True,
            restored_path=restored_path,
            message=f"Project restored successfully to {restored_path}",
        )
    except BackupError as e:
        raise HTTPException(
            status_code=400 if "does not exist" in str(e) else 500,
            detail=f"Restore failed: {e.message}",
        )


# =============================================================================
# SSE LIVE EXECUTION STREAM (ADR-008)
# =============================================================================


class EventResponse(BaseModel):
    """Single event in the stream."""
    type: str
    timestamp: str
    data: Dict[str, Any]
    task_id: Optional[str] = None
    stage: Optional[str] = None


class RecentEventsResponse(BaseModel):
    """Response for recent events endpoint."""
    events: List[Dict[str, Any]]
    count: int


async def _generate_sse_events(include_buffer: bool = True):
    """Generate SSE events as async iterator.

    Yields events in SSE format: data: {json}\n\n
    """
    try:
        async for event in subscribe(include_buffer=include_buffer):
            yield f"data: {event.to_sse()}\n\n"
    except Exception as e:
        logger.error(f"SSE stream error: {e}")
        yield f"data: {json.dumps({'type': 'error', 'data': {'error': str(e)}})}\n\n"


@app.get("/api/events/stream")
async def api_events_stream(
    include_buffer: bool = Query(True, description="Include recent buffered events"),
    _token: str = Depends(verify_token),
):
    """Server-Sent Events stream for live execution updates.

    Connect to this endpoint to receive real-time execution events.
    Events are sent as SSE (text/event-stream) format.

    Event types:
    - execution_start: Pipeline started for a task
    - execution_end: Pipeline completed (success or failure)
    - stage_start: Individual stage began
    - stage_end: Individual stage completed
    - stage_progress: Progress update within a stage
    - tdd_retry: TDD cycle retry attempt
    - error: Error occurred during execution
    - heartbeat: Keep-alive (sent every 30s of inactivity)
    - queue_update: Queue state changed

    Usage (JavaScript):
        const eventSource = new EventSource('/api/events/stream');
        eventSource.onmessage = (e) => {
            const event = JSON.parse(e.data);
            console.log(event.type, event.data);
        };

    Returns:
        SSE stream of execution events.
    """
    if SSE_AVAILABLE and EventSourceResponse:
        # Use sse-starlette if available
        return EventSourceResponse(_generate_sse_events(include_buffer))
    else:
        # Fallback to manual SSE
        return StreamingResponse(
            _generate_sse_events(include_buffer),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",  # Disable nginx buffering
            },
        )


@app.get("/api/events/recent", response_model=RecentEventsResponse)
async def api_events_recent(
    limit: int = Query(50, ge=1, le=500, description="Maximum events to return"),
    _token: str = Depends(verify_token),
):
    """Get recent execution events from buffer.

    Returns buffered events without establishing SSE connection.
    Useful for initial page load or polling fallback.

    Args:
        limit: Maximum number of events to return (1-500, default 50)

    Returns:
        List of recent events with count.
    """
    events = get_recent_events(limit)
    return RecentEventsResponse(
        events=[e.to_dict() for e in events],
        count=len(events),
    )


# =============================================================================
# JSON SCHEMA ENDPOINT (T-006)
# =============================================================================


# Registry of available Pydantic models for schema generation
_SCHEMA_MODELS: Dict[str, type] = {
    # API models
    "RunRequest": RunRequest,
    "RunResponse": RunResponse,
    "StatusResponse": StatusResponse,
    "HealthResponse": HealthResponse,
    "InboxMessage": InboxMessage,
    "InboxResponse": InboxResponse,
    "PhaseMetrics": PhaseMetrics,
    "MetricsResponse": MetricsResponse,
    "BackupRequest": BackupRequest,
    "BackupResponse": BackupResponse,
    "BackupInfo": BackupInfo,
    "BackupsListResponse": BackupsListResponse,
    "RestoreRequest": RestoreRequest,
    "RestoreResponse": RestoreResponse,
    "RealitySummaryResponse": RealitySummaryResponse,
    "RealityHistoryResponse": RealityHistoryResponse,
}


def _register_model_schemas():
    """Register orchestrator models for schema generation.

    Called lazily to avoid circular imports.
    """
    if "TaskModel" not in _SCHEMA_MODELS:
        try:
            from orchestrator.models import (
                TaskModel,
                QueueModel,
                TaskStatus,
                ContextPacket,
                Contract,
                ArtifactSpec,
                SecretSpec,
                VerificationSpec,
            )
            _SCHEMA_MODELS.update({
                "TaskModel": TaskModel,
                "QueueModel": QueueModel,
                "TaskStatus": TaskStatus,
                "ContextPacket": ContextPacket,
                "Contract": Contract,
                "ArtifactSpec": ArtifactSpec,
                "SecretSpec": SecretSpec,
                "VerificationSpec": VerificationSpec,
            })
        except ImportError:
            pass  # Models not available


@app.get("/api/schemas")
async def api_list_schemas(
    _token: str = Depends(verify_token),
):
    """List available model names for schema generation.

    Returns:
        Dict with list of available model names.
    """
    _register_model_schemas()
    return {"models": sorted(_SCHEMA_MODELS.keys())}


@app.get("/api/schemas/{model_name}")
async def api_get_schema(
    model_name: str,
    _token: str = Depends(verify_token),
):
    """Return JSON schema for a Pydantic model.

    Used for frontend form generation - provides the schema that can be used
    to dynamically build forms for API requests.

    Args:
        model_name: Name of the Pydantic model to get schema for.

    Returns:
        JSON schema for the requested model.
    """
    _register_model_schemas()

    if model_name not in _SCHEMA_MODELS:
        available = sorted(_SCHEMA_MODELS.keys())
        raise HTTPException(
            status_code=404,
            detail=f"Model '{model_name}' not found. Available models: {available}",
        )

    model_class = _SCHEMA_MODELS[model_name]
    schema = model_class.model_json_schema()

    return {
        "model_name": model_name,
        "schema": schema,
    }


# =============================================================================
# State and Activity Endpoints (T-009)
# =============================================================================


def _compile_project_state(working_dir: Path) -> dict[str, Any]:
    """Compile project state from SSoT files.

    This is a lightweight state compiler that reads SSoT files
    and returns a structured summary for the UI.

    Returns:
        Dict with project state including:
        - project: metadata
        - northstar: goals and features
        - roadmap: phases and progress
        - queue: current task queue
        - activity: recent events
    """
    from datetime import datetime, timezone

    state = {
        "project": {"name": working_dir.name, "path": str(working_dir)},
        "last_compiled": datetime.now(timezone.utc).isoformat(),
        "northstar": None,
        "roadmap": None,
        "queue": None,
        "daemon": None,
    }

    # Read NORTHSTAR.md
    northstar_path = working_dir / ".claude" / "PM" / "SSoT" / "NORTHSTAR.md"
    if northstar_path.exists():
        content = northstar_path.read_text(encoding="utf-8")
        # Extract basic structure - activated items
        activated = []
        for line in content.split("\n"):
            if line.strip().startswith("- [ ]"):
                activated.append(line.strip()[5:].strip())
            elif line.strip().startswith("- [x]"):
                pass  # Completed items
        state["northstar"] = {
            "path": str(northstar_path),
            "activated_count": len(activated),
            "activated_items": activated[:10],  # First 10
        }

    # Read ROADMAP.yaml
    roadmap_path = working_dir / ".claude" / "PM" / "SSoT" / "ROADMAP.yaml"
    if roadmap_path.exists():
        try:
            import yaml

            content = roadmap_path.read_text(encoding="utf-8")
            roadmap_data = yaml.safe_load(content)
            if roadmap_data:
                phases = roadmap_data.get("phases", [])
                state["roadmap"] = {
                    "path": str(roadmap_path),
                    "phase_count": len(phases),
                    "current_phase": roadmap_data.get("current_phase"),
                    "phases": [
                        {"id": p.get("id"), "name": p.get("name"), "status": p.get("status")}
                        for p in phases[:10]
                    ],
                }
        except Exception:
            state["roadmap"] = {"path": str(roadmap_path), "error": "Parse error"}

    # Read queue.json
    queue_path = working_dir / ".claude" / "queue.json"
    if queue_path.exists():
        try:
            queue_data = json.loads(queue_path.read_text(encoding="utf-8"))
            tasks = queue_data.get("tasks", [])
            state["queue"] = {
                "path": str(queue_path),
                "task_count": len(tasks),
                "tasks": [
                    {"id": t.get("id"), "status": t.get("status"), "description": t.get("description", "")[:80]}
                    for t in tasks[:10]
                ],
            }
        except Exception:
            state["queue"] = {"path": str(queue_path), "error": "Parse error"}

    # Read daemon heartbeat
    heartbeat_path = working_dir / ".claude" / "daemon-heartbeat.json"
    if heartbeat_path.exists():
        try:
            heartbeat_data = json.loads(heartbeat_path.read_text(encoding="utf-8"))
            state["daemon"] = heartbeat_data
        except Exception:
            state["daemon"] = {"error": "Parse error"}

    return state


@app.get("/api/state")
async def api_get_state(_token: str = Depends(verify_token)):
    """Get compiled project state from SSoT files.

    Returns JSON with:
    - project: metadata
    - northstar: goals, activated items
    - roadmap: phases, progress
    - queue: current tasks
    - daemon: heartbeat state
    """
    try:
        state = _compile_project_state(Path.cwd())
        return state
    except Exception as e:
        logger.exception("Failed to compile project state")
        raise HTTPException(status_code=500, detail=str(e))



@app.get("/api/activity")
async def api_get_activity(_token: str = Depends(verify_token)):
    """Get recent agent activity from event stream.

    Returns JSON with:
    - active: events from currently running executions
    - history: completed activities (last 50)
    """
    try:
        events = get_recent_events(limit=100)

        # Separate active vs completed based on event types
        active = []
        history = []

        # Track execution state
        execution_states: dict[str, dict] = {}

        for event in events:
            data = event.data
            task_id = data.get("task_id", "unknown")

            if event.event_type == "execution_start":
                execution_states[task_id] = {
                    "task_id": task_id,
                    "started_at": event.timestamp,
                    "description": data.get("task_description", ""),
                    "current_stage": None,
                }
            elif event.event_type == "execution_end":
                if task_id in execution_states:
                    exec_state = execution_states.pop(task_id)
                    exec_state["ended_at"] = event.timestamp
                    exec_state["success"] = data.get("success", False)
                    history.append(exec_state)
            elif event.event_type == "stage_start":
                if task_id in execution_states:
                    execution_states[task_id]["current_stage"] = data.get("stage")

        # Remaining execution_states are active
        active = list(execution_states.values())

        return {
            "active": active,
            "history": history[:50],
        }
    except Exception as e:
        logger.exception("Failed to get activity")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/activity/stream")
async def api_activity_stream(_token: str = Depends(verify_token)):
    """SSE stream for real-time activity updates.

    Clients can connect to receive events as they happen.
    This is an alias for /api/events/stream focused on activity.
    """
    async def generate():
        try:
            async for event in subscribe():
                # Filter to activity-relevant events
                if event.event_type in (
                    "execution_start",
                    "execution_end",
                    "stage_start",
                    "stage_end",
                    "stage_progress",
                    "tdd_cycle_start",
                    "tdd_cycle_end",
                    "tdd_retry",
                    "error",
                ):
                    yield {
                        "event": event.event_type,
                        "data": json.dumps({
                            "timestamp": event.timestamp,
                            "event_type": event.event_type,
                            "data": event.data,
                        }),
                    }
        except asyncio.CancelledError:
            pass

    if SSE_AVAILABLE and EventSourceResponse:
        return EventSourceResponse(generate())
    else:
        # Manual SSE fallback
        async def manual_sse():
            async for item in generate():
                yield f"event: {item['event']}\ndata: {item['data']}\n\n"

        return StreamingResponse(
            manual_sse(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )


@app.get("/api/activity/{activity_id}")
async def api_get_activity_by_id(activity_id: str, _token: str = Depends(verify_token)):
    """Get specific activity by task ID.

    Searches recent events for all events matching the given task_id.
    """
    try:
        events = get_recent_events(limit=200)

        # Find events for this task
        task_events = [
            {
                "event_type": e.event_type,
                "timestamp": e.timestamp,
                "data": e.data,
            }
            for e in events
            if e.data.get("task_id") == activity_id
        ]

        if not task_events:
            raise HTTPException(status_code=404, detail="Activity not found")

        return {
            "activity_id": activity_id,
            "event_count": len(task_events),
            "events": task_events,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get activity by ID")
        raise HTTPException(status_code=500, detail=str(e))
