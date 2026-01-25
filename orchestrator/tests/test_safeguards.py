"""
Tests for orchestrator/safeguards/ - ADR-015 Phase 4 Safeguards.

Tests cover:
- CostCircuitBreaker: Token budget enforcement
- SimplifyGuardrail: Scope reduction detection
"""

from dataclasses import dataclass, field
from typing import Any

import pytest

from orchestrator.safeguards.cost import CostCircuitBreaker, CostCheckResult
from orchestrator.safeguards.simplify import SimplifyGuardrail, create_approval_request


# === Mock Objects ===


@dataclass
class MockContext:
    """Mock context for testing safeguards."""

    token_cost: float = 0.0
    max_token_budget: float = 1.50
    task: Any = None

    def add_token_cost(self, cost: float) -> None:
        """Add cost to running total."""
        self.token_cost += cost


@dataclass
class MockTask:
    """Mock task for testing."""

    id: str = "TASK-001"
    description: str = "Test task description"
    complexity: str = "standard"


@dataclass
class MockLLMResponse:
    """Mock LLM response with token counts."""

    prompt_tokens: int = 0
    completion_tokens: int = 0


# === CostCircuitBreaker Tests ===


class TestCostCircuitBreaker:
    """Tests for CostCircuitBreaker."""

    @pytest.fixture
    def breaker(self) -> CostCircuitBreaker:
        """Create fresh CostCircuitBreaker."""
        return CostCircuitBreaker()

    @pytest.fixture
    def ctx_trivial(self) -> MockContext:
        """Context with trivial budget ($0.50)."""
        return MockContext(
            token_cost=0.0,
            max_token_budget=CostCircuitBreaker.BUDGET_TIERS["trivial"],
        )

    @pytest.fixture
    def ctx_complex(self) -> MockContext:
        """Context with complex budget ($3.00)."""
        return MockContext(
            token_cost=0.0,
            max_token_budget=CostCircuitBreaker.BUDGET_TIERS["complex"],
        )

    def test_cost_check_trivial_budget(self, breaker: CostCircuitBreaker, ctx_trivial: MockContext):
        """Trivial tasks should have $0.50 budget - check passes when under."""
        # Under budget
        ctx_trivial.token_cost = 0.25
        result = breaker.check(ctx_trivial)

        assert not result.exceeded
        assert result.reason is None
        assert result.recommendation is None

    def test_cost_check_complex_budget(self, breaker: CostCircuitBreaker, ctx_complex: MockContext):
        """Complex tasks should have $3.00 budget - check passes when under."""
        # Under budget but high for trivial
        ctx_complex.token_cost = 2.50
        result = breaker.check(ctx_complex)

        assert not result.exceeded
        assert result.reason is None

    def test_cost_exceeded_returns_true(self, breaker: CostCircuitBreaker):
        """Cost check should return exceeded=True when budget hit."""
        ctx = MockContext(token_cost=1.60, max_token_budget=1.50)
        result = breaker.check(ctx)

        assert result.exceeded is True
        assert "exceeded" in result.reason.lower()
        assert "$1.60" in result.reason
        assert "$1.50" in result.reason
        assert result.recommendation == "BLOCK for human review"

    def test_cost_exactly_at_budget_exceeds(self, breaker: CostCircuitBreaker):
        """Cost exactly at budget should trigger exceeded."""
        ctx = MockContext(token_cost=1.50, max_token_budget=1.50)
        result = breaker.check(ctx)

        assert result.exceeded is True

    def test_record_cost_calculates_correctly(self, breaker: CostCircuitBreaker):
        """record_cost should calculate using correct rates."""
        ctx = MockContext(token_cost=0.0, max_token_budget=1.50)
        response = MockLLMResponse(
            prompt_tokens=10000,      # 10K prompt tokens
            completion_tokens=5000,   # 5K completion tokens
        )

        breaker.record_cost(ctx, response)

        # Expected: 10000 * 0.000003 + 5000 * 0.000015 = 0.03 + 0.075 = 0.105
        expected_cost = 10000 * 0.000003 + 5000 * 0.000015
        assert abs(ctx.token_cost - expected_cost) < 0.0001

    def test_record_cost_accumulates(self, breaker: CostCircuitBreaker):
        """Multiple record_cost calls should accumulate."""
        ctx = MockContext(token_cost=0.10, max_token_budget=1.50)
        response = MockLLMResponse(prompt_tokens=1000, completion_tokens=500)

        breaker.record_cost(ctx, response)
        first_total = ctx.token_cost

        breaker.record_cost(ctx, response)
        second_total = ctx.token_cost

        assert second_total > first_total
        assert second_total == first_total + (1000 * 0.000003 + 500 * 0.000015)

    def test_get_budget_for_complexity(self, breaker: CostCircuitBreaker):
        """get_budget_for_complexity should return correct tier values."""
        assert breaker.get_budget_for_complexity("trivial") == 0.50
        assert breaker.get_budget_for_complexity("standard") == 1.50
        assert breaker.get_budget_for_complexity("complex") == 3.00

    def test_get_budget_unknown_defaults_to_standard(self, breaker: CostCircuitBreaker):
        """Unknown complexity should default to standard tier."""
        assert breaker.get_budget_for_complexity("unknown") == 1.50
        assert breaker.get_budget_for_complexity("") == 1.50

    def test_budget_tiers_values(self):
        """Budget tiers should match ADR-015 specification."""
        assert CostCircuitBreaker.BUDGET_TIERS == {
            "trivial": 0.50,
            "standard": 1.50,
            "complex": 3.00,
        }


