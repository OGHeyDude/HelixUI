"""Tests for DAG module (ADR-011: Parallel Execution).

Tests dependency graph resolution, cycle detection, and ready task selection.
"""

import pytest
from orchestrator.dag import (
    DependencyGraph,
    DependencyError,
    CyclicDependencyError,
    UnknownDependencyError,
    validate_task_dependencies,
    visualize_dag_ascii,
    visualize_dag_mermaid,
)
from orchestrator.models import TaskModel, TaskStatus


def create_task(
    task_id: str,
    deps: list[str] | None = None,
    status: TaskStatus = TaskStatus.OPEN,
    priority: int = 1,
) -> TaskModel:
    """Helper to create a TaskModel."""
    return TaskModel(
        id=task_id,
        status=status,
        priority=priority,
        description=f"Task {task_id}",
        northstar_goal="G1",
        dependencies=deps or [],
    )


class TestDependencyGraph:
    """Tests for DependencyGraph class."""

    def test_empty_task_list(self):
        """Empty task list creates empty graph."""
        dag = DependencyGraph([])
        assert dag.tasks == {}
        assert dag.graph == {}
        assert dag.reverse_graph == {}

    def test_single_task_no_deps(self):
        """Single task with no dependencies."""
        tasks = [create_task("task-1")]
        dag = DependencyGraph(tasks)

        assert "task-1" in dag.tasks
        assert dag.graph["task-1"] == set()
        assert dag.reverse_graph["task-1"] == set()

    def test_linear_dependencies(self):
        """Linear chain: task-1 <- task-2 <- task-3."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-2"]),
        ]
        dag = DependencyGraph(tasks)

        # Forward graph: task -> who depends on it
        assert dag.graph["task-1"] == {"task-2"}
        assert dag.graph["task-2"] == {"task-3"}
        assert dag.graph["task-3"] == set()

        # Reverse graph: task -> what it depends on
        assert dag.reverse_graph["task-1"] == set()
        assert dag.reverse_graph["task-2"] == {"task-1"}
        assert dag.reverse_graph["task-3"] == {"task-2"}

    def test_diamond_dependencies(self):
        """Diamond pattern: task-1 <- (task-2, task-3) <- task-4."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-1"]),
            create_task("task-4", deps=["task-2", "task-3"]),
        ]
        dag = DependencyGraph(tasks)

        assert dag.graph["task-1"] == {"task-2", "task-3"}
        assert dag.reverse_graph["task-4"] == {"task-2", "task-3"}

    def test_unknown_dependency_raises(self):
        """Referencing unknown dependency raises error."""
        tasks = [create_task("task-1", deps=["nonexistent"])]

        with pytest.raises(UnknownDependencyError) as exc_info:
            DependencyGraph(tasks)

        assert exc_info.value.task_id == "task-1"
        assert exc_info.value.unknown_dep == "nonexistent"


