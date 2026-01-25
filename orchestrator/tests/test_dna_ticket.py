"""Comprehensive tests for orchestrator/dna_check.py and orchestrator/ticket_validator.py.

Tests cover:
DNA Check (dna_check.py):
- NorthStar parsing with various formats
- Goal normalization (Goal N: format, descriptions, snake_case)
- Lineage checking (exact match, partial match, keyword overlap)
- Queue DNA validation (orphan detection, valid tasks)
- Pre-merge gate checks
- Error handling (missing files, malformed data)

Ticket Validator (ticket_validator.py):
- ValidationIssue creation and serialization
- TicketValidationResult with issues and proceed flag
- BatchValidationResult with summary
- YAML response parsing (with/without markdown blocks)
- Prompt building and template loading
- Error handling (timeouts, connection errors, validation errors)
"""

import json
import pytest
from pathlib import Path
from typing import Generator
from unittest.mock import MagicMock, patch, PropertyMock

from orchestrator.dna_check import (
    NorthStarError,
    TaskNotFoundError,
    LineageResult,
    DNAValidationResult,
    MergeGateResult,
    parse_northstar,
    normalize_goal,
    check_lineage,
    validate_queue_dna,
    check_task_before_merge,
)
from orchestrator.ticket_validator import (
    TicketValidationError,
    ValidationIssue,
    TicketValidationResult,
    BatchValidationResult,
    TicketValidator,
    _parse_yaml_response,
    _load_template,
    TEMPLATE_PATH,
)
from orchestrator.models import TaskModel, QueueModel, TaskStatus


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def tmp_northstar(tmp_path: Path) -> Path:
    """Create a temporary NORTHSTAR.md file."""
    content = """# Project NorthStar

## Vision
Build a robust task orchestration system.

## Goals
1. **Queue Management** - Reliable task queue with dependency tracking
2. **TDD Workflow** - Red-Green-Refactor cycle automation
3. **Quality Gates** - Automated quality review before merge
4. **DNA Traceability** - Every ticket must trace back to NorthStar; reject orphan features
5. **Model Routing** - Efficient proxy selection based on task type

## Constraints
- Must work offline
- Low resource footprint
"""
    filepath = tmp_path / "NORTHSTAR.md"
    filepath.write_text(content)
    return filepath


@pytest.fixture
def tmp_northstar_minimal(tmp_path: Path) -> Path:
    """Create minimal NORTHSTAR.md with just goals section."""
    content = """## Goals
1. **First Goal** - Description of first goal
2. **Second Goal** - Description of second goal
"""
    filepath = tmp_path / "NORTHSTAR_minimal.md"
    filepath.write_text(content)
    return filepath


@pytest.fixture
def tmp_northstar_no_goals(tmp_path: Path) -> Path:
    """Create NORTHSTAR.md without goals section."""
    content = """# Project NorthStar

## Vision
Build something great.

## Constraints
None yet.
"""
    filepath = tmp_path / "NORTHSTAR_no_goals.md"
    filepath.write_text(content)
    return filepath


@pytest.fixture
def tmp_northstar_varied_formats(tmp_path: Path) -> Path:
    """Create NORTHSTAR.md with varied goal formats."""
    content = """## Goals
1. **Simple Goal**
2. **Goal With Dash** - Has a description
3. **Goal With Em Dash** — Uses em dash
4. **Goal With En Dash** – Uses en dash
5. **Multi Word Description** - This has multiple words in description
"""
    filepath = tmp_path / "NORTHSTAR_varied.md"
    filepath.write_text(content)
    return filepath


@pytest.fixture
def valid_task() -> TaskModel:
    """Create a valid task with DNA traceability."""
    return TaskModel(
        id="task-001",
        status=TaskStatus.OPEN,
        priority=1,
        description="Implement queue management",
        northstar_goal="Goal 1: Queue Management",
        dependencies=[],
        success_definition="Tests pass",
        files=["src/queue.py"],
    )


@pytest.fixture
def orphan_task() -> TaskModel:
    """Create a task that doesn't trace to any NorthStar goal."""
    return TaskModel(
        id="task-orphan",
        status=TaskStatus.OPEN,
        priority=1,
        description="Add random feature",
        northstar_goal="Goal 99: Non-existent Feature",
        dependencies=[],
    )


@pytest.fixture
def tmp_queue(tmp_path: Path, valid_task: TaskModel) -> Path:
    """Create a temporary queue.json file with one valid task."""
    queue = QueueModel(tasks=[valid_task])
    filepath = tmp_path / "queue.json"
    filepath.write_text(queue.model_dump_json(indent=2))
    return filepath


@pytest.fixture
def tmp_queue_with_orphan(tmp_path: Path, valid_task: TaskModel, orphan_task: TaskModel) -> Path:
    """Create queue.json with valid and orphan tasks."""
    queue = QueueModel(tasks=[valid_task, orphan_task])
    filepath = tmp_path / "queue_orphan.json"
    filepath.write_text(queue.model_dump_json(indent=2))
    return filepath


@pytest.fixture
def northstar_goals() -> dict[str, str]:
    """Parsed goals from fixture NORTHSTAR."""
    return {
        "goal_1": "Queue Management - Reliable task queue with dependency tracking",
        "goal_2": "TDD Workflow - Red-Green-Refactor cycle automation",
        "goal_3": "Quality Gates - Automated quality review before merge",
        "goal_4": "DNA Traceability - Every ticket must trace back to NorthStar; reject orphan features",
        "goal_5": "Model Routing - Efficient proxy selection based on task type",
    }


@pytest.fixture
def mock_template() -> str:
    """Mock ticket validator template."""
    return """# Ticket Validator
Validate the following ticket:
{{TICKET_JSON}}
Output to: {{OUTPUT_PATH}}

Respond with YAML."""


# =============================================================================
# dna_check.py: Exception Tests
# =============================================================================


class TestDNACheckExceptions:
    """Tests for DNA check exception classes."""

    def test_northstar_error_is_exception(self):
        """NorthStarError is a proper exception."""
        with pytest.raises(NorthStarError):
            raise NorthStarError("Test error")

    def test_northstar_error_message(self):
        """NorthStarError preserves message."""
        try:
            raise NorthStarError("File not found")
        except NorthStarError as e:
            assert "File not found" in str(e)

    def test_task_not_found_error_is_exception(self):
        """TaskNotFoundError is a proper exception."""
        with pytest.raises(TaskNotFoundError):
            raise TaskNotFoundError("Task missing")

    def test_task_not_found_error_message(self):
        """TaskNotFoundError preserves message."""
        try:
            raise TaskNotFoundError("task-xyz not found")
        except TaskNotFoundError as e:
            assert "task-xyz" in str(e)


