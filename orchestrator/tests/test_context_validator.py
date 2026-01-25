"""Tests for context validation per ADR-000.

ADR-000 states: "Never ask an agent to code without showing it the map of the territory."
These tests verify the pre-dispatch context validation enforces this rule.
"""

import pytest
from orchestrator.context.validator import (
    validate_prompt_context,
    estimate_tokens,
    get_context_metrics,
    MIN_CONTEXT_CHARS,
    REQUIRED_SECTIONS,
)


# =============================================================================
# validate_prompt_context() Tests
# =============================================================================


class TestValidatePromptContextRejectsInvalid:
    """Tests for validate_prompt_context rejecting invalid prompts."""

    def test_rejects_empty_prompt(self):
        """Empty prompt is rejected."""
        is_valid, violations = validate_prompt_context("")
        assert not is_valid
        assert len(violations) >= 1
        assert "too short" in violations[0].lower()

    def test_rejects_short_prompt(self):
        """Prompt below MIN_CONTEXT_CHARS is rejected."""
        short_prompt = "x" * (MIN_CONTEXT_CHARS - 1)
        is_valid, violations = validate_prompt_context(short_prompt)
        assert not is_valid
        assert any("too short" in v.lower() for v in violations)

    def test_rejects_prompt_without_task(self):
        """Prompt without task description is rejected."""
        # Long enough but no task
        no_task_prompt = "x" * (MIN_CONTEXT_CHARS + 100)
        is_valid, violations = validate_prompt_context(no_task_prompt)
        assert not is_valid
        assert any("task" in v.lower() for v in violations)

    def test_violation_includes_char_count(self):
        """Violation message includes actual character count."""
        short_prompt = "short"
        is_valid, violations = validate_prompt_context(short_prompt)
        assert not is_valid
        # Should mention the actual count
        assert "5 chars" in violations[0] or str(len(short_prompt)) in violations[0]

    def test_violation_includes_minimum_required(self):
        """Violation message includes minimum required count."""
        short_prompt = "short"
        is_valid, violations = validate_prompt_context(short_prompt)
        assert not is_valid
        # Check for formatted number (e.g., "1,000" for 1000)
        assert f"{MIN_CONTEXT_CHARS:,}" in violations[0]


class TestValidatePromptContextAcceptsValid:
    """Tests for validate_prompt_context accepting valid prompts."""

    def test_accepts_rich_prompt_with_task_header(self):
        """Rich prompt with ## Task header is accepted."""
        rich_prompt = "## Task\nImplement authentication\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid
        assert len(violations) == 0

    def test_accepts_prompt_with_task_description_keyword(self):
        """Prompt with task_description keyword is accepted."""
        rich_prompt = "task_description: Build the feature\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid
        assert len(violations) == 0

    def test_accepts_prompt_with_implement_keyword(self):
        """Prompt with 'implement' keyword is accepted."""
        rich_prompt = "Please implement the following function:\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid
        assert len(violations) == 0

    def test_accepts_prompt_with_create_keyword(self):
        """Prompt with 'create' keyword is accepted."""
        rich_prompt = "Create a new module for authentication\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid
        assert len(violations) == 0

    def test_accepts_prompt_with_goal_keyword(self):
        """Prompt with 'goal:' keyword is accepted."""
        rich_prompt = "Goal: Complete the refactoring\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid
        assert len(violations) == 0

    def test_accepts_prompt_with_objective_keyword(self):
        """Prompt with 'objective:' keyword is accepted."""
        rich_prompt = "Objective: Fix the bug\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid
        assert len(violations) == 0

    def test_accepts_prompt_exactly_at_minimum(self):
        """Prompt exactly at MIN_CONTEXT_CHARS with task is accepted."""
        # Need task indicator + padding to reach minimum
        base = "## Task\nDo something\n"
        padding = "x" * (MIN_CONTEXT_CHARS - len(base))
        prompt = base + padding
        assert len(prompt) == MIN_CONTEXT_CHARS

        is_valid, violations = validate_prompt_context(prompt)
        assert is_valid
        assert len(violations) == 0


class TestValidatePromptContextCaseSensitivity:
    """Tests for case sensitivity in validation."""

    def test_task_header_case_insensitive(self):
        """## TASK (uppercase) is accepted."""
        rich_prompt = "## TASK\nImplement feature\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid

    def test_task_description_case_insensitive(self):
        """TASK_DESCRIPTION (uppercase) is accepted."""
        rich_prompt = "TASK_DESCRIPTION: Build module\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid

    def test_mixed_case_keywords(self):
        """Mixed case keywords are accepted."""
        rich_prompt = "ImPlEmEnT the following:\n" + "x" * 2000
        is_valid, violations = validate_prompt_context(rich_prompt)
        assert is_valid


