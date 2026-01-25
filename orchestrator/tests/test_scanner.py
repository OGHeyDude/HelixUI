"""Tests for NORTHSTAR scanning functionality.

Tests the scanner module that detects checkbox items with links to ADRs,
UserStories, and Specs directories. Critical for activation detection.
"""

import pytest
from pathlib import Path
from orchestrator.hd.scanner import (
    scan_northstar,
    get_active_links,
    get_all_links,
    prune_orphans,
    CHECKBOX_LINK_PATTERN,
)


@pytest.fixture
def test_northstar(tmp_path):
    """Create a test NORTHSTAR.md file with various patterns."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR Test

## Activated Work
- [ ] Feature A → [ADR-001](ADRs/adr-001-feature-a.md)
- [ ] PHASE-001: Initial Setup → [ADR-002](ADRs/adr-002-setup.md)
- [ ] Bug Fix → [US-001](UserStories/US-001-bugfix.md)
- [ ] BUG: Critical issue → [ADR-003](ADRs/adr-003-critical.md)
- [ ] HOTFIX: Emergency patch
- [x] Completed Feature → [ADR-004](ADRs/adr-004-done.md)
- [ ] Design Spec → [SPEC-001](Specs/spec-001-design.md)

## Candidate Work
- [ ] Future Feature → [BACKLOG-001](BACKLOG/future.md)
- [ ] Maybe Later → [ADR-005](ADRs/adr-005-maybe.md)

## Notes
- [ ] Regular checklist item without link
""")
    return northstar


@pytest.fixture
def minimal_northstar(tmp_path):
    """Create minimal NORTHSTAR with only unchecked items."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Task One → [ADR-001](ADRs/adr-001.md)
- [ ] Task Two → [US-001](UserStories/us-001.md)
""")
    return northstar


@pytest.fixture
def empty_northstar(tmp_path):
    """Create empty NORTHSTAR file."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("# NORTHSTAR\n\nNo activations here.\n")
    return northstar


def test_scan_finds_unchecked_activations(test_northstar):
    """Test that scan_northstar finds all items (both checked and unchecked) with valid links."""
    results = scan_northstar(str(test_northstar))

    # Extract names for easier checking
    names = [r["name"] for r in results]

    # Should find unchecked items in Activated Work section
    assert "ADR-001" in names
    assert "ADR-002" in names
    assert "US-001" in names
    assert "ADR-003" in names
    assert "SPEC-001" in names

    # Should also find items in Candidate Work (scanner doesn't filter by section)
    assert "ADR-005" in names

    # Scanner returns ALL items (checked and unchecked), filtering happens in get_active_links
    assert "ADR-004" in names

    # Should NOT find BACKLOG items
    assert "BACKLOG-001" not in names


def test_scan_ignores_checked_items(tmp_path):
    """Test that checked [x] items are marked as checked=True."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Active Task → [ADR-001](ADRs/adr-001.md)
- [x] Done Task → [ADR-002](ADRs/adr-002.md)
- [X] Also Done → [ADR-003](ADRs/adr-003.md)
""")

    results = scan_northstar(str(northstar))

    # Check that we got all items
    assert len(results) == 3

    # Check checked status
    adr_001 = next(r for r in results if r["name"] == "ADR-001")
    adr_002 = next(r for r in results if r["name"] == "ADR-002")
    adr_003 = next(r for r in results if r["name"] == "ADR-003")

    assert adr_001["checked"] is False
    assert adr_002["checked"] is True
    assert adr_003["checked"] is True  # Capital X should work


def test_scan_extracts_phase_pattern(tmp_path):
    """Test that PHASE-XXX patterns are detected."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] PHASE-001: Foundation → [ADR-001](ADRs/adr-001-phase.md)
- [ ] PHASE-012: Advanced Features → [ADR-012](ADRs/adr-012-advanced.md)
""")

    results = scan_northstar(str(northstar))

    assert len(results) == 2
    assert results[0]["name"] == "ADR-001"
    assert results[0]["source_file"] == "ADRs/adr-001-phase.md"
    assert results[1]["name"] == "ADR-012"


def test_scan_extracts_bug_pattern(tmp_path):
    """Test that BUG: patterns are detected."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] BUG: Login fails on mobile → [ADR-007](ADRs/adr-007-bugfix.md)
- [ ] Regular feature → [ADR-008](ADRs/adr-008-feature.md)
""")

    results = scan_northstar(str(northstar))

    assert len(results) == 2
    # Scanner doesn't parse the prefix, just extracts the link
    assert results[0]["name"] == "ADR-007"
    assert results[0]["source_file"] == "ADRs/adr-007-bugfix.md"


def test_scan_extracts_hotfix_pattern(tmp_path):
    """Test that HOTFIX: patterns are detected (even without links)."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] HOTFIX: Critical security issue → [ADR-009](ADRs/adr-009-security.md)
- [ ] HOTFIX: Inline fix without link
""")

    results = scan_northstar(str(northstar))

    # Only the one with a valid link should be found
    assert len(results) == 1
    assert results[0]["name"] == "ADR-009"


def test_scan_handles_different_link_formats(tmp_path):
    """Test various markdown link formats."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] With arrow → [ADR-001](ADRs/adr-001.md)
