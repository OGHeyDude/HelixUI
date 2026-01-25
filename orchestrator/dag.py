"""Dependency graph resolution for H-Claude parallel execution.

ADR-011: Parallel Execution

This module provides DAG (Directed Acyclic Graph) resolution for task dependencies,
enabling parallel execution of independent tasks while respecting dependency ordering.

Key Features:
- Build dependency graph from task list
- Detect circular dependencies (fail-fast)
- Compute execution levels (tasks at same level can run in parallel)
- Get ready tasks (dependencies satisfied, not started)

Example:
    from orchestrator.dag import DependencyGraph

    dag = DependencyGraph(tasks)
    cycles = dag.detect_cycles()
    if cycles:
        raise ValueError(f"Circular dependencies: {cycles}")

    ready = dag.get_ready_tasks(completed=set(), in_progress=set())
"""

import logging
from dataclasses import dataclass, field
from typing import Optional

from orchestrator.models import TaskModel, TaskStatus

logger = logging.getLogger(__name__)


class DependencyError(Exception):
    """Raised when dependency resolution fails."""
    pass


class CyclicDependencyError(DependencyError):
    """Raised when circular dependencies are detected."""

    def __init__(self, cycles: list[list[str]]):
        self.cycles = cycles
        cycle_strs = [" -> ".join(c) for c in cycles]
        super().__init__(f"Circular dependencies detected: {'; '.join(cycle_strs)}")


class UnknownDependencyError(DependencyError):
    """Raised when a task references an unknown dependency."""

    def __init__(self, task_id: str, unknown_dep: str):
        self.task_id = task_id
        self.unknown_dep = unknown_dep
        super().__init__(f"Task '{task_id}' references unknown dependency '{unknown_dep}'")