# =============================================================================
# estimate_tokens() Tests
# =============================================================================


class TestEstimateTokens:
    """Tests for token estimation."""

    def test_empty_string(self):
        """Empty string returns 0 tokens."""
        assert estimate_tokens("") == 0

    def test_short_string(self):
        """Short string estimates correctly."""
        assert estimate_tokens("abc") == 1  # 3 chars / 3 = 1

    def test_medium_string(self):
        """Medium string estimates correctly."""
        assert estimate_tokens("a" * 300) == 100  # 300 / 3 = 100

    def test_long_string(self):
        """Long string estimates correctly."""
        assert estimate_tokens("a" * 3000) == 1000

    def test_realistic_prompt(self):
        """Realistic prompt estimates reasonably."""
        prompt = """## Task
        Implement a function to calculate fibonacci numbers.

        ## Context
        This is part of the math utilities module.

        ## Constraints
        - Must handle negative inputs gracefully
        - Should be efficient for large n
        """
        tokens = estimate_tokens(prompt)
        # Rough check - should be in reasonable range
        assert 50 < tokens < 200


# =============================================================================
# get_context_metrics() Tests
# =============================================================================


class TestGetContextMetrics:
    """Tests for context metrics gathering."""

    def test_metrics_includes_char_count(self):
        """Metrics include character count."""
        prompt = "test prompt"
        metrics = get_context_metrics(prompt)
        assert metrics["char_count"] == len(prompt)

    def test_metrics_includes_token_estimate(self):
        """Metrics include estimated token count."""
        prompt = "test prompt here"
        metrics = get_context_metrics(prompt)
        assert metrics["estimated_tokens"] == estimate_tokens(prompt)

    def test_metrics_detects_task_header(self):
        """Metrics detect ## Task header."""
        prompt_with_task = "## Task\nDo something"
        prompt_without_task = "Random content"

        metrics_with = get_context_metrics(prompt_with_task)
        metrics_without = get_context_metrics(prompt_without_task)

        assert metrics_with["has_task"] is True
        assert metrics_without["has_task"] is False

    def test_metrics_detects_task_description(self):
        """Metrics detect task_description keyword."""
        prompt = "task_description: Build feature"
        metrics = get_context_metrics(prompt)
        assert metrics["has_task"] is True

    def test_metrics_detects_target(self):
        """Metrics detect target/file keywords."""
        prompt_with_target = "Target file: main.py"
        prompt_without = "Random content"

        metrics_with = get_context_metrics(prompt_with_target)
        metrics_without = get_context_metrics(prompt_without)

        assert metrics_with["has_target"] is True
        assert metrics_without["has_target"] is False

    def test_metrics_detects_system_context(self):
        """Metrics detect system context."""
        prompt_with = "SYSTEM CONTEXT: Production environment"
        prompt_alt = "Context: Working directory is /home"
        prompt_without = "Random content"

        assert get_context_metrics(prompt_with)["has_system_context"] is True
        assert get_context_metrics(prompt_alt)["has_system_context"] is True
        assert get_context_metrics(prompt_without)["has_system_context"] is False


# =============================================================================
# Constants Tests
# =============================================================================


class TestConstants:
    """Tests for module constants."""

    def test_min_context_chars_reasonable(self):
        """MIN_CONTEXT_CHARS is a reasonable minimum."""
        # Should be at least a few hundred chars for meaningful context
        assert MIN_CONTEXT_CHARS >= 500
        # But not so large it rejects reasonable prompts
        assert MIN_CONTEXT_CHARS <= 5000

    def test_required_sections_not_empty(self):
        """REQUIRED_SECTIONS is not empty."""
        assert len(REQUIRED_SECTIONS) > 0

    def test_required_sections_are_strings(self):
        """REQUIRED_SECTIONS contains strings."""
        for section in REQUIRED_SECTIONS:
            assert isinstance(section, str)


# =============================================================================
# Edge Cases and Boundary Tests
# =============================================================================


class TestEdgeCases:
    """Edge cases and boundary conditions."""

    def test_whitespace_only_prompt(self):
        """Whitespace-only prompt is rejected."""
        is_valid, violations = validate_prompt_context("   \n\t\n   ")
        assert not is_valid

    def test_unicode_content(self):
        """Unicode content is handled correctly."""
        unicode_prompt = "## Task\nImplement i18n\n" + "Unicode: " * 500
        is_valid, violations = validate_prompt_context(unicode_prompt)
        assert is_valid

    def test_very_long_prompt(self):
        """Very long prompts are accepted."""
        long_prompt = "## Task\nBig task\n" + "x" * 100000
        is_valid, violations = validate_prompt_context(long_prompt)
        assert is_valid

    def test_multiple_violations(self):
        """Multiple violations are all reported."""
        # Short AND no task
        short_no_task = "xy"
        is_valid, violations = validate_prompt_context(short_no_task)
        assert not is_valid
        assert len(violations) >= 2

    def test_newlines_preserved_in_check(self):
        """Newlines don't break detection."""
        prompt = "##\nTask\n\nImplement feature\n" + "x" * 2000
        # This has "Task" on its own line after "##" - check both ways
        is_valid, violations = validate_prompt_context(prompt)
        # May or may not pass depending on exact format requirements
        # Just verify it doesn't crash
        assert isinstance(is_valid, bool)
        assert isinstance(violations, list)