- [ ] Without arrow [ADR-002](ADRs/adr-002.md)
- [ ] Spaces around arrow  →  [ADR-003](ADRs/adr-003.md)
- [ ] Multiple words before link Feature description → [ADR-004](ADRs/adr-004.md)
""")

    results = scan_northstar(str(northstar))

    # All formats should be detected
    assert len(results) == 4
    names = [r["name"] for r in results]
    assert "ADR-001" in names
    assert "ADR-002" in names
    assert "ADR-003" in names
    assert "ADR-004" in names


def test_scan_ignores_backlog_links(tmp_path):
    """Test that links to BACKLOG/ directory are ignored."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Valid task → [ADR-001](ADRs/adr-001.md)
- [ ] Backlog item → [IDEA-001](BACKLOG/idea-001.md)
- [ ] Another backlog → [FUTURE](BACKLOG/future.md)
""")

    results = scan_northstar(str(northstar))

    # Only the ADR link should be found
    assert len(results) == 1
    assert results[0]["name"] == "ADR-001"


def test_scan_validates_source_directories(tmp_path):
    """Test that only valid source directories (ADRs/, UserStories/, Specs/) are included."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Valid ADR → [ADR-001](ADRs/adr-001.md)
- [ ] Valid US → [US-001](UserStories/us-001.md)
- [ ] Valid Spec → [SPEC-001](Specs/spec-001.md)
- [ ] Invalid dir → [DOC-001](docs/doc-001.md)
- [ ] Random link → [README](README.md)
""")

    results = scan_northstar(str(northstar))

    # Only ADRs/, UserStories/, and Specs/ should be included
    assert len(results) == 3
    names = [r["name"] for r in results]
    assert "ADR-001" in names
    assert "US-001" in names
    assert "SPEC-001" in names
    assert "DOC-001" not in names
    assert "README" not in names


def test_get_active_links(test_northstar):
    """Test get_active_links returns only unchecked items."""
    active = get_active_links(str(test_northstar))

    # Should include unchecked items
    assert "ADRs/adr-001-feature-a.md" in active
    assert "ADRs/adr-002-setup.md" in active
    assert "UserStories/US-001-bugfix.md" in active
    assert "Specs/spec-001-design.md" in active

    # Should NOT include checked items
    assert "ADRs/adr-004-done.md" not in active

    # Should NOT include BACKLOG
    assert "BACKLOG/future.md" not in active


def test_get_all_links(test_northstar):
    """Test get_all_links returns both checked and unchecked items."""
    all_links = get_all_links(str(test_northstar))

    # Should include both checked and unchecked
    assert "ADRs/adr-001-feature-a.md" in all_links
    assert "ADRs/adr-004-done.md" in all_links  # Checked item

    # Should still NOT include BACKLOG
    assert "BACKLOG/future.md" not in all_links


def test_scan_file_not_found():
    """Test that scan_northstar raises FileNotFoundError for missing file."""
    with pytest.raises(FileNotFoundError, match="NORTHSTAR file not found"):
        scan_northstar("/nonexistent/path/NORTHSTAR.md")


def test_scan_empty_northstar(empty_northstar):
    """Test scanning an empty NORTHSTAR file."""
    results = scan_northstar(str(empty_northstar))
    assert results == []


def test_prune_orphans_no_source_file(minimal_northstar):
    """Test that tasks without source_file are marked as orphans."""
    queue_tasks = [
        {"id": "task-1", "source_file": "ADRs/adr-001.md", "dependencies": []},
        {"id": "task-2", "dependencies": []},  # No source_file
    ]

    orphans = prune_orphans(queue_tasks, str(minimal_northstar))

    # task-2 should be marked as orphan
    assert len(orphans) == 1
    assert orphans[0]["task_id"] == "task-2"
    assert "No source_file field" in orphans[0]["reason"]


def test_prune_orphans_checked_source_file(tmp_path):
    """Test that tasks with checked source files are marked as orphans."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Active → [ADR-001](ADRs/adr-001.md)
