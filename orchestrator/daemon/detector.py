"""Activation detector for NORTHSTAR checkbox items.

Detects unchecked `- [ ]` items and extracts:
- type: task, decision, phase, generic
- description: The text content
- source_file: Path from markdown link (e.g., ADRs/adr-001.md)
- name: Link text (e.g., ADR-001)
"""

import re
from pathlib import Path
from typing import Optional


class ActivationDetector:
    """Detect activation patterns in NORTHSTAR content.

    Supports two formats:
    1. Simple: `- [ ] TASK: description`
    2. Linked: `- [ ] Feature name → [ADR-001](ADRs/adr-001.md)`

    The linked format is preferred as it provides source_file traceability.
    """

    # Pattern for unchecked checkbox with optional link
    # Matches: - [ ] text [LinkName](path.md)
    _CHECKBOX_PATTERN = re.compile(
        r"^\s*-\s*\[ \]\s*(?P<content>.*?)(?:\s*→?\s*\[(?P<link_name>[^\]]+)\]\((?P<link_path>[^)]+)\))?$"
    )

    # Valid source directories for linked activations
    _VALID_SOURCE_DIRS = {"ADRs/", "UserStories/", "Specs/", "wiki/", "docs/", ".claude/prompts/"}

    # Ignored directories
    _IGNORED_DIRS = {"BACKLOG/"}

    # Type prefix mappings
    _PREFIX_MAP = {
        "TASK:": "task",
        "DECISION:": "decision",
        "BUG:": "task",
        "HOTFIX:": "hotfix",  # ADR-006: Route to hotfix handler
    }

    # Section headers that mark activation zones
    _ACTIVATION_SECTIONS = {
        "## Activated Work",
        "## Activated Work (Orchestrator Queue)",
    }

    # Section header pattern (any ## header ends the activation zone)
    _SECTION_HEADER_PATTERN = re.compile(r"^##\s+")

    def detect(self, content: str) -> list[dict]:
        """Detect all unchecked activation items in content.

        Only matches items within "Activated Work" sections to prevent
        false positives from validation checklists, candidate work, etc.

        Args:
            content: NORTHSTAR.md file content.

        Returns:
            List of activation dicts with keys:
            - type: task, decision, phase, generic
            - description: Text description
            - source_file: Path to linked doc (if present)
            - name: Link text (if present)
        """
        activations = []
        in_activation_section = False

        for line in content.splitlines():
            # Check for section headers
            if self._SECTION_HEADER_PATTERN.match(line):
                # Check if entering an activation section
                in_activation_section = any(
                    line.strip().startswith(section)
                    for section in self._ACTIVATION_SECTIONS
                )
                continue

            # Only process checkboxes within activation sections
            if not in_activation_section:
                continue

            match = self._CHECKBOX_PATTERN.match(line)
            if match:
                activation = self._parse_match(match)
                if activation:
                    activations.append(activation)
        return activations

    def _parse_match(self, match: re.Match) -> Optional[dict]:
        """Parse a regex match into an activation dict."""
        content = match.group("content").strip()
        link_name = match.group("link_name")
        link_path = match.group("link_path")

        # Normalize path (strip leading ./)
        if link_path:
            normalized_path = link_path.lstrip("./")
        else:
            normalized_path = None

        # Skip if link points to ignored directory
        if normalized_path and any(normalized_path.startswith(d) for d in self._IGNORED_DIRS):
            return None

        # Determine type from content and link context
        act_type = self._determine_type(content, normalized_path)

        # Build description (strip type prefix if present)
        description = content
        for prefix in self._PREFIX_MAP:
            if content.startswith(prefix):
                description = content[len(prefix):].strip()
                break

        # Handle PHASE-NNN: prefix (e.g., "PHASE-016: Generative UI" -> "Generative UI")
        if description == content and content.startswith("PHASE-"):
            colon_pos = content.find(": ")
            if colon_pos > 0:
                description = content[colon_pos + 2:].strip()

        result = {
            "type": act_type,
            "description": description,
        }

        # Add source_file and name if link present and valid
        if normalized_path:
            # Only add source_file for valid directories (using normalized path)
            if any(normalized_path.startswith(d) for d in self._VALID_SOURCE_DIRS):
                result["source_file"] = link_path  # Keep original for traceability
                result["name"] = link_name or ""

        return result

    def _determine_type(self, content: str, link_path: Optional[str] = None) -> str:
        """Determine activation type from content and link context.

        Args:
            content: The checkbox content text.
            link_path: Normalized path to linked document (if present).

        Returns:
            Activation type: task, decision, phase, hotfix, or generic.
        """
        # Check for explicit prefixes
        for prefix, act_type in self._PREFIX_MAP.items():
            if content.startswith(prefix):
                return act_type

        # Check for PHASE pattern (only at start to avoid false positives)
        if content.startswith("PHASE-"):
            return "phase"

        # Linked activations with valid source files are implicitly tasks
        # Pattern: "Feature name → [ADR-001](ADRs/...)"
        if link_path and any(link_path.startswith(d) for d in self._VALID_SOURCE_DIRS):
            return "task"

        return "generic"


_PHASE_PATTERN = re.compile(r'\bPHASE-(\d{3})\b')


def extract_phase_dependencies(source_file: str) -> list[str]:
    """Extract PHASE-NNN dependencies mentioned anywhere in the ADR file."""
    try:
        content = Path(source_file).read_text()
    except FileNotFoundError:
        return []

    matches = _PHASE_PATTERN.findall(content)
    return sorted(set(f'PHASE-{m}' for m in matches))
