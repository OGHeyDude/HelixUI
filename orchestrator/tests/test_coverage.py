"""
Tests for wiki_governance.coverage module.

Tests coverage tracking functionality per ADR-016.
"""

import tempfile
from pathlib import Path

import pytest
import yaml

from orchestrator.wiki_governance.coverage import (
    CoverageGenerator,
    CoverageMatrix,
    CoverageStatus,
    DeletedModule,
    ModuleCoverage,
)


@pytest.fixture
def temp_project():
    """Create a temporary project structure for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)

        # Create orchestrator directory with test modules
        (project_root / "orchestrator").mkdir()
        (project_root / "orchestrator" / "cli.py").write_text("# CLI module")
        (project_root / "orchestrator" / "execution.py").write_text("# Execution module")
        (project_root / "orchestrator" / "__init__.py").write_text("")  # Should be excluded

        # Create wiki directory with test pages
        (project_root / "wiki").mkdir()
        (project_root / "wiki" / "reference").mkdir()

        # Create a wiki page with valid frontmatter
        wiki_content = """---
id: WIKI-001
title: "CLI Reference"
archetype: reference
status: stable
owner: orchestrator-team
related_files:
  - orchestrator/cli.py
source_hash: abc123d
created: 2026-01-24
updated: 2026-01-24
---

# CLI Reference

Documentation for the CLI module.
"""
        (project_root / "wiki" / "reference" / "cli.md").write_text(wiki_content)

        yield project_root


def test_scan_codebase(temp_project):
    """Test scanning for Python modules."""
    generator = CoverageGenerator(temp_project)
    modules = generator.scan_codebase("orchestrator")

    # Should find cli.py and execution.py, but not __init__.py
    assert "orchestrator/cli.py" in modules
    assert "orchestrator/execution.py" in modules
    assert "orchestrator/__init__.py" not in modules

    # Should return sorted list
    assert modules == sorted(modules)


def test_scan_wiki(temp_project):
    """Test scanning wiki pages and extracting metadata."""
    generator = CoverageGenerator(temp_project)
    wiki_pages = generator.scan_wiki("wiki")

    assert len(wiki_pages) == 1
    assert "wiki/reference/cli.md" in wiki_pages

    metadata = wiki_pages["wiki/reference/cli.md"]
    assert metadata["id"] == "WIKI-001"
    assert metadata["archetype"] == "reference"
    assert "orchestrator/cli.py" in metadata["related_files"]
    assert metadata["source_hash"] == "abc123d"


def test_compute_source_hash(temp_project):
    """Test hash computation for source files."""
    generator = CoverageGenerator(temp_project)

    # Test single file hash
    hash1 = generator.compute_source_hash(["orchestrator/cli.py"])
    assert isinstance(hash1, str)
    assert len(hash1) == 7  # First 7 chars of SHA256

    # Test multi-file hash
    hash2 = generator.compute_source_hash(["orchestrator/cli.py", "orchestrator/execution.py"])
    assert isinstance(hash2, str)
    assert len(hash2) == 7

    # Different files should produce different hashes
    hash3 = generator.compute_source_hash(["orchestrator/execution.py"])
    assert hash1 != hash3


def test_generate_coverage_matrix(temp_project):
    """Test generating coverage matrix."""
    generator = CoverageGenerator(temp_project)
    matrix = generator.generate_coverage_matrix(wiki_dir="wiki")

    assert isinstance(matrix, CoverageMatrix)
    assert matrix.total_modules == 2  # cli.py and execution.py
    assert len(matrix.critical_modules) == 2

    # Check cli.py coverage
    cli_coverage = matrix.critical_modules["orchestrator/cli.py"]
    assert cli_coverage.doc_path == "wiki/reference/cli.md"
    assert cli_coverage.doc_archetype == "reference"

    # Check execution.py is missing
    exec_coverage = matrix.critical_modules["orchestrator/execution.py"]
    assert exec_coverage.status == CoverageStatus.MISSING


def test_coverage_status_outdated(temp_project):
    """Test detection of OUTDATED status when hash doesn't match."""
    generator = CoverageGenerator(temp_project)

    # Modify cli.py to change its hash
    (temp_project / "orchestrator" / "cli.py").write_text("# Modified CLI module")

    matrix = generator.generate_coverage_matrix(wiki_dir="wiki")

    # cli.py should now be OUTDATED because wiki has abc123d but file changed
    cli_coverage = matrix.critical_modules["orchestrator/cli.py"]
    assert cli_coverage.status == CoverageStatus.OUTDATED
    assert cli_coverage.stale_since is not None


def test_priority_determination(temp_project):
    """Test priority assignment based on module path."""
    generator = CoverageGenerator(temp_project)

    # cli.py should be HIGH priority
    priority = generator._determine_priority("orchestrator/cli.py")
    assert priority == "HIGH"

    # Random module should be MEDIUM
    priority = generator._determine_priority("orchestrator/utils/helper.py")
    assert priority == "MEDIUM"


def test_archetype_suggestion(temp_project):
    """Test archetype suggestion for undocumented modules."""
    generator = CoverageGenerator(temp_project)

    # CLI should suggest reference
    archetype = generator._suggest_archetype("orchestrator/cli.py")
    assert archetype == "reference"

    # Execution should suggest architecture
    archetype = generator._suggest_archetype("orchestrator/execution.py")
    assert archetype == "architecture"