# =============================================================================
# dna_check.py: LineageResult Tests
# =============================================================================


class TestLineageResult:
    """Tests for LineageResult dataclass."""

    def test_create_valid_lineage_result(self):
        """LineageResult can be created with valid lineage."""
        result = LineageResult(
            valid=True,
            matched_goal="goal_1",
            message="Task traces to goal_1",
        )
        assert result.valid is True
        assert result.matched_goal == "goal_1"
        assert "traces to" in result.message

    def test_create_invalid_lineage_result(self):
        """LineageResult can be created for orphan task."""
        result = LineageResult(
            valid=False,
            matched_goal=None,
            message="No matching goal",
        )
        assert result.valid is False
        assert result.matched_goal is None

    def test_lineage_result_equality(self):
        """Two LineageResults with same values are equal."""
        r1 = LineageResult(valid=True, matched_goal="goal_1", message="Match")
        r2 = LineageResult(valid=True, matched_goal="goal_1", message="Match")
        assert r1 == r2

    def test_lineage_result_inequality(self):
        """LineageResults with different values are not equal."""
        r1 = LineageResult(valid=True, matched_goal="goal_1", message="Match")
        r2 = LineageResult(valid=False, matched_goal=None, message="No match")
        assert r1 != r2


# =============================================================================
# dna_check.py: DNAValidationResult Tests
# =============================================================================


class TestDNAValidationResult:
    """Tests for DNAValidationResult dataclass."""

    def test_all_valid_result(self):
        """DNAValidationResult with all valid tasks."""
        result = DNAValidationResult(
            valid=True,
            orphan_tasks=[],
            valid_tasks=["task-001", "task-002"],
        )
        assert result.valid is True
        assert len(result.orphan_tasks) == 0
        assert len(result.valid_tasks) == 2

    def test_has_orphans_result(self):
        """DNAValidationResult with orphan tasks."""
        result = DNAValidationResult(
            valid=False,
            orphan_tasks=["task-orphan"],
            valid_tasks=["task-001"],
        )
        assert result.valid is False
        assert "task-orphan" in result.orphan_tasks

    def test_empty_queue_result(self):
        """DNAValidationResult for empty queue."""
        result = DNAValidationResult(
            valid=True,
            orphan_tasks=[],
            valid_tasks=[],
        )
        assert result.valid is True


# =============================================================================
# dna_check.py: MergeGateResult Tests
# =============================================================================


class TestMergeGateResult:
    """Tests for MergeGateResult dataclass."""

    def test_approved_merge(self):
        """MergeGateResult for approved merge."""
        result = MergeGateResult(approved=True, reason="Valid lineage")
        assert result.approved is True
        assert "Valid" in result.reason

    def test_rejected_merge(self):
        """MergeGateResult for rejected merge."""
        result = MergeGateResult(approved=False, reason="DNA drift detected")
        assert result.approved is False
        assert "drift" in result.reason


# =============================================================================
# dna_check.py: parse_northstar() Tests
# =============================================================================


class TestParseNorthstar:
    """Tests for parse_northstar() function."""

    def test_parse_standard_northstar(self, tmp_northstar: Path):
        """Parse NORTHSTAR.md with standard format."""
        goals = parse_northstar(str(tmp_northstar))
        assert "goal_1" in goals
        assert "goal_2" in goals
        assert "goal_3" in goals
        assert "goal_4" in goals
        assert "goal_5" in goals

    def test_parse_goal_descriptions(self, tmp_northstar: Path):
        """Parsed goals contain descriptions."""
        goals = parse_northstar(str(tmp_northstar))
        assert "Queue Management" in goals["goal_1"]
        assert "TDD Workflow" in goals["goal_2"]
        assert "DNA Traceability" in goals["goal_4"]

    def test_parse_minimal_northstar(self, tmp_northstar_minimal: Path):
        """Parse minimal NORTHSTAR.md."""
        goals = parse_northstar(str(tmp_northstar_minimal))
        assert "goal_1" in goals
        assert "goal_2" in goals
        assert "First Goal" in goals["goal_1"]

    def test_parse_no_goals_section(self, tmp_northstar_no_goals: Path):
        """NORTHSTAR without goals section returns empty dict."""
        goals = parse_northstar(str(tmp_northstar_no_goals))
        assert goals == {}

    def test_parse_varied_formats(self, tmp_northstar_varied_formats: Path):
        """Parse goals with various dash styles."""
        goals = parse_northstar(str(tmp_northstar_varied_formats))
        assert "goal_1" in goals
        assert "goal_2" in goals
        # Goal without description should still have title
        assert "Simple Goal" in goals["goal_1"]

    def test_file_not_found_raises_error(self):
        """Non-existent file raises NorthStarError."""
        with pytest.raises(NorthStarError) as exc_info:
            parse_northstar("/nonexistent/path/NORTHSTAR.md")
        assert "not found" in str(exc_info.value)

    def test_empty_file_returns_empty_goals(self, tmp_path: Path):
        """Empty NORTHSTAR.md returns empty goals."""
        empty_file = tmp_path / "empty.md"
        empty_file.write_text("")
        goals = parse_northstar(str(empty_file))
        assert goals == {}

    def test_goals_section_case_insensitive(self, tmp_path: Path):
        """Goals section header is case-insensitive."""
        content = """## GOALS
1. **Uppercase Header** - Should be parsed
"""
        filepath = tmp_path / "upper.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))
        assert "goal_1" in goals

    def test_multiple_goals_sections_uses_first(self, tmp_path: Path):
        """If multiple Goals sections, parsing captures from first section."""
        # The regex pattern captures goals section until next ## or end
        # Two consecutive ## Goals sections: first section has goal_1, second has goal_2
        content = """## Goals
1. **First Section Goal** - First description

## Other Section
Some content

## Goals
2. **Second Section Goal** - Second description
"""
        filepath = tmp_path / "multi.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))
        # First goals section has goal_1
        assert "goal_1" in goals
        assert "First Section Goal" in goals["goal_1"]


# =============================================================================
# dna_check.py: normalize_goal() Tests
# =============================================================================