- [x] Done → [ADR-002](ADRs/adr-002.md)
""")

    queue_tasks = [
        {"id": "task-1", "source_file": "ADRs/adr-001.md", "dependencies": []},
        {"id": "task-2", "source_file": "ADRs/adr-002.md", "dependencies": []},
    ]

    orphans = prune_orphans(queue_tasks, str(northstar))

    # task-2 should be orphan (source file is checked)
    assert len(orphans) == 1
    assert orphans[0]["task_id"] == "task-2"
    assert "not in active links" in orphans[0]["reason"]


def test_prune_orphans_cascade(minimal_northstar):
    """Test that orphan status cascades through dependencies."""
    queue_tasks = [
        {"id": "task-1", "dependencies": []},  # Orphan (no source_file)
        {"id": "task-2", "source_file": "ADRs/adr-001.md", "dependencies": ["task-1"]},
        {"id": "task-3", "source_file": "UserStories/us-001.md", "dependencies": ["task-2"]},
    ]

    orphans = prune_orphans(queue_tasks, str(minimal_northstar))

    # All three should be orphans (cascade)
    assert len(orphans) == 3
    orphan_ids = {o["task_id"] for o in orphans}
    assert orphan_ids == {"task-1", "task-2", "task-3"}

    # Check cascade reasons
    task_2_orphan = next(o for o in orphans if o["task_id"] == "task-2")
    task_3_orphan = next(o for o in orphans if o["task_id"] == "task-3")
    assert "Depends on orphan" in task_2_orphan["reason"]
    assert "Depends on orphan" in task_3_orphan["reason"]


def test_prune_orphans_not_in_northstar_is_valid(minimal_northstar):
    """Test that tasks with source_file NOT in NORTHSTAR are NOT orphans.

    These may be valid implementation sub-tasks not tracked in NORTHSTAR.
    """
    queue_tasks = [
        {"id": "task-1", "source_file": "ADRs/adr-001.md", "dependencies": []},
        {"id": "task-2", "source_file": "ADRs/adr-999.md", "dependencies": []},  # Not in NORTHSTAR
    ]

    orphans = prune_orphans(queue_tasks, str(minimal_northstar))

    # task-2 should NOT be an orphan (not tracked in NORTHSTAR at all)
    assert len(orphans) == 0


def test_prune_orphans_empty_queue(minimal_northstar):
    """Test prune_orphans with empty task list."""
    orphans = prune_orphans([], str(minimal_northstar))
    assert orphans == []


def test_prune_orphans_no_orphans(minimal_northstar):
    """Test prune_orphans when all tasks are valid."""
    queue_tasks = [
        {"id": "task-1", "source_file": "ADRs/adr-001.md", "dependencies": []},
        {"id": "task-2", "source_file": "UserStories/us-001.md", "dependencies": []},
    ]

    orphans = prune_orphans(queue_tasks, str(minimal_northstar))
    assert orphans == []


def test_regex_pattern_matches():
    """Test the CHECKBOX_LINK_PATTERN regex directly."""
    import re

    # Should match
    test_cases = [
        "- [ ] Text → [Link](path.md)",
        "- [x] Done → [Link](path.md)",
        "  - [ ] Indented → [Link](path.md)",
        "- [ ] No arrow [Link](path.md)",
    ]

    for case in test_cases:
        match = CHECKBOX_LINK_PATTERN.search(case)
        assert match is not None, f"Should match: {case}"

    # Should NOT match
    non_matches = [
        "Just text [Link](path.md)",
        "- Regular item without checkbox",
        "[ ] No dash",
    ]

    for case in non_matches:
        match = CHECKBOX_LINK_PATTERN.search(case)
        assert match is None, f"Should NOT match: {case}"


def test_scan_handles_complex_dependency_graph(tmp_path):
    """Test orphan detection with complex dependency relationships."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Active task → [ADR-001](ADRs/adr-001.md)
- [x] Done task → [ADR-002](ADRs/adr-002.md)
""")

    # Complex graph:
    #   task-1 (valid) ← task-3 ← task-5
    #   task-2 (orphan) ← task-4 ← task-5
    queue_tasks = [
        {"id": "task-1", "source_file": "ADRs/adr-001.md", "dependencies": []},
        {"id": "task-2", "source_file": "ADRs/adr-002.md", "dependencies": []},  # Checked
        {"id": "task-3", "source_file": "ADRs/adr-001.md", "dependencies": ["task-1"]},
        {"id": "task-4", "source_file": "ADRs/adr-001.md", "dependencies": ["task-2"]},
        {"id": "task-5", "source_file": "ADRs/adr-001.md", "dependencies": ["task-3", "task-4"]},
    ]

    orphans = prune_orphans(queue_tasks, str(northstar))

    # task-2, task-4, and task-5 should be orphans
    orphan_ids = {o["task_id"] for o in orphans}
    assert orphan_ids == {"task-2", "task-4", "task-5"}


def test_scan_handles_relative_paths(tmp_path):
    """Test that relative paths with ./ prefix are NOT included (path validation fails)."""
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("""# NORTHSTAR

## Activated Work
- [ ] Task with ./ → [ADR-001](./ADRs/adr-001.md)
- [ ] Task without ./ → [ADR-002](ADRs/adr-002.md)
""")

    results = scan_northstar(str(northstar))

    # Only the one without ./ should be found (path validation requires exact match)
    assert len(results) == 1
    assert results[0]["name"] == "ADR-002"
    assert results[0]["source_file"] == "ADRs/adr-002.md"


def test_get_active_links_returns_set(minimal_northstar):
    """Test that get_active_links returns a set (no duplicates)."""
    active = get_active_links(str(minimal_northstar))

    assert isinstance(active, set)
    assert len(active) == 2


def test_get_all_links_returns_set(minimal_northstar):
    """Test that get_all_links returns a set (no duplicates)."""
    all_links = get_all_links(str(minimal_northstar))

    assert isinstance(all_links, set)
    assert len(all_links) == 2
