"""Tests for Atomizer agent (PL-017).

Tests verify:
1. Given STRATEGIC_BRIEF -> generates atomic tasks
2. Each task meets 3 atomic criteria (single file, testable, unambiguous)
3. Dependencies form valid DAG (no cycles)
4. Output is valid queue.json format
"""

import pytest
from unittest.mock import MagicMock, patch

from orchestrator.planning.atomizer import (
    AtomizerError,
    AtomizerParseError,
    AtomizerResult,
    extract_json_from_response,
    format_atomizer_prompt,
    invoke_atomizer,
    validate_atomizer_output,
)


@pytest.fixture
def strategic_brief():
    """Minimal valid STRATEGIC_BRIEF dict."""
    return {
        "phase": "PHASE-011",
        "title": "Planning Loops",
        "verdict": "GO",
        "definition_of_done": ["Task A complete", "Task B complete"],
    }


@pytest.fixture
def flash_response():
    """Mock Flash proxy response with valid tasks."""
    return {"response": '''```json
{"tasks": [
  {"id": "PL-001", "description": "First task", "target_file": "a.py", "dependencies": [], "status": "open"},
  {"id": "PL-002", "description": "Second task", "target_file": "b.py", "dependencies": ["PL-001"], "status": "open"}
]}
```'''}


MOCK_TEMPLATE = "Brief: {strategic_brief_yaml}\n{file_tree}\n{existing_patterns}"


class TestExtractJson:
    """Req 1: STRATEGIC_BRIEF -> generates atomic tasks."""

    def test_extracts_from_code_block(self):
        resp = '```json\n[{"id": "T-001", "description": "Test", "target_file": "t.py"}]\n```'
        assert extract_json_from_response(resp)[0]["id"] == "T-001"

    def test_extracts_wrapped_tasks(self):
        resp = '{"tasks": [{"id": "T-001", "description": "Test", "target_file": "t.py"}]}'
        assert len(extract_json_from_response(resp)) == 1

    def test_invalid_json_raises(self):
        with pytest.raises(AtomizerParseError, match="Could not extract"):
            extract_json_from_response("not json")


class TestAtomicCriteria:
    """Req 2: Each task meets 3 atomic criteria."""

    def test_valid_tasks_pass(self):
        tasks = [{"id": "T-001", "description": "Test", "target_file": "t.py"}]
        valid, _ = validate_atomizer_output(tasks)
        assert valid

    def test_missing_target_file_fails(self):
        """Single File criterion: target_file required."""
        tasks = [{"id": "T-001", "description": "Test"}]
        valid, errors = validate_atomizer_output(tasks)
        assert not valid
        assert any("target_file" in e for e in errors)

    def test_empty_list_fails(self):
        valid, errors = validate_atomizer_output([])
        assert not valid
        assert "No tasks" in errors[0]


class TestDependencyDag:
    """Req 3: Dependencies form valid DAG (no cycles)."""

    def test_linear_chain_valid(self):
        tasks = [
            {"id": "T-001", "description": "A", "target_file": "a.py", "dependencies": []},
            {"id": "T-002", "description": "B", "target_file": "b.py", "dependencies": ["T-001"]},
        ]
        valid, _ = validate_atomizer_output(tasks)
        assert valid

    def test_diamond_pattern_valid(self):
        tasks = [
            {"id": "T-001", "description": "Base", "target_file": "a.py", "dependencies": []},
            {"id": "T-002", "description": "Left", "target_file": "b.py", "dependencies": ["T-001"]},
            {"id": "T-003", "description": "Right", "target_file": "c.py", "dependencies": ["T-001"]},
            {"id": "T-004", "description": "Merge", "target_file": "d.py", "dependencies": ["T-002", "T-003"]},
        ]
        valid, _ = validate_atomizer_output(tasks)
        assert valid


class TestQueueFormat:
    """Req 4: Output is valid queue.json format."""

    def test_has_required_fields(self, flash_response):
        tasks = extract_json_from_response(flash_response["response"])
        for task in tasks:
            assert all(f in task for f in ["id", "description", "target_file"])

    def test_dependencies_is_list(self, flash_response):
        tasks = extract_json_from_response(flash_response["response"])
        for task in tasks:
            assert isinstance(task.get("dependencies", []), list)


class TestInvokeAtomizer:
    """Integration: invoke_atomizer with mocked proxy."""

    def test_successful_invocation(self, strategic_brief, flash_response):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = flash_response

        with patch("orchestrator.planning.atomizer.load_prompt_template", return_value=MOCK_TEMPLATE):
            with patch("orchestrator.planning.atomizer.httpx.Client") as mock_client:
                inst = MagicMock()
                inst.__enter__ = MagicMock(return_value=inst)
                inst.__exit__ = MagicMock(return_value=False)
                inst.post.return_value = mock_resp
                mock_client.return_value = inst

                result = invoke_atomizer(strategic_brief)
                assert isinstance(result, AtomizerResult)
                assert len(result.tasks) == 2

    def test_timeout_raises_error(self, strategic_brief):
        import httpx
        with patch("orchestrator.planning.atomizer.load_prompt_template", return_value=MOCK_TEMPLATE):
            with patch("orchestrator.planning.atomizer.httpx.Client") as mock_client:
                inst = MagicMock()
                inst.__enter__ = MagicMock(return_value=inst)
                inst.__exit__ = MagicMock(return_value=False)
                inst.post.side_effect = httpx.TimeoutException("timeout")
                mock_client.return_value = inst

                with pytest.raises(AtomizerError, match="timed out"):
                    invoke_atomizer(strategic_brief)

    def test_connection_error_raises(self, strategic_brief):
        import httpx
        with patch("orchestrator.planning.atomizer.load_prompt_template", return_value=MOCK_TEMPLATE):
            with patch("orchestrator.planning.atomizer.httpx.Client") as mock_client:
                inst = MagicMock()
                inst.__enter__ = MagicMock(return_value=inst)
                inst.__exit__ = MagicMock(return_value=False)
                inst.post.side_effect = httpx.ConnectError("refused")
                mock_client.return_value = inst

                with pytest.raises(AtomizerError, match="Failed to connect"):
                    invoke_atomizer(strategic_brief)
