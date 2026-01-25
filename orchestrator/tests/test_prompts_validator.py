"""Comprehensive tests for prompts.py and validator.py modules.

Tests cover:
- Prompt template registry and retrieval
- Template variable substitution
- Validation of queue.json files
- Error handling for edge cases
"""

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from orchestrator.prompts import (
    TEMPLATES,
    PromptTemplate,
    TemplateNotFoundError,
    get_prompt,
)
from orchestrator.validator import validate_queue
from orchestrator.models import QueueModel, TaskModel, TaskStatus


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def valid_task_data() -> dict[str, Any]:
    """Minimal valid task data."""
    return {
        "id": "task-001",
        "status": "open",
        "priority": 1,
        "description": "Implement feature X",
        "northstar_goal": "Goal: Deliver MVP",
    }


@pytest.fixture
def valid_queue_data(valid_task_data: dict[str, Any]) -> dict[str, Any]:
    """Minimal valid queue with one task."""
    return {"tasks": [valid_task_data]}


@pytest.fixture
def queue_file(valid_queue_data: dict[str, Any]) -> Path:
    """Create a temporary valid queue.json file."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as f:
        json.dump(valid_queue_data, f)
        return Path(f.name)


@pytest.fixture
def empty_queue_file() -> Path:
    """Create a temporary empty queue.json file."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as f:
        json.dump({"tasks": []}, f)
        return Path(f.name)


# =============================================================================
# PROMPT TEMPLATE TESTS
# =============================================================================


class TestPromptTemplateRegistry:
    """Tests for the TEMPLATES registry."""

    def test_all_expected_templates_exist(self):
        """Verify all documented templates are registered."""
        expected = {"tdd_worker", "qa_review", "strategic_filter", "memory_update"}
        assert set(TEMPLATES.keys()) == expected

    def test_templates_are_prompt_template_instances(self):
        """Each template should be a PromptTemplate dataclass instance."""
        for name, template in TEMPLATES.items():
            assert isinstance(template, PromptTemplate), f"{name} is not PromptTemplate"

    def test_templates_have_required_fields(self):
        """Each template must have name, system_prompt, and user_prompt_template."""
        for name, template in TEMPLATES.items():
            assert template.name == name, f"Template name mismatch: {template.name} != {name}"
            assert template.system_prompt, f"{name} has empty system_prompt"
            assert template.user_prompt_template, f"{name} has empty user_prompt_template"

    def test_template_names_match_keys(self):
        """Template.name should match its registry key."""
        for key, template in TEMPLATES.items():
            assert key == template.name, f"Key '{key}' != template.name '{template.name}'"


class TestGetPrompt:
    """Tests for get_prompt function."""

    @pytest.mark.parametrize("template_name", list(TEMPLATES.keys()))
    def test_get_prompt_returns_correct_template(self, template_name: str):
        """get_prompt should return the correct template for valid names.

        Note: Uses equality (==) not identity (is) because get_prompt()
        loads from MD files, creating new PromptTemplate objects.
        """
        result = get_prompt(template_name)
        assert result.name == template_name
        # Compare by name - content may differ between MD file and TEMPLATES fallback
        assert result.name == TEMPLATES[template_name].name

    def test_get_prompt_unknown_template_raises(self):
        """get_prompt should raise TemplateNotFoundError for unknown templates."""
        with pytest.raises(TemplateNotFoundError) as exc_info:
            get_prompt("nonexistent_template")
        assert "nonexistent_template" in str(exc_info.value)
        assert "Valid:" in str(exc_info.value)

    def test_get_prompt_error_lists_valid_templates(self):
        """Error message should list all valid template names."""
        with pytest.raises(TemplateNotFoundError) as exc_info:
            get_prompt("invalid")
        error_msg = str(exc_info.value)
        for valid_name in TEMPLATES.keys():
            assert valid_name in error_msg, f"'{valid_name}' not in error message"

    def test_get_prompt_empty_string_raises(self):
        """Empty string should raise TemplateNotFoundError."""
        with pytest.raises(TemplateNotFoundError):
            get_prompt("")

    def test_get_prompt_case_sensitive(self):
        """Template names are case-sensitive."""
        with pytest.raises(TemplateNotFoundError):
            get_prompt("TDD_WORKER")
        with pytest.raises(TemplateNotFoundError):
            get_prompt("Tdd_Worker")

    def test_get_prompt_whitespace_handling(self):
        """Whitespace in template name should raise error."""
        with pytest.raises(TemplateNotFoundError):
            get_prompt(" tdd_worker")
        with pytest.raises(TemplateNotFoundError):
            get_prompt("tdd_worker ")
        with pytest.raises(TemplateNotFoundError):
            get_prompt(" tdd_worker ")


