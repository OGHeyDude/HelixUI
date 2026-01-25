import pytest
from orchestrator.prompts import get_prompt
from orchestrator.dispatcher import ModelDispatcher
from unittest.mock import MagicMock, patch

def test_tdd_worker_template_has_previous_error_placeholder():
    """Verify that tdd_worker template now includes {previous_error}."""
    template = get_prompt("tdd_worker")
    assert "{previous_error}" in template.user_prompt_template

def test_prompt_formatting_with_previous_error():
    """Verify that the template formats correctly with previous_error."""
    template = get_prompt("tdd_worker")
    prompt_vars = {
        "task_description": "test task",
        "target_file": "test.py",
        "phase": "green",
        "strategy": "incremental",  # ADR-000 strategy field
        "strategy_hints": "",  # ADR-000 strategy hints
        "constraints": "",
        "pattern_examples": "",
        "code": "print('hi')",
        "test_results": "failed",
        "previous_error": "SyntaxError",
        "enriched_context": "Context: module is for CLI operations",
        "modification_anchor": "",  # Empty for non-WIRE tasks
    }
    formatted = template.user_prompt_template.format(**prompt_vars)
    assert "SyntaxError" in formatted
    assert "test task" in formatted

def test_prompt_formatting_empty_previous_error():
    """Verify that the template formats correctly with empty previous_error."""
    template = get_prompt("tdd_worker")
    prompt_vars = {
        "task_description": "test task",
        "target_file": "test.py",
        "phase": "green",
        "strategy": "incremental",  # ADR-000 strategy field
        "strategy_hints": "",  # ADR-000 strategy hints
        "constraints": "",
        "pattern_examples": "",
        "code": "print('hi')",
        "test_results": "failed",
        "previous_error": "",
        "enriched_context": "",
        "modification_anchor": "",  # Empty for non-WIRE tasks
    }
    formatted = template.user_prompt_template.format(**prompt_vars)
    assert "test task" in formatted
    # Should not have Previous Error header if empty (depending on implementation)
    # Our implementation in tdd_cycle adds the header, but here we just check it formats.

@patch("httpx.Client")
def test_dispatcher_fails_if_previous_error_missing(mock_client):
    """Verify that dispatcher fails if previous_error is not provided in prompt_vars."""
    dispatcher = ModelDispatcher(check_health=False)
    prompt_vars = {
        "task_description": "test task",
        "target_file": "test.py",
        "phase": "green",
        "strategy": "incremental",  # ADR-000 strategy field
        "strategy_hints": "",  # ADR-000 strategy hints
        "constraints": "",
        "pattern_examples": "",
        "code": "print('hi')",
        "test_results": "failed",
        "enriched_context": "Context: test module",
        "modification_anchor": "",  # Required variable
        # "previous_error" is missing
    }
    result = dispatcher.send_request("tdd_worker", prompt_vars)
    assert not result.success
    assert "Missing prompt variable: 'previous_error'" in result.error

def test_template_registry_all_keys_in_tdd_worker():
    """Check all required keys are present for tdd_worker."""
    template = get_prompt("tdd_worker")
    required_keys = ["task_description", "target_file", "phase", "code", "test_results", "previous_error", "enriched_context"]
    for key in required_keys:
        assert f"{{{key}}}" in template.user_prompt_template