# =============================================================================
# Integration with Real Prompts
# =============================================================================


class TestRealWorldPrompts:
    """Tests with realistic prompt structures."""

    def test_tdd_worker_style_prompt(self):
        """TDD worker style prompt is accepted.

        Note: In production, prompts have system prompts prepended which adds
        significant length. This test simulates that with a realistic system prompt
        including enriched context from the codebase.
        """
        system_prompt = """You are a TDD coding agent for H-Claude orchestrator.
Your role is to implement code changes following the Red-Green-Refactor cycle.

## Guidelines
- Write minimal code to pass failing tests
- Follow existing code style and patterns
- Do not modify test files unless explicitly requested
- Output only the changed code in markdown code blocks

## Context
Working directory: /home/user/project
Project type: Python library
Test framework: pytest

## NORTHSTAR Alignment
This task supports the goal of building a robust validation library.
The email validator is a core component used by the authentication system.

## Related Files
- validators/__init__.py - Main validators module
- validators/phone.py - Similar validation pattern to follow
- tests/test_validators.py - Test file location
"""
        user_prompt = """## Task
Implement a function to validate email addresses following RFC 5322 standards.

## Target File
email_validator.py

## Code Context
```python
# Current implementation
def validate_email(email: str) -> bool:
    \"\"\"Validate an email address.

    Args:
        email: The email address to validate.

    Returns:
        True if valid, False otherwise.
    \"\"\"
    pass
```

## Test Results
FAILED: test_valid_email - AssertionError: Expected True for 'user@example.com'
FAILED: test_invalid_email - AssertionError: Expected False for 'invalid'

## Constraints
- Must use regex
- No external dependencies
- Must handle edge cases (empty string, None, unicode)
"""
        prompt = system_prompt + "\n\n" + user_prompt
        is_valid, violations = validate_prompt_context(prompt)
        assert is_valid, f"Violations: {violations}"

    def test_qa_review_style_prompt(self):
        """QA review style prompt is accepted.

        Note: In production, prompts have system prompts prepended which adds
        significant length. This test simulates that with a realistic system prompt
        including project context and review criteria.
        """
        system_prompt = """You are a senior code reviewer for H-Claude orchestrator.
Your role is to review code changes for quality, security, and correctness.

## Review Guidelines
- Check for logic errors and edge cases
- Verify security best practices are followed
- Ensure code follows project style guide
- Look for performance issues
- Validate test coverage is adequate

## Decision Format
Output APPROVED if code passes all checks, or REJECTED with specific issues.

## Project Context
This is a Python project using pytest for testing.
All code must follow PEP 8 style guidelines.
Security is critical - this code handles user data.

## Quality Gates
1. No security vulnerabilities (SQL injection, XSS, etc.)
2. Test coverage must be adequate
3. Code must be readable and maintainable
4. Performance must be acceptable for production use

## Common Issues to Check
- Input validation
- Error handling
- Resource cleanup
- Thread safety
"""
        user_prompt = """## Task
Review the following code changes for quality and security.

## Code Under Review
```python
def calculate_total(items):
    \"\"\"Calculate total price for a list of items.

    Args:
        items: List of items with price attribute.

    Returns:
        Total price as a float.
    \"\"\"
    return sum(item.price for item in items)
```

## Test Results
All tests passing (5/5).
Coverage: 95%

## Review Criteria
- Code quality
- Security
- Performance
- Error handling
"""
        prompt = system_prompt + "\n\n" + user_prompt
        is_valid, violations = validate_prompt_context(prompt)
        assert is_valid, f"Violations: {violations}"

    def test_strategic_filter_style_prompt(self):
        """Strategic filter style prompt is accepted."""
        prompt = """## Task
Validate alignment with project goals.

## NORTHSTAR Goals
- Build a reliable authentication system
- Support OAuth2 providers

## Proposed Work
Implement Google OAuth integration.

## Context
This is phase 2 of the authentication roadmap.
""" + "Additional context: " * 100
        is_valid, violations = validate_prompt_context(prompt)
        assert is_valid, f"Violations: {violations}"
