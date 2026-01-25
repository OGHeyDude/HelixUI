"""Pydantic models for H-Conductor task queue."""

from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, Field, model_validator, field_validator

from orchestrator.models.task import ExecutionRecord


class TaskStatus(str, Enum):
    """Valid task status values."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    COMPLETE = "complete"
    BLOCKED = "blocked"
    # HD Interface status values
    CANCELLED = "cancelled"  # Removed from NORTHSTAR (pruned)
    PENDING_REPLAN = "pending_replan"  # Source file changed, needs re-planning
    PENDING_PARENT = "pending_parent"  # Waiting on parent task re-plan


class TaskType(str, Enum):
    """Task type classification for pipeline behavior.

    Used by Atomizer to generate appropriate tasks:
    - BUILD: Create new implementation (requires WIRE task if new file)
    - WIRE: Integrate code into existing entry points (depends on BUILD)
    - MODIFY: Change existing code (no WIRE needed if already integrated)
    - HOTFIX: Lightweight bypass for trivial changes (ADR-006)
    """

    BUILD = "build"   # Create new implementation
    WIRE = "wire"     # Integrate into existing code (entry points)
    MODIFY = "modify" # Change existing code
    HOTFIX = "hotfix" # Lightweight bypass (skips planning, QA; keeps TDD, DNA)


class TDDStrategy(str, Enum):
    """TDD strategy variants (ADR-010).

    Controls how code generation behaves during TDD cycles:
    - BASELINE: Standard TDD (RED/GREEN/REFACTOR) for greenfield development
    - MUTATION: TDD with mutation testing hints for higher test quality
    - PROPERTY: TDD with property-based testing for edge case coverage
    - PATCH: Brownfield surgical edits (minimal changes, preserve style)
    - REWRITE: Full file regeneration for major refactors
    - AUTO: Auto-detect based on task and file context
    """

    BASELINE = "baseline"   # Standard TDD cycle (default)
    MUTATION = "mutation"   # TDD with mutation testing guidance
    PROPERTY = "property"   # TDD with property-based testing hints
    PATCH = "patch"         # Brownfield: surgical line edits
    REWRITE = "rewrite"     # Brownfield: full file generation
    AUTO = "auto"           # Auto-detect strategy based on context


class TaskModel(BaseModel):
    """Model for a single task in the queue.

    DNA Traceability: Every task must have a northstar_goal to trace
    back to the project's guiding principles.
    """

    id: str
    phase: str = Field(
        default="legacy",
        description="Phase identifier for dashboard grouping (default for migration)"
    )
    status: TaskStatus
    task_type: TaskType = Field(
        default=TaskType.BUILD,
        description="Task type: build (new impl), wire (integrate), modify (change existing)"
    )
    strategy: TDDStrategy = Field(
        default=TDDStrategy.BASELINE,
        description="TDD strategy: baseline (default), mutation, property, patch, rewrite, auto (ADR-010)"
    )
    priority: int
    description: str
    northstar_goal: str = Field(
        ..., description="NorthStar goal this task traces to (DNA traceability)"
    )
    dependencies: list[str] = Field(default_factory=list)
    success_definition: str = ""
    # target_file is the Atomizer output field, files is what execution expects
    target_file: str | None = Field(
        default=None,
        description="Primary implementation file from Atomizer (mapped to files[0])"
    )
    test_file: str | None = Field(
        default=None,
        description="Explicit test file path from Atomizer V2"
    )
    files: list[str] = Field(default_factory=list)
    # Atomizer V2: Atomic check block for self-verification
    atomic_check: dict[str, Any] | None = Field(
        default=None,
        description="Atomizer V2 self-verification: single_concept, no_decisions, pattern_strategy, contract_defined, verification_clear"
    )
    timeout: Optional[int] = Field(
        default=None,
        description="Task-specific timeout override in seconds"
    )
    # HD Interface fields for activation pattern
    source_file: str | None = Field(
        default=None,
        description="Path to SSoT doc (UserStory, ADR, Spec) that activated this task"
    )
    source_hash: str | None = Field(
        default=None,
        description="SHA256 hash of source_file for change detection"
    )
    # Error tracking for blocked tasks
    error: str | None = Field(
        default=None,
        description="Error message if task is blocked"
    )
    blocked_stage: str | None = Field(
        default=None,
        description="Pipeline stage where task was blocked"
    )
    # ADR-018: Context Packet for agent execution
    context: dict[str, Any] | None = Field(
        default=None,
        description="Context packet with pattern_refs, dependencies, constraints, contract, secrets, verification"
    )
    # ADR-019: Verification stage configuration
    verification: dict[str, Any] | None = Field(
        default=None,
        description="Task-specific verification config (e.g. {type: command, command: ...})"
    )
    # BMad Feature 2: Execution audit trail
    execution_record: dict[str, Any] | None = Field(
        default=None,
        description="Execution audit trail: model used, timing, files touched, debug refs"
    )

    @model_validator(mode="before")
    @classmethod
    def populate_files_from_target_file(cls, data: Any) -> Any:
        """Map target_file to files[0] for backwards compatibility.

        The Atomizer generates target_file, but execution expects files array.
        This validator bridges that gap at parse time (fail-fast).
        """
        if isinstance(data, dict):
            target = data.get("target_file")
            files = data.get("files", [])
            # If target_file is set and files is empty, populate files
            if target and not files:
                data["files"] = [target]
        return data

    def get_execution_record(self) -> Optional[ExecutionRecord]:
        """Parse execution_record dict into ExecutionRecord object.

        Returns:
            ExecutionRecord if execution_record is set, None otherwise.
        """
        if self.execution_record is None:
            return None
        return ExecutionRecord.from_dict(self.execution_record)

    def set_execution_record(self, record: ExecutionRecord) -> None:
        """Set execution_record from ExecutionRecord object.

        Args:
            record: ExecutionRecord to serialize and store.
        """
        self.execution_record = record.to_dict()


class QueueModel(BaseModel):
    """Model for the task queue (list of tasks with cross-task validation).

    Validates:
    - Unique task IDs
    - Valid dependency references (no orphan dependencies)
    - No circular dependencies
    """

    tasks: list[TaskModel] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_queue(self) -> "QueueModel":
        """Validate cross-task constraints."""
        task_ids = set()
        for task in self.tasks:
            if task.id in task_ids:
                raise ValueError(f"Duplicate task ID: {task.id}")
            task_ids.add(task.id)

        # Check for orphan dependencies
        for task in self.tasks:
            for dep in task.dependencies:
                if dep not in task_ids:
                    raise ValueError(
                        f"Task '{task.id}' depends on non-existent task '{dep}'"
                    )

        # Check for circular dependencies using DFS
        self._check_circular_dependencies(task_ids)

        return self

    def _check_circular_dependencies(self, task_ids: set[str]) -> None:
        """Detect circular dependencies using depth-first search."""
        dep_map = {task.id: task.dependencies for task in self.tasks}

        # States: 0 = unvisited, 1 = visiting (in current path), 2 = visited
        state: dict[str, int] = {tid: 0 for tid in task_ids}

        def dfs(task_id: str, path: list[str]) -> None:
            if state[task_id] == 1:
                cycle = path[path.index(task_id) :] + [task_id]
                raise ValueError(f"Circular dependency detected: {' -> '.join(cycle)}")
            if state[task_id] == 2:
                return

            state[task_id] = 1
            path.append(task_id)

            for dep in dep_map.get(task_id, []):
                if dep in task_ids:
                    dfs(dep, path)

            path.pop()
            state[task_id] = 2

        for task_id in task_ids:
            if state[task_id] == 0:
                dfs(task_id, [])