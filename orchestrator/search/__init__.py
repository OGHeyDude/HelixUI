"""SSoT Search module for the Self-Healing Pipeline (ADR-015).

Provides search capabilities for:
- ADRs and specs in the SSoT directory
- Codebase patterns via SKELETON.yaml
"""

from orchestrator.search.ssot import SSoTSearcher
from orchestrator.search.skeleton import SkeletonSearcher, ModuleRef, CodeReference

__all__ = [
    "SSoTSearcher",
    "SkeletonSearcher",
    "ModuleRef",
    "CodeReference",
]
