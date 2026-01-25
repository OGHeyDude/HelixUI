"""Task dependency resolver for H-Claude planning.

Builds a Directed Acyclic Graph (DAG) from task dependencies,
detects cycles, and determines execution order.

Features:
- Topological sort for execution order
- Cycle detection with path reporting
- Parallel group identification
"""

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Optional


class CycleDetectedError(Exception):
    """Raised when a dependency cycle is detected."""

    def __init__(self, cycle_path: list[str]):
        self.cycle_path = cycle_path
        path_str = " -> ".join(cycle_path)
        super().__init__(f"Dependency cycle detected: {path_str}")


class MissingDependencyError(Exception):
    """Raised when a task depends on a non-existent task."""

    def __init__(self, task_id: str, missing_dep: str):
        self.task_id = task_id
        self.missing_dep = missing_dep
        super().__init__(f"Task '{task_id}' depends on unknown task '{missing_dep}'")


@dataclass
class DependencyGraph:
    """A directed acyclic graph of task dependencies.

    Attributes:
        nodes: Set of all task IDs
        edges: Dict mapping task_id -> list of dependencies
        reverse_edges: Dict mapping task_id -> list of dependents
    """
    nodes: set[str] = field(default_factory=set)
    edges: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    reverse_edges: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))


@dataclass
class ResolutionResult:
    """Result of dependency resolution.

    Attributes:
        execution_order: Tasks in topological order
        parallel_groups: Groups of tasks that can run in parallel
        depth_map: Task ID -> depth in graph (0 = no dependencies)
    """
    execution_order: list[str]
    parallel_groups: list[list[str]]
    depth_map: dict[str, int]


def build_graph(tasks: list[dict]) -> DependencyGraph:
    """Build a dependency graph from tasks.

    Args:
        tasks: List of task dicts with id and dependencies

    Returns:
        DependencyGraph with nodes and edges

    Raises:
        MissingDependencyError: If a task depends on non-existent task
    """
    graph = DependencyGraph()

    # First pass: collect all node IDs
    for task in tasks:
        task_id = task.get("id")
        if task_id:
            graph.nodes.add(task_id)

    # Second pass: build edges
    for task in tasks:
        task_id = task.get("id")
        dependencies = task.get("dependencies", [])

        if not task_id:
            continue

        for dep in dependencies:
            if dep not in graph.nodes:
                raise MissingDependencyError(task_id, dep)

            graph.edges[task_id].append(dep)
            graph.reverse_edges[dep].append(task_id)

    return graph


def detect_cycle(graph: DependencyGraph) -> Optional[list[str]]:
    """Detect if the graph contains a cycle.

    Uses DFS with three-color marking:
    - WHITE: unvisited
    - GRAY: in current DFS path (potential cycle)
    - BLACK: fully processed

    Args:
        graph: DependencyGraph to check

    Returns:
        Cycle path if found, None otherwise
    """
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {node: WHITE for node in graph.nodes}
    parent = {}

    def dfs(node: str) -> Optional[list[str]]:
        color[node] = GRAY

        for dep in graph.edges[node]:
            if color[dep] == GRAY:
                # Found cycle - reconstruct path
                path = [dep, node]
                current = node
                while parent.get(current) and parent[current] != dep:
                    current = parent[current]
                    path.append(current)
                path.append(dep)
                return list(reversed(path))

            if color[dep] == WHITE:
                parent[dep] = node
                result = dfs(dep)
                if result:
                    return result

        color[node] = BLACK
        return None

    for node in graph.nodes:
        if color[node] == WHITE:
            result = dfs(node)
            if result:
                return result

    return None


