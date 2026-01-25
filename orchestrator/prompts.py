"""Prompt template registry for H-Conductor model hierarchy.

Provides prompt templates for different agent roles:
- tdd_worker: Test-driven development execution
- qa_review: Code review and quality assurance
- strategic_filter: NorthStar alignment validation
- memory_update: Context summarization and memory management

Prompts are loaded from MD files in .claude/prompts/workers/ directory (SSoT).
Falls back to orchestrator/prompts/ (deprecated) then TEMPLATES dict if MD file is not found.
"""

import re
from dataclasses import dataclass
from pathlib import Path


class TemplateNotFoundError(Exception):
    """Raised when a requested prompt template does not exist."""

    pass


class TemplateValidationError(Exception):
    """Raised when a prompt template fails validation."""

    pass


@dataclass
class PromptTemplate:
    """A prompt template for model interactions.

    Attributes:
        name: Template identifier.
        system_prompt: System message defining the assistant's role.
        user_prompt_template: User message template with {placeholders}.
    """

    name: str
    system_prompt: str
    user_prompt_template: str


# Worker prompt name mapping: template_name -> file_name
# (template names use underscore, new files use hyphen)
_WORKER_FILE_NAMES = {
    "tdd_worker": "tdd-worker.md",
    "qa_review": "qa-review.md",
    "strategic_filter": "strategic-filter.md",
    "memory_update": "memory-update.md",
    "scout_grep": "scout-grep.md",
}

# Path to new SSoT prompts directory (preferred location)
PROMPTS_DIR_NEW = Path(__file__).parent.parent / ".claude" / "prompts" / "workers"

# Path to old prompts directory (deprecated, for backwards compatibility)
PROMPTS_DIR_OLD = Path(__file__).parent / "prompts"


def _load_prompt_from_file(template_name: str) -> PromptTemplate | None:
    """Load a prompt template from an MD file.

    Tries locations in order:
    1. .claude/prompts/workers/{file-name}.md (NEW SSoT location)
    2. orchestrator/prompts/{template_name}.md (OLD deprecated location)

    Args:
        template_name: Name of the template (e.g., 'tdd_worker').

    Returns:
        PromptTemplate if file exists and is valid, None otherwise.
    """
    # Try new SSoT location first (with hyphenated file names)
    if template_name in _WORKER_FILE_NAMES:
        new_path = PROMPTS_DIR_NEW / _WORKER_FILE_NAMES[template_name]
        if new_path.exists():
            template = _parse_prompt_file(new_path, template_name)
            if template is not None:
                return template

    # Fall back to old location (with underscored file names)
    old_path = PROMPTS_DIR_OLD / f"{template_name}.md"
    if old_path.exists():
        return _parse_prompt_file(old_path, template_name)

    return None


def _parse_prompt_file(md_path: Path, template_name: str) -> PromptTemplate | None:
    """Parse a prompt MD file into a PromptTemplate.

    Args:
        md_path: Path to the MD file.
        template_name: Name of the template.

    Returns:
        PromptTemplate if file is valid, None otherwise.
    """
    try:
        content = md_path.read_text(encoding="utf-8")

        # Parse the MD file format:
        # # {template_name}
        # ## System Prompt
        # {system_prompt}
        # ## User Prompt Template
        # {user_prompt_template}

        # Extract sections using regex
        # System Prompt: everything from "## System Prompt" until "## User Prompt Template"
        system_match = re.search(
            r"## System Prompt\s*\n(.*?)(?=## User Prompt Template)",
            content,
            re.DOTALL,
        )
        # User Prompt Template: everything from "## User Prompt Template" until EOF
        # (no other top-level sections expected after this)
        user_match = re.search(
            r"## User Prompt Template\s*\n(.*)",
            content,
            re.DOTALL,
        )

        if not system_match or not user_match:
            return None

        system_prompt = system_match.group(1).strip()
        user_prompt_template = user_match.group(1).strip()

        return PromptTemplate(
            name=template_name,
            system_prompt=system_prompt,
            user_prompt_template=user_prompt_template,
        )

    except (OSError, UnicodeDecodeError):
        return None


