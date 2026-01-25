"""TDD Strategy Router (ADR-010).

Routes TDD execution based on strategy variants:
- BASELINE: Standard TDD cycle (default)
- MUTATION: TDD with mutation testing guidance
- PROPERTY: TDD with property-based testing hints
- PATCH: Brownfield surgical edits
- REWRITE: Brownfield full file generation
- AUTO: Auto-detect based on context

The router provides strategy-specific prompt modifiers that augment
the base TDD worker prompt with additional guidance.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from orchestrator.models.queue import TDDStrategy

logger = logging.getLogger(__name__)


@dataclass
class StrategyContext:
    """Context for strategy routing decisions.

    Attributes:
        target_file: Path to the target implementation file.
        file_exists: Whether the target file already exists.
        file_lines: Number of lines in existing file (0 if new).
        task_description: Description of the task.
        change_scope: Estimated percentage of file affected (0.0-1.0).
    """

    target_file: str
    file_exists: bool = False
    file_lines: int = 0
    task_description: str = ""
    change_scope: float = 0.0


@dataclass
class StrategyHints:
    """Strategy-specific hints to inject into TDD prompts.

    Attributes:
        strategy: The resolved strategy being used.
        prompt_modifier: Additional text to prepend to the TDD prompt.
        test_guidance: Specific guidance for test generation.
        impl_guidance: Specific guidance for implementation.
        edit_mode: How edits should be made ("full" or "surgical").
    """

    strategy: TDDStrategy
    prompt_modifier: str
    test_guidance: str
    impl_guidance: str
    edit_mode: str = "full"  # "full" or "surgical"


# Strategy-specific prompt modifiers
STRATEGY_PROMPTS = {
    TDDStrategy.BASELINE: StrategyHints(
        strategy=TDDStrategy.BASELINE,
        prompt_modifier="",  # No modifier for baseline
        test_guidance="Write clear, focused tests that verify the expected behavior.",
        impl_guidance="Write minimal implementation to pass the tests.",
        edit_mode="full",
    ),
    TDDStrategy.MUTATION: StrategyHints(
        strategy=TDDStrategy.MUTATION,
        prompt_modifier="""
## MUTATION TESTING STRATEGY

Your tests must be MUTATION-RESISTANT. This means:
1. Test boundary conditions explicitly (off-by-one, empty inputs, edge cases)
2. Avoid weak assertions like `assert result is not None` - be specific
3. Test both positive and negative cases for each behavior
4. Include assertions that would fail if operators were changed (+/-), comparisons flipped (>/< ), or conditions inverted

Example mutation-resistant test:
```python
def test_validate_age():
    # Boundary: exactly 18 should pass (tests >= vs >)
    assert validate_age(18) is True
    # Just below boundary should fail (tests < vs <=)
    assert validate_age(17) is False
    # Just above boundary should pass
    assert validate_age(19) is True
    # Edge: zero should fail
    assert validate_age(0) is False
    # Edge: negative should fail
    assert validate_age(-1) is False
```

GOAL: If a mutant changes `age >= 18` to `age > 18`, your tests MUST catch it.
""",
        test_guidance="Write mutation-resistant tests with boundary conditions and operator sensitivity.",
        impl_guidance="Write implementation that satisfies all boundary tests precisely.",
        edit_mode="full",
    ),
    TDDStrategy.PROPERTY: StrategyHints(
        strategy=TDDStrategy.PROPERTY,
        prompt_modifier="""
## PROPERTY-BASED TESTING STRATEGY

Your tests should include PROPERTY-BASED tests using hypothesis (Python) or fast-check (TypeScript).

Property-based testing generates many random inputs to find edge cases. Focus on:
1. Invariants: Properties that must ALWAYS hold (e.g., sorted output is always sorted)
2. Round-trip: encode(decode(x)) == x
3. Idempotence: f(f(x)) == f(x) where applicable
4. Commutativity: f(a, b) == f(b, a) where applicable

