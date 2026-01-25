"""Check for broken links in wiki documentation.

Validates internal markdown links to ensure documentation integrity.
Part of ADR-016 Wiki Governance implementation.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# Markdown link patterns
# [text](url) - standard links
MARKDOWN_LINK_PATTERN = re.compile(r'\[([^\]]*)\]\(([^)]+)\)')

# [[wiki-style]] links (if used)
WIKI_LINK_PATTERN = re.compile(r'\[\[([^\]]+)\]\]')

# Reference-style links [text][ref] and [ref]: url
REF_LINK_PATTERN = re.compile(r'\[([^\]]*)\]\[([^\]]*)\]')
REF_DEF_PATTERN = re.compile(r'^\[([^\]]+)\]:\s*(.+)$', re.MULTILINE)


@dataclass
class BrokenLink:
    """Represents a broken link found in wiki."""

    source_file: str
    line_number: int
    link_text: str
    link_target: str
    reason: str

    def __str__(self) -> str:
        return f"{self.source_file}:{self.line_number}: [{self.link_text}]({self.link_target}) - {self.reason}"


@dataclass
class LinkCheckResult:
    """Result of link checking operation."""

    total_links: int = 0
    valid_links: int = 0
    broken_links: list[BrokenLink] = field(default_factory=list)
    skipped_links: int = 0  # External URLs, mailto, etc.

    @property
    def has_broken_links(self) -> bool:
        return len(self.broken_links) > 0

    @property
    def broken_count(self) -> int:
        return len(self.broken_links)

    def to_markdown(self) -> str:
        """Generate markdown report."""
        lines = [
            "# Link Check Report",
            "",
            f"**Total links:** {self.total_links}",
            f"**Valid:** {self.valid_links}",
            f"**Broken:** {self.broken_count}",
            f"**Skipped (external):** {self.skipped_links}",
            "",
        ]

        if self.broken_links:
            lines.append("## Broken Links")
            lines.append("")
            for link in self.broken_links:
                lines.append(f"- `{link.source_file}:{link.line_number}`: [{link.link_text}]({link.link_target})")
                lines.append(f"  - Reason: {link.reason}")
            lines.append("")

        return "\n".join(lines)


def is_external_link(url: str) -> bool:
    """Check if URL is external (http, https, mailto, etc.)."""
    url_lower = url.lower()
    return (
        url_lower.startswith('http://') or
        url_lower.startswith('https://') or
        url_lower.startswith('mailto:') or
        url_lower.startswith('tel:') or
        url_lower.startswith('#')  # Anchor links
    )


def is_anchor_link(url: str) -> bool:
    """Check if URL is a same-page anchor link."""
    return url.startswith('#')


def resolve_link_path(
    link_target: str,
    source_file: Path,
    wiki_root: Path,
) -> Optional[Path]:
    """Resolve a link target to an absolute path.

    Args:
        link_target: The link target from markdown.
        source_file: Path to the file containing the link.
        wiki_root: Root directory of the wiki.

    Returns:
        Resolved path or None if cannot resolve.
    """
    # Remove anchor from target
    target = link_target.split('#')[0]

    if not target:
        return None

    # Handle absolute paths (from wiki root)
    if target.startswith('/'):
        return wiki_root / target.lstrip('/')

    # Handle relative paths
    return source_file.parent / target


def check_file_links(
    file_path: Path,
    wiki_root: Path,
    project_root: Optional[Path] = None,
) -> list[BrokenLink]:
    """Check all links in a single file.

    Args:
        file_path: Path to the markdown file.
        wiki_root: Root directory of the wiki.
        project_root: Root of the project (for non-wiki links).

    Returns:
        List of broken links found.
    """
    if project_root is None:
        project_root = wiki_root.parent

    broken = []

    try:
        content = file_path.read_text(encoding='utf-8')
    except Exception as e:
        return [BrokenLink(
            source_file=str(file_path),
            line_number=0,
            link_text="<file>",
            link_target=str(file_path),
            reason=f"Cannot read file: {e}",
        )]

    lines = content.split('\n')

    # Build reference definitions map
    ref_defs = {}
    for match in REF_DEF_PATTERN.finditer(content):
        ref_defs[match.group(1).lower()] = match.group(2).strip()

    for line_num, line in enumerate(lines, start=1):
        # Check standard markdown links
        for match in MARKDOWN_LINK_PATTERN.finditer(line):
            link_text = match.group(1)
            link_target = match.group(2)

            # Skip external and anchor links
            if is_external_link(link_target):
                continue

            # Resolve and check
            resolved = resolve_link_path(link_target, file_path, wiki_root)
            if resolved is None:
                continue

            # Try with and without .md extension
            exists = resolved.exists()
            if not exists and not resolved.suffix:
                exists = resolved.with_suffix('.md').exists()

            if not exists:
                # Also try from project root for non-wiki paths
                project_resolved = project_root / link_target
                if not project_resolved.exists():
                    broken.append(BrokenLink(
                        source_file=str(file_path.relative_to(wiki_root.parent) if wiki_root.parent in file_path.parents else file_path),
                        line_number=line_num,
                        link_text=link_text,
                        link_target=link_target,
                        reason="Target file not found",
                    ))

        # Check reference-style links
        for match in REF_LINK_PATTERN.finditer(line):
            link_text = match.group(1)
            ref_id = match.group(2) or link_text  # [text][] uses text as ref
            ref_id_lower = ref_id.lower()

            if ref_id_lower not in ref_defs:
                broken.append(BrokenLink(
                    source_file=str(file_path.relative_to(wiki_root.parent) if wiki_root.parent in file_path.parents else file_path),
                    line_number=line_num,
                    link_text=link_text,
                    link_target=f"[{ref_id}]",
                    reason=f"Reference definition not found: [{ref_id}]",
                ))
            else:
                # Check if reference target exists
                target = ref_defs[ref_id_lower]
                if not is_external_link(target):
                    resolved = resolve_link_path(target, file_path, wiki_root)
                    if resolved and not resolved.exists():
                        if not resolved.with_suffix('.md').exists():
                            broken.append(BrokenLink(
                                source_file=str(file_path.relative_to(wiki_root.parent) if wiki_root.parent in file_path.parents else file_path),
                                line_number=line_num,
                                link_text=link_text,
                                link_target=target,
                                reason="Reference target file not found",
                            ))

    return broken


def check_wiki_links(
    wiki_root: Path,
    project_root: Optional[Path] = None,
) -> LinkCheckResult:
    """Check all links in wiki directory.

    Args:
        wiki_root: Root directory of the wiki.
        project_root: Root of the project.

    Returns:
        LinkCheckResult with all findings.
    """
    if project_root is None:
        project_root = wiki_root.parent

    result = LinkCheckResult()

    if not wiki_root.exists():
        return result

    # Find all markdown files
    md_files = list(wiki_root.rglob('*.md'))

    for md_file in md_files:
        try:
            content = md_file.read_text(encoding='utf-8')
        except Exception:
            continue

        # Count links
        standard_links = MARKDOWN_LINK_PATTERN.findall(content)
        for link_text, link_target in standard_links:
            result.total_links += 1
            if is_external_link(link_target):
                result.skipped_links += 1

        ref_links = REF_LINK_PATTERN.findall(content)
        result.total_links += len(ref_links)

        # Check for broken links
        broken = check_file_links(md_file, wiki_root, project_root)
        result.broken_links.extend(broken)

    result.valid_links = result.total_links - result.broken_count - result.skipped_links

    return result
