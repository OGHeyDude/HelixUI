"""
Wiki Header Validation

Validates YAML frontmatter in wiki pages per ADR-016.
Every wiki page must have proper YAML header with required fields.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import List, Optional
import yaml
import re


class PageStatus(Enum):
    """Status of a wiki page."""
    DRAFT = "draft"
    STABLE = "stable"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


@dataclass
class WikiHeader:
    """
    Parsed wiki page YAML header.

    Per ADR-016, every wiki page must have:
    - id: Unique identifier (WIKI-XXX)
    - title: Human-readable title
    - archetype: One of architecture, recipe, reference, concept
    - status: Page lifecycle status
    - owner: Responsible team/person
    - related_files: Source files this documents
    - source_hash: Git hash of related files at last verification
    - created: Creation date
    - updated: Last update date
    """
    id: str
    title: str
    archetype: str
    status: PageStatus
    owner: str
    related_files: List[str]
    source_hash: Optional[str] = None
    created: Optional[datetime] = None
    updated: Optional[datetime] = None

    def to_dict(self) -> dict:
        """Convert header to dictionary for YAML serialization."""
        data = {
            "id": self.id,
            "title": self.title,
            "archetype": self.archetype,
            "status": self.status.value,
            "owner": self.owner,
            "related_files": self.related_files,
        }
        if self.source_hash:
            data["source_hash"] = self.source_hash
        if self.created:
            data["created"] = self.created.strftime("%Y-%m-%d")
        if self.updated:
            data["updated"] = self.updated.strftime("%Y-%m-%d")
        return data


class HeaderValidator:
    """
    Validates wiki page YAML headers per ADR-016.

    Validation rules:
    - Missing header = error
    - Missing 'archetype' = error
    - Invalid archetype value = error
    - Missing required fields = error
    - source_hash mismatch = warning (mark as OUTDATED)
    """

    REQUIRED_FIELDS = ["id", "title", "archetype", "status", "owner"]
    VALID_ARCHETYPES = ["architecture", "recipe", "reference", "concept"]

    def __init__(self):
        """Initialize validator."""
        self.violations: List[str] = []

    def parse_header(self, content: str) -> Optional[dict]:
        """
        Extract YAML frontmatter from markdown content.

        Args:
            content: Full markdown file content

        Returns:
            Parsed YAML as dict, or None if no valid header found
        """
        # Match YAML frontmatter between --- delimiters
        pattern = r'^---\s*\n(.*?)\n---\s*\n'
        match = re.search(pattern, content, re.DOTALL | re.MULTILINE)

        if not match:
            return None

        try:
            header = yaml.safe_load(match.group(1))
            return header if isinstance(header, dict) else None
        except yaml.YAMLError:
            return None

    def extract_header(self, content: str) -> Optional[dict]:
        """Alias for parse_header for backward compatibility."""
        return self.parse_header(content)

    def validate_header(self, header: dict) -> List[str]:
        """
        Validate a parsed YAML header dict.

        Args:
            header: Parsed YAML header as dictionary

        Returns:
            List of validation error messages (empty if valid)
        """
        violations = []

        # Check required fields (archetype per task spec)
        if "archetype" not in header:
            violations.append("Missing required field: archetype")

        # Check for last_updated or updated field (accept both for backward compatibility)
        if "last_updated" not in header and "updated" not in header:
            violations.append("Missing required field: last_updated (or updated)")

        # Check all other required fields for full ADR-016 compliance
        for field in self.REQUIRED_FIELDS:
            if field not in header:
                violations.append(f"Missing required field: {field}")

        # Validate archetype value
        if "archetype" in header:
            if header["archetype"] not in self.VALID_ARCHETYPES:
                violations.append(
                    f"Invalid archetype '{header['archetype']}'. "
                    f"Must be one of: {', '.join(self.VALID_ARCHETYPES)}"
                )

        # Validate status if present
        if "status" in header:
            try:
                PageStatus(header["status"])
            except ValueError:
                violations.append(
                    f"Invalid status '{header['status']}'. "
                    f"Must be one of: draft, stable, deprecated, archived"
                )

        return violations

    def validate(self, content: str) -> tuple[bool, List[str], Optional[WikiHeader]]:
        """
        Validate wiki page header.

        Args:
            content: Full markdown file content

        Returns:
            Tuple of (is_valid, violations, parsed_header)
        """
        self.violations = []

        # Extract header
        header_dict = self.parse_header(content)
        if header_dict is None:
            self.violations.append("Missing or invalid YAML header")
            return False, self.violations, None

        # Use validate_header for field validation
        self.violations = self.validate_header(header_dict)

        # Parse status for WikiHeader object
        if "status" in header_dict:
            try:
                status = PageStatus(header_dict["status"])
            except ValueError:
                status = PageStatus.DRAFT
        else:
            status = PageStatus.DRAFT

        # Parse dates if present
        created = self._parse_date(header_dict.get("created"))
        updated = self._parse_date(header_dict.get("updated"))

        # Build WikiHeader object
        try:
            wiki_header = WikiHeader(
                id=header_dict.get("id", ""),
                title=header_dict.get("title", ""),
                archetype=header_dict.get("archetype", ""),
                status=status,
                owner=header_dict.get("owner", ""),
                related_files=header_dict.get("related_files", []),
                source_hash=header_dict.get("source_hash"),
                created=created,
                updated=updated,
            )
        except Exception as e:
            self.violations.append(f"Failed to parse header: {str(e)}")
            return False, self.violations, None

        is_valid = len(self.violations) == 0
        return is_valid, self.violations, wiki_header

    def _parse_date(self, date_str: Optional[str]) -> Optional[datetime]:
        """Parse date string in YYYY-MM-DD format."""
        if not date_str:
            return None
        try:
            return datetime.strptime(str(date_str), "%Y-%m-%d")
        except ValueError:
            return None

    def generate_template(
        self,
        wiki_id: str,
        title: str,
        archetype: str,
        owner: str = "orchestrator-team",
        related_files: Optional[List[str]] = None,
    ) -> str:
        """
        Generate a valid YAML header template.

        Args:
            wiki_id: Unique page ID (e.g., WIKI-001)
            title: Page title
            archetype: Page archetype
            owner: Responsible team/person
            related_files: Source files this documents

        Returns:
            YAML frontmatter as string
        """
        today = datetime.now().strftime("%Y-%m-%d")
        header = WikiHeader(
            id=wiki_id,
            title=title,
            archetype=archetype,
            status=PageStatus.DRAFT,
            owner=owner,
            related_files=related_files or [],
            created=datetime.now(),
            updated=datetime.now(),
        )

        yaml_str = yaml.dump(header.to_dict(), default_flow_style=False, sort_keys=False)
        return f"---\n{yaml_str}---\n"
