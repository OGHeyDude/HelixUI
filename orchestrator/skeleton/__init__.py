"""
Codebase Skeletonization Module

Generates token-efficient representations of code structure for context-constrained agents.
Implements ADR-012: Codebase Skeletonization.

Key Components:
- SkeletonGenerator: AST-based extraction of code structure
- SkeletonParser: Load and query SKELETON.yaml
- Schema: YAML schema definition

Usage:
    from orchestrator.skeleton import SkeletonGenerator, SkeletonParser

    # Generate skeleton
    generator = SkeletonGenerator()
    skeleton = generator.generate(path="orchestrator/")
    skeleton.save(".claude/PM/SSoT/SKELETON.yaml")

    # Query skeleton
    parser = SkeletonParser(".claude/PM/SSoT/SKELETON.yaml")
    modules = parser.get_modules()
    classes = parser.get_classes("orchestrator.execution")
"""

from orchestrator.skeleton.generator import SkeletonGenerator
from orchestrator.skeleton.parser import SkeletonParser
from orchestrator.skeleton.schema import SkeletonSchema

__all__ = ["SkeletonGenerator", "SkeletonParser", "SkeletonSchema"]
