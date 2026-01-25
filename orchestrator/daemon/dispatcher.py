import re
from enum import Enum
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, Callable
import logging
import os
import time
import httpx

from orchestrator.config import get_proxy_config
from orchestrator.memory_agent import add_phase_to_roadmap
from orchestrator.daemon.detector import extract_phase_dependencies
from orchestrator.learning.circuit_breaker import CircuitBreaker
from orchestrator.daemon.dispatch_state import DispatchState

logger = logging.getLogger(__name__)

# ADR-024: Default timeout for proxy calls (10 minutes)
DEFAULT_PROXY_TIMEOUT = 600

class DispatchStatus(str, Enum):
    """Status tracking for the dispatch action."""
    PENDING = "pending"
    DISPATCHING = "dispatching"
    DISPATCHED = "dispatched"
    FAILED = "failed"

@dataclass
class DispatchRecord:
    """Record of a dispatch attempt."""
    activation: Dict[str, Any]
    status: DispatchStatus
    timestamp: float = field(default_factory=time.monotonic)
    error: Optional[str] = None
    response: Optional[str] = None

def write_inbox_item(item: Dict[str, Any], inbox_path: str = ".claude/PM/INBOX.md"):
    """Write a notification item to the daemon inbox using InboxWriter.

    ADR-022: Items are automatically routed to ESCALATION.md or execution.log
    based on category and escalation flag.
    """
    try:
        from orchestrator.hd.inbox_writer import InboxWriter
        writer = InboxWriter(inbox_path)
        item_type = item.get("type", "INFO")

        # Map internal types to InboxWriter categories
        category_map = {
            "BLOCKER_REPORT": "ERROR",
            "COMPLETE": "COMPLETE",
            "CHANGED": "CHANGED",
            "ERROR": "ERROR",
        }
        category = category_map.get(item_type, "INFO")

        # ADR-022: Determine if this should escalate to user
        # BLOCKER_REPORT and ERROR types require user attention
        escalate_types = {"BLOCKER_REPORT", "ERROR", "CHANGED"}
        user_escalation = item_type in escalate_types

        content = item.get("content", "")
        subject = item.get("subject", "")
        writer.log(category, content, action=subject, user_escalation=user_escalation)
    except Exception as e:
        logger.error(f"Failed to write inbox item: {e}")