@dataclass
class DependencyGraph:
    """Resolves task dependencies into execution levels.

    Builds a DAG from task list and provides methods for:
    - Cycle detection
    - Level computation (topological sort)
    - Ready task selection

    Attributes:
        tasks: Dictionary mapping task_id to TaskModel.
        graph: Adjacency list of task -> set of dependents (tasks that depend on it).
        reverse_graph: Adjacency list of task -> set of dependencies (tasks it depends on).
    """

    tasks: dict[str, TaskModel] = field(default_factory=dict)
    graph: dict[str, set[str]] = field(default_factory=dict)
    reverse_graph: dict[str, set[str]] = field(default_factory=dict)

    def __init__(self, tasks: list[TaskModel]):
        """Initialize dependency graph from task list.

        Args:
            tasks: List of TaskModel objects.

        Raises:
            UnknownDependencyError: If a task references an unknown dependency.
        """
        self.tasks = {t.id: t for t in tasks}
        self.graph, self.reverse_graph = self._build_graph()

    def _build_graph(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """Build adjacency lists for dependency resolution.

        Returns:
            Tuple of (graph, reverse_graph):
            - graph: task_id -> set of task_ids that depend on it
            - reverse_graph: task_id -> set of task_ids it depends on
        """
        # Forward graph: task -> dependents (tasks that depend on this task)
        graph: dict[str, set[str]] = {task_id: set() for task_id in self.tasks}
        # Reverse graph: task -> dependencies (tasks this task depends on)
        reverse_graph: dict[str, set[str]] = {task_id: set() for task_id in self.tasks}

        for task in self.tasks.values():
            for dep in task.dependencies:
                if dep not in self.tasks:
                    raise UnknownDependencyError(task.id, dep)
                # Task depends on dep, so add task to dep's dependents
                graph[dep].add(task.id)
                # And record the reverse relationship
                reverse_graph[task.id].add(dep)

        return graph, reverse_graph

    def detect_cycles(self) -> list[list[str]]:
        """Detect circular dependencies using DFS.

        Uses Tarjan's algorithm variant to find all strongly connected components
        with more than one node (cycles).

        Returns:
            List of cycles, where each cycle is a list of task IDs forming a loop.
            Empty list if no cycles detected.
        """
        # Track visit state: 0=unvisited, 1=in_progress, 2=done
        state: dict[str, int] = {task_id: 0 for task_id in self.tasks}
        cycles: list[list[str]] = []
        path: list[str] = []

        def dfs(task_id: str) -> None:
            if state[task_id] == 2:  # Already processed
                return
            if state[task_id] == 1:  # Back edge - cycle found
                # Extract cycle from path
                cycle_start = path.index(task_id)
                cycle = path[cycle_start:] + [task_id]
                cycles.append(cycle)
                return

            state[task_id] = 1  # Mark as in progress
            path.append(task_id)

            # Visit dependents (tasks that depend on this one)
            for dependent in self.graph[task_id]:
                dfs(dependent)

            path.pop()
            state[task_id] = 2  # Mark as done

        # Run DFS from each unvisited node
        for task_id in self.tasks:
            if state[task_id] == 0:
                dfs(task_id)

        return cycles

    def compute_levels(self) -> list[list[str]]:
        """Topological sort into execution levels.

        Tasks at the same level can run in parallel.
        Level 0 contains tasks with no dependencies.
        Level N contains tasks whose dependencies are all in levels 0 to N-1.

        Returns:
            List of levels, where each level is a list of task IDs.

        Raises:
            CyclicDependencyError: If circular dependencies are detected.
        """
        # Check for cycles first
        cycles = self.detect_cycles()
        if cycles:
            raise CyclicDependencyError(cycles)

        levels: list[list[str]] = []
        assigned: set[str] = set()

        while len(assigned) < len(self.tasks):
            # Find tasks whose dependencies are all assigned
            level: list[str] = []
            for task_id in self.tasks:
                if task_id in assigned:
                    continue
                # Check if all dependencies are assigned
                deps = self.reverse_graph[task_id]
                if deps <= assigned:  # All deps are in assigned set
                    level.append(task_id)

            if not level:
                # This shouldn't happen if cycles were properly detected
                remaining = set(self.tasks.keys()) - assigned
                raise DependencyError(f"Cannot resolve dependencies for: {remaining}")

            levels.append(sorted(level))  # Sort for deterministic ordering
            assigned.update(level)

        return levels

    def get_ready_tasks(
        self,
        completed: set[str],
        in_progress: set[str],
    ) -> list[str]:
        """Get tasks ready to run (dependencies satisfied, not started).

        Args:
            completed: Set of task IDs that have completed.
            in_progress: Set of task IDs currently running.

        Returns:
            List of task IDs ready to execute, sorted by priority (higher first).
        """
        ready: list[tuple[int, str]] = []  # (priority, task_id)

        for task_id, task in self.tasks.items():
            # Skip if already done or running
            if task_id in completed or task_id in in_progress:
                continue

            # Skip if not in OPEN status (might be blocked or cancelled)
            if task.status != TaskStatus.OPEN:
                continue

            # Check if all dependencies are complete
            deps = self.reverse_graph[task_id]
            if deps <= completed:  # All deps are in completed set
                ready.append((task.priority, task_id))

        # Sort by priority (descending) then by ID for determinism
        ready.sort(key=lambda x: (-x[0], x[1]))
        return [task_id for _, task_id in ready]

    def get_dependent_tasks(self, task_id: str) -> set[str]:
        """Get all tasks that depend on the given task (directly or indirectly).

        Args:
            task_id: The task to find dependents for.

        Returns:
            Set of task IDs that depend on this task.
        """
        if task_id not in self.graph:
            return set()

        dependents: set[str] = set()
        to_visit = list(self.graph[task_id])

        while to_visit:
            current = to_visit.pop()
            if current in dependents:
                continue
            dependents.add(current)
            to_visit.extend(self.graph.get(current, set()))

        return dependents

    def get_tasks_at_level(self, level: int) -> list[str]:
        """Get tasks at a specific execution level.

        Args:
            level: The level index (0-based).

        Returns:
            List of task IDs at that level.

        Raises:
            IndexError: If level is out of range.
        """
        levels = self.compute_levels()
        if level < 0 or level >= len(levels):
            raise IndexError(f"Level {level} out of range (0-{len(levels) - 1})")
        return levels[level]

    def get_max_parallelism(self) -> int:
        """Get the maximum number of tasks that can run in parallel.

        This is the size of the largest execution level.

        Returns:
            Maximum parallelism possible based on dependencies.
        """
        try:
            levels = self.compute_levels()
            return max(len(level) for level in levels) if levels else 0
        except CyclicDependencyError:
            return 0


def validate_task_dependencies(tasks: list[TaskModel]) -> tuple[bool, list[str]]:
    """Validate task dependencies are valid.

    Checks for:
    - Unknown dependency references
    - Self-dependencies
    - Circular dependencies

    Args:
        tasks: List of TaskModel objects.

    Returns:
        Tuple of (valid, error_messages).
    """
    errors: list[str] = []
    task_ids = {t.id for t in tasks}

    # Check for unknown and self dependencies
    for task in tasks:
        for dep in task.dependencies:
            if dep == task.id:
                errors.append(f"Task '{task.id}' has self-dependency")
            elif dep not in task_ids:
                errors.append(f"Task '{task.id}' references unknown dependency '{dep}'")

    # If basic validation failed, return early
    if errors:
        return False, errors

    # Check for cycles
    try:
        dag = DependencyGraph(tasks)
        cycles = dag.detect_cycles()
        if cycles:
            for cycle in cycles:
                errors.append(f"Circular dependency: {' -> '.join(cycle)}")
    except DependencyError as e:
        errors.append(str(e))

    return len(errors) == 0, errors


def visualize_dag_ascii(tasks: list[TaskModel], completed: Optional[set[str]] = None) -> str:
    """Generate ASCII visualization of task dependency graph.

    Args:
        tasks: List of TaskModel objects.
        completed: Optional set of completed task IDs.

    Returns:
        ASCII art representation of the DAG.
    """
    if completed is None:
        completed = set()

    lines: list[str] = []
    lines.append("+" + "-" * 50 + "+")
    lines.append("|  Task Dependency Graph" + " " * 27 + "|")
    lines.append("+" + "-" * 50 + "+")

    try:
        dag = DependencyGraph(tasks)
        levels = dag.compute_levels()

        # Status symbols
        def get_status(task_id: str) -> str:
            task = dag.tasks[task_id]
            if task.status == TaskStatus.COMPLETE or task_id in completed:
                return "\u2713"  # checkmark
            elif task.status == TaskStatus.IN_PROGRESS:
                return "\u25cf"  # filled circle
            elif task.status == TaskStatus.BLOCKED:
                return "\u2717"  # X
            elif task.status in (TaskStatus.PENDING_REPLAN, TaskStatus.PENDING_PARENT):
                return "\u29d7"  # hourglass
            else:
                return "\u25cb"  # empty circle

        for level_idx, level in enumerate(levels):
            lines.append(f"|  Level {level_idx}:" + " " * 39 + "|")
            for task_id in level:
                status = get_status(task_id)
                deps = dag.reverse_graph[task_id]
                dep_str = f" <- [{', '.join(deps)}]" if deps else ""
                line = f"|    {status} {task_id}{dep_str}"
                lines.append(line + " " * (50 - len(line)) + "|")

    except DependencyError as e:
        lines.append(f"|  Error: {str(e)[:40]}" + " " * 10 + "|")

    lines.append("+" + "-" * 50 + "+")
    lines.append("|  Legend: \u2713 complete  \u25cf in_progress  \u25cb pending" + " " * 3 + "|")
    lines.append("|          \u2717 blocked   \u29d7 pending_replan" + " " * 10 + "|")
    lines.append("+" + "-" * 50 + "+")

    return "\n".join(lines)


def visualize_dag_mermaid(tasks: list[TaskModel], completed: Optional[set[str]] = None) -> str:
    """Generate Mermaid diagram of task dependency graph.

    Args:
        tasks: List of TaskModel objects.
        completed: Optional set of completed task IDs.

    Returns:
        Mermaid graph definition.
    """
    if completed is None:
        completed = set()

    lines: list[str] = ["```mermaid", "graph TD"]

    try:
        dag = DependencyGraph(tasks)

        # Add node definitions with descriptions
        for task_id, task in dag.tasks.items():
            # Truncate description for readability
            desc = task.description[:30] + "..." if len(task.description) > 30 else task.description
            lines.append(f"    {task_id}[\"{task_id}: {desc}\"]")

        # Add edges
        for task_id, deps in dag.reverse_graph.items():
            for dep in deps:
                lines.append(f"    {dep} --> {task_id}")

        # Add styling based on status
        for task_id, task in dag.tasks.items():
            if task.status == TaskStatus.COMPLETE or task_id in completed:
                lines.append(f"    style {task_id} fill:#90EE90")  # Green
            elif task.status == TaskStatus.IN_PROGRESS:
                lines.append(f"    style {task_id} fill:#FFD700")  # Yellow
            elif task.status == TaskStatus.BLOCKED:
                lines.append(f"    style {task_id} fill:#FF6B6B")  # Red
            elif task.status == TaskStatus.OPEN:
                # Check if ready (all deps complete)
                deps = dag.reverse_graph[task_id]
                if all(d in completed or dag.tasks[d].status == TaskStatus.COMPLETE for d in deps):
                    lines.append(f"    style {task_id} fill:#ADD8E6")  # Light blue (ready)
                else:
                    lines.append(f"    style {task_id} fill:#D3D3D3")  # Gray (pending)

    except DependencyError as e:
        lines.append(f"    Error[\"{str(e)}\"]")
        lines.append("    style Error fill:#FF6B6B")

    lines.append("```")
    return "\n".join(lines)
