"""
Code block extractor for wiki doc-tests.

Parses markdown files and extracts fenced code blocks with their metadata,
handling special markers for skip, expected output, and display-only blocks.
"""

import re
from pathlib import Path
from typing import Optional

from orchestrator.wiki.doctest.models import CodeLanguage, DocTestBlock
from orchestrator.wiki.header_parser import parse_header


# Pattern for fenced code blocks: ```language\ncode\n```
CODE_BLOCK_PATTERN = re.compile(
    r"```(\w*)\n(.*?)```",
    re.DOTALL
)

# Special markers
SKIP_MARKER = re.compile(r"<!--\s*doctest:\s*skip\s*(?::\s*(.+?))?\s*-->", re.IGNORECASE)
NO_EXEC_MARKER = re.compile(r"<!--\s*doctest:\s*no-exec\s*-->", re.IGNORECASE)
EXPECTED_OUTPUT_MARKER = re.compile(
    r"<!--\s*doctest:\s*expected-output\s*-->\s*```\w*\n(.*?)```",
    re.DOTALL | re.IGNORECASE
)


def is_executable_language(lang: str) -> bool:
    """Check if a language can be executed (vs display-only)."""
    code_lang = CodeLanguage.from_string(lang)
    return code_lang.is_executable


def extract_code_blocks(content: str, source_file: str) -> list[DocTestBlock]:
    """
    Extract all code blocks from markdown content.

    Args:
        content: Markdown file content
        source_file: Path to source file (for identification)

    Returns:
        List of DocTestBlock instances
    """
    blocks: list[DocTestBlock] = []

    # Find all code blocks
    block_index = 0
    for match in CODE_BLOCK_PATTERN.finditer(content):
        lang_str = match.group(1) or ""
        code = match.group(2).strip()

        if not code:  # Skip empty blocks
            continue

        # Calculate line number
        start_pos = match.start()
        line_number = content[:start_pos].count("\n") + 1

        # Check for skip marker in preceding 3 lines
        skip_reason = None
        is_executable = True

        # Get content before this block (last ~200 chars)
        preceding = content[max(0, start_pos - 200):start_pos]

        skip_match = SKIP_MARKER.search(preceding)
        if skip_match:
            skip_reason = skip_match.group(1) or "Marked with skip directive"

        no_exec_match = NO_EXEC_MARKER.search(preceding)
        if no_exec_match:
            is_executable = False

        # Check for expected output after this block
        expected_output = None
        end_pos = match.end()
        following = content[end_pos:end_pos + 500]

        output_match = EXPECTED_OUTPUT_MARKER.search(following)
        if output_match:
            expected_output = output_match.group(1).strip()

        # Parse language
        language = CodeLanguage.from_string(lang_str) if lang_str else CodeLanguage.OTHER

        # Non-executable languages are display-only
        if not language.is_executable:
            is_executable = False

        block = DocTestBlock(
            source_file=source_file,
            language=language,
            code=code,
            line_number=line_number,
            block_index=block_index,
            is_executable=is_executable,
            skip_reason=skip_reason,
            expected_output=expected_output,
        )
        blocks.append(block)
        block_index += 1

    return blocks


def extract_from_file(wiki_path: Path) -> list[DocTestBlock]:
    """
    Extract code blocks from a wiki file.

    Args:
        wiki_path: Path to the wiki markdown file

    Returns:
        List of DocTestBlock instances
    """
    if not wiki_path.exists():
        return []

    if not wiki_path.suffix == ".md":
        return []

    content = wiki_path.read_text(encoding="utf-8")

    # Use relative path from wiki root if possible
    source_file = str(wiki_path)
    if "wiki/" in source_file:
        source_file = source_file.split("wiki/", 1)[1]

    return extract_code_blocks(content, source_file)


def extract_from_directory(
    wiki_root: Path,
    archetype_filter: Optional[str] = None,
    language_filter: Optional[str] = None,
    executable_only: bool = True,
) -> dict[str, list[DocTestBlock]]:
    """
    Extract code blocks from all wiki pages in a directory.

    Args:
        wiki_root: Root directory of wiki
        archetype_filter: Only include pages of this archetype (e.g., "recipe", "reference")
        language_filter: Only include blocks of this language
        executable_only: If True, only return executable blocks

    Returns:
        Dictionary mapping file paths to their code blocks
    """
    result: dict[str, list[DocTestBlock]] = {}

    wiki_path = Path(wiki_root)
    if not wiki_path.exists():
        return result

    # Find all markdown files
    for md_file in wiki_path.rglob("*.md"):
        # Skip non-documentation files
        if any(skip in str(md_file) for skip in [".git", "node_modules", "__pycache__"]):
            continue

        # Check archetype filter
        if archetype_filter:
            content = md_file.read_text(encoding="utf-8")
            header = parse_header(content)
            if header is None:
                continue
            if header.archetype.value != archetype_filter:
                continue

        # Extract blocks
        blocks = extract_from_file(md_file)

        # Apply language filter
        if language_filter:
            target_lang = CodeLanguage.from_string(language_filter)
            blocks = [b for b in blocks if b.language == target_lang]

        # Apply executable filter
        if executable_only:
            blocks = [b for b in blocks if b.is_executable and not b.should_skip]

        if blocks:
            rel_path = str(md_file.relative_to(wiki_path))
            result[rel_path] = blocks

    return result


def get_executable_blocks(wiki_root: Path) -> list[DocTestBlock]:
    """
    Get all executable code blocks from wiki.

    Convenience function that flattens the directory extraction.

    Args:
        wiki_root: Root directory of wiki

    Returns:
        Flat list of all executable DocTestBlock instances
    """
    blocks_by_file = extract_from_directory(wiki_root, executable_only=True)
    all_blocks = []
    for blocks in blocks_by_file.values():
        all_blocks.extend(blocks)
    return all_blocks


def count_blocks_by_language(blocks: list[DocTestBlock]) -> dict[str, int]:
    """Count blocks grouped by language."""
    counts: dict[str, int] = {}
    for block in blocks:
        lang = block.language.value
        counts[lang] = counts.get(lang, 0) + 1
    return counts
