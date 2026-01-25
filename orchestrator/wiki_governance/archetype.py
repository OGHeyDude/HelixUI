"""
Wiki Archetype Definitions

Per ADR-016, every wiki page must declare its archetype.
Each archetype has specific structural requirements and automation rules.
"""

from enum import Enum
from dataclasses import dataclass
from typing import List, Optional


class Archetype(Enum):
    """
    Wiki page archetypes per ADR-016.

    Each archetype defines different automation rules and structural requirements.
    """
    ARCHITECTURE = "architecture"  # The WHY - decisions, mental models
    RECIPE = "recipe"              # The HOW-TO - task completion
    REFERENCE = "reference"        # The WHAT - specs, APIs, CLI
    CONCEPT = "concept"            # The CONTEXT - definitions


@dataclass
class ArchetypeRules:
    """
    Rules and requirements for a specific archetype.

    Attributes:
        archetype: The archetype type
        auto_update: Whether agents can auto-update this archetype
        required_sections: List of required markdown sections
        max_code_lines: Maximum lines allowed in code blocks (None = unlimited)
        requires_diagram: Whether a Mermaid diagram is required
        requires_source_link: Whether source file links are required
    """
    archetype: Archetype
    auto_update: bool
    required_sections: List[str]
    max_code_lines: Optional[int] = None
    requires_diagram: bool = False
    requires_source_link: bool = False

    @classmethod
    def for_archetype(cls, archetype: Archetype) -> "ArchetypeRules":
        """
        Get validation rules for a specific archetype.

        Args:
            archetype: The archetype to get rules for

        Returns:
            ArchetypeRules instance with appropriate constraints
        """
        rules_map = {
            Archetype.ARCHITECTURE: cls(
                archetype=Archetype.ARCHITECTURE,
                auto_update=False,  # NO auto-update - flag only
                required_sections=["Purpose", "Decision", "How It Works", "Key Constraints", "Related"],
                max_code_lines=15,  # Code blocks must be ≤15 lines
                requires_diagram=True,  # Must have Mermaid diagram
                requires_source_link=False,
            ),
            Archetype.RECIPE: cls(
                archetype=Archetype.RECIPE,
                auto_update=True,  # YES - agents can apply changes
                required_sections=["Goal", "Prerequisites", "Steps", "Validation"],
                max_code_lines=None,
                requires_diagram=False,
                requires_source_link=False,
            ),
            Archetype.REFERENCE: cls(
                archetype=Archetype.REFERENCE,
                auto_update=True,  # YES - agents can apply changes
                required_sections=["Overview", "API / CLI / Config", "Examples", "Source"],
                max_code_lines=None,
                requires_diagram=False,
                requires_source_link=True,  # Must link to source files
            ),
            Archetype.CONCEPT: cls(
                archetype=Archetype.CONCEPT,
                auto_update=False,  # NO auto-update - flag only
                required_sections=["Definition", "Metaphor", "In Practice", "See Also"],
                max_code_lines=None,
                requires_diagram=False,
                requires_source_link=False,
            ),
        }
        return rules_map[archetype]


def validate_archetype_compliance(
    archetype: Archetype,
    content: str,
    has_diagram: bool = False,
    has_source_links: bool = False,
    code_block_lines: Optional[List[int]] = None,
) -> tuple[bool, List[str]]:
    """
    Validate that wiki page content complies with archetype rules.

    Args:
        archetype: The declared archetype
        content: The markdown content
        has_diagram: Whether content contains a Mermaid diagram
        has_source_links: Whether content has source file links
        code_block_lines: List of line counts for each code block

    Returns:
        Tuple of (is_valid, list_of_violations)
    """
    rules = ArchetypeRules.for_archetype(archetype)
    violations = []

    # Check required sections
    for section in rules.required_sections:
        if f"## {section}" not in content and f"# {section}" not in content:
            violations.append(f"Missing required section: {section}")

    # Check diagram requirement
    if rules.requires_diagram and not has_diagram:
        violations.append(f"{archetype.value} pages must include a Mermaid diagram")

    # Check source link requirement
    if rules.requires_source_link and not has_source_links:
        violations.append(f"{archetype.value} pages must link to source files")

    # Check code block line limits
    if rules.max_code_lines is not None and code_block_lines:
        for i, line_count in enumerate(code_block_lines):
            if line_count > rules.max_code_lines:
                violations.append(
                    f"Code block {i+1} has {line_count} lines (max {rules.max_code_lines} for {archetype.value})"
                )

    return len(violations) == 0, violations


def should_auto_update(archetype: Archetype) -> bool:
    """
    Check if this archetype allows automatic updates.

    Args:
        archetype: The archetype to check

    Returns:
        True if agents can auto-update, False if human review required
    """
    rules = ArchetypeRules.for_archetype(archetype)
    return rules.auto_update


def detect_archetype(path: str) -> Optional[Archetype]:
    """
    Detect archetype from file content by reading the frontmatter.

    Args:
        path: Path to the markdown file

    Returns:
        Detected Archetype or None if not found or invalid
    """
    import re

    try:
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Look for YAML frontmatter
        frontmatter_match = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
        if not frontmatter_match:
            return None

        frontmatter = frontmatter_match.group(1)

        # Extract archetype field
        archetype_match = re.search(r'^archetype:\s*(\w+)\s*$', frontmatter, re.MULTILINE)
        if not archetype_match:
            return None

        archetype_value = archetype_match.group(1)

        # Try to map to enum
        try:
            return Archetype(archetype_value)
        except ValueError:
            return None

    except (IOError, OSError):
        return None


def validate_archetype(content: str, archetype: Archetype) -> List[str]:
    """
    Validate content against archetype rules and return list of violations.

    Args:
        content: The markdown content to validate
        archetype: The archetype to validate against

    Returns:
        List of violation messages (empty list if valid)
    """
    import re

    rules = ArchetypeRules.for_archetype(archetype)
    violations = []

    # Check required sections
    for section in rules.required_sections:
        # Look for section headers (## Section or # Section)
        section_pattern = rf'^##?\s+{re.escape(section)}\s*$'
        if not re.search(section_pattern, content, re.MULTILINE):
            violations.append(f"Missing required section: {section}")

    # Check for Mermaid diagram if required
    has_diagram = bool(re.search(r'```mermaid', content, re.IGNORECASE))
    if rules.requires_diagram and not has_diagram:
        violations.append(f"{archetype.value} pages must include a Mermaid diagram")

    # Check for source links if required
    # Look for links that reference source files (common patterns)
    has_source_links = bool(re.search(r'\[.*?\]\((?:\.\.\/)*(?:orchestrator|src|lib)\/.*?\.py\)', content))
    if rules.requires_source_link and not has_source_links:
        violations.append(f"{archetype.value} pages must link to source files")

    # Check code block line limits
    if rules.max_code_lines is not None:
        code_blocks = re.findall(r'```[\w]*\n(.*?)```', content, re.DOTALL)
        for i, block in enumerate(code_blocks, 1):
            # Skip mermaid diagrams from line count
            if block.strip().startswith('mermaid'):
                continue
            line_count = len(block.split('\n'))
            if line_count > rules.max_code_lines:
                violations.append(
                    f"Code block {i} has {line_count} lines (max {rules.max_code_lines} for {archetype.value})"
                )

    return violations


def get_required_sections(archetype: Archetype) -> List[str]:
    """
    Get the list of required sections for a specific archetype.

    Args:
        archetype: The archetype to get required sections for

    Returns:
        List of required section names
    """
    rules = ArchetypeRules.for_archetype(archetype)
    return rules.required_sections