def topological_sort(graph: DependencyGraph) -> list[str]:
    """Sort tasks in topological order (dependencies first).

    Uses Kahn's algorithm for deterministic ordering.

    Args:
        graph: DependencyGraph to sort

    Returns:
        List of task IDs in execution order

    Raises:
        CycleDetectedError: If graph contains a cycle
    """
    # Check for cycles first
    cycle = detect_cycle(graph)
    if cycle:
        raise CycleDetectedError(cycle)

    # Calculate in-degree for each node
    in_degree = {node: len(graph.edges[node]) for node in graph.nodes}

    # Start with nodes that have no dependencies
    queue = deque([node for node in graph.nodes if in_degree[node] == 0])
    result = []

    while queue:
        # Sort queue for deterministic order (by task ID)
        queue = deque(sorted(queue))
        node = queue.popleft()
        result.append(node)

        # Remove this node from dependents
        for dependent in graph.reverse_edges[node]:
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                queue.append(dependent)

    return result


def calculate_depth(graph: DependencyGraph) -> dict[str, int]:
    """Calculate depth (longest path from root) for each task.

    Depth 0 = no dependencies
    Depth N = depends on task with depth N-1

    Args:
        graph: DependencyGraph to analyze

    Returns:
        Dict mapping task_id -> depth
    """
    depth = {}

    def get_depth(node: str) -> int:
        if node in depth:
            return depth[node]

        deps = graph.edges[node]
        if not deps:
            depth[node] = 0
        else:
            depth[node] = max(get_depth(dep) for dep in deps) + 1

        return depth[node]

    for node in graph.nodes:
        get_depth(node)

    return depth


def identify_parallel_groups(
    graph: DependencyGraph,
    execution_order: list[str],
    depth_map: dict[str, int],
) -> list[list[str]]:
    """Identify groups of tasks that can run in parallel.

    Tasks at the same depth with no inter-dependencies can run together.

    Args:
        graph: DependencyGraph
        execution_order: Topologically sorted task IDs
        depth_map: Task ID -> depth mapping

    Returns:
        List of parallel groups (each group is a list of task IDs)
    """
    # Group by depth
    depth_groups: dict[int, list[str]] = defaultdict(list)
    for task_id in execution_order:
        depth_groups[depth_map[task_id]].append(task_id)

    # Return groups in depth order
    max_depth = max(depth_map.values()) if depth_map else 0
    return [depth_groups[d] for d in range(max_depth + 1) if d in depth_groups]


def resolve_dependencies(tasks: list[dict]) -> ResolutionResult:
    """Resolve task dependencies and determine execution order.

    Args:
        tasks: List of task dicts with id and dependencies

    Returns:
        ResolutionResult with execution order and parallel groups

    Raises:
        CycleDetectedError: If dependencies form a cycle
        MissingDependencyError: If a dependency doesn't exist
    """
    if not tasks:
        return ResolutionResult(
            execution_order=[],
            parallel_groups=[],
            depth_map={},
        )

    # Build graph
    graph = build_graph(tasks)

    # Get execution order
    execution_order = topological_sort(graph)

    # Calculate depths
    depth_map = calculate_depth(graph)

    # Identify parallel groups
    parallel_groups = identify_parallel_groups(graph, execution_order, depth_map)

    return ResolutionResult(
        execution_order=execution_order,
        parallel_groups=parallel_groups,
        depth_map=depth_map,
    )


def format_dependency_graph(result: ResolutionResult, tasks: list[dict]) -> str:
    """Format dependency resolution as ASCII graph.

    Args:
        result: ResolutionResult to format
        tasks: Original task list for descriptions

    Returns:
        ASCII representation of the graph
    """
    # Build task lookup
    task_lookup = {t.get("id"): t for t in tasks}

    lines = ["# Dependency Graph", ""]

    for i, group in enumerate(result.parallel_groups):
        lines.append(f"## Wave {i + 1} (parallel)")
        for task_id in group:
            task = task_lookup.get(task_id, {})
            desc = task.get("description", "")[:40]
            deps = task.get("dependencies", [])
            dep_str = f" <- [{', '.join(deps)}]" if deps else ""
            lines.append(f"  - {task_id}: {desc}{dep_str}")
        lines.append("")

    return "\n".join(lines)