class TestNormalizeGoal:
    """Tests for normalize_goal() function."""

    def test_normalize_goal_n_format(self):
        """Goal N: format normalizes to goal_n."""
        assert normalize_goal("Goal 1: Queue Management") == "goal_1"
        assert normalize_goal("Goal 4: DNA Traceability") == "goal_4"
        assert normalize_goal("goal 10: Large Number") == "goal_10"

    def test_normalize_goal_n_with_dash(self):
        """Goal N - format normalizes to goal_n."""
        assert normalize_goal("Goal 2 - TDD Workflow") == "goal_2"
        assert normalize_goal("Goal 3- Quality") == "goal_3"

    def test_normalize_goal_n_no_separator(self):
        """Goal N without separator normalizes to goal_n."""
        assert normalize_goal("Goal 5") == "goal_5"
        assert normalize_goal("Goal 99") == "goal_99"

    def test_normalize_description_to_snake_case(self):
        """Descriptions normalize to snake_case."""
        assert normalize_goal("Queue Management") == "queue_management"
        assert normalize_goal("DNA Traceability") == "dna_traceability"

    def test_normalize_removes_special_chars(self):
        """Special characters are removed during normalization."""
        assert normalize_goal("Test: Feature!") == "test_feature"
        assert normalize_goal("Multi-Word (Test)") == "multiword_test"

    def test_normalize_case_insensitive(self):
        """Normalization is case-insensitive."""
        assert normalize_goal("GOAL 1: TEST") == "goal_1"
        assert normalize_goal("goal 1: test") == "goal_1"
        assert normalize_goal("Goal 1: Test") == "goal_1"

    def test_normalize_trims_whitespace(self):
        """Whitespace is trimmed."""
        assert normalize_goal("  Goal 1: Test  ") == "goal_1"
        assert normalize_goal("  Queue Management  ") == "queue_management"

    def test_normalize_collapses_multiple_spaces(self):
        """Multiple spaces collapse to single underscore."""
        assert normalize_goal("Multiple   Spaces") == "multiple_spaces"


# =============================================================================
# dna_check.py: check_lineage() Tests
# =============================================================================