def test_save_and_load_matrix(temp_project):
    """Test saving and loading coverage matrix."""
    generator = CoverageGenerator(temp_project)
    matrix = generator.generate_coverage_matrix(wiki_dir="wiki")

    # Save matrix
    output_path = temp_project / "coverage.yaml"
    generator.save_matrix(str(output_path))

    assert output_path.exists()

    # Load and verify
    with open(output_path, "r") as f:
        data = yaml.safe_load(f)

    assert data["meta"]["total_modules"] == 2
    assert "orchestrator/cli.py" in data["critical_modules"]


def test_deleted_modules_tracking(temp_project):
    """Test tracking of deleted modules."""
    generator = CoverageGenerator(temp_project)

    # Generate initial matrix
    matrix1 = generator.generate_coverage_matrix(wiki_dir="wiki")
    coverage_path = temp_project / "coverage.yaml"
    generator.save_matrix(str(coverage_path))

    # Delete execution.py
    (temp_project / "orchestrator" / "execution.py").unlink()

    # Generate new matrix - should detect deletion
    generator2 = CoverageGenerator(temp_project)
    matrix2 = generator2.generate_coverage_matrix(
        wiki_dir="wiki",
        coverage_path=str(coverage_path)
    )

    assert "orchestrator/execution.py" in matrix2.deleted_modules
    deleted = matrix2.deleted_modules["orchestrator/execution.py"]
    assert deleted.action == "PENDING_ARCHIVE"


def test_extract_frontmatter():
    """Test YAML frontmatter extraction."""
    generator = CoverageGenerator(Path.cwd())

    # Valid frontmatter
    content = """---
key: value
number: 42
---

Content here
"""
    metadata = generator._extract_frontmatter(content)
    assert metadata["key"] == "value"
    assert metadata["number"] == 42

    # No frontmatter
    content = "Just content"
    metadata = generator._extract_frontmatter(content)
    assert metadata is None

    # Invalid YAML
    content = """---
invalid: yaml: syntax:
---
Content
"""
    metadata = generator._extract_frontmatter(content)
    assert metadata is None


def test_check_freshness():
    """Test freshness checking between wiki hash and source files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)
        (project_root / "file.py").write_text("content")

        generator = CoverageGenerator(project_root)
        current_hash = generator.compute_source_hash(["file.py"])

        # Same hash = FRESH
        result = generator.check_freshness(current_hash, ["file.py"])
        assert result == "FRESH"

        # Different hash = OUTDATED
        result = generator.check_freshness("oldHash", ["file.py"])
        assert result == "OUTDATED"


def test_module_coverage_to_dict():
    """Test ModuleCoverage serialization."""
    coverage = ModuleCoverage(
        module_path="orchestrator/cli.py",
        status=CoverageStatus.COVERED,
        doc_path="wiki/reference/cli.md",
        doc_archetype="reference",
        source_hash="abc123d",
        priority="HIGH",
    )

    data = coverage.to_dict()

    assert data["status"] == "COVERED"
    assert data["doc_path"] == "wiki/reference/cli.md"
    assert data["doc_archetype"] == "reference"
    assert data["source_hash"] == "abc123d"
    assert data["priority"] == "HIGH"


def test_coverage_matrix_to_dict():
    """Test CoverageMatrix serialization."""
    coverage = ModuleCoverage(
        module_path="orchestrator/cli.py",
        status=CoverageStatus.MISSING,
        priority="HIGH",
    )

    deleted = DeletedModule(
        module_path="orchestrator/old.py",
        deleted_date="2026-01-24",
        former_doc="wiki/old.md",
        action="PENDING_ARCHIVE",
    )

    matrix = CoverageMatrix(
        last_scan="2026-01-24",
        total_modules=1,
        covered=0,
        missing=1,
        critical_modules={"orchestrator/cli.py": coverage},
        deleted_modules={"orchestrator/old.py": deleted},
    )

    data = matrix.to_dict()

    assert data["meta"]["last_scan"] == "2026-01-24"
    assert data["meta"]["total_modules"] == 1
    assert "orchestrator/cli.py" in data["critical_modules"]
    assert "orchestrator/old.py" in data["deleted_modules"]


# Integration test using real project structure
def test_real_project_integration():
    """Integration test on real orchestrator/ and wiki/ directories."""
    project_root = Path.cwd()

    # Skip if not in H-Claude project
    if not (project_root / "orchestrator").exists():
        pytest.skip("Not in H-Claude project root")

    generator = CoverageGenerator(project_root)

    # Test scanning
    modules = generator.scan_codebase("orchestrator")
    assert len(modules) > 0
    assert any("cli.py" in m for m in modules)

    wiki_pages = generator.scan_wiki("wiki")
    assert len(wiki_pages) > 0

    # Test matrix generation
    matrix = generator.generate_coverage_matrix(wiki_dir="wiki")
    assert matrix.total_modules > 0
    assert matrix.total_modules == len(modules)

    # Verify stats add up
    status_counts = {}
    for cov in matrix.critical_modules.values():
        status_counts[cov.status] = status_counts.get(cov.status, 0) + 1

    total = sum(status_counts.values())
    assert total == matrix.total_modules
