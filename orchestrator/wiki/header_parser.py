"""Parse YAML frontmatter from wiki pages.

Handles both new YAML headers and legacy blockquote format.
"""

import re
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from orchestrator.wiki.models import WikiArchetype, WikiHeader, WikiPage, WikiStatus


# YAML frontmatter pattern: --- at start, content, --- to close
YAML_HEADER_PATTERN = re.compile(
    r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL | re.MULTILINE
)

# Legacy blockquote pattern: > **Path:** ...
LEGACY_HEADER_PATTERN = re.compile(
    r"^>\s*\*\*Path:\*\*\s*(.+)$", re.MULTILINE
)


def parse_header(content: str) -> Optional[WikiHeader]:
    """Parse YAML frontmatter from wiki page content.

    Args:
        content: Full wiki page content.

    Returns:
        WikiHeader if valid YAML frontmatter exists, None otherwise.
    """
    match = YAML_HEADER_PATTERN.match(content)
    if not match:
        return None

    try:
        data = yaml.safe_load(match.group(1))
        if not data or not isinstance(data, dict):
            return None

        # Required fields
        if not all(k in data for k in ["id", "title", "archetype"]):
            return None

        # Parse archetype
        archetype_str = data.get("archetype", "").lower()
        try:
            archetype = WikiArchetype(archetype_str)
        except ValueError:
            return None

        # Parse status
        status_str = data.get("status", "stable").lower()
        try:
            status = WikiStatus(status_str)
        except ValueError:
            status = WikiStatus.STABLE

        # Parse dates
        created = _parse_date(data.get("created"))
        updated = _parse_date(data.get("updated"))

        # Parse related files
        related_files = data.get("related_files", [])
        if not isinstance(related_files, list):
            related_files = []

        return WikiHeader(
            id=str(data["id"]),
            title=str(data["title"]),
            archetype=archetype,
            status=status,
            owner=str(data.get("owner", "orchestrator-team")),
            related_files=related_files,
            source_hash=data.get("source_hash"),
            created=created,
            updated=updated,
        )
    except yaml.YAMLError:
        return None


def _parse_date(value) -> Optional[date]:
    """Parse date from various formats."""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def has_legacy_header(content: str) -> bool:
    """Check if content has legacy blockquote header format.

    Legacy format: > **Path:** architecture/foo.md
    """
    return bool(LEGACY_HEADER_PATTERN.search(content))


def extract_legacy_path(content: str) -> Optional[str]:
    """Extract path from legacy blockquote header.

    Args:
        content: Wiki page content.

    Returns:
        Extracted path or None if not found.
    """
    match = LEGACY_HEADER_PATTERN.search(content)
    if match:
        return match.group(1).strip()
    return None


def get_content_without_header(content: str) -> str:
    """Remove YAML frontmatter or legacy header from content.

    Args:
        content: Full wiki page content.

    Returns:
        Content without the header section.
    """
    # Try YAML header first
    match = YAML_HEADER_PATTERN.match(content)
    if match:
        return content[match.end():].lstrip("\n")

    # Try legacy header (remove all leading blockquotes)
    lines = content.split("\n")
    content_start = 0
    for i, line in enumerate(lines):
        if line.startswith(">"):
            content_start = i + 1
        elif line.strip():
            break

    return "\n".join(lines[content_start:]).lstrip("\n")


def parse_wiki_page(file_path: str) -> WikiPage:
    """Parse a complete wiki page from file.

    Args:
        file_path: Path to the wiki markdown file.

    Returns:
        WikiPage with parsed header and content.
    """
    path = Path(file_path)
    content = path.read_text(encoding="utf-8")

    # Calculate relative path from wiki root
    # Handle both absolute and relative paths
    rel_path = str(path)
    if "wiki/" in rel_path:
        rel_path = rel_path.split("wiki/", 1)[1]

    header = parse_header(content)
    body = get_content_without_header(content)
    legacy = has_legacy_header(content) and header is None

    return WikiPage(
        path=rel_path,
        header=header,
        content=body,
        has_legacy_header=legacy,
    )


def validate_header(header: WikiHeader) -> list[str]:
    """Validate a wiki header for ADR-016 compliance.

    Args:
        header: The header to validate.

    Returns:
        List of validation error messages (empty if valid).
    """
    errors = []

    # Required field checks
    if not header.id:
        errors.append("Missing required field: id")
    elif not header.id.startswith("WIKI-"):
        errors.append(f"Invalid id format: {header.id} (must start with WIKI-)")

    if not header.title:
        errors.append("Missing required field: title")

    # Archetype-specific checks
    if header.archetype == WikiArchetype.REFERENCE:
        if not header.related_files:
            errors.append("Reference pages must have related_files")

    if header.archetype == WikiArchetype.ARCHITECTURE:
        # Architecture pages should link to ADRs (checked in content, not header)
        pass

    # Source hash validation
    if header.related_files and not header.source_hash:
        errors.append("Pages with related_files should have source_hash")

    return errors


def validate_wiki_page(file_path: str) -> dict:
    """Validate a wiki page file for ADR-016 compliance.

    Args:
        file_path: Path to the wiki markdown file.

    Returns:
        Dict with 'valid' bool and 'errors' list.
    """
    try:
        page = parse_wiki_page(file_path)
    except Exception as e:
        return {"valid": False, "errors": [f"Failed to parse file: {e}"]}

    if page.header is None:
        if page.has_legacy_header:
            return {
                "valid": False,
                "errors": ["Page uses legacy blockquote header format"],
            }
        return {"valid": False, "errors": ["Missing YAML frontmatter"]}

    errors = validate_header(page.header)
    return {"valid": len(errors) == 0, "errors": errors}
