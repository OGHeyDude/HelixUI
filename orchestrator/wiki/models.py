"""Data models for wiki governance.

Defines the core types for wiki header metadata, page representation,
and coverage tracking per ADR-016.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Optional


class WikiArchetype(str, Enum):
    """Wiki page archetypes as defined in ADR-016.

    Each archetype has specific automation rules:
    - architecture: NO auto-update (human review required)
    - recipe: YES auto-update
    - reference: YES auto-update
    - concept: NO auto-update (human review required)
    """

    ARCHITECTURE = "architecture"
    RECIPE = "recipe"
    REFERENCE = "reference"
    CONCEPT = "concept"

    @property
    def auto_update(self) -> bool:
        """Whether this archetype allows automatic updates."""
        return self in (WikiArchetype.RECIPE, WikiArchetype.REFERENCE)


class CoverageStatus(str, Enum):
    """Documentation coverage status values."""

    COVERED = "COVERED"  # Doc exists, hash matches
    MISSING = "MISSING"  # No documentation
    OUTDATED = "OUTDATED"  # Hash mismatch
    PENDING_ARCHIVE = "PENDING_ARCHIVE"  # Source deleted


class WikiStatus(str, Enum):
    """Wiki page lifecycle status."""

    DRAFT = "draft"
    STABLE = "stable"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


@dataclass
class WikiHeader:
    """YAML frontmatter header for wiki pages.

    Required fields per ADR-016:
    - id: Unique identifier (WIKI-XXX)
    - title: Human-readable title
    - archetype: One of architecture|recipe|reference|concept
    - status: draft|stable|deprecated|archived
    - owner: Responsible team/person

    Optional fields:
    - related_files: Source files this documents
    - source_hash: Git hash of related_files at last verification
    - created: Creation date
    - updated: Last update date
    """

    id: str
    title: str
    archetype: WikiArchetype
    status: WikiStatus = WikiStatus.STABLE
    owner: str = "orchestrator-team"
    related_files: list[str] = field(default_factory=list)
    source_hash: Optional[str] = None
    created: Optional[date] = None
    updated: Optional[date] = None

    def to_yaml(self) -> str:
        """Convert header to YAML frontmatter string."""
        lines = [
            "---",
            f"id: {self.id}",
            f'title: "{self.title}"',
            f"archetype: {self.archetype.value}",
            f"status: {self.status.value}",
            f"owner: {self.owner}",
        ]

        if self.related_files:
            lines.append("related_files:")
            for rf in self.related_files:
                lines.append(f"  - {rf}")

        if self.source_hash:
            lines.append(f"source_hash: {self.source_hash}")

        if self.created:
            lines.append(f"created: {self.created.isoformat()}")

        if self.updated:
            lines.append(f"updated: {self.updated.isoformat()}")

        lines.append("---")
        return "\n".join(lines)


@dataclass
class WikiPage:
    """Represents a wiki page with its metadata and content."""

    path: str  # Relative path from wiki root
    header: Optional[WikiHeader] = None
    content: str = ""
    has_legacy_header: bool = False  # True if using blockquote format

    @property
    def archetype(self) -> Optional[WikiArchetype]:
        """Get page archetype from header."""
        return self.header.archetype if self.header else None

    @property
    def auto_update(self) -> bool:
        """Whether this page allows automatic updates."""
        if self.header is None:
            return False
        return self.header.archetype.auto_update


@dataclass
class CoverageEntry:
    """Entry in WIKI_COVERAGE.yaml for a source module.

    Tracks the documentation status of a source file.
    """

    module_path: str  # e.g., orchestrator/tdd_cycle.py
    status: CoverageStatus
    doc_path: Optional[str] = None  # e.g., wiki/architecture/tdd-runner.md
    doc_archetype: Optional[WikiArchetype] = None
    source_hash: Optional[str] = None
    priority: Optional[str] = None  # HIGH, MEDIUM, LOW for MISSING
    suggested_archetype: Optional[WikiArchetype] = None  # For MISSING
    stale_since: Optional[date] = None  # For OUTDATED

    def to_dict(self) -> dict:
        """Convert to dictionary for YAML serialization."""
        result = {"status": self.status.value}

        if self.doc_path:
            result["doc_path"] = self.doc_path
        if self.doc_archetype:
            result["doc_archetype"] = self.doc_archetype.value
        if self.source_hash:
            result["source_hash"] = self.source_hash
        if self.priority:
            result["priority"] = self.priority
        if self.suggested_archetype:
            result["suggested_archetype"] = self.suggested_archetype.value
        if self.stale_since:
            result["stale_since"] = self.stale_since.isoformat()

        return result


@dataclass
class DeletedModule:
    """Entry for tracking deleted source modules."""

    module_path: str
    deleted_date: date
    former_doc: Optional[str] = None
    action: str = "PENDING_ARCHIVE"  # archive | delete | merged_into

    def to_dict(self) -> dict:
        """Convert to dictionary for YAML serialization."""
        result = {
            "deleted_date": self.deleted_date.isoformat(),
            "action": self.action,
        }
        if self.former_doc:
            result["former_doc"] = self.former_doc
        return result


@dataclass
class WikiCoverage:
    """Complete coverage matrix for WIKI_COVERAGE.yaml."""

    last_scan: date
    total_modules: int = 0
    covered: int = 0
    missing: int = 0
    critical_modules: dict[str, CoverageEntry] = field(default_factory=dict)
    deleted_modules: dict[str, DeletedModule] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert to dictionary for YAML serialization."""
        return {
            "meta": {
                "last_scan": self.last_scan.isoformat(),
                "total_modules": self.total_modules,
                "covered": self.covered,
                "missing": self.missing,
            },
            "critical_modules": {
                path: entry.to_dict()
                for path, entry in self.critical_modules.items()
            },
            "deleted_modules": {
                path: dm.to_dict() for path, dm in self.deleted_modules.items()
            },
        }