class TestCycleDetection:
    """Tests for cycle detection."""

    def test_no_cycles_empty(self):
        """Empty graph has no cycles."""
        dag = DependencyGraph([])
        assert dag.detect_cycles() == []

    def test_no_cycles_linear(self):
        """Linear chain has no cycles."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-2"]),
        ]
        dag = DependencyGraph(tasks)
        assert dag.detect_cycles() == []

    def test_simple_cycle(self):
        """Simple A -> B -> A cycle is detected."""
        tasks = [
            create_task("task-a", deps=["task-b"]),
            create_task("task-b", deps=["task-a"]),
        ]
        dag = DependencyGraph(tasks)
        cycles = dag.detect_cycles()

        assert len(cycles) >= 1
        # Cycle contains both tasks
        flat_cycle = cycles[0]
        assert "task-a" in flat_cycle
        assert "task-b" in flat_cycle

    def test_three_node_cycle(self):
        """Three-node cycle A -> B -> C -> A."""
        tasks = [
            create_task("task-a", deps=["task-c"]),
            create_task("task-b", deps=["task-a"]),
            create_task("task-c", deps=["task-b"]),
        ]
        dag = DependencyGraph(tasks)
        cycles = dag.detect_cycles()

        assert len(cycles) >= 1


class TestLevelComputation:
    """Tests for topological sort into levels."""

    def test_single_level(self):
        """Independent tasks are all in level 0."""
        tasks = [
            create_task("task-1"),
            create_task("task-2"),
            create_task("task-3"),
        ]
        dag = DependencyGraph(tasks)
        levels = dag.compute_levels()

        assert len(levels) == 1
        assert set(levels[0]) == {"task-1", "task-2", "task-3"}

    def test_linear_levels(self):
        """Linear chain produces N levels."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-2"]),
        ]
        dag = DependencyGraph(tasks)
        levels = dag.compute_levels()

        assert len(levels) == 3
        assert levels[0] == ["task-1"]
        assert levels[1] == ["task-2"]
        assert levels[2] == ["task-3"]

    def test_diamond_levels(self):
        """Diamond pattern produces correct levels."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-1"]),
            create_task("task-4", deps=["task-2", "task-3"]),
        ]
        dag = DependencyGraph(tasks)
        levels = dag.compute_levels()

        assert len(levels) == 3
        assert levels[0] == ["task-1"]
        assert set(levels[1]) == {"task-2", "task-3"}
        assert levels[2] == ["task-4"]

    def test_cycle_raises_error(self):
        """Cycle in graph raises CyclicDependencyError."""
        tasks = [
            create_task("task-a", deps=["task-b"]),
            create_task("task-b", deps=["task-a"]),
        ]
        dag = DependencyGraph(tasks)

        with pytest.raises(CyclicDependencyError) as exc_info:
            dag.compute_levels()

        assert len(exc_info.value.cycles) >= 1


class TestReadyTasks:
    """Tests for get_ready_tasks method."""

    def test_all_ready_no_deps(self):
        """Tasks with no deps are all ready."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", priority=2),
            create_task("task-3"),
        ]
        dag = DependencyGraph(tasks)
        ready = dag.get_ready_tasks(completed=set(), in_progress=set())

        # All tasks ready, sorted by priority (descending), then ID
        assert ready == ["task-2", "task-1", "task-3"]

    def test_deps_block_tasks(self):
        """Tasks are blocked until dependencies complete."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
        ]
        dag = DependencyGraph(tasks)

        ready = dag.get_ready_tasks(completed=set(), in_progress=set())
        assert ready == ["task-1"]

        ready = dag.get_ready_tasks(completed={"task-1"}, in_progress=set())
        assert ready == ["task-2"]

    def test_in_progress_excluded(self):
        """Tasks in progress are excluded."""
        tasks = [
            create_task("task-1"),
            create_task("task-2"),
        ]
        dag = DependencyGraph(tasks)

        ready = dag.get_ready_tasks(completed=set(), in_progress={"task-1"})
        assert ready == ["task-2"]

    def test_completed_excluded(self):
        """Completed tasks are excluded."""
        tasks = [
            create_task("task-1"),
            create_task("task-2"),
        ]
        dag = DependencyGraph(tasks)

        ready = dag.get_ready_tasks(completed={"task-1"}, in_progress=set())
        assert ready == ["task-2"]

    def test_blocked_status_excluded(self):
        """Tasks with BLOCKED status are excluded."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", status=TaskStatus.BLOCKED),
        ]
        dag = DependencyGraph(tasks)

        ready = dag.get_ready_tasks(completed=set(), in_progress=set())
        assert ready == ["task-1"]

    def test_diamond_parallelism(self):
        """Diamond pattern allows parallel execution of middle layer."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"], priority=2),
            create_task("task-3", deps=["task-1"], priority=1),
            create_task("task-4", deps=["task-2", "task-3"]),
        ]
        dag = DependencyGraph(tasks)

        # Initially only task-1 is ready
        ready = dag.get_ready_tasks(completed=set(), in_progress=set())
        assert ready == ["task-1"]

        # After task-1 completes, both task-2 and task-3 are ready
        ready = dag.get_ready_tasks(completed={"task-1"}, in_progress=set())
        assert ready == ["task-2", "task-3"]  # task-2 first due to higher priority

        # task-4 waits for both
        ready = dag.get_ready_tasks(completed={"task-1", "task-2"}, in_progress=set())
        assert ready == ["task-3"]  # task-4 still blocked

        ready = dag.get_ready_tasks(completed={"task-1", "task-2", "task-3"}, in_progress=set())
        assert ready == ["task-4"]


class TestDependentTasks:
    """Tests for get_dependent_tasks method."""

    def test_no_dependents(self):
        """Leaf task has no dependents."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
        ]
        dag = DependencyGraph(tasks)

        assert dag.get_dependent_tasks("task-2") == set()

    def test_direct_dependents(self):
        """Returns direct dependents."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-1"]),
        ]
        dag = DependencyGraph(tasks)

        assert dag.get_dependent_tasks("task-1") == {"task-2", "task-3"}

    def test_transitive_dependents(self):
        """Returns all transitive dependents."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-2"]),
        ]
        dag = DependencyGraph(tasks)

        assert dag.get_dependent_tasks("task-1") == {"task-2", "task-3"}