class TestPromptTemplateVariableSubstitution:
    """Tests for template variable substitution."""

    def test_tdd_worker_substitution(self):
        """TDD worker template should substitute all variables."""
        template = get_prompt("tdd_worker")
        result = template.user_prompt_template.format(
            task_description="Build login form",
            target_file="auth.py",
            phase="green",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="- No external dependencies",
            pattern_examples="",  # Empty pattern examples
            code="def login(): pass",
            test_results="All tests passed",
            previous_error="",
            enriched_context="",
            modification_anchor="",  # Empty for non-WIRE tasks
        )
        assert "Build login form" in result
        assert "def login(): pass" in result
        assert "All tests passed" in result
        assert "No external dependencies" in result

    def test_qa_review_substitution(self):
        """QA review template should substitute all variables."""
        template = get_prompt("qa_review")
        result = template.user_prompt_template.format(
            code="def vulnerable(): eval(input())",
            test_results="1 passed",
            task_description="Security review",
            integration_context="Integration context here",
        )
        assert "eval(input())" in result
        assert "1 passed" in result
        assert "Security review" in result

    def test_strategic_filter_substitution(self):
        """Strategic filter template should substitute all variables."""
        template = get_prompt("strategic_filter")
        result = template.user_prompt_template.format(
            task_description="Add analytics",
            files_changed="analytics.py, events.py",
            work_summary="Implemented event tracking",
            northstar="Ship MVP by Q1",
            current_phase="Phase 1",
            roadmap_context="Phase 1: Core features",
        )
        assert "Add analytics" in result
        assert "Ship MVP by Q1" in result
        assert "Phase 1: Core features" in result

    def test_memory_update_substitution(self):
        """Memory update template should substitute all variables."""
        template = get_prompt("memory_update")
        result = template.user_prompt_template.format(
            session_context="Working on auth module",
            completed_tasks="Login, logout implemented",
            decisions="Using JWT for auth",
            verification_results="All claims verified (100% pass)",
        )
        assert "Working on auth module" in result
        assert "Login, logout implemented" in result
        assert "Using JWT for auth" in result

    def test_missing_variable_raises_key_error(self):
        """Missing template variable should raise KeyError."""
        template = get_prompt("tdd_worker")
        with pytest.raises(KeyError):
            template.user_prompt_template.format(
                task_description="Test",
                # missing: code, test_results
            )

    def test_extra_variables_ignored(self):
        """Extra variables should be silently ignored (str.format behavior)."""
        template = get_prompt("tdd_worker")
        result = template.user_prompt_template.format(
            task_description="Test",
            target_file="test_file.py",
            phase="green",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="",
            pattern_examples="",
            code="code",
            test_results="results",
            previous_error="",
            enriched_context="",
            modification_anchor="",  # Empty for non-WIRE tasks
            extra_variable="ignored",
        )
        assert "ignored" not in result

    def test_empty_string_substitution(self):
        """Empty strings should substitute correctly."""
        template = get_prompt("tdd_worker")
        result = template.user_prompt_template.format(
            task_description="",
            target_file="test_file.py",
            phase="green",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="",
            pattern_examples="",
            code="",
            test_results="",
            previous_error="",
            enriched_context="",
            modification_anchor="",  # Empty for non-WIRE tasks
        )
        assert "## Task" in result
        assert "## Current Code" in result

    def test_special_characters_in_substitution(self):
        """Special characters should pass through substitution unchanged."""
        template = get_prompt("tdd_worker")
        special = "Test with {braces} and $dollars and 'quotes' and \"double\""
        result = template.user_prompt_template.format(
            task_description=special,
            target_file="test_file.py",
            phase="green",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="",
            pattern_examples="",
            code="# Comment with unicode: 你好 🚀",
            test_results="Line1\nLine2\tTabbed",
            previous_error="",
            enriched_context="",
            modification_anchor="",  # Empty for non-WIRE tasks
        )
        # The special string should appear, but note that {braces} would need escaping
        # in a format string; this tests the result contains expected parts
        assert "你好 🚀" in result
        assert "Line1\nLine2\tTabbed" in result

    def test_multiline_substitution(self):
        """Multiline content should substitute correctly."""
        template = get_prompt("tdd_worker")
        multiline_code = """def function():
    '''Docstring'''
    return 42"""
        result = template.user_prompt_template.format(
            task_description="Multiline test",
            target_file="test_file.py",
            phase="green",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="",
            pattern_examples="",
            code=multiline_code,
            test_results="OK",
            previous_error="",
            enriched_context="",
            modification_anchor="",  # Empty for non-WIRE tasks
        )
        assert "def function():" in result
        assert "'''Docstring'''" in result
        assert "return 42" in result