Python example:
```python
from hypothesis import given
from hypothesis import strategies as st

@given(st.lists(st.integers()))
def test_sort_maintains_length(items):
    result = sort_items(items)
    assert len(result) == len(items)

@given(st.lists(st.integers()))
def test_sort_output_is_sorted(items):
    result = sort_items(items)
    assert result == sorted(items)
```

TypeScript example:
```typescript
import fc from 'fast-check';

test('sort maintains length', () => {
  fc.assert(fc.property(fc.array(fc.integer()), (items) => {
    const result = sortItems(items);
    return result.length === items.length;
  }));
});
```

GOAL: Find edge cases that example-based tests would miss.
""",
        test_guidance="Include property-based tests using hypothesis/fast-check alongside example tests.",
        impl_guidance="Ensure implementation handles all property invariants correctly.",
        edit_mode="full",
    ),
    TDDStrategy.PATCH: StrategyHints(
        strategy=TDDStrategy.PATCH,
        prompt_modifier="""
## PATCH (BROWNFIELD) STRATEGY

You are making SURGICAL EDITS to existing code. PRESERVE:
1. Existing code style (indentation, naming conventions, docstring format)
2. Import structure (don't add unnecessary imports)
3. Surrounding code (only change what's necessary)

EDIT APPROACH:
- Identify the MINIMAL change needed
- Use the exact same patterns as surrounding code
- Keep diff size as small as possible

DO NOT:
- Reformat existing code
- Change variable names unless required
- Add features beyond the task scope
- Restructure the file

Example patch for bug fix:
```python
# BEFORE (line 142):
    if age > 18:

# AFTER (line 142):
    if age >= 18:
```

GOAL: Minimal, targeted change that fits seamlessly with existing code.
""",
        test_guidance="Test the specific behavior being changed without rewriting existing tests.",
        impl_guidance="Make minimal, surgical edits that preserve existing code style.",
        edit_mode="surgical",
    ),
    TDDStrategy.REWRITE: StrategyHints(
        strategy=TDDStrategy.REWRITE,
        prompt_modifier="""
## REWRITE (BROWNFIELD) STRATEGY

You are REWRITING existing code while preserving its CONTRACT. Important:
1. Maintain the same public API (function signatures, class interfaces)
2. Keep external imports compatible
3. Preserve any documented behavior

BUT you MAY:
- Restructure internal implementation
- Improve code organization
- Update to modern patterns
- Fix code smells while implementing

PRESERVE these from existing code:
- Function/method signatures
- Class public interfaces
- Module exports
- Type annotations (unless improving them)

GOAL: Improved implementation that maintains backward compatibility.
""",
        test_guidance="Test both existing behavior (regression) and new functionality.",
        impl_guidance="Rewrite implementation while maintaining public API contract.",
        edit_mode="full",
    ),
    TDDStrategy.AUTO: StrategyHints(
        strategy=TDDStrategy.AUTO,
        prompt_modifier="",  # Resolved dynamically
        test_guidance="",  # Resolved dynamically
        impl_guidance="",  # Resolved dynamically
        edit_mode="full",
    ),
}


class TDDStrategyRouter:
    """Routes TDD execution based on strategy variants.

    Resolves strategy from task configuration and provides
    strategy-specific hints for the TDD worker.

    Example:
        router = TDDStrategyRouter()
        hints = router.get_hints(TDDStrategy.MUTATION)
        # Inject hints.prompt_modifier into TDD prompt
    """

    def __init__(self, working_dir: Optional[str] = None):
        """Initialize the strategy router.

        Args:
            working_dir: Base directory for file existence checks (auto-detection).
        """
        self.working_dir = Path(working_dir) if working_dir else Path.cwd()

    def resolve_strategy(
        self,
        strategy: TDDStrategy,
        context: Optional[StrategyContext] = None,
    ) -> TDDStrategy:
        """Resolve AUTO strategy to a concrete strategy.

        For non-AUTO strategies, returns the strategy unchanged.
        For AUTO, analyzes context to determine best strategy.

        Args:
            strategy: Requested strategy (may be AUTO).
            context: Context for auto-detection (required if AUTO).

        Returns:
            Resolved concrete strategy.
        """
        if strategy != TDDStrategy.AUTO:
            return strategy

        if context is None:
            logger.warning("AUTO strategy without context, defaulting to BASELINE")
            return TDDStrategy.BASELINE

        # Auto-detection logic (per ADR-010)
        if not context.file_exists:
            # New file -> greenfield -> BASELINE
            logger.info(f"AUTO resolved to BASELINE (new file: {context.target_file})")
            return TDDStrategy.BASELINE

        if context.change_scope < 0.3:
            # Small change -> PATCH
            logger.info(
                f"AUTO resolved to PATCH (change_scope={context.change_scope:.0%})"
            )
            return TDDStrategy.PATCH

        # Larger change -> REWRITE
        logger.info(
            f"AUTO resolved to REWRITE (change_scope={context.change_scope:.0%})"
        )
        return TDDStrategy.REWRITE

    def get_hints(
        self,
        strategy: TDDStrategy,
        context: Optional[StrategyContext] = None,
    ) -> StrategyHints:
        """Get strategy-specific hints for TDD execution.

        Args:
            strategy: The TDD strategy to use.
            context: Optional context for AUTO resolution.

        Returns:
            StrategyHints with prompt modifiers and guidance.
        """
        resolved = self.resolve_strategy(strategy, context)

        if resolved not in STRATEGY_PROMPTS:
            logger.warning(f"Unknown strategy {resolved}, using BASELINE")
            resolved = TDDStrategy.BASELINE

        hints = STRATEGY_PROMPTS[resolved]

        # For AUTO, copy hints from resolved strategy
        if strategy == TDDStrategy.AUTO:
            return StrategyHints(
                strategy=resolved,
                prompt_modifier=hints.prompt_modifier,
                test_guidance=hints.test_guidance,
                impl_guidance=hints.impl_guidance,
                edit_mode=hints.edit_mode,
            )

        return hints

    def build_context(
        self,
        target_file: str,
        task_description: str = "",
    ) -> StrategyContext:
        """Build strategy context from file path.

        Analyzes the target file to determine appropriate strategy.

        Args:
            target_file: Relative path to target file.
            task_description: Task description for scope estimation.

        Returns:
            StrategyContext with file analysis.
        """
        full_path = self.working_dir / target_file
        file_exists = full_path.exists()
        file_lines = 0
        change_scope = 0.0

        if file_exists:
            try:
                content = full_path.read_text(encoding="utf-8")
                file_lines = len(content.splitlines())

                # Simple heuristic: estimate change scope from task keywords
                # This is a placeholder - real implementation would use AST analysis
                change_keywords = [
                    "rewrite",
                    "refactor",
                    "restructure",
                    "redesign",
                    "overhaul",
                ]
                patch_keywords = ["fix", "bug", "typo", "error", "issue", "adjust"]

                desc_lower = task_description.lower()
                if any(kw in desc_lower for kw in change_keywords):
                    change_scope = 0.5  # Likely major change
                elif any(kw in desc_lower for kw in patch_keywords):
                    change_scope = 0.1  # Likely minor change
                else:
                    change_scope = 0.3  # Default to threshold
            except Exception as e:
                logger.warning(f"Error analyzing {target_file}: {e}")

        return StrategyContext(
            target_file=target_file,
            file_exists=file_exists,
            file_lines=file_lines,
            task_description=task_description,
            change_scope=change_scope,
        )


def get_strategy_prompt_modifier(
    strategy: TDDStrategy,
    target_file: str = "",
    task_description: str = "",
    working_dir: Optional[str] = None,
) -> str:
    """Convenience function to get prompt modifier for a strategy.

    Args:
        strategy: TDD strategy to use.
        target_file: Target file path (for AUTO resolution).
        task_description: Task description (for AUTO resolution).
        working_dir: Working directory (for AUTO resolution).

    Returns:
        Prompt modifier string to prepend to TDD prompt.
    """
    router = TDDStrategyRouter(working_dir)

    if strategy == TDDStrategy.AUTO:
        context = router.build_context(target_file, task_description)
        hints = router.get_hints(strategy, context)
    else:
        hints = router.get_hints(strategy)

    return hints.prompt_modifier