# === SimplifyGuardrail Tests ===


class TestSimplifyGuardrail:
    """Tests for SimplifyGuardrail."""

    @pytest.fixture
    def guardrail(self) -> SimplifyGuardrail:
        """Create fresh SimplifyGuardrail."""
        return SimplifyGuardrail()

    @pytest.fixture
    def ctx_with_task(self) -> MockContext:
        """Context with task attached."""
        return MockContext(task=MockTask())

    def test_simplify_creates_approval_request(self, ctx_with_task: MockContext):
        """create_approval_request should generate NORTHSTAR HOTFIX markdown."""
        result = create_approval_request(ctx_with_task)

        assert "[ ] HOTFIX:" in result
        assert "Simplify" in result
        assert "TASK-001" in result
        assert "Test task" in result

    def test_simplify_approval_truncates_long_description(self):
        """Long task descriptions should be truncated."""
        long_desc = "A" * 100
        task = MockTask(id="TASK-002", description=long_desc)
        ctx = MockContext(task=task)

        result = create_approval_request(ctx)

        assert len(result) < 200  # Reasonable line length
        assert "..." in result

    def test_simplify_validate_detects_scope_reduction(self, guardrail: SimplifyGuardrail):
        """validate should detect when requirements are missing from code."""
        original_spec = """
        Requirements:
        - [ ] Must validate user input
        - [ ] Must return error response on failure
        - [ ] Must log all requests
        """

        # Code missing logging
        new_code = """
        def handle_request(user_input):
            if not validate(user_input):
                return ErrorResponse("Invalid input")
            return process(user_input)
        """

        result = guardrail.validate(MockContext(task=MockTask()), original_spec, new_code)

        # Should detect missing "log" requirement
        assert result is False

    def test_simplify_validate_passes_when_requirements_met(self, guardrail: SimplifyGuardrail):
        """validate should pass when all requirements appear in code."""
        original_spec = """
        Requirements:
        - [ ] Must validate user input
        - [ ] Must return error response on failure
        """

        new_code = """
        def handle_request(user_input):
            # Validate user input
            if not validate(user_input):
                return error_response("Invalid input")
            return process(user_input)
        """

        result = guardrail.validate(MockContext(task=MockTask()), original_spec, new_code)
        assert result is True

    def test_extract_requirements_checklist_items(self, guardrail: SimplifyGuardrail):
        """Should extract requirements from checklist format."""
        spec = """
        - [ ] First requirement
        - [x] Second requirement (completed)
        - [ ] Third requirement
        """

        reqs = guardrail._extract_requirements(spec)

        assert "First requirement" in reqs
        assert "Second requirement (completed)" in reqs
        assert "Third requirement" in reqs

    def test_extract_requirements_gherkin(self, guardrail: SimplifyGuardrail):
        """Should extract requirements from Gherkin patterns."""
        spec = """
        Given a user is logged in
        When the user submits a form
        Then the system should save the data
        """

        reqs = guardrail._extract_requirements(spec)

        assert any("user is logged in" in r for r in reqs)
        assert any("submits a form" in r for r in reqs)
        assert any("save the data" in r for r in reqs)

    def test_extract_requirements_rfc_style(self, guardrail: SimplifyGuardrail):
        """Should extract RFC-style requirements."""
        spec = """
        The system Must validate input.
        The system Shall return JSON.
        The system Should log errors.
        """

        reqs = guardrail._extract_requirements(spec)

        assert any("validate" in r.lower() for r in reqs)
        assert any("json" in r.lower() for r in reqs)
        assert any("log" in r.lower() for r in reqs)

    def test_requirement_satisfied_basic_matching(self, guardrail: SimplifyGuardrail):
        """Should match requirements via keyword presence."""
        req = "Must validate email address format"
        code = "def validate_email(email): return '@' in email and format_check(email)"

        assert guardrail._requirement_satisfied(req, code) is True

    def test_requirement_satisfied_missing_keywords(self, guardrail: SimplifyGuardrail):
        """Should fail when key terms are missing."""
        req = "Must validate email address format"
        code = "def process(x): return x"

        assert guardrail._requirement_satisfied(req, code) is False

    def test_get_scope_diff_provides_detail(self, guardrail: SimplifyGuardrail):
        """get_scope_diff should categorize satisfied vs missing."""
        spec = """
        - [ ] Must validate input
        - [ ] Must log requests
        - [ ] Must return JSON
        """

        code = """
        def handle(input):
            validate(input)
            return json_response()
        """

        diff = guardrail.get_scope_diff(spec, code)

        # "log" not in code
        assert "potentially_missing" in diff
        assert any("log" in r.lower() for r in diff["potentially_missing"])

    def test_validate_empty_spec_passes(self, guardrail: SimplifyGuardrail):
        """Empty spec should conservatively pass (human still reviews)."""
        result = guardrail.validate(
            MockContext(task=MockTask()),
            "",
            "def foo(): pass",
        )
        assert result is True

    def test_validate_no_extractable_requirements_passes(self, guardrail: SimplifyGuardrail):
        """Spec with no parseable requirements should pass."""
        spec = "Just some prose without clear requirements."
        code = "def foo(): pass"

        result = guardrail.validate(
            MockContext(task=MockTask()),
            spec,
            code,
        )
        assert result is True


# === Integration Tests ===


class TestSafeguardsIntegration:
    """Integration tests combining safeguards."""

    def test_cost_and_simplify_can_coexist(self):
        """Both safeguards should work on same context."""
        ctx = MockContext(
            token_cost=0.50,
            max_token_budget=1.50,
            task=MockTask(),
        )

        breaker = CostCircuitBreaker()
        guardrail = SimplifyGuardrail()

        # Cost check should pass
        cost_result = breaker.check(ctx)
        assert not cost_result.exceeded

        # Simplify check should work
        spec = "- [ ] Must return data"
        code = "def get(): return data"
        simplify_result = guardrail.validate(ctx, spec, code)
        assert simplify_result is True

    def test_approval_request_format_for_northstar(self):
        """Approval request should be valid NORTHSTAR checklist format."""
        ctx = MockContext(task=MockTask(id="TASK-123", description="Add user authentication"))

        markdown = create_approval_request(ctx)

        # Should be valid markdown checklist item
        assert markdown.startswith("[ ]")
        assert "HOTFIX:" in markdown
        assert "TASK-123" in markdown