class TestPromptTemplateContent:
    """Tests verifying template content is appropriate for its role."""

    def test_tdd_worker_mentions_tdd_workflow(self):
        """TDD worker system prompt should mention TDD principles."""
        template = get_prompt("tdd_worker")
        prompt = template.system_prompt.lower()
        assert "test" in prompt
        assert "tdd" in prompt or "test-driven" in prompt

    def test_qa_review_mentions_security(self):
        """QA review should mention security concerns."""
        template = get_prompt("qa_review")
        prompt = template.system_prompt.lower()
        assert "security" in prompt
        # New template uses "parameterized" instead of specific vulnerability names
        assert "parameterized" in prompt or "validation" in prompt or "sql" in prompt

    def test_qa_review_has_decision_format(self):
        """QA review should specify output format with decisions."""
        template = get_prompt("qa_review")
        assert "APPROVED" in template.system_prompt
        assert "REJECTED" in template.system_prompt

    def test_strategic_filter_mentions_northstar(self):
        """Strategic filter should reference NorthStar alignment."""
        template = get_prompt("strategic_filter")
        assert "NorthStar" in template.system_prompt or "northstar" in template.system_prompt.lower()

    def test_memory_update_mentions_summarization(self):
        """Memory update should mention summarization or context."""
        template = get_prompt("memory_update")
        prompt = template.system_prompt.lower()
        assert "summarize" in prompt or "summary" in prompt or "context" in prompt


# =============================================================================
# VALIDATOR TESTS
# =============================================================================


class TestValidateQueueBasic:
    """Basic tests for validate_queue function."""

    def test_validate_valid_queue(self, queue_file: Path):
        """Valid queue file should parse without errors."""
        result = validate_queue(queue_file)
        assert isinstance(result, QueueModel)
        assert len(result.tasks) == 1
        assert result.tasks[0].id == "task-001"

    def test_validate_empty_queue(self, empty_queue_file: Path):
        """Empty task list should be valid."""
        result = validate_queue(empty_queue_file)
        assert isinstance(result, QueueModel)
        assert len(result.tasks) == 0

    def test_validate_accepts_path_string(self, queue_file: Path):
        """validate_queue should accept string paths."""
        result = validate_queue(str(queue_file))
        assert isinstance(result, QueueModel)

    def test_validate_accepts_path_object(self, queue_file: Path):
        """validate_queue should accept Path objects."""
        result = validate_queue(queue_file)
        assert isinstance(result, QueueModel)


