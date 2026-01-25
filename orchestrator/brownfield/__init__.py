"""Brownfield Context Module for H-Claude.

Provides risk-aware context generation for existing codebases.
The BrownfieldContextGenerator analyzes existing code to detect:
- Patterns (frameworks, conventions, file structure)
- Integration boundaries (modules, services, APIs)
- Don't-touch zones (critical paths, core infrastructure)
- Backward compatibility requirements

Reference: BMad Implementation Plan Feature 5

Usage:
    from orchestrator.brownfield import BrownfieldContextGenerator

    generator = BrownfieldContextGenerator(Path("/path/to/project"))
    context = generator.analyze()
    markdown = generator.export_markdown()
"""

__version__ = "0.1.0"

from orchestrator.brownfield.context_generator import (
    BrownfieldContextGenerator,
    BrownfieldContext,
    Pattern,
    Boundary,
    CriticalPath,
    BrownfieldError,
    PatternType,
    BoundaryType,
    CriticalPathType,
)

__all__ = [
    "__version__",
    "BrownfieldContextGenerator",
    "BrownfieldContext",
    "Pattern",
    "Boundary",
    "CriticalPath",
    "BrownfieldError",
    "PatternType",
    "BoundaryType",
    "CriticalPathType",
]