class TestMaxParallelism:
    """Tests for get_max_parallelism method."""

    def test_single_task(self):
        """Single task has max parallelism of 1."""
        tasks = [create_task("task-1")]
        dag = DependencyGraph(tasks)
        assert dag.get_max_parallelism() == 1

    def test_linear_chain(self):
        """Linear chain has max parallelism of 1."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-2"]),
        ]
        dag = DependencyGraph(tasks)
        assert dag.get_max_parallelism() == 1

    def test_diamond(self):
        """Diamond has max parallelism of 2."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
            create_task("task-3", deps=["task-1"]),
            create_task("task-4", deps=["task-2", "task-3"]),
        ]
        dag = DependencyGraph(tasks)
        assert dag.get_max_parallelism() == 2

    def test_all_independent(self):
        """All independent tasks have max parallelism equal to task count."""
        tasks = [create_task(f"task-{i}") for i in range(5)]
        dag = DependencyGraph(tasks)
        assert dag.get_max_parallelism() == 5


class TestValidation:
    """Tests for validate_task_dependencies function."""

    def test_valid_dependencies(self):
        """Valid dependencies pass validation."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
        ]
        valid, errors = validate_task_dependencies(tasks)
        assert valid is True
        assert errors == []

    def test_unknown_dependency(self):
        """Unknown dependency fails validation."""
        tasks = [create_task("task-1", deps=["nonexistent"])]
        valid, errors = validate_task_dependencies(tasks)
        assert valid is False
        assert len(errors) == 1
        assert "nonexistent" in errors[0]

    def test_self_dependency(self):
        """Self-dependency fails validation."""
        tasks = [create_task("task-1", deps=["task-1"])]
        valid, errors = validate_task_dependencies(tasks)
        assert valid is False
        assert len(errors) == 1
        assert "self-dependency" in errors[0]

    def test_circular_dependency(self):
        """Circular dependency fails validation."""
        tasks = [
            create_task("task-a", deps=["task-b"]),
            create_task("task-b", deps=["task-a"]),
        ]
        valid, errors = validate_task_dependencies(tasks)
        assert valid is False
        assert len(errors) >= 1


class TestVisualization:
    """Tests for visualization functions."""

    def test_ascii_basic(self):
        """ASCII visualization produces output."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
        ]
        output = visualize_dag_ascii(tasks)

        assert "Task Dependency Graph" in output
        assert "task-1" in output
        assert "task-2" in output
        assert "Level 0" in output
        assert "Level 1" in output

    def test_mermaid_basic(self):
        """Mermaid visualization produces valid mermaid syntax."""
        tasks = [
            create_task("task-1"),
            create_task("task-2", deps=["task-1"]),
        ]
        output = visualize_dag_mermaid(tasks)

        assert "```mermaid" in output
        assert "graph TD" in output
        assert "task-1" in output
        assert "task-2" in output
        assert "task-1 --> task-2" in output
