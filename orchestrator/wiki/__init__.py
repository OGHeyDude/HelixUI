"""Wiki governance module for ADR-016 compliance.

This module provides tools for wiki header management, archetype classification,
coverage tracking, link checking, header migration, and wiki auditing.
"""

from orchestrator.wiki.models import (
    WikiArchetype,
    WikiHeader,
    WikiPage,
    CoverageEntry,
    CoverageStatus,
)
from orchestrator.wiki.header_parser import parse_header, validate_header
from orchestrator.wiki.header_generator import generate_header, classify_archetype
from orchestrator.wiki.coverage_scanner import scan_coverage, load_coverage, save_coverage
from orchestrator.wiki.link_checker import check_wiki_links, check_file_links, LinkCheckResult
from orchestrator.wiki.audit import (
    AuditSeverity,
    AuditFinding,
    AuditReport,
    run_wiki_audit,
)

__all__ = [
    # Models
    "WikiArchetype",
    "WikiHeader",
    "WikiPage",
    "CoverageEntry",
    "CoverageStatus",
    # Parser
    "parse_header",
    "validate_header",
    # Generator
    "generate_header",
    "classify_archetype",
    # Scanner
    "scan_coverage",
    "load_coverage",
    "save_coverage",
    # Link checker
    "check_wiki_links",
    "check_file_links",
    "LinkCheckResult",
    # Audit
    "AuditSeverity",
    "AuditFinding",
    "AuditReport",
    "run_wiki_audit",
]