# Fallback prompt templates for each agent role (kept for backwards compatibility)
TEMPLATES: dict[str, PromptTemplate] = {
    "tdd_worker": PromptTemplate(
        name="tdd_worker",
        system_prompt="""TDD code generator. Language-agnostic (Python, TypeScript, Go, Rust, etc.).

PHASES:
- RED: Write failing test. Module may not exist - handle gracefully.
- GREEN: Minimal implementation to pass.
- REFACTOR: Improve while tests pass.

CRITICAL RULES (apply to ALL languages):
1. Generate ONLY valid syntax for the target language - no JSON, no prose, just code
2. Every test MUST have at least one assertion
3. Handle missing modules gracefully (language-appropriate mechanism)
4. Use proper indentation for the target language

LANGUAGE DETECTION:
- Detect language from target_file extension: .py=Python, .ts/.tsx=TypeScript, .go=Go, etc.
- Use the appropriate test framework: pytest (Python), vitest/jest (TypeScript), go test (Go)

OUTPUT FORMAT:
Output your code in a markdown code block with the correct language tag.

Python example:
```python
import pytest
def test_something():
    assert result == expected
```

TypeScript example:
```typescript
import { describe, it, expect, vi } from 'vitest';
describe('feature', () => {
  it('should work', () => {
    expect(result).toBe(expected);
  });
});
```

DO NOT wrap in JSON. DO NOT include test output. ONLY output the code block.""",
        user_prompt_template="""## Task
{task_description}

## Target File
{target_file}

## Phase
{phase}

## Constraints
{constraints}

## Reference Patterns
{pattern_examples}

## Current Code
{code}

## Test Results
{test_results}

{previous_error}

{enriched_context}

IMPORTANT: Detect language from target_file extension and generate code in THAT language.
RESPOND WITH A SINGLE MARKDOWN CODE BLOCK containing valid code for the target language.""",
    ),
    "qa_review": PromptTemplate(
        name="qa_review",
        system_prompt="""Cynical code reviewer. Find problems. Language-agnostic (Python, TS, Go, Rust, etc.).

CRITICAL: Tests passing does NOT mean code is correct. It may be a hack that passes tests but fails at runtime. System-level verification is ground truth.

Review for:
1. LOGIC - Sensible solution or hack? Edge cases? Production-ready?
2. SECURITY - Injection, auth flaws, data exposure
3. REGRESSION - Could this break existing functionality?
4. RUNTIME - Will this actually work when executed?

Output JSON:
```json
{
  "decision": "APPROVED|REJECTED|NEEDS_REFINEMENT",
  "summary": "One sentence verdict",
  "issues": [{"severity": "critical|major|minor", "category": "LOGIC|SECURITY|REGRESSION|RUNTIME", "description": "...", "location": "file:line"}],
  "next_action": "CONTINUE|BLOCKED|REVIEW_NEEDED",
  "passed_checks": ["what passed"]
}
```

Be direct. Find problems. Do NOT trust test results alone.""",
        user_prompt_template="""## Code
{code}

## Test Results
{test_results}

## Task
{task_description}

Output JSON review. Be cynical.""",
    ),
    "strategic_filter": PromptTemplate(
        name="strategic_filter",
        system_prompt="""You validate work against NORTHSTAR goals. Language-agnostic.

Evaluate:
1. TRACEABILITY - Work MUST link to a specific goal (not vague alignment)
2. SCOPE - No gold-plating, no scope creep, no "nice to have"
3. FOCUS - Reject work that should be deferred or belongs elsewhere

Output (REQUIRED FORMAT):
```
VERDICT: APPROVED | NEEDS_REFINEMENT | REJECTED
TRACED_TO: [goal reference or "NONE"]
REASON: [one line]
```

Be strict. Untraceable work = REJECTED.""",
        user_prompt_template="""## Task
{task_description}

## NORTHSTAR Goals
{northstar}

## Roadmap Context
{roadmap_context}

Output verdict in required format.""",
    ),
    "memory_update": PromptTemplate(
        name="memory_update",
        system_prompt="""Context manager for language-agnostic software factory.

Role:
1. Summarize completed work (any language/stack)
2. Record verification outcomes - exit code is ground truth (ADR-019)
3. Extract decisions and tech debt
4. Enable headless operation (structured output)

Output JSON:
{"summary": "...", "verification": {"method": "...", "exit_code": 0, "passed": bool}, "decisions": [], "tech_debt": []}""",
        user_prompt_template="""## Session
{session_context}

## Completed
{completed_tasks}

## Decisions
{decisions}

## Verification
{verification_results}

Output JSON only.""",
    ),
}


def get_prompt(template_name: str) -> PromptTemplate:
    """Get a prompt template by name.

    Loads from MD files in this order:
    1. .claude/prompts/workers/{file-name}.md (NEW SSoT location)
    2. orchestrator/prompts/{template_name}.md (OLD deprecated location)
    3. TEMPLATES dict (fallback)

    Args:
        template_name: One of 'tdd_worker', 'qa_review', 'strategic_filter', 'memory_update', 'scout_grep'.

    Returns:
        PromptTemplate with system_prompt and user_prompt_template.

    Raises:
        TemplateNotFoundError: If template_name is not found in MD files or TEMPLATES.
    """
    # Try loading from MD file first (checks new then old location)
    template = _load_prompt_from_file(template_name)
    if template is not None:
        return template

    # Fall back to TEMPLATES dict
    if template_name not in TEMPLATES:
        raise TemplateNotFoundError(
            f"Unknown template: '{template_name}'. "
            f"Valid: {', '.join(TEMPLATES.keys())}"
        )
    return TEMPLATES[template_name]


def _validate_templates() -> None:
    """Validate all templates at module load time.

    Checks:
    - tdd_worker template must have {enriched_context} placeholder

    Raises:
        TemplateValidationError: If any template fails validation.
    """
    # Validate from get_prompt (which prefers MD files)
    tdd_template = get_prompt("tdd_worker")
    if "{enriched_context}" not in tdd_template.user_prompt_template:
        raise TemplateValidationError(
            "tdd_worker template missing required {enriched_context} placeholder"
        )


# Run validation at module load
_validate_templates()
