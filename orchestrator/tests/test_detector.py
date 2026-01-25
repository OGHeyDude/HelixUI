import pytest
from orchestrator.daemon.detector import ActivationDetector, extract_phase_dependencies


def _wrap_in_activation_section(checkbox_lines: str) -> str:
    """Wrap checkbox content in activation section for detector to process."""
    return f"## Activated Work\n{checkbox_lines}"


def test_detect_no_activations():
    detector = ActivationDetector()
    content = "This is a normal line.\nAnother line without activations."
    activations = detector.detect(content)
    assert activations == []

def test_detect_single_activation():
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] This is an activation")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['description'] == "This is an activation"
    assert activations[0]['type'] == "generic"

def test_classify_task_type():
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] TASK: Implement auth")
    activations = detector.detect(content)
    assert activations[0]['type'] == "task"
    assert activations[0]['description'] == "Implement auth"

def test_classify_decision_type():
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] DECISION: Use SQLite")
    activations = detector.detect(content)
    assert activations[0]['type'] == "decision"
    assert activations[0]['description'] == "Use SQLite"

def test_ignore_completed_activations():
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [x] Already done task")
    activations = detector.detect(content)
    assert len(activations) == 0

def test_detect_multiple_activations():
    detector = ActivationDetector()
    content = _wrap_in_activation_section("""
    - [ ] TASK: Task 1
    - [ ] DECISION: Decision 1
    - [ ] Just a note
    """)
    activations = detector.detect(content)
    assert len(activations) == 3
    assert activations[0]['type'] == "task"
    assert activations[1]['type'] == "decision"
    assert activations[2]['type'] == "generic"

def test_detect_empty_string():
    detector = ActivationDetector()
    assert detector.detect("") == []


def test_extract_phase_dependencies(tmp_path):
    adr_file = tmp_path / "ADR-001.md"
    adr_file.write_text("""
    # ADR-001
    This depends on PHASE-001 and PHASE-002.
    Also mentions PHASE-001 again.
    But not PHASE-ABC or PHASE-12.
    """)

    deps = extract_phase_dependencies(str(adr_file))
    assert deps == ["PHASE-001", "PHASE-002"]


def test_extract_phase_dependencies_file_not_found():
    deps = extract_phase_dependencies("non_existent_file.md")
    assert deps == []


def test_extract_phase_dependencies_no_matches(tmp_path):
    adr_file = tmp_path / "ADR-002.md"
    adr_file.write_text("No phases here.")
    deps = extract_phase_dependencies(str(adr_file))
    assert deps == []


def test_classify_hotfix_type():
    """ADR-006: HOTFIX prefix should be detected as 'hotfix' type."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] HOTFIX: Fix typo in button label")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "hotfix"
    assert activations[0]['description'] == "Fix typo in button label"


def test_hotfix_with_file_flag():
    """HOTFIX with inline file specification should preserve the --file argument."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] HOTFIX: Fix typo --file ui/button.tsx")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "hotfix"
    # Description includes the file flag for downstream parsing
    assert "--file" in activations[0]['description']


def test_bug_type_maps_to_task():
    """BUG prefix should still map to 'task' type (not hotfix)."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] BUG: Something is broken")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "task"
    assert activations[0]['description'] == "Something is broken"


def test_linked_adr_activation_is_task():
    """Linked ADR activations (without prefix) should be classified as 'task'."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] HD Memory System Integration → [ADR-025](ADRs/ADR-025-hd-memory-system.md)")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "task"
    assert activations[0]['description'] == "HD Memory System Integration"
    assert activations[0]['source_file'] == "ADRs/ADR-025-hd-memory-system.md"
    assert activations[0]['name'] == "ADR-025"


def test_linked_userstory_activation_is_task():
    """Linked UserStory activations should be classified as 'task'."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] Login Flow → [US-001](UserStories/US-001-login.md)")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "task"
    assert activations[0]['source_file'] == "UserStories/US-001-login.md"


def test_linked_spec_activation_is_task():
    """Linked Spec activations should be classified as 'task'."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] API Design → [SPEC-001](Specs/api-design.md)")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "task"


def test_linked_backlog_still_ignored():
    """Links to BACKLOG/ should still be ignored (not activated)."""
    detector = ActivationDetector()
    content = _wrap_in_activation_section("- [ ] Future Feature → [IDEA-001](BACKLOG/future-feature.md)")
    activations = detector.detect(content)
    assert len(activations) == 0


def test_explicit_prefix_overrides_link():
    """Explicit prefix (PHASE-, HOTFIX:, etc.) takes precedence over link-based detection."""
    detector = ActivationDetector()
    # PHASE with ADR link should still be 'phase', not 'task'
    content = _wrap_in_activation_section("- [ ] PHASE-001: Setup → [ADR-001](ADRs/ADR-001-setup.md)")
    activations = detector.detect(content)
    assert len(activations) == 1
    assert activations[0]['type'] == "phase"
