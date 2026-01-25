"""
Wiki Governance Module

Implements ADR-016: Wiki Governance & Maintenance System.

This module provides:
- Archetype definitions for wiki page classification
- Header validation for YAML frontmatter
- Coverage tracking and reporting
- Link integrity checking

Components:
- archetype.py: Archetype enum and rules
- header_validator.py: YAML frontmatter validation
- coverage.py: Coverage matrix generation and tracking
"""

from orchestrator.wiki_governance.archetype import Archetype, ArchetypeRules
from orchestrator.wiki_governance.header_validator import HeaderValidator, WikiHeader
from orchestrator.wiki_governance.coverage import CoverageGenerator, CoverageStatus

__all__ = [
    "Archetype",
    "ArchetypeRules",
    "HeaderValidator",
    "WikiHeader",
    "CoverageGenerator",
    "CoverageStatus",
]

__version__ = "0.1.0"
