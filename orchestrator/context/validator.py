"""Context validation per ADR-000.

Enforces: "Never dispatch without the map."

This module provides pre-dispatch validation to ensure prompts contain
sufficient context before being sent to model proxies. ADR-000 states:
"Never ask an agent to code without showing it the map of the territory."

The validation is currently soft enforcement (warning only) to gather
metrics before enabling hard blocking.
"""

import logging
from typing import Tuple, List

logger = logging.getLogger(__name__)

# Minimum context thresholds
MIN_CONTEXT_CHARS = 1000  # ~333 tokens minimum
REQUIRED_SECTIONS = ["SYSTEM CONTEXT", "Task", "Target"]  # At least task info required

# Maximum prompt size thresholds (prevent proxy failures from oversized prompts)
MAX_PROMPT_CHARS = 200 * 1024  # 200KB hard limit
WARN_PROMPT_CHARS = 100 * 1024  # 100KB warning threshold


def validate_prompt_context(prompt: str) -> Tuple[bool, List[str]]:
    """Validate prompt has sufficient context per ADR-000.

    Checks that the prompt meets minimum and maximum requirements before dispatch:
    1. Minimum character length (proxy for token count)
    2. Maximum character length (prevent proxy failures from oversized prompts)
    3. Presence of task description

    Args:
        prompt: The full prompt to be dispatched.

    Returns:
        Tuple of (is_valid, list of violations)
        - is_valid: True if prompt passes all checks
        - violations: List of human-readable violation descriptions

    Example:
        >>> is_valid, violations = validate_prompt_context("short")
        >>> is_valid
        False
        >>> "too short" in violations[0].lower()
        True
    """
    violations: List[str] = []
    prompt_len = len(prompt)

    # Check minimum length
    if prompt_len < MIN_CONTEXT_CHARS:
        violations.append(
            f"Prompt too short: {prompt_len:,} chars (min: {MIN_CONTEXT_CHARS:,})"
        )

    # Check maximum length (hard limit to prevent proxy failures)
    if prompt_len > MAX_PROMPT_CHARS:
        violations.append(
            f"CRITICAL: Prompt too large: {prompt_len:,} chars (max: {MAX_PROMPT_CHARS:,}). "
            f"Estimated ~{prompt_len // 3:,} tokens. This will likely cause proxy failure."
        )
    elif prompt_len > WARN_PROMPT_CHARS:
        # Warning level - log but don't fail validation
        logger.warning(
            f"Large prompt detected: {prompt_len:,} chars (~{prompt_len // 3:,} tokens). "
            f"Consider reducing context size."
        )

    # Check for task information (minimum required)
    prompt_lower = prompt.lower()
    if "## task" not in prompt_lower and "task_description" not in prompt_lower:
        # Also check for common task indicators
        has_task_indicator = any(
            indicator in prompt_lower
            for indicator in ["task:", "objective:", "goal:", "implement", "create"]
        )
        if not has_task_indicator:
            violations.append("Missing task description")

    return (len(violations) == 0, violations)


def estimate_tokens(text: str) -> int:
    """Estimate token count from text length.

    Uses a simple heuristic of ~3 characters per token, which is
    a reasonable approximation for English text with code.

    Args:
        text: The text to estimate tokens for.

    Returns:
        Estimated token count.

    Example:
        >>> estimate_tokens("abc")
        1
        >>> estimate_tokens("a" * 300)
        100
    """
    return len(text) // 3


def get_context_metrics(prompt: str) -> dict:
    """Get detailed metrics about prompt context.

    Useful for logging and monitoring context richness.

    Args:
        prompt: The prompt to analyze.

    Returns:
        Dict with context metrics:
        - char_count: Total character count
        - estimated_tokens: Estimated token count
        - has_task: Whether task description detected
        - has_target: Whether target file detected
        - has_system_context: Whether system context detected
    """
    prompt_lower = prompt.lower()

    return {
        "char_count": len(prompt),
        "estimated_tokens": estimate_tokens(prompt),
        "has_task": "## task" in prompt_lower or "task_description" in prompt_lower,
        "has_target": "target" in prompt_lower or "file" in prompt_lower,
        "has_system_context": "system context" in prompt_lower or "context:" in prompt_lower,
    }