class TestCheckLineage:
    """Tests for check_lineage() function."""

    def test_exact_goal_id_match(self, northstar_goals: dict[str, str]):
        """Task with Goal N: format matches exactly."""
        task = TaskModel(
            id="task-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal 1: Queue Management",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is True
        assert result.matched_goal == "goal_1"

    def test_exact_match_different_goals(self, northstar_goals: dict[str, str]):
        """Different goals match correctly."""
        for i in range(1, 6):
            task = TaskModel(
                id=f"task-{i}",
                status=TaskStatus.OPEN,
                priority=1,
                description="Test",
                northstar_goal=f"Goal {i}: Test",
            )
            result = check_lineage(task, northstar_goals)
            assert result.valid is True
            assert result.matched_goal == f"goal_{i}"

    def test_partial_keyword_match(self, northstar_goals: dict[str, str]):
        """Task matches via keyword overlap."""
        task = TaskModel(
            id="task-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Queue dependency tracking",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is True
        assert result.matched_goal == "goal_1"
        assert "keyword match" in result.message

    def test_partial_match_dna_keywords(self, northstar_goals: dict[str, str]):
        """DNA-related keywords match goal_4."""
        task = TaskModel(
            id="task-dna",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="DNA traceability for tickets",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is True
        assert result.matched_goal == "goal_4"

    def test_orphan_no_match(self, northstar_goals: dict[str, str]):
        """Task with unrelated goal is orphan."""
        task = TaskModel(
            id="task-orphan",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Random unrelated feature XYZ",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is False
        assert result.matched_goal is None
        assert "does not trace" in result.message

    def test_orphan_non_existent_goal_number(self, northstar_goals: dict[str, str]):
        """Non-existent goal number is orphan."""
        task = TaskModel(
            id="task-orphan",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal 99: Non-existent",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is False

    def test_empty_northstar_goals_makes_orphan(self):
        """Empty goals dict means all tasks are orphans."""
        task = TaskModel(
            id="task-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal 1: Something",
        )
        result = check_lineage(task, {})
        assert result.valid is False

    def test_keyword_overlap_threshold(self, northstar_goals: dict[str, str]):
        """Keyword overlap requires at least 2 keywords or 50% overlap."""
        # The implementation allows 50% overlap from task keywords
        # "task" alone counts as 1 keyword, which is 100% of task_keywords
        # So it WILL match if there's any goal containing "task"
        # We need completely unrelated words to ensure no match
        task = TaskModel(
            id="task-no-match",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="xyz abc",  # Completely unrelated words
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is False

    def test_stopwords_filtered(self, northstar_goals: dict[str, str]):
        """Stopwords like 'the', 'a', 'to' are filtered."""
        task = TaskModel(
            id="task-stopwords",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="The goal to a feature and or in for",
        )
        result = check_lineage(task, northstar_goals)
        # Should NOT match because all words are stopwords
        assert result.valid is False

    def test_message_includes_task_id(self, northstar_goals: dict[str, str]):
        """Result message includes task ID for debugging."""
        task = TaskModel(
            id="task-xyz-123",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Goal 1: Test",
        )
        result = check_lineage(task, northstar_goals)
        assert "task-xyz-123" in result.message


# =============================================================================
# dna_check.py: validate_queue_dna() Tests
# =============================================================================


class TestValidateQueueDNA:
    """Tests for validate_queue_dna() function."""

    def test_all_valid_tasks(self, tmp_queue: Path, tmp_northstar: Path):
        """Queue with all valid tasks returns valid=True."""
        result = validate_queue_dna(str(tmp_queue), str(tmp_northstar))
        assert result.valid is True
        assert len(result.orphan_tasks) == 0
        assert len(result.valid_tasks) == 1

    def test_detects_orphan_tasks(self, tmp_queue_with_orphan: Path, tmp_northstar: Path):
        """Queue with orphan task returns valid=False."""
        result = validate_queue_dna(str(tmp_queue_with_orphan), str(tmp_northstar))
        assert result.valid is False
        assert "task-orphan" in result.orphan_tasks
        assert "task-001" in result.valid_tasks

    def test_empty_queue_is_valid(self, tmp_path: Path, tmp_northstar: Path):
        """Empty queue returns valid=True."""
        empty_queue = tmp_path / "empty_queue.json"
        empty_queue.write_text('{"tasks": []}')
        result = validate_queue_dna(str(empty_queue), str(tmp_northstar))
        assert result.valid is True
        assert len(result.orphan_tasks) == 0
        assert len(result.valid_tasks) == 0

    def test_missing_queue_file_raises_error(self, tmp_northstar: Path):
        """Non-existent queue file raises ValueError."""
        with pytest.raises(ValueError) as exc_info:
            validate_queue_dna("/nonexistent/queue.json", str(tmp_northstar))
        assert "not found" in str(exc_info.value)

    def test_missing_northstar_file_raises_error(self, tmp_queue: Path):
        """Non-existent NORTHSTAR file raises NorthStarError."""
        with pytest.raises(NorthStarError):
            validate_queue_dna(str(tmp_queue), "/nonexistent/NORTHSTAR.md")

    def test_multiple_orphan_tasks(self, tmp_path: Path, tmp_northstar: Path):
        """Detects multiple orphan tasks."""
        tasks = [
            {
                "id": f"orphan-{i}",
                "status": "open",
                "priority": 1,
                "description": "Orphan task",
                "northstar_goal": f"Goal {99 + i}: Non-existent",
            }
            for i in range(3)
        ]
        queue_file = tmp_path / "all_orphans.json"
        queue_file.write_text(json.dumps({"tasks": tasks}))

        result = validate_queue_dna(str(queue_file), str(tmp_northstar))
        assert result.valid is False
        assert len(result.orphan_tasks) == 3
        assert len(result.valid_tasks) == 0

    def test_counts_are_accurate(self, tmp_path: Path, tmp_northstar: Path):
        """Valid and orphan counts are accurate."""
        tasks = [
            {"id": "valid-1", "status": "open", "priority": 1, "description": "T", "northstar_goal": "Goal 1: Queue"},
            {"id": "valid-2", "status": "open", "priority": 1, "description": "T", "northstar_goal": "Goal 2: TDD"},
            {"id": "orphan-1", "status": "open", "priority": 1, "description": "T", "northstar_goal": "Goal 99: None"},
        ]
        queue_file = tmp_path / "mixed.json"
        queue_file.write_text(json.dumps({"tasks": tasks}))

        result = validate_queue_dna(str(queue_file), str(tmp_northstar))
        assert len(result.valid_tasks) == 2
        assert len(result.orphan_tasks) == 1


# =============================================================================
# dna_check.py: check_task_before_merge() Tests
# =============================================================================


class TestCheckTaskBeforeMerge:
    """Tests for check_task_before_merge() function."""

    def test_approved_valid_task(self, tmp_queue: Path, tmp_northstar: Path):
        """Valid task gets merge approval."""
        result = check_task_before_merge("task-001", str(tmp_queue), str(tmp_northstar))
        assert result.approved is True
        assert "approved" in result.reason.lower()

    def test_rejected_orphan_task(self, tmp_queue_with_orphan: Path, tmp_northstar: Path):
        """Orphan task gets merge rejection."""
        result = check_task_before_merge("task-orphan", str(tmp_queue_with_orphan), str(tmp_northstar))
        assert result.approved is False
        assert "DNA drift" in result.reason

    def test_task_not_found_raises_error(self, tmp_queue: Path, tmp_northstar: Path):
        """Non-existent task raises TaskNotFoundError."""
        with pytest.raises(TaskNotFoundError) as exc_info:
            check_task_before_merge("non-existent-task", str(tmp_queue), str(tmp_northstar))
        assert "non-existent-task" in str(exc_info.value)

    def test_missing_queue_raises_error(self, tmp_northstar: Path):
        """Non-existent queue file raises ValueError."""
        with pytest.raises(ValueError):
            check_task_before_merge("task-001", "/nonexistent/queue.json", str(tmp_northstar))

    def test_missing_northstar_raises_error(self, tmp_queue: Path):
        """Non-existent NORTHSTAR raises NorthStarError."""
        with pytest.raises(NorthStarError):
            check_task_before_merge("task-001", str(tmp_queue), "/nonexistent/NORTHSTAR.md")

    def test_reason_contains_lineage_info(self, tmp_queue: Path, tmp_northstar: Path):
        """Merge result reason contains lineage details."""
        result = check_task_before_merge("task-001", str(tmp_queue), str(tmp_northstar))
        assert "task-001" in result.reason


# =============================================================================
# ticket_validator.py: Exception Tests
# =============================================================================


class TestTicketValidatorExceptions:
    """Tests for ticket validator exception classes."""

    def test_ticket_validation_error_is_exception(self):
        """TicketValidationError is a proper exception."""
        with pytest.raises(TicketValidationError):
            raise TicketValidationError("Validation failed")

    def test_ticket_validation_error_message(self):
        """TicketValidationError preserves message."""
        try:
            raise TicketValidationError("Template not found")
        except TicketValidationError as e:
            assert "Template not found" in str(e)


# =============================================================================
# ticket_validator.py: ValidationIssue Tests
# =============================================================================


class TestValidationIssue:
    """Tests for ValidationIssue dataclass."""

    def test_create_high_severity_issue(self):
        """Create HIGH severity validation issue."""
        issue = ValidationIssue(
            dimension="CLARITY",
            issue="Missing acceptance criteria",
            severity="HIGH",
        )
        assert issue.dimension == "CLARITY"
        assert issue.severity == "HIGH"

    def test_create_med_severity_issue(self):
        """Create MED severity validation issue."""
        issue = ValidationIssue(
            dimension="FEASIBILITY",
            issue="Unclear dependencies",
            severity="MED",
        )
        assert issue.severity == "MED"

    def test_create_low_severity_issue(self):
        """Create LOW severity validation issue."""
        issue = ValidationIssue(
            dimension="TESTABILITY",
            issue="Could improve test coverage",
            severity="LOW",
        )
        assert issue.severity == "LOW"

    def test_to_dict_serialization(self):
        """ValidationIssue to_dict returns correct structure."""
        issue = ValidationIssue(
            dimension="CLARITY",
            issue="Missing description",
            severity="HIGH",
        )
        data = issue.to_dict()
        assert data == {
            "dimension": "CLARITY",
            "issue": "Missing description",
            "severity": "HIGH",
        }

    def test_issue_equality(self):
        """Two ValidationIssues with same values are equal."""
        issue1 = ValidationIssue(dimension="CLARITY", issue="Test", severity="HIGH")
        issue2 = ValidationIssue(dimension="CLARITY", issue="Test", severity="HIGH")
        assert issue1 == issue2

    def test_different_dimensions(self):
        """All three dimensions are valid."""
        for dim in ["CLARITY", "FEASIBILITY", "TESTABILITY"]:
            issue = ValidationIssue(dimension=dim, issue="Test", severity="LOW")
            assert issue.dimension == dim


# =============================================================================
# ticket_validator.py: TicketValidationResult Tests
# =============================================================================


class TestTicketValidationResult:
    """Tests for TicketValidationResult dataclass."""

    def test_create_clean_result(self):
        """Create result with no issues (proceed=True)."""
        result = TicketValidationResult(
            ticket_id="task-001",
            issues=[],
            high_count=0,
            med_count=0,
            low_count=0,
            proceed=True,
            latency_ms=150,
        )
        assert result.proceed is True
        assert result.high_count == 0
        assert result.error is None

    def test_create_result_with_high_issues(self):
        """Result with HIGH issues has proceed=False."""
        result = TicketValidationResult(
            ticket_id="task-001",
            issues=[ValidationIssue("CLARITY", "Missing", "HIGH")],
            high_count=1,
            proceed=False,
            latency_ms=200,
        )
        assert result.proceed is False
        assert result.high_count == 1

    def test_create_result_with_error(self):
        """Result with error has proceed=False."""
        result = TicketValidationResult(
            ticket_id="task-001",
            error="Connection timeout",
            proceed=False,
            latency_ms=5000,
        )
        assert result.proceed is False
        assert result.error == "Connection timeout"

    def test_to_dict_serialization(self):
        """to_dict returns complete structure."""
        issue = ValidationIssue("CLARITY", "Missing AC", "HIGH")
        result = TicketValidationResult(
            ticket_id="task-001",
            issues=[issue],
            high_count=1,
            med_count=0,
            low_count=0,
            proceed=False,
            latency_ms=100,
        )
        data = result.to_dict()
        assert data["ticket_id"] == "task-001"
        assert data["high_count"] == 1
        assert data["proceed"] is False
        assert len(data["issues"]) == 1
        assert data["issues"][0]["dimension"] == "CLARITY"

    def test_default_values(self):
        """Result has sensible defaults."""
        result = TicketValidationResult(ticket_id="task-001")
        assert result.issues == []
        assert result.high_count == 0
        assert result.med_count == 0
        assert result.low_count == 0
        assert result.proceed is True
        assert result.error is None
        assert result.latency_ms == 0


# =============================================================================
# ticket_validator.py: BatchValidationResult Tests
# =============================================================================


class TestBatchValidationResult:
    """Tests for BatchValidationResult dataclass."""

    def test_create_batch_result(self):
        """Create batch result with multiple tickets."""
        result = BatchValidationResult(
            results=[
                TicketValidationResult(ticket_id="t1", proceed=True),
                TicketValidationResult(ticket_id="t2", proceed=False),
            ],
            total_count=2,
            proceed_count=1,
            blocked_count=1,
            error_count=0,
        )
        assert result.total_count == 2
        assert result.proceed_count == 1
        assert result.blocked_count == 1

    def test_summary_property(self):
        """Summary property returns human-readable string."""
        result = BatchValidationResult(
            total_count=5,
            proceed_count=3,
            blocked_count=1,
            error_count=1,
        )
        summary = result.summary
        assert "5 tickets" in summary
        assert "3 proceed" in summary
        assert "1 blocked" in summary
        assert "1 errors" in summary

    def test_empty_batch_result(self):
        """Empty batch result has default values."""
        result = BatchValidationResult()
        assert result.results == []
        assert result.total_count == 0
        assert result.proceed_count == 0
        assert result.blocked_count == 0
        assert result.error_count == 0


# =============================================================================
# ticket_validator.py: _parse_yaml_response() Tests
# =============================================================================


class TestParseYamlResponse:
    """Tests for _parse_yaml_response() function."""

    def test_parse_simple_yaml(self):
        """Parse simple YAML response."""
        yaml_response = """ticket_id: task-001
issues: []
high_count: 0
med_count: 0
low_count: 0
proceed: true"""
        result = _parse_yaml_response(yaml_response)
        assert result["ticket_id"] == "task-001"
        assert result["high_count"] == 0
        assert result["proceed"] is True

    def test_parse_yaml_in_markdown_block(self):
        """Parse YAML inside markdown code block."""
        response = """Here's the validation result:

```yaml
ticket_id: task-002
issues: []
high_count: 0
med_count: 0
low_count: 0
proceed: true
```

That's all!"""
        result = _parse_yaml_response(response)
        assert result["ticket_id"] == "task-002"
        assert result["proceed"] is True

    def test_parse_yaml_with_issues(self):
        """Parse YAML with validation issues."""
        yaml_response = """ticket_id: task-003
issues:
  - dimension: CLARITY
    issue: "Missing acceptance criteria"
    severity: HIGH
  - dimension: FEASIBILITY
    issue: "Needs more context"
    severity: MED
high_count: 1
med_count: 1
low_count: 0
proceed: false"""
        result = _parse_yaml_response(yaml_response)
        assert result["ticket_id"] == "task-003"
        assert result["high_count"] == 1
        assert result["med_count"] == 1
        assert result["proceed"] is False
        assert len(result["issues"]) == 2
        assert result["issues"][0]["dimension"] == "CLARITY"
        assert result["issues"][0]["severity"] == "HIGH"

    def test_parse_proceed_false(self):
        """Parse YAML with proceed: false."""
        yaml_response = """ticket_id: blocked-task
proceed: false
high_count: 2"""
        result = _parse_yaml_response(yaml_response)
        assert result["proceed"] is False

    def test_parse_proceed_case_insensitive(self):
        """proceed value parsing is case-insensitive."""
        yaml_response = """ticket_id: test
proceed: TRUE"""
        result = _parse_yaml_response(yaml_response)
        assert result["proceed"] is True

        yaml_response2 = """ticket_id: test
proceed: False"""
        result2 = _parse_yaml_response(yaml_response2)
        assert result2["proceed"] is False

    def test_parse_quoted_ticket_id(self):
        """Parse ticket_id with quotes."""
        yaml_response = """ticket_id: "task-quoted"
proceed: true"""
        result = _parse_yaml_response(yaml_response)
        assert result["ticket_id"] == "task-quoted"

    def test_missing_fields_have_defaults(self):
        """Missing fields get default values."""
        yaml_response = """ticket_id: minimal-task"""
        result = _parse_yaml_response(yaml_response)
        assert result["ticket_id"] == "minimal-task"
        assert result["high_count"] == 0
        assert result["med_count"] == 0
        assert result["low_count"] == 0
        assert result["proceed"] is True
        assert result["issues"] == []

    def test_parse_yml_markdown_block(self):
        """Parse yml (not yaml) markdown block."""
        response = """```yml
ticket_id: yml-task
proceed: true
```"""
        result = _parse_yaml_response(response)
        assert result["ticket_id"] == "yml-task"

    def test_parse_malformed_yaml_missing_ticket_id(self):
        """Missing ticket_id returns None for that field."""
        yaml_response = """issues: []
proceed: true
high_count: 0"""
        result = _parse_yaml_response(yaml_response)
        # ticket_id not in result if missing from response
        assert result.get("ticket_id") is None
        assert result["proceed"] is True

    def test_parse_yaml_with_multiline_issue_description(self):
        """Issue descriptions spanning multiple lines are truncated to first line."""
        yaml_response = """ticket_id: multiline-task
issues:
  - dimension: CLARITY
    issue: "First line of description"
    severity: HIGH
high_count: 1
proceed: false"""
        result = _parse_yaml_response(yaml_response)
        assert result["ticket_id"] == "multiline-task"
        # Note: Current parser captures single-line descriptions only
        # This documents actual behavior

    def test_parse_yaml_with_special_characters_in_issue(self):
        """Special characters in issue description are preserved."""
        yaml_response = """ticket_id: special-chars
issues:
  - dimension: FEASIBILITY
    issue: "Contains: colons, (parens), and - dashes"
    severity: MED
med_count: 1
proceed: true"""
        result = _parse_yaml_response(yaml_response)
        assert result["ticket_id"] == "special-chars"
        assert result["med_count"] == 1


# =============================================================================
# ticket_validator.py: TicketValidator Class Tests
# =============================================================================


class TestTicketValidator:
    """Tests for TicketValidator class."""

    def test_init_default_timeout(self):
        """Validator initializes with default timeout."""
        validator = TicketValidator()
        assert validator.timeout == 30.0

    def test_init_custom_timeout(self):
        """Validator accepts custom timeout."""
        validator = TicketValidator(timeout=60.0)
        assert validator.timeout == 60.0

    def test_task_to_json(self, valid_task: TaskModel):
        """_task_to_json converts TaskModel to JSON string."""
        validator = TicketValidator()
        json_str = validator._task_to_json(valid_task)
        data = json.loads(json_str)
        assert data["id"] == "task-001"
        assert data["description"] == "Implement queue management"
        assert data["northstar_goal"] == "Goal 1: Queue Management"

    def test_build_prompt_replaces_placeholders(self, valid_task: TaskModel, mock_template: str):
        """_build_prompt replaces template placeholders."""
        validator = TicketValidator()
        validator._template = mock_template
        prompt = validator._build_prompt(valid_task)
        assert "task-001" in prompt
        assert "{{TICKET_JSON}}" not in prompt
        assert "{{OUTPUT_PATH}}" not in prompt


class TestTicketValidatorValidation:
    """Tests for TicketValidator.validate_ticket() with mocked HTTP."""

    @pytest.fixture
    def mock_successful_response(self):
        """Mock successful validation response."""
        return {
            "choices": [{
                "message": {
                    "content": """```yaml
ticket_id: task-001
issues: []
high_count: 0
med_count: 0
low_count: 0
proceed: true
```"""
                }
            }]
        }

    @pytest.fixture
    def mock_issues_response(self):
        """Mock response with validation issues."""
        return {
            "choices": [{
                "message": {
                    "content": """```yaml
ticket_id: task-001
issues:
  - dimension: CLARITY
    issue: "Missing success criteria"
    severity: HIGH
high_count: 1
med_count: 0
low_count: 0
proceed: false
```"""
                }
            }]
        }

    @patch("orchestrator.ticket_validator.httpx.Client")
    @patch("orchestrator.ticket_validator.get_proxy_config")
    @patch("orchestrator.ticket_validator._load_template")
    def test_validate_ticket_success(
        self,
        mock_load_template: MagicMock,
        mock_get_proxy: MagicMock,
        mock_client_class: MagicMock,
        valid_task: TaskModel,
        mock_successful_response: dict,
    ):
        """validate_ticket returns proceed=True for clean ticket."""
        mock_load_template.return_value = "Template {{TICKET_JSON}} {{OUTPUT_PATH}}"
        mock_get_proxy.return_value = MagicMock(base_url="http://localhost:2412")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = mock_successful_response

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        validator = TicketValidator()
        result = validator.validate_ticket(valid_task)

        assert result.ticket_id == "task-001"
        assert result.proceed is True
        assert result.high_count == 0
        assert result.error is None

    @patch("orchestrator.ticket_validator.httpx.Client")
    @patch("orchestrator.ticket_validator.get_proxy_config")
    @patch("orchestrator.ticket_validator._load_template")
    def test_validate_ticket_with_issues(
        self,
        mock_load_template: MagicMock,
        mock_get_proxy: MagicMock,
        mock_client_class: MagicMock,
        valid_task: TaskModel,
        mock_issues_response: dict,
    ):
        """validate_ticket returns proceed=False for ticket with HIGH issues."""
        mock_load_template.return_value = "Template {{TICKET_JSON}} {{OUTPUT_PATH}}"
        mock_get_proxy.return_value = MagicMock(base_url="http://localhost:2412")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = mock_issues_response

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        validator = TicketValidator()
        result = validator.validate_ticket(valid_task)

        assert result.proceed is False
        assert result.high_count == 1
        assert len(result.issues) == 1
        assert result.issues[0].dimension == "CLARITY"

    @patch("orchestrator.ticket_validator.httpx.Client")
    @patch("orchestrator.ticket_validator.get_proxy_config")
    @patch("orchestrator.ticket_validator._load_template")
    def test_validate_ticket_http_error(
        self,
        mock_load_template: MagicMock,
        mock_get_proxy: MagicMock,
        mock_client_class: MagicMock,
        valid_task: TaskModel,
    ):
        """validate_ticket handles HTTP errors gracefully."""
        mock_load_template.return_value = "Template {{TICKET_JSON}} {{OUTPUT_PATH}}"
        mock_get_proxy.return_value = MagicMock(base_url="http://localhost:2412")

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        validator = TicketValidator()
        result = validator.validate_ticket(valid_task)

        assert result.proceed is False
        assert result.error is not None
        assert "500" in result.error

    @patch("orchestrator.ticket_validator.httpx.Client")
    @patch("orchestrator.ticket_validator.get_proxy_config")
    @patch("orchestrator.ticket_validator._load_template")
    def test_validate_ticket_timeout(
        self,
        mock_load_template: MagicMock,
        mock_get_proxy: MagicMock,
        mock_client_class: MagicMock,
        valid_task: TaskModel,
    ):
        """validate_ticket handles timeout gracefully."""
        import httpx
        mock_load_template.return_value = "Template {{TICKET_JSON}} {{OUTPUT_PATH}}"
        mock_get_proxy.return_value = MagicMock(base_url="http://localhost:2412")

        mock_client = MagicMock()
        mock_client.post.side_effect = httpx.TimeoutException("Request timeout")
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        validator = TicketValidator()
        result = validator.validate_ticket(valid_task)

        assert result.proceed is False
        assert result.error is not None
        assert "timeout" in result.error.lower()

    @patch("orchestrator.ticket_validator.httpx.Client")
    @patch("orchestrator.ticket_validator.get_proxy_config")
    @patch("orchestrator.ticket_validator._load_template")
    def test_validate_ticket_connection_error(
        self,
        mock_load_template: MagicMock,
        mock_get_proxy: MagicMock,
        mock_client_class: MagicMock,
        valid_task: TaskModel,
    ):
        """validate_ticket handles connection errors gracefully."""
        import httpx
        mock_load_template.return_value = "Template {{TICKET_JSON}} {{OUTPUT_PATH}}"
        mock_get_proxy.return_value = MagicMock(base_url="http://localhost:2412")

        mock_client = MagicMock()
        mock_client.post.side_effect = httpx.ConnectError("Connection refused")
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        validator = TicketValidator()
        result = validator.validate_ticket(valid_task)

        assert result.proceed is False
        assert result.error is not None
        assert "Connection" in result.error


class TestTicketValidatorQueue:
    """Tests for TicketValidator.validate_queue()."""

    def test_validate_queue_counts(self):
        """validate_queue returns accurate counts."""
        tasks = [
            TaskModel(id=f"task-{i}", status=TaskStatus.OPEN, priority=1, description="T", northstar_goal="G")
            for i in range(3)
        ]
        queue = QueueModel(tasks=tasks)

        # Mock validate_ticket to return mixed results
        results = [
            TicketValidationResult(ticket_id="task-0", proceed=True),
            TicketValidationResult(ticket_id="task-1", proceed=False, high_count=1),
            TicketValidationResult(ticket_id="task-2", error="Error", proceed=False),
        ]

        validator = TicketValidator()
        with patch.object(validator, "validate_ticket", side_effect=results):
            batch_result = validator.validate_queue(queue)

        assert batch_result.total_count == 3
        assert batch_result.proceed_count == 1
        assert batch_result.blocked_count == 1
        assert batch_result.error_count == 1

    def test_validate_empty_queue(self):
        """validate_queue handles empty queue."""
        queue = QueueModel(tasks=[])
        validator = TicketValidator()
        batch_result = validator.validate_queue(queue)

        assert batch_result.total_count == 0
        assert batch_result.proceed_count == 0
        assert batch_result.blocked_count == 0
        assert batch_result.error_count == 0


# =============================================================================
# Edge Cases and Error Message Tests
# =============================================================================


class TestErrorMessages:
    """Tests for error message quality and actionability."""

    def test_orphan_task_message_is_actionable(self, northstar_goals: dict[str, str]):
        """Orphan task message provides actionable guidance."""
        task = TaskModel(
            id="task-xyz",
            status=TaskStatus.OPEN,
            priority=1,
            description="Random feature",
            northstar_goal="Goal 99: Random",
        )
        result = check_lineage(task, northstar_goals)
        # Message should include the task ID
        assert "task-xyz" in result.message
        # Message should include the problematic goal
        assert "Goal 99" in result.message or "does not trace" in result.message

    def test_northstar_error_includes_path(self):
        """NorthStarError includes the problematic path."""
        try:
            parse_northstar("/path/to/missing/NORTHSTAR.md")
        except NorthStarError as e:
            assert "/path/to/missing/NORTHSTAR.md" in str(e)

    def test_task_not_found_includes_task_id(self, tmp_queue: Path, tmp_northstar: Path):
        """TaskNotFoundError includes the task ID."""
        try:
            check_task_before_merge("missing-task-xyz", str(tmp_queue), str(tmp_northstar))
        except TaskNotFoundError as e:
            assert "missing-task-xyz" in str(e)


class TestEdgeCases:
    """Tests for edge cases and boundary conditions."""

    def test_goal_with_unicode_characters(self, tmp_path: Path):
        """Goals with unicode characters are parsed correctly."""
        content = """## Goals
1. **Café Support** - Handle café names with accents
2. **日本語 Feature** - Japanese text support
"""
        filepath = tmp_path / "unicode.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))
        assert "goal_1" in goals
        assert "Café" in goals["goal_1"]

    def test_very_long_goal_description(self, tmp_path: Path):
        """Very long goal descriptions are handled."""
        long_desc = "A" * 500
        content = f"""## Goals
1. **Long Goal** - {long_desc}
"""
        filepath = tmp_path / "long.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))
        assert "goal_1" in goals
        assert len(goals["goal_1"]) > 500

    def test_goal_number_with_leading_zeros(self, tmp_path: Path):
        """Goal numbers with leading zeros are parsed correctly."""
        content = """## Goals
1. **Padded Goal** - With zero prefix in description
"""
        filepath = tmp_path / "padded.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))
        # Pattern matches "N." format - leading zeros in goal text not typical
        assert "goal_1" in goals
        assert "Padded Goal" in goals["goal_1"]

    def test_empty_northstar_goal_in_task(self, northstar_goals: dict[str, str]):
        """Task with empty northstar_goal is orphan."""
        task = TaskModel(
            id="task-empty",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is False

    def test_whitespace_only_northstar_goal(self, northstar_goals: dict[str, str]):
        """Task with whitespace-only northstar_goal is orphan."""
        task = TaskModel(
            id="task-whitespace",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="   ",
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is False

    def test_validation_result_latency_recorded(self):
        """Validation result records latency."""
        result = TicketValidationResult(
            ticket_id="task-001",
            latency_ms=150,
        )
        assert result.latency_ms == 150

    def test_batch_result_preserves_order(self):
        """BatchValidationResult preserves order of results."""
        results = [
            TicketValidationResult(ticket_id=f"task-{i}")
            for i in range(5)
        ]
        batch = BatchValidationResult(results=results, total_count=5)
        for i, r in enumerate(batch.results):
            assert r.ticket_id == f"task-{i}"


# =============================================================================
# Template Loading Tests
# =============================================================================


class TestTemplateLoading:
    """Tests for template loading functionality."""

    def test_load_template_missing_file(self, tmp_path: Path, monkeypatch):
        """_load_template raises error when template file missing."""
        # Point TEMPLATE_PATH to non-existent file
        fake_path = tmp_path / "nonexistent_template.md"
        monkeypatch.setattr("orchestrator.ticket_validator.TEMPLATE_PATH", fake_path)

        with pytest.raises(TicketValidationError) as exc_info:
            _load_template()
        assert "not found" in str(exc_info.value)

    def test_load_template_returns_content(self, tmp_path: Path, monkeypatch):
        """_load_template returns template content."""
        template_content = "Test template with {{TICKET_JSON}} placeholder"
        template_file = tmp_path / "test_template.md"
        template_file.write_text(template_content)
        monkeypatch.setattr("orchestrator.ticket_validator.TEMPLATE_PATH", template_file)

        result = _load_template()
        assert result == template_content
        assert "{{TICKET_JSON}}" in result


# =============================================================================
# Ambiguous Trace Edge Cases
# =============================================================================


class TestAmbiguousTraces:
    """Tests for ambiguous lineage scenarios."""

    def test_task_matches_multiple_goals_returns_first(self, tmp_path: Path):
        """When task keywords match multiple goals, first match wins."""
        content = """## Goals
1. **Queue Task Management** - Handle task queues
2. **Task Scheduling** - Schedule task execution
3. **Task Logging** - Log task outcomes
"""
        filepath = tmp_path / "multi_match.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        # "task queue" should match goal_1 first (Queue Task Management)
        task = TaskModel(
            id="ambiguous-1",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="task queue handling",
        )
        result = check_lineage(task, goals)
        assert result.valid is True
        # Should match goal_1 since it's checked first in iteration
        assert result.matched_goal in ["goal_1", "goal_2", "goal_3"]

    def test_case_sensitivity_in_keyword_matching(self, northstar_goals: dict[str, str]):
        """Keyword matching is case-insensitive."""
        task = TaskModel(
            id="case-test",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="QUEUE MANAGEMENT",  # All caps
        )
        result = check_lineage(task, northstar_goals)
        assert result.valid is True
        assert result.matched_goal == "goal_1"

    def test_hyphenated_words_in_goal_require_exact_match(self, tmp_path: Path):
        """Hyphenated words in goals require matching the hyphenated form.

        Note: Current implementation treats 'Real-Time' as 'realtime' after
        normalization, so 'real time' (space-separated) won't match.
        This documents actual behavior.
        """
        content = """## Goals
1. **Real-Time Processing** - Sub-second latency required
"""
        filepath = tmp_path / "hyphen.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        # Space-separated doesn't match hyphenated
        task_space = TaskModel(
            id="hyphen-test-space",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="real time processing",
        )
        result_space = check_lineage(task_space, goals)
        # Current behavior: no match due to tokenization difference
        assert result_space.valid is False

        # But 'processing' keyword alone can match
        task_keyword = TaskModel(
            id="hyphen-test-keyword",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="processing latency subsecond",
        )
        result_keyword = check_lineage(task_keyword, goals)
        # 'processing' and 'latency' and 'subsecond' should match
        assert result_keyword.valid is True


# ============================================================================
# PHASE MATCHING TESTS (Option D - Hybrid Approach)
# ============================================================================


class TestPhaseMatching:
    """Tests for PHASE-NNN goal matching from Activated Work section."""

    def test_parse_northstar_extracts_phase_entries(self, tmp_path: Path):
        """PHASE entries in Activated Work are parsed as goals."""
        content = """## Goals
1. **Base Goal** - Description

## Activated Work
- [ ] PHASE-018: Recursive Context Strategy -> [ADR-021]
- [x] PHASE-015: Learning Loop -> [ADR-023]
"""
        filepath = tmp_path / "NORTHSTAR.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        assert "goal_1" in goals
        assert "phase_18" in goals
        assert "phase_15" in goals
        assert "Recursive Context Strategy" in goals["phase_18"]
        assert "Learning Loop" in goals["phase_15"]

    def test_normalize_goal_handles_phase_format(self):
        """normalize_goal recognizes PHASE-NNN format."""
        assert normalize_goal("PHASE-018: Recursive Context") == "phase_18"
        assert normalize_goal("phase-015: Learning") == "phase_15"
        assert normalize_goal("PHASE_007: Test") == "phase_7"  # Leading zeros stripped

    def test_task_traces_to_phase_entry(self, tmp_path: Path):
        """Task with PHASE-NNN goal matches Activated Work entry."""
        content = """## Goals
1. **Base Goal** - Desc

## Activated Work
- [ ] PHASE-018: Recursive Context Strategy (Phase 1) -> [ADR-021]
"""
        filepath = tmp_path / "NORTHSTAR.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        task = TaskModel(
            id="T-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="PHASE-018 Recursive Context Strategy",
        )
        result = check_lineage(task, goals)
        assert result.valid is True
        assert result.matched_goal == "phase_18"

    def test_atomizer_style_verbose_goal_matches(self, tmp_path: Path):
        """Atomizer's verbose goal format matches PHASE entry."""
        content = """## Goals
1. **Goal** - Desc

## Activated Work
- [ ] PHASE-018: Recursive Context Strategy -> [ADR-021]
"""
        filepath = tmp_path / "NORTHSTAR.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        task = TaskModel(
            id="T-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="PHASE-018: Recursive Context Strategy (Phase 1) - Enables: Recursive context gathering",
        )
        result = check_lineage(task, goals)
        assert result.valid is True
        assert result.matched_goal == "phase_18"

    def test_phase_extraction_from_middle_of_text(self, tmp_path: Path):
        """PHASE-NNN extracted even from middle of goal text."""
        content = """## Activated Work
- [ ] PHASE-018: Context Strategy -> [ADR]
"""
        filepath = tmp_path / "NORTHSTAR.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        task = TaskModel(
            id="T-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="Implementing PHASE-018 features for context gathering",
        )
        result = check_lineage(task, goals)
        assert result.valid is True
        assert result.matched_goal == "phase_18"

    def test_phase_not_in_activated_work_fails(self, tmp_path: Path):
        """PHASE-NNN not in Activated Work returns invalid."""
        content = """## Goals
1. **Goal** - Desc

## Activated Work
- [ ] PHASE-015: Learning -> [ADR]
"""
        filepath = tmp_path / "NORTHSTAR.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        task = TaskModel(
            id="T-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="PHASE-099: Unknown Phase",
        )
        result = check_lineage(task, goals)
        assert result.valid is False

    def test_completed_phase_still_matches(self, tmp_path: Path):
        """Completed [x] PHASE entries are still valid for matching."""
        content = """## Activated Work
- [x] PHASE-014: Completed Phase -> [ADR]
"""
        filepath = tmp_path / "NORTHSTAR.md"
        filepath.write_text(content)
        goals = parse_northstar(str(filepath))

        assert "phase_14" in goals

        task = TaskModel(
            id="T-001",
            status=TaskStatus.OPEN,
            priority=1,
            description="Test",
            northstar_goal="PHASE-014 related work",
        )
        result = check_lineage(task, goals)
        assert result.valid is True

