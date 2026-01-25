from typing import Dict, List, Set
from graphlib import TopologicalSorter

def resolve_dependencies(graph: Dict[str, Set[str]]) -> List[str]:
    sorter = TopologicalSorter(graph)
    return list(sorter.static_order())