class Dispatcher:
    """Daemon Dispatcher for routing activations to workers.

    Integrates CircuitBreaker (ADR-023) to pause on repeated failures:
    - Same error type 3+ times in 1 hour -> trips circuit
    - 5+ consecutive failures (any type) -> trips circuit
    """

    def __init__(
        self,
        planning_orchestrator=None,
        execution_loop=None,
        circuit_breaker: Optional[CircuitBreaker] = None,
        enable_parallel_execution: bool = False,
    ):
        self.history: Dict[str, DispatchRecord] = {}
        self.planning_orchestrator = planning_orchestrator
        self.execution_loop = execution_loop
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        # ADR-011: Parallel execution config (default: False for safety)
        self.enable_parallel_execution = enable_parallel_execution
        self._handlers: Dict[str, Callable[[dict, DispatchRecord], None]] = {
            "task": self._handle_task,
            "decision": self._handle_decision,
            "generic": self._handle_generic,
            "phase": self._handle_phase,
            "hotfix": self._handle_hotfix,  # ADR-006: Lightweight bypass
            "doc": self._handle_doc_task,  # Documentation fast-track
        }
        # Documentation target patterns for detection
        self._doc_target_patterns = ("wiki/", ".claude/prompts/", "docs/")

    def _generate_dispatch_id(self, activation: dict) -> str:
        """Generate a unique ID for the dispatch record."""
        act_type = activation.get("type", "generic")
        description = activation.get("description", "")[:30]
        return f"{act_type}:{description}:{time.monotonic()}"

    def _extract_phase_id(self, activation: dict) -> Optional[str]:
        """Extract PHASE-XXX from the description using regex."""
        description = activation.get("description", "")
        match = re.search(r'(PHASE-\d+)', description)
        return match.group(1) if match else None

    def dispatch(self, activation: dict) -> str:
        """Route an activation based on its type and track status.

        Checks CircuitBreaker before dispatching. If circuit is tripped,
        returns 'circuit_open' instead of processing.
        """
        dispatch_id = self._generate_dispatch_id(activation)
        record = DispatchRecord(activation=activation, status=DispatchStatus.PENDING)
        self.history[dispatch_id] = record

        # Check circuit breaker before dispatching (ADR-023)
        paused, reason = self.circuit_breaker.should_pause()
        if paused:
            record.status = DispatchStatus.FAILED
            record.error = f"Circuit breaker tripped: {reason}"
            logger.warning(f"Dispatch blocked - circuit open: {reason}")
            write_inbox_item({
                "type": "ERROR",
                "subject": "CIRCUIT BREAKER TRIPPED",
                "content": f"Execution paused: {reason}. Use 'hc circuit reset' to resume.",
            })
            return "circuit_open"

        handler = self._handlers.get(activation.get("type", "generic"), self._handle_generic)
        record.status = DispatchStatus.DISPATCHING

        try:
            handler(activation, record)
            record.status = DispatchStatus.DISPATCHED
            # Record success to reset consecutive failure counter (ADR-023)
            self.circuit_breaker.record_success(dispatch_id)
            return "dispatched"
        except Exception as e:
            record.status = DispatchStatus.FAILED
            record.error = str(e)
            # Record failure with error classification (ADR-023)
            error_type = self._classify_error(e)
            self.circuit_breaker.record_failure(error_type, dispatch_id)
            return "failed"

    def _classify_error(self, error: Exception) -> str:
        """Classify error into a type for circuit breaker tracking.

        Groups similar errors so the circuit breaker can detect patterns.
        """
        error_str = str(error).lower()

        if "timeout" in error_str or "timed out" in error_str:
            return "proxy_timeout"
        elif "connection" in error_str or "connect" in error_str:
            return "connection_error"
        elif "status 5" in error_str or "500" in error_str or "503" in error_str:
            return "proxy_server_error"
        elif "status 4" in error_str or "400" in error_str or "404" in error_str:
            return "proxy_client_error"
        elif "rate limit" in error_str or "429" in error_str:
            return "rate_limit"
        else:
            return "unknown_error"

    def _is_doc_task(self, activation: dict) -> bool:
        """Check if task is documentation-focused.

        Detection criteria:
        - Explicit DOC: prefix in description
        - Target file in wiki/, .claude/prompts/, or docs/
        - Source file (link) points to doc path (wiki/, prompts/)
        - Target is .md file (excluding ADRs themselves)
        """
        description = activation.get("description", "")
        target_file = activation.get("target_file", "")
        source_file = activation.get("source_file", "")

        # Explicit prefix
        if description.upper().startswith("DOC:"):
            return True

        # Target is documentation path
        if any(target_file.startswith(p) for p in self._doc_target_patterns):
            return True

        # Source file (NORTHSTAR link) points to doc path
        # This handles: - [ ] Update wiki → [wiki/page.md](wiki/page.md)
        if source_file:
            if any(source_file.startswith(p) for p in self._doc_target_patterns):
                return True
            # Also check for .claude/prompts pattern
            if ".claude/prompts/" in source_file:
                return True

        # Target is markdown (but not ADR or UserStory)
        if target_file.endswith(".md"):
            if "ADRs/" not in target_file and "UserStories/" not in target_file:
                return True

        return False

    def _handle_task(self, activation: dict, record: DispatchRecord):
        """Handle task-type activations.

        Routes based on target and source:
        - Documentation target: Doc-writer fast track (skip TDD)
        - ADR/UserStory/Spec linked: Full planning pipeline (Strategist → Atomizer → TDD)
        - Simple TASK: prefix: Direct worker dispatch
        """
        # Check for documentation tasks first (fast-track)
        if self._is_doc_task(activation):
            self._handle_doc_task(activation, record)
            return

        source_file = activation.get("source_file", "")

        # ADR-linked tasks need planning pipeline
        if source_file and any(d in source_file for d in ("ADRs/", "UserStories/", "Specs/")):
            self._handle_adr_task(activation, record)
        else:
            # Simple tasks go direct to worker
            self.dispatch_to_worker(activation, record)

    def _handle_adr_task(self, activation: dict, record: DispatchRecord):
        """Handle ADR/UserStory/Spec-linked tasks via planning pipeline.

        Reuses the same infrastructure as _handle_phase to ensure
        proper planning and TDD execution.
        """
        if not self.planning_orchestrator:
            record.response = "No planning orchestrator configured"
            return

        description = activation.get("description", "")
        source_file = activation.get("source_file", "")
        name = activation.get("name", description)

        try:
            result = self.planning_orchestrator.plan_phase(
                phase_name=name,
                northstar_path=".claude/PM/SSoT/NORTHSTAR.md",
                roadmap_path=".claude/PM/SSoT/ROADMAP.yaml",
                context_path=".claude/context.yaml",
                source_path=source_file,
            )
            self._process_phase_result(name, result, record)
        except Exception as e:
            record.error = str(e)
            raise

    def _handle_doc_task(self, activation: dict, record: DispatchRecord):
        """Handle documentation tasks via doc-writer fast track.

        Fast track pipeline (skips TDD):
        1. Read source material (ADR, spec, code)
        2. Load doc-writer prompt
        3. Dispatch to HC-Flash with doc context
        4. Write output to target file
        5. QA review (optional based on config)

        This bypasses TDD since documentation doesn't have tests.
        """
        from pathlib import Path

        task_id = activation.get("id", f"doc-{time.monotonic()}")
        source_file = activation.get("source_file", "")
        target_file = activation.get("target_file", "")
        description = activation.get("description", "")

        # Load source content if available
        source_content = ""
        if source_file:
            try:
                source_path = Path(source_file)
                if source_path.exists():
                    source_content = source_path.read_text()
            except Exception as e:
                logger.warning(f"Could not read source file {source_file}: {e}")

        # Load doc-writer prompt
        doc_writer_prompt_path = Path(".claude/prompts/workers/doc-writer.md")
        doc_writer_prompt = ""
        if doc_writer_prompt_path.exists():
            doc_writer_prompt = doc_writer_prompt_path.read_text()

        # Build the prompt for the doc-writer
        prompt = f"""## Task
{task_id}

## Source Material
File: {source_file}
```
{source_content[:8000] if source_content else "No source file provided"}
```

## Target File
{target_file}

## Description
{description}

---

Execute the Chain of Thought documentation process. Output JSON result.
"""

        # ADR-024: Track dispatch state
        dispatch_state = DispatchState(
            task_id=task_id,
            phase="doc-writer",
            proxy="HC-Flash",
            started_at=time.time(),
            timeout_at=time.time() + DEFAULT_PROXY_TIMEOUT,
            status="in_flight",
        )
        dispatch_state.save()

        config = get_proxy_config("flash")
        payload = {
            "prompt": prompt,
            "workdir": str(Path.cwd()),
            "system": doc_writer_prompt[:4000] if doc_writer_prompt else None,
        }

        try:
            with httpx.Client(timeout=120.0) as client:
                response = client.post(
                    f"{config.base_url}/prompt",
                    json=payload,
                    headers={"X-Task-ID": task_id},
                )
                if response.status_code != 200:
                    raise Exception(f"Doc-writer failed with status {response.status_code}: {response.text}")

                result_text = response.json().get("response", "")
                record.response = result_text

                # Try to parse JSON output and write file
                self._process_doc_result(result_text, target_file, record)

        except Exception as e:
            record.error = str(e)
            write_inbox_item({
                "type": "ERROR",
                "subject": f"DOC TASK FAILED: {description[:50]}",
                "content": f"Documentation generation failed: {e}",
            })
            raise
        finally:
            DispatchState.clear()

    def _process_doc_result(self, result_text: str, target_file: str, record: DispatchRecord):
        """Process doc-writer output and write to target file.

        Expects JSON format:
        {
            "status": "complete|blocked",
            "content": "file content",
            "changes_summary": "what changed"
        }
        """
        import json
        from pathlib import Path

        try:
            # Try to extract JSON from result
            json_match = re.search(r'\{[^{}]*"status"[^{}]*\}', result_text, re.DOTALL)
            if json_match:
                result = json.loads(json_match.group())
            else:
                # Fallback: treat entire response as content
                result = {"status": "complete", "content": result_text}

            if result.get("status") == "blocked":
                record.error = result.get("blocked_reason", "Documentation blocked")
                write_inbox_item({
                    "type": "CHANGED",
                    "subject": f"DOC BLOCKED: {target_file}",
                    "content": result.get("blocked_reason", "Unknown reason"),
                })
                return

            content = result.get("content", "")
            if content and target_file:
                target_path = Path(target_file)
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(content)
                record.response = f"Documentation written to {target_file}"
                write_inbox_item({
                    "type": "COMPLETE",
                    "subject": f"DOC COMPLETE: {target_file}",
                    "content": result.get("changes_summary", "Documentation updated"),
                })

        except json.JSONDecodeError:
            # If JSON parsing fails, log but don't fail the task
            logger.warning(f"Could not parse doc-writer JSON output, raw response stored")
            record.response = result_text

    def _handle_decision(self, activation: dict, record: DispatchRecord):
        """Handle decision-type activations."""
        record.response = f"Decision processed: {activation.get('description')}"

    def _handle_generic(self, activation: dict, record: DispatchRecord):
        """Handle generic activations."""
        record.response = f"Generic activation processed: {activation.get('description')}"

    def _handle_hotfix(self, activation: dict, record: DispatchRecord):
        """Handle HOTFIX activations using lightweight bypass (ADR-006).

        HOTFIX bypasses the full pipeline:
        - Skips: Planning (Strategist/Atomizer), Worktree isolation, QA review
        - Runs: Branch, agent change, lint check, tests (relaxed retry), commit
        - Guards: Max 3 files, max 50 lines diff, no test/config files

        Pattern: `- [ ] HOTFIX: description`
        """
        from pathlib import Path
        from orchestrator.hotfix import run_hotfix, check_guardrails

        description = activation.get("description", "")
        source_file = activation.get("source_file", "")

        # Parse files from description if specified (format: "description --file path1 --file path2")
        # Or extract from linked document if available
        files = self._extract_hotfix_files(description, source_file)

        if not files:
            record.error = "HOTFIX requires file(s) to modify. Use format: HOTFIX: description --file path/to/file"
            write_inbox_item({
                "type": "ERROR",
                "subject": "HOTFIX FAILED",
                "content": f"No files specified for hotfix: {description}",
            })
            raise ValueError(record.error)

        working_dir = Path.cwd()

        # Pre-check guardrails before executing
        guardrail_result = check_guardrails(files, working_dir)
        if not guardrail_result.allowed:
            record.error = f"Hotfix guardrail failed: {guardrail_result.reason}"
            write_inbox_item({
                "type": "ERROR",
                "subject": "HOTFIX BLOCKED",
                "content": f"Guardrail check failed: {guardrail_result.reason}",
            })
            raise ValueError(record.error)

        # Execute hotfix with auto-merge disabled (user must confirm via CLI or commit)
        result = run_hotfix(
            description=description,
            files=files,
            working_dir=working_dir,
            dispatcher=None,  # No AI assistance for daemon-triggered hotfixes
            auto_merge=False,
            dry_run=False,
        )

        if result.success:
            record.response = f"Hotfix applied: {result.description} (commit: {result.commit_sha})"
            write_inbox_item({
                "type": "COMPLETE",
                "subject": f"HOTFIX COMPLETE: {description[:50]}",
                "content": f"Files modified: {', '.join(result.files_changed)}. Commit: {result.commit_sha}",
            })
        else:
            record.error = result.error
            write_inbox_item({
                "type": "ERROR",
                "subject": "HOTFIX FAILED",
                "content": f"Hotfix execution failed: {result.error}",
            })
            raise RuntimeError(result.error)

    def _extract_hotfix_files(self, description: str, source_file: str) -> list[str]:
        """Extract file paths from hotfix description or linked source document.

        Supports:
        1. Inline format: "HOTFIX: description --file path1 --file path2"
        2. Linked doc with Files: section
        """
        import re

        files = []

        # Parse inline --file arguments
        file_pattern = re.compile(r'--file\s+([^\s]+)')
        inline_files = file_pattern.findall(description)
        files.extend(inline_files)

        # If no inline files and source_file exists, try to parse it
        if not files and source_file:
            try:
                from pathlib import Path
                content = Path(source_file).read_text()

                # Look for "Files:" section in the linked document
                # Format: Files: path/to/file1, path/to/file2
                # Or bullet list:
                # Files:
                # - path/to/file1
                # - path/to/file2
                files_section = re.search(r'Files?:\s*(.+?)(?=\n\n|\n#|\Z)', content, re.DOTALL)
                if files_section:
                    files_text = files_section.group(1)
                    # Try comma-separated first
                    if ',' in files_text:
                        files = [f.strip() for f in files_text.split(',') if f.strip()]
                    else:
                        # Try bullet list
                        bullet_files = re.findall(r'[-*]\s*(.+)', files_text)
                        if bullet_files:
                            files = [f.strip() for f in bullet_files]
                        else:
                            # Single file on same line
                            single = files_text.strip()
                            if single and not single.startswith('#'):
                                files = [single]
            except Exception:
                pass  # Ignore errors reading source file

        return files

    def _handle_phase(self, activation: dict, record: DispatchRecord):
        """Handle PHASE activations by triggering the planning pipeline and execution loop."""
        if not self.planning_orchestrator:
            record.response = "No planning orchestrator configured"
            return

        description = activation.get("description", "")
        phase_name = description.split(":")[0].strip() if ":" in description else description
        source_file = activation.get("source_file", "")

        try:
            # Create ROADMAP entry for new phase
            phase_id = self._extract_phase_id(activation)
            if phase_id:
                dependencies = extract_phase_dependencies(source_file) if source_file else []
                add_phase_to_roadmap(
                    phase_id=phase_id,
                    phase_name=description,
                    source_file=source_file,
                    dependencies=dependencies,
                    roadmap_path='.claude/PM/SSoT/ROADMAP.yaml',
                )

            result = self.planning_orchestrator.plan_phase(
                phase_name=phase_name,
                northstar_path=".claude/PM/SSoT/NORTHSTAR.md",
                roadmap_path=".claude/PM/SSoT/ROADMAP.yaml",
                context_path=".claude/context.yaml",
                source_path=source_file,  # Pass source for traceability
            )
            self._process_phase_result(phase_name, result, record)
        except Exception as e:
            record.error = str(e)
            raise

    def _process_phase_result(self, phase_name: str, result: Any, record: DispatchRecord):
        """Process the planning result and trigger execution if required."""
        # Handle both dict and object results
        if isinstance(result, dict):
            status = result.get('status', "ERROR")
            message = result.get('message', str(result))
            queue_path = result.get('queue_path')
            task_count = result.get('task_count', 0)
        else:
            status = getattr(result, 'status', "ERROR")
            message = getattr(result, 'message', str(result))
            queue_path = getattr(result, 'queue_path', None)
            task_count = getattr(result, 'task_count', 0)

        if status == "GO":
            record.response = f"Pipeline triggered for {phase_name}: {task_count} tasks"
            # Use injected execution_loop if available (for testing), else real implementation
            if self.execution_loop and hasattr(self.execution_loop, 'run_pipeline'):
                self.execution_loop.run_pipeline(phase_name)
            elif queue_path:
                # ADR-011: Pass parallel execution config
                self._run_execution_loop(queue_path, enable_parallel=self.enable_parallel_execution)
        elif status == "BLOCKED":
            record.response = f"Phase blocked: {message}"
            write_inbox_item({
                "type": "BLOCKER_REPORT",
                "subject": f"BLOCKER: {phase_name}",
                "content": message
            })
        elif status == "ERROR":
            record.response = f"Phase failed: {message}"
            write_inbox_item({
                "type": "ERROR",
                "subject": f"PLANNING FAILED: {phase_name}",
                "content": f"Phase planning failed: {message}"
            })
        else:
            record.response = f"Phase planning result: {result}"

    def _run_execution_loop(self, queue_path: str, enable_parallel: bool = False) -> None:
        """Run the real execution loop with proper config and pipeline.

        Imports are done lazily to avoid circular dependencies.

        Args:
            queue_path: Path to queue.json file.
            enable_parallel: If True, use parallel_execution_loop (ADR-011).
        """
        try:
            from orchestrator.execution import (
                execution_loop,
                parallel_execution_loop,
                ParallelExecutionConfig,
            )
            from orchestrator.main import create_pipeline
            from orchestrator.observability import MetricsCollector, Watchdog
            from orchestrator.worktree import startup_recovery

            # Build config with standard paths
            repo_path = os.getcwd()
            config = {
                "repo_path": repo_path,
                "queue_path": queue_path,
                "northstar_path": ".claude/PM/SSoT/NORTHSTAR.md",
                "context_path": ".claude/context.yaml",
                "inbox_path": ".claude/PM/INBOX.md",
                # Safe defaults: validation ON to catch issues before execution
                "validate_tickets": True,
                "strict_tickets": True,
                # ADR-011: Parallel execution configuration
                "enable_parallel_execution": enable_parallel,
                "max_parallel_workers": 3,
            }

            # Run startup recovery to clean stale worktrees
            logger.info("Running startup recovery...")
            startup_recovery(repo_path)

            # Initialize observability (match main.py pattern)
            metrics = MetricsCollector(metrics_path=".claude/metrics.json")
            watchdog = Watchdog(
                inbox_path=config.get("inbox_path", ".claude/PM/INBOX.md"),
                project_root=repo_path,
            )

            # Create pipeline and run
            pipeline = create_pipeline(config, metrics=metrics, watchdog=watchdog)
            logger.info(f"Starting execution loop for queue: {queue_path}")

            # ADR-011: Choose execution mode
            if enable_parallel:
                logger.info("Using parallel execution mode (ADR-011)")
                parallel_config = ParallelExecutionConfig(
                    enabled=True,
                    max_workers=config.get("max_parallel_workers", 3),
                )
                try:
                    results = parallel_execution_loop(
                        queue_path=queue_path,
                        config=config,
                        pipeline=pipeline,
                        parallel_config=parallel_config,
                    )
                except Exception as e:
                    logger.warning(f"Parallel execution failed: {e}. Falling back to sequential.")
                    results = execution_loop(
                        queue_path=queue_path,
                        config=config,
                        pipeline=pipeline,
                    )
            else:
                results = execution_loop(
                    queue_path=queue_path,
                    config=config,
                    pipeline=pipeline,
                )

            logger.info(f"Execution loop complete: {len(results)} tasks processed")

            # Flush metrics on completion
            metrics.flush()

        except Exception as e:
            import traceback
            error_details = f"Execution loop failed: {e}\n\nTraceback:\n{traceback.format_exc()}"
            logger.error(error_details)
            # Write error to INBOX so HD can see it
            write_inbox_item({
                "type": "ERROR",
                "subject": "EXECUTION FAILED",
                "content": error_details
            })
            raise

    def dispatch_to_worker(self, activation: dict, record: DispatchRecord):
        """Execute a task using the HC-Flash proxy.

        ADR-024: Tracks dispatch state before/after proxy call for visibility.
        """
        config = get_proxy_config("flash")
        task_id = activation.get("id", f"task-{time.monotonic()}")
        phase = activation.get("phase", "unknown")

        # ADR-024: Write dispatch state BEFORE making proxy call
        dispatch_state = DispatchState(
            task_id=task_id,
            phase=phase,
            proxy="HC-Flash",
            started_at=time.time(),
            timeout_at=time.time() + DEFAULT_PROXY_TIMEOUT,
            status="in_flight",
        )
        dispatch_state.save()

        payload = {
            "prompt": activation.get("description", ""),
            "workdir": "/tmp"
        }

        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.post(
                    f"{config.base_url}/prompt",
                    json=payload,
                    headers={"X-Task-ID": task_id},  # ADR-024: Pass task ID for proxy logging
                )
                if response.status_code != 200:
                    raise Exception(f"Worker failed with status {response.status_code}: {response.text}")
                record.response = response.json().get("response", "")
        finally:
            # ADR-024: Clear dispatch state after call (success or failure)
            DispatchState.clear()
