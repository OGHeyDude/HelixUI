"""Tests for wiki governance module."""

import pytest
from datetime import date

from orchestrator.wiki.models import (
    WikiArchetype,
    WikiHeader,
    WikiPage,
    WikiStatus,
    CoverageEntry,
    CoverageStatus,
)
from orchestrator.wiki.header_parser import (
    parse_header,
    has_legacy_header,
    get_content_without_header,
    validate_header,
)
from orchestrator.wiki.header_generator import (
    classify_archetype,
    generate_header,
    extract_title_from_content,
    extract_title_from_path,
)


class TestWikiArchetype:
    """Test WikiArchetype enum."""

    def test_auto_update_recipe(self):
        """Recipe archetype allows auto-update."""
        assert WikiArchetype.RECIPE.auto_update is True

    def test_auto_update_reference(self):
        """Reference archetype allows auto-update."""
        assert WikiArchetype.REFERENCE.auto_update is True

    def test_no_auto_update_architecture(self):
        """Architecture archetype does not allow auto-update."""
        assert WikiArchetype.ARCHITECTURE.auto_update is False

    def test_no_auto_update_concept(self):
        """Concept archetype does not allow auto-update."""
        assert WikiArchetype.CONCEPT.auto_update is False


class TestWikiHeader:
    """Test WikiHeader dataclass."""

    def test_to_yaml_minimal(self):
        """Generate YAML for minimal header."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test Page",
            archetype=WikiArchetype.REFERENCE,
        )
        yaml_str = header.to_yaml()

        assert "---" in yaml_str
        assert "id: WIKI-001" in yaml_str
        assert 'title: "Test Page"' in yaml_str
        assert "archetype: reference" in yaml_str

    def test_to_yaml_full(self):
        """Generate YAML for full header."""
        header = WikiHeader(
            id="WIKI-002",
            title="Full Page",
            archetype=WikiArchetype.ARCHITECTURE,
            status=WikiStatus.STABLE,
            owner="test-team",
            related_files=["orchestrator/foo.py"],
            source_hash="abc1234",
            created=date(2026, 1, 17),
            updated=date(2026, 1, 17),
        )
        yaml_str = header.to_yaml()

        assert "related_files:" in yaml_str
        assert "- orchestrator/foo.py" in yaml_str
        assert "source_hash: abc1234" in yaml_str
        assert "created: 2026-01-17" in yaml_str


class TestHeaderParser:
    """Test header parsing functions."""

    def test_parse_valid_yaml_header(self):
        """Parse valid YAML frontmatter."""
        content = '''---
id: WIKI-001
title: "Test Page"
archetype: reference
status: stable
owner: test-team
---

# Test Page

Content here.
'''
        header = parse_header(content)

        assert header is not None
        assert header.id == "WIKI-001"
        assert header.title == "Test Page"
        assert header.archetype == WikiArchetype.REFERENCE
        assert header.status == WikiStatus.STABLE

    def test_parse_missing_header(self):
        """Return None for content without header."""
        content = "# Just Content\n\nNo header here."
        header = parse_header(content)
        assert header is None

    def test_parse_invalid_archetype(self):
        """Return None for invalid archetype."""
        content = '''---
id: WIKI-001
title: "Test"
archetype: invalid_type
---
'''
        header = parse_header(content)
        assert header is None

    def test_has_legacy_header_true(self):
        """Detect legacy blockquote header."""
        content = '''> **Path:** architecture/foo.md
> **Parent:** [Index](index.md)

# Title
'''
        assert has_legacy_header(content) is True

    def test_has_legacy_header_false(self):
        """No legacy header when using YAML."""
        content = '''---
id: WIKI-001
title: "Test"
archetype: reference
---

# Title
'''
        assert has_legacy_header(content) is False

    def test_get_content_without_yaml_header(self):
        """Strip YAML header from content."""
        content = '''---
id: WIKI-001
title: "Test"
archetype: reference
---

# Title

Body text.
'''
        body = get_content_without_header(content)
        assert body.startswith("# Title")
        assert "---" not in body

    def test_get_content_without_legacy_header(self):
        """Strip legacy header from content."""
        content = '''> **Path:** foo.md
> **Parent:** bar.md

# Title

Body text.
'''
        body = get_content_without_header(content)
        assert body.startswith("# Title")
        assert ">" not in body


class TestHeaderValidator:
    """Test header validation."""

    def test_validate_valid_header(self):
        """No errors for valid header."""
        header = WikiHeader(
            id="WIKI-001",
            title="Valid Page",
            archetype=WikiArchetype.REFERENCE,
            related_files=["orchestrator/foo.py"],
            source_hash="abc1234",
        )
        errors = validate_header(header)
        assert errors == []

    def test_validate_missing_id(self):
        """Error for missing ID."""
        header = WikiHeader(
            id="",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        errors = validate_header(header)
        assert any("id" in e.lower() for e in errors)

    def test_validate_invalid_id_format(self):
        """Error for invalid ID format."""
        header = WikiHeader(
            id="INVALID-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        errors = validate_header(header)
        assert any("WIKI-" in e for e in errors)

    def test_validate_reference_needs_related_files(self):
        """Reference pages need related_files."""
        header = WikiHeader(
            id="WIKI-001",
            title="Reference Page",
            archetype=WikiArchetype.REFERENCE,
            related_files=[],  # Empty!
        )
        errors = validate_header(header)
        assert any("related_files" in e for e in errors)


class TestArchetypeClassification:
    """Test archetype classification from paths."""

    def test_classify_architecture(self):
        """Classify architecture directory."""
        assert classify_archetype("architecture/tdd-runner.md") == WikiArchetype.ARCHITECTURE

    def test_classify_reference(self):
        """Classify reference directory."""
        assert classify_archetype("reference/cli-reference.md") == WikiArchetype.REFERENCE

    def test_classify_workflow_as_recipe(self):
        """Classify workflow directory as recipe."""
        assert classify_archetype("workflow/planning.md") == WikiArchetype.RECIPE

    def test_classify_tutorials_as_recipe(self):
        """Classify tutorials directory as recipe."""
        assert classify_archetype("tutorials/getting-started.md") == WikiArchetype.RECIPE

    def test_classify_concepts(self):
        """Classify concepts directory."""
        assert classify_archetype("concepts/dialogue-loop.md") == WikiArchetype.CONCEPT

    def test_classify_adr_as_architecture(self):
        """ADR files are architecture."""
        assert classify_archetype("reference/adr-007.md") == WikiArchetype.ARCHITECTURE


class TestTitleExtraction:
    """Test title extraction functions."""

    def test_extract_title_from_content(self):
        """Extract title from H1 heading."""
        content = "# My Great Title\n\nBody text here."
        title = extract_title_from_content(content)
        assert title == "My Great Title"

    def test_extract_title_no_heading(self):
        """Return None when no H1."""
        content = "Just body text\n\n## Secondary heading"
        title = extract_title_from_content(content)
        assert title is None

    def test_extract_title_from_path(self):
        """Generate title from file path."""
        assert extract_title_from_path("tdd-runner.md") == "TDD Runner"
        assert extract_title_from_path("cli-reference.md") == "CLI Reference"
        assert extract_title_from_path("api-docs.md") == "API Docs"


class TestHeaderGeneration:
    """Test header generation."""

    def test_generate_header_basic(self):
        """Generate header for a wiki path."""
        header = generate_header(
            wiki_path="reference/cli-reference.md",
            id_counter=42,
        )

        assert header.id == "WIKI-042"
        assert header.archetype == WikiArchetype.REFERENCE
        assert header.title == "CLI Reference"

    def test_generate_header_with_title(self):
        """Use provided title."""
        header = generate_header(
            wiki_path="architecture/foo.md",
            title="Custom Title",
            id_counter=1,
        )

        assert header.title == "Custom Title"

    def test_generate_header_extracts_related_files(self):
        """Extract related files from content."""
        content = """
# TDD Runner

See: orchestrator/tdd_cycle.py

```python
# From orchestrator/execution.py
```
"""
        header = generate_header(
            wiki_path="architecture/tdd.md",
            content=content,
            id_counter=1,
        )

        assert "orchestrator/tdd_cycle.py" in header.related_files
        assert "orchestrator/execution.py" in header.related_files


class TestCoverageModels:
    """Test coverage tracking models."""

    def test_coverage_entry_covered(self):
        """Create covered entry."""
        entry = CoverageEntry(
            module_path="orchestrator/foo.py",
            status=CoverageStatus.COVERED,
            doc_path="wiki/reference/foo.md",
            source_hash="abc1234",
        )

        d = entry.to_dict()
        assert d["status"] == "COVERED"
        assert d["doc_path"] == "wiki/reference/foo.md"

    def test_coverage_entry_missing(self):
        """Create missing entry."""
        entry = CoverageEntry(
            module_path="orchestrator/bar.py",
            status=CoverageStatus.MISSING,
            priority="HIGH",
            suggested_archetype=WikiArchetype.REFERENCE,
        )

        d = entry.to_dict()
        assert d["status"] == "MISSING"
        assert d["priority"] == "HIGH"
        assert d["suggested_archetype"] == "reference"
