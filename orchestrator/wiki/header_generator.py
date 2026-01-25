"""Generate YAML frontmatter headers for wiki pages.

Provides archetype classification and header generation based on
wiki page paths per ADR-016.
"""

import re
from datetime import date
from pathlib import Path
from typing import Optional

from orchestrator.wiki.models import WikiArchetype, WikiHeader, WikiStatus


# Directory-based archetype mapping
ARCHETYPE_MAP = {
    "architecture": WikiArchetype.ARCHITECTURE,
    "concepts": WikiArchetype.CONCEPT,
    "reference": WikiArchetype.REFERENCE,
    "tutorials": WikiArchetype.RECIPE,
    "setup": WikiArchetype.RECIPE,
    "workflow": WikiArchetype.RECIPE,
    "how-to": WikiArchetype.RECIPE,
    "development": WikiArchetype.REFERENCE,
}

# Default archetype if directory doesn't match
DEFAULT_ARCHETYPE = WikiArchetype.REFERENCE


def classify_archetype(wiki_path: str) -> WikiArchetype:
    """Classify wiki page archetype based on directory path.

    ADR-016 mapping:
    - wiki/architecture/** → architecture (NO auto-update)
    - wiki/concepts/** → concept (NO auto-update)
    - wiki/reference/**, wiki/development/** → reference (YES auto-update)
    - wiki/tutorials/**, wiki/setup/**, wiki/workflow/** → recipe (YES auto-update)

    Args:
        wiki_path: Relative path from wiki root (e.g., "architecture/tdd-runner.md")

    Returns:
        Classified WikiArchetype.
    """
    # Check for ADR pages first (always architecture regardless of directory)
    if "adr" in wiki_path.lower():
        return WikiArchetype.ARCHITECTURE

    path = Path(wiki_path)
    parts = path.parts

    # Check first directory component
    if parts:
        first_dir = parts[0].lower()
        if first_dir in ARCHETYPE_MAP:
            return ARCHETYPE_MAP[first_dir]

    return DEFAULT_ARCHETYPE


def generate_wiki_id(wiki_path: str, id_counter: Optional[int] = None) -> str:
    """Generate a wiki ID for a page.

    Format: WIKI-XXX where XXX is a unique number.

    Args:
        wiki_path: Path to the wiki page.
        id_counter: Optional counter to use for ID generation.

    Returns:
        Generated wiki ID string.
    """
    if id_counter is not None:
        return f"WIKI-{id_counter:03d}"

    # Fallback: generate from path hash
    import hashlib

    path_hash = hashlib.md5(wiki_path.encode()).hexdigest()[:3].upper()
    return f"WIKI-{path_hash}"


def extract_title_from_content(content: str) -> Optional[str]:
    """Extract title from page content (first H1 heading).

    Args:
        content: Wiki page content.

    Returns:
        Title string or None if not found.
    """
    # Match first H1 heading: # Title
    match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
    if match:
        return match.group(1).strip()
    return None


def extract_title_from_path(wiki_path: str) -> str:
    """Generate title from file path.

    Converts: architecture/tdd-runner.md → "TDD Runner"

    Args:
        wiki_path: Path to wiki page.

    Returns:
        Generated title string.
    """
    path = Path(wiki_path)
    name = path.stem  # Remove .md extension

    # Convert kebab-case to Title Case
    words = name.replace("-", " ").replace("_", " ").split()
    # Keep common acronyms uppercase
    acronyms = {"tdd", "api", "cli", "adr", "hd", "ui", "qa", "dna", "ssot"}
    title_words = []
    for w in words:
        if w.lower() in acronyms:
            title_words.append(w.upper())
        else:
            title_words.append(w.capitalize())

    return " ".join(title_words)


def find_related_files(wiki_path: str, content: str) -> list[str]:
    """Extract related source files from wiki content.

    Looks for source file references in:
    - Code block headers (e.g., # orchestrator/foo.py:45-80)
    - Link targets (e.g., [source](../orchestrator/foo.py))
    - Explicit source markers

    Args:
        wiki_path: Path to the wiki page.
        content: Wiki page content.

    Returns:
        List of related source file paths.
    """
    related = set()

    # Pattern: orchestrator/... or .claude/...
    source_patterns = [
        r"orchestrator/[a-zA-Z0-9_/]+\.py",
        r"\.claude/[a-zA-Z0-9_/]+\.(?:py|md|yaml)",
        r"ui/[a-zA-Z0-9_/]+\.(?:tsx?|js)",
    ]

    for pattern in source_patterns:
        matches = re.findall(pattern, content)
        related.update(matches)

    return sorted(related)


def generate_header(
    wiki_path: str,
    title: Optional[str] = None,
    related_files: Optional[list[str]] = None,
    content: Optional[str] = None,
    id_counter: Optional[int] = None,
    source_hash: Optional[str] = None,
) -> WikiHeader:
    """Generate a complete YAML header for a wiki page.

    Args:
        wiki_path: Relative path from wiki root.
        title: Page title (extracted from content if not provided).
        related_files: List of related source files (extracted if not provided).
        content: Page content for extraction.
        id_counter: Counter for ID generation.
        source_hash: Pre-computed source hash.

    Returns:
        Complete WikiHeader ready for serialization.
    """
    # Classify archetype from path
    archetype = classify_archetype(wiki_path)

    # Determine title
    if title is None and content:
        title = extract_title_from_content(content)
    if title is None:
        title = extract_title_from_path(wiki_path)

    # Determine related files
    if related_files is None and content:
        related_files = find_related_files(wiki_path, content)
    if related_files is None:
        related_files = []

    # Generate ID
    wiki_id = generate_wiki_id(wiki_path, id_counter)

    today = date.today()

    return WikiHeader(
        id=wiki_id,
        title=title,
        archetype=archetype,
        status=WikiStatus.STABLE,
        owner="orchestrator-team",
        related_files=related_files,
        source_hash=source_hash,
        created=today,
        updated=today,
    )


def add_header_to_content(header: WikiHeader, content: str) -> str:
    """Add YAML header to page content.

    Replaces legacy header if present, prepends otherwise.

    Args:
        header: WikiHeader to add.
        content: Existing page content.

    Returns:
        Content with YAML header prepended.
    """
    from orchestrator.wiki.header_parser import get_content_without_header

    # Remove existing header (YAML or legacy)
    body = get_content_without_header(content)

    # Prepend new YAML header
    return header.to_yaml() + "\n\n" + body