class TestValidateQueueFileErrors:
    """Tests for file-related errors in validate_queue."""

    def test_nonexistent_file_raises_file_not_found(self):
        """Non-existent file should raise FileNotFoundError."""
        with pytest.raises(FileNotFoundError) as exc_info:
            validate_queue("/nonexistent/path/queue.json")
        assert "Queue file not found" in str(exc_info.value)

    def test_malformed_json_raises_decode_error(self):
        """Malformed JSON should raise JSONDecodeError."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            f.write("{invalid json}")
            path = Path(f.name)

        with pytest.raises(json.JSONDecodeError):
            validate_queue(path)

    def test_empty_file_raises_decode_error(self):
        """Empty file should raise JSONDecodeError."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            # Write nothing
            path = Path(f.name)

        with pytest.raises(json.JSONDecodeError):
            validate_queue(path)


class TestValidateQueueSchemaErrors:
    """Tests for schema validation errors."""

    def test_missing_tasks_key_uses_default_empty_list(self):
        """Missing 'tasks' key uses default_factory (empty list)."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"not_tasks": []}, f)
            path = Path(f.name)

        # QueueModel has default_factory for tasks, so missing key = empty list
        result = validate_queue(path)
        assert result.tasks == []

    def test_missing_required_task_field_raises(self):
        """Task missing required field should raise ValidationError."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(
                {
                    "tasks": [
                        {
                            "id": "task-001",
                            "status": "open",
                            "priority": 1,
                            # missing: description, northstar_goal
                        }
                    ]
                },
                f,
            )
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        errors = exc_info.value.errors()
        field_names = [e["loc"][-1] for e in errors]
        assert "description" in field_names or "northstar_goal" in field_names

    def test_invalid_status_raises_validation_error(self):
        """Invalid task status should raise ValidationError."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(
                {
                    "tasks": [
                        {
                            "id": "task-001",
                            "status": "invalid_status",
                            "priority": 1,
                            "description": "Test",
                            "northstar_goal": "Goal",
                        }
                    ]
                },
                f,
            )
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        assert "status" in str(exc_info.value).lower()

    @pytest.mark.parametrize(
        "status",
        ["open", "in_progress", "review", "complete", "blocked", "cancelled", "pending_replan", "pending_parent"],
    )
    def test_all_valid_statuses_accepted(self, status: str, valid_task_data: dict[str, Any]):
        """All defined TaskStatus values should be accepted."""
        valid_task_data["status"] = status
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[0].status == TaskStatus(status)

    def test_priority_must_be_integer(self, valid_task_data: dict[str, Any]):
        """Priority must be an integer."""
        valid_task_data["priority"] = "high"  # String instead of int
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        with pytest.raises(ValidationError):
            validate_queue(path)


class TestValidateQueueDuplicateIds:
    """Tests for duplicate task ID detection."""

    def test_duplicate_task_ids_raises_error(self, valid_task_data: dict[str, Any]):
        """Duplicate task IDs should raise ValidationError."""
        task1 = valid_task_data.copy()
        task2 = valid_task_data.copy()
        task2["description"] = "Different task, same ID"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [task1, task2]}, f)
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        assert "Duplicate task ID" in str(exc_info.value)
        assert "task-001" in str(exc_info.value)

    def test_unique_task_ids_accepted(self, valid_task_data: dict[str, Any]):
        """Unique task IDs should be accepted."""
        task1 = valid_task_data.copy()
        task2 = valid_task_data.copy()
        task2["id"] = "task-002"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [task1, task2]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert len(result.tasks) == 2
        assert {t.id for t in result.tasks} == {"task-001", "task-002"}


class TestValidateQueueDependencies:
    """Tests for dependency validation."""

    def test_valid_dependency_accepted(self, valid_task_data: dict[str, Any]):
        """Valid dependency reference should be accepted."""
        task1 = valid_task_data.copy()
        task2 = valid_task_data.copy()
        task2["id"] = "task-002"
        task2["dependencies"] = ["task-001"]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [task1, task2]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[1].dependencies == ["task-001"]

    def test_orphan_dependency_raises_error(self, valid_task_data: dict[str, Any]):
        """Dependency on non-existent task should raise error."""
        valid_task_data["dependencies"] = ["nonexistent-task"]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        assert "non-existent task" in str(exc_info.value)
        assert "nonexistent-task" in str(exc_info.value)

    def test_self_dependency_raises_error(self, valid_task_data: dict[str, Any]):
        """Task depending on itself should raise circular dependency error."""
        valid_task_data["dependencies"] = ["task-001"]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        assert "Circular dependency" in str(exc_info.value)


class TestValidateQueueCircularDependencies:
    """Tests for circular dependency detection."""

    def test_two_task_cycle_detected(self, valid_task_data: dict[str, Any]):
        """A -> B -> A cycle should be detected."""
        task1 = valid_task_data.copy()
        task1["dependencies"] = ["task-002"]
        task2 = valid_task_data.copy()
        task2["id"] = "task-002"
        task2["dependencies"] = ["task-001"]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [task1, task2]}, f)
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        assert "Circular dependency" in str(exc_info.value)

    def test_three_task_cycle_detected(self, valid_task_data: dict[str, Any]):
        """A -> B -> C -> A cycle should be detected."""
        task1 = valid_task_data.copy()
        task1["dependencies"] = ["task-003"]
        task2 = valid_task_data.copy()
        task2["id"] = "task-002"
        task2["dependencies"] = ["task-001"]
        task3 = valid_task_data.copy()
        task3["id"] = "task-003"
        task3["dependencies"] = ["task-002"]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [task1, task2, task3]}, f)
            path = Path(f.name)

        with pytest.raises(ValidationError) as exc_info:
            validate_queue(path)
        assert "Circular dependency" in str(exc_info.value)

    def test_diamond_dependency_no_cycle(self, valid_task_data: dict[str, Any]):
        """Diamond pattern (A -> B, A -> C, B -> D, C -> D) should be valid."""
        task_a = valid_task_data.copy()
        task_a["id"] = "A"
        task_a["dependencies"] = []

        task_b = valid_task_data.copy()
        task_b["id"] = "B"
        task_b["dependencies"] = ["A"]

        task_c = valid_task_data.copy()
        task_c["id"] = "C"
        task_c["dependencies"] = ["A"]

        task_d = valid_task_data.copy()
        task_d["id"] = "D"
        task_d["dependencies"] = ["B", "C"]

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [task_a, task_b, task_c, task_d]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert len(result.tasks) == 4

    def test_long_chain_no_cycle(self, valid_task_data: dict[str, Any]):
        """Long chain without cycle should be valid."""
        tasks = []
        for i in range(10):
            task = valid_task_data.copy()
            task["id"] = f"task-{i:03d}"
            task["dependencies"] = [f"task-{i-1:03d}"] if i > 0 else []
            tasks.append(task)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": tasks}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert len(result.tasks) == 10


class TestValidateQueueOptionalFields:
    """Tests for optional field handling."""

    def test_optional_fields_have_defaults(self, valid_task_data: dict[str, Any]):
        """Optional fields should have sensible defaults."""
        # Remove optional fields
        for key in ["dependencies", "success_definition", "files", "source_file", "source_hash"]:
            valid_task_data.pop(key, None)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        task = result.tasks[0]
        assert task.dependencies == []
        assert task.success_definition == ""
        assert task.files == []
        assert task.source_file is None
        assert task.source_hash is None

    def test_source_file_and_hash_accepted(self, valid_task_data: dict[str, Any]):
        """source_file and source_hash should be accepted when provided."""
        valid_task_data["source_file"] = "SSoT/UserStories/US-001.md"
        valid_task_data["source_hash"] = "abc123def456"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[0].source_file == "SSoT/UserStories/US-001.md"
        assert result.tasks[0].source_hash == "abc123def456"


class TestValidateQueueEdgeCases:
    """Edge case tests for validate_queue."""

    def test_unicode_in_task_fields(self, valid_task_data: dict[str, Any]):
        """Unicode characters should be handled correctly."""
        valid_task_data["description"] = "实现功能 🚀 Ümläut"
        valid_task_data["northstar_goal"] = "目标: 🎯 Deliver"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f, ensure_ascii=False)
            path = Path(f.name)

        result = validate_queue(path)
        assert "🚀" in result.tasks[0].description
        assert "🎯" in result.tasks[0].northstar_goal

    def test_very_long_description(self, valid_task_data: dict[str, Any]):
        """Very long descriptions should be accepted."""
        valid_task_data["description"] = "A" * 10000

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert len(result.tasks[0].description) == 10000

    def test_special_characters_in_id(self, valid_task_data: dict[str, Any]):
        """Special characters in task ID should be accepted."""
        valid_task_data["id"] = "task-with-dashes_and_underscores.and.dots"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[0].id == "task-with-dashes_and_underscores.and.dots"

    def test_negative_priority_accepted(self, valid_task_data: dict[str, Any]):
        """Negative priority values should be accepted."""
        valid_task_data["priority"] = -1

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[0].priority == -1

    def test_zero_priority_accepted(self, valid_task_data: dict[str, Any]):
        """Zero priority should be accepted."""
        valid_task_data["priority"] = 0

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[0].priority == 0

    def test_large_priority_accepted(self, valid_task_data: dict[str, Any]):
        """Very large priority should be accepted."""
        valid_task_data["priority"] = 999999

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"tasks": [valid_task_data]}, f)
            path = Path(f.name)

        result = validate_queue(path)
        assert result.tasks[0].priority == 999999


class TestPromptTemplateDataclass:
    """Tests for PromptTemplate dataclass behavior."""

    def test_prompt_template_equality(self):
        """Two PromptTemplates with same data should be equal."""
        t1 = PromptTemplate(name="test", system_prompt="sys", user_prompt_template="user")
        t2 = PromptTemplate(name="test", system_prompt="sys", user_prompt_template="user")
        assert t1 == t2

    def test_prompt_template_inequality(self):
        """PromptTemplates with different data should not be equal."""
        t1 = PromptTemplate(name="test1", system_prompt="sys", user_prompt_template="user")
        t2 = PromptTemplate(name="test2", system_prompt="sys", user_prompt_template="user")
        assert t1 != t2

    def test_prompt_template_hashable(self):
        """PromptTemplate should not be hashable (mutable dataclass)."""
        t = PromptTemplate(name="test", system_prompt="sys", user_prompt_template="user")
        # By default, dataclasses without frozen=True are not hashable
        # This is expected behavior
        with pytest.raises(TypeError):
            hash(t)


class TestTemplateNotFoundError:
    """Tests for TemplateNotFoundError exception."""

    def test_exception_message(self):
        """TemplateNotFoundError should preserve message."""
        err = TemplateNotFoundError("custom message")
        assert str(err) == "custom message"

    def test_exception_inheritance(self):
        """TemplateNotFoundError should inherit from Exception."""
        assert issubclass(TemplateNotFoundError, Exception)

    def test_exception_can_be_raised_and_caught(self):
        """TemplateNotFoundError should be catchable."""
        with pytest.raises(TemplateNotFoundError):
            raise TemplateNotFoundError("test")
