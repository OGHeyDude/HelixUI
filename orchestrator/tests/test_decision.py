"""Tests for decision agents (ADR-015 Phase 3).

Tests cover:
- PostQADecisionAgent routing logic
- TDDResilienceGate strategy progression
- RegressionDetector ping-pong detection

Reference: ADR-015-self-healing-pipeline.md
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime

from orchestrator.context import IterationContext, QARejection, TDDError
from orchestrator.decision import (
    PostQADecisionAgent,
    Decision,
    TDDResilienceGate,
    RetryStrategy,
    RegressionDetector,
    RegressionResult,
)


# === Fixtures ===

@pytest.fixture
def mock_task():
    """Create a mock TaskModel for testing."""
    task = MagicMock()
    task.id = "TASK-001"
    task.description = "Implement user authentication with JWT tokens"
    task.files = ["src/auth.py", "src/tokens.py"]
    return task


@pytest.fixture
def fresh_context(mock_task):
    """Create a fresh IterationContext for testing."""
    return IterationContext(task=mock_task)


@pytest.fixture
def context_with_attempts(mock_task):
    """Create an IterationContext with some attempt history."""
    ctx = IterationContext(task=mock_task)
    ctx.attempt_number = 3
    ctx.strategies_tried = ["direct", "direct"]
    return ctx


@pytest.fixture
def context_at_max_attempts(mock_task):
    """Create an IterationContext at max attempts."""
    ctx = IterationContext(task=mock_task)
    ctx.attempt_number = 5
    ctx.max_attempts = 5
    ctx.strategies_tried = ["direct", "direct", "search", "simplify"]
    return ctx


# === PostQADecisionAgent Tests ===

class TestPostQADecisionAgent:
    """Tests for PostQADecisionAgent routing logic."""

    def test_post_qa_routes_logic_error_to_dev(self, fresh_context):
        """Logic errors should route back to DEV for retry."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["Missing null check in process_user()"],
            category="logic",
            timestamp=datetime.now()
        )

        decision = agent.decide(fresh_context, rejection)

        assert decision.action == "RETRY"
        assert decision.route_to == "DEV"
        assert decision.feedback is not None
        assert "null check" in decision.feedback.lower()

    def test_post_qa_routes_style_error_to_dev(self, fresh_context):
        """Style errors should route back to DEV for retry."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["Function name should be snake_case"],
            category="style",
            timestamp=datetime.now()
        )

        decision = agent.decide(fresh_context, rejection)

        assert decision.action == "RETRY"
        assert decision.route_to == "DEV"

    def test_post_qa_routes_performance_error_to_dev(self, fresh_context):
        """Performance errors should route back to DEV for retry."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["O(n^2) complexity in main loop"],
            category="performance",
            timestamp=datetime.now()
        )

        decision = agent.decide(fresh_context, rejection)

        assert decision.action == "RETRY"
        assert decision.route_to == "DEV"

    def test_post_qa_routes_ambiguity_to_block(self, fresh_context):
        """Ambiguity without SSoT guidance should BLOCK."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["Unclear requirement: what format should the date be?"],
            category="ambiguity",
            timestamp=datetime.now()
        )

        # Mock SSoT search to return None (no guidance found)
        with patch.object(agent, "_search_ssot", return_value=None):
            decision = agent.decide(fresh_context, rejection)

        assert decision.action == "BLOCK"
        assert decision.needs_user_input is True
        assert "SSoT" in decision.reason

    def test_post_qa_routes_ambiguity_to_retry_if_ssot_found(self, fresh_context):
        """Ambiguity with SSoT guidance should retry with that guidance."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["Unclear date format requirement"],
            category="ambiguity",
            timestamp=datetime.now()
        )

        # Mock SSoT search to return guidance
        with patch.object(agent, "_search_ssot", return_value=".claude/PM/SSoT/ADRs/ADR-005-date-formats.md"):
            decision = agent.decide(fresh_context, rejection)

        assert decision.action == "RETRY"
        assert decision.route_to == "DEV"
        assert "SSoT" in decision.feedback

    def test_post_qa_security_error_high_priority(self, fresh_context):
        """Security errors should have high priority."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["SQL injection vulnerability detected"],
            category="security",
            timestamp=datetime.now()
        )

        decision = agent.decide(fresh_context, rejection)

        assert decision.action == "RETRY"
        assert decision.priority == "high"
        assert "CRITICAL SECURITY" in decision.feedback

    def test_post_qa_security_blocks_after_focused_retry(self, mock_task):
        """Security issues block if they persist near max attempts."""
        agent = PostQADecisionAgent()

        # Context near max attempts
        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 4
        ctx.max_attempts = 5

        rejection = QARejection(
            attempt=4,
            issues=["SQL injection still present"],
            category="security",
            timestamp=datetime.now()
        )

        decision = agent.decide(ctx, rejection)

        assert decision.action == "BLOCK"
        assert "Security issue persists" in decision.reason

    def test_post_qa_replans_before_blocking(self, context_at_max_attempts):
        """Should try REPLAN before BLOCK when at max attempts."""
        agent = PostQADecisionAgent()

        # Remove replan from strategies tried
        context_at_max_attempts.strategies_tried = ["direct", "direct", "search", "simplify"]

        rejection = QARejection(
            attempt=5,
            issues=["Logic error persists"],
            category="logic",
            timestamp=datetime.now()
        )

        decision = agent.decide(context_at_max_attempts, rejection)

        assert decision.action == "REPLAN"
        assert decision.route_to == "PLAN"

    def test_post_qa_blocks_after_replan_tried(self, mock_task):
        """Should BLOCK if already tried replan."""
        agent = PostQADecisionAgent()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 5
        ctx.max_attempts = 5
        ctx.strategies_tried = ["direct", "direct", "search", "simplify", "replan"]

        rejection = QARejection(
            attempt=5,
            issues=["Logic error persists"],
            category="logic",
            timestamp=datetime.now()
        )

        decision = agent.decide(ctx, rejection)

        assert decision.action == "BLOCK"
        assert "Max attempts" in decision.reason

    def test_post_qa_blocks_unknown_category(self, fresh_context):
        """Unknown rejection categories should BLOCK conservatively."""
        agent = PostQADecisionAgent()

        rejection = QARejection(
            attempt=1,
            issues=["Something weird happened"],
            category="unknown_category",
            timestamp=datetime.now()
        )

        decision = agent.decide(fresh_context, rejection)

        assert decision.action == "BLOCK"
        assert "Unknown rejection category" in decision.reason


# === TDDResilienceGate Tests ===

class TestTDDResilienceGate:
    """Tests for TDDResilienceGate strategy progression."""

    def test_resilience_strategy_progression(self, mock_task):
        """Strategy should progress: direct -> search -> simplify -> replan."""
        gate = TDDResilienceGate()

        # Attempt 1: direct
        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 1
        strategy = gate.get_strategy(ctx)
        assert strategy.name == "direct"
        assert strategy.search_codebase is False

        # Attempt 2: still direct
        ctx.attempt_number = 2
        strategy = gate.get_strategy(ctx)
        assert strategy.name == "direct"

        # Attempt 3: search
        ctx.attempt_number = 3
        strategy = gate.get_strategy(ctx)
        assert strategy.name == "search"
        assert strategy.search_codebase is True

        # Attempt 4: simplify
        ctx.attempt_number = 4
        strategy = gate.get_strategy(ctx)
        assert strategy.name == "simplify"

        # Attempt 5: replan
        ctx.attempt_number = 5
        strategy = gate.get_strategy(ctx)
        assert strategy.name == "replan"
        assert strategy.route_to == "PLAN"

    def test_simplify_requires_human_approval(self, mock_task):
        """Simplify strategy MUST require human approval (Phase 1 safeguard)."""
        gate = TDDResilienceGate()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 4

        strategy = gate.get_strategy(ctx)

        assert strategy.name == "simplify"
        assert strategy.requires_human_approval is True
        assert strategy.experimental is True
        assert strategy.requires_spec_check is True

    def test_direct_strategy_has_prompt_modifier(self, fresh_context):
        """Direct strategy should have a prompt modifier."""
        gate = TDDResilienceGate()

        fresh_context.attempt_number = 1
        strategy = gate.get_strategy(fresh_context)

        assert strategy.prompt_modifier is not None
        assert "Fix" in strategy.prompt_modifier

    def test_search_strategy_populates_examples(self, mock_task):
        """Search strategy should attempt to populate examples."""
        gate = TDDResilienceGate()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 3

        # The examples list may be empty if files don't exist, but should be a list
        strategy = gate.get_strategy(ctx)

        assert strategy.name == "search"
        assert isinstance(strategy.examples, list)

    def test_replan_routes_to_plan_state(self, mock_task):
        """Replan strategy should route to PLAN state."""
        gate = TDDResilienceGate()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 5

        strategy = gate.get_strategy(ctx)

        assert strategy.name == "replan"
        assert strategy.route_to == "PLAN"
        assert strategy.reason is not None

    def test_simplify_prompt_includes_constraints(self, mock_task):
        """Simplify prompt must include constraints to prevent scope reduction."""
        gate = TDDResilienceGate()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 4

        strategy = gate.get_strategy(ctx)

        assert "CONSTRAINTS" in strategy.prompt_modifier
        assert "Do NOT reduce functional scope" in strategy.prompt_modifier
        assert "Do NOT change the public API" in strategy.prompt_modifier


# === RegressionDetector Tests ===

class TestRegressionDetector:
    """Tests for RegressionDetector ping-pong detection."""

    def test_regression_detection(self, mock_task):
        """Should detect when same error appears again."""
        detector = RegressionDetector()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 1

        # Add first error
        error_a = "TypeError: cannot read property 'foo' of undefined at line 42"
        ctx.add_tdd_error(error_a, "red")

        # Advance to attempt 2, different error
        ctx.attempt_number = 2
        error_b = "SyntaxError: unexpected token at line 100"
        ctx.add_tdd_error(error_b, "red")

        # Advance to attempt 3, same as error A (regression!)
        ctx.attempt_number = 3
        error_a_repeat = "TypeError: cannot read property 'foo' of undefined at line 50"  # Different line, same error

        result = detector.check(ctx, error_a_repeat)

        assert result.is_regression is True
        assert result.original_attempt == 1
        assert result.current_attempt == 3
        assert "ping-pong" in result.recommendation.lower()

    def test_no_regression_for_new_errors(self, fresh_context):
        """Should not flag regression for genuinely new errors."""
        detector = RegressionDetector()

        fresh_context.attempt_number = 1
        fresh_context.add_tdd_error("Error A", "red")

        fresh_context.attempt_number = 2
        result = detector.check(fresh_context, "Completely different Error B")

        assert result.is_regression is False
        assert result.original_attempt is None

    def test_regression_normalizes_line_numbers(self, fresh_context):
        """Same error at different line numbers should still be detected."""
        detector = RegressionDetector()

        fresh_context.attempt_number = 1
        fresh_context.add_tdd_error("Error at line 10", "red")

        fresh_context.attempt_number = 2
        result = detector.check(fresh_context, "Error at line 999")  # Same error, different line

        # Should be detected as regression because line numbers are normalized
        assert result.is_regression is True

    def test_error_signature_extraction(self):
        """Signature extraction should normalize properly."""
        detector = RegressionDetector()

        error = "TypeError: foo is not a function at /home/user/project/src/app.js:42:10"
        sig = detector._extract_error_signature(error)

        # Should be lowercase, paths normalized, line numbers normalized
        assert sig.islower() or "N" in sig  # Either all lower or has N replacements
        assert "42" not in sig  # Line numbers removed
        assert len(sig) <= 100  # Truncated

    def test_oscillation_detection(self, mock_task):
        """Should detect oscillation patterns in recent errors."""
        detector = RegressionDetector()

        ctx = IterationContext(task=mock_task)

        # Simulate A -> B -> A pattern
        ctx.attempt_number = 1
        ctx.add_tdd_error("Error pattern A", "red")

        ctx.attempt_number = 2
        ctx.add_tdd_error("Error pattern B", "red")

        ctx.attempt_number = 3
        ctx.add_tdd_error("Error pattern A", "red")  # Back to A

        ctx.attempt_number = 4
        ctx.add_tdd_error("Error pattern B", "red")  # Back to B

        # Should detect oscillation
        oscillating = detector.detect_oscillation(ctx, window_size=4)
        assert oscillating is True

    def test_no_oscillation_with_unique_errors(self, mock_task):
        """Should not flag oscillation if all errors are unique."""
        detector = RegressionDetector()

        ctx = IterationContext(task=mock_task)

        ctx.attempt_number = 1
        ctx.add_tdd_error("Unique error 1", "red")

        ctx.attempt_number = 2
        ctx.add_tdd_error("Unique error 2", "red")

        ctx.attempt_number = 3
        ctx.add_tdd_error("Unique error 3", "red")

        ctx.attempt_number = 4
        ctx.add_tdd_error("Unique error 4", "red")

        oscillating = detector.detect_oscillation(ctx, window_size=4)
        assert oscillating is False


# === Integration Tests ===

class TestDecisionIntegration:
    """Integration tests for decision agents working together."""

    def test_full_decision_flow_logic_error(self, fresh_context):
        """Full flow: logic error -> retry -> eventual success path."""
        post_qa = PostQADecisionAgent()
        resilience = TDDResilienceGate()

        # First QA rejection - logic error
        rejection = QARejection(
            attempt=1,
            issues=["Logic error in validation"],
            category="logic",
            timestamp=datetime.now()
        )

        decision = post_qa.decide(fresh_context, rejection)
        assert decision.action == "RETRY"
        assert decision.route_to == "DEV"

        # Get strategy for retry
        fresh_context.attempt_number = 2
        strategy = resilience.get_strategy(fresh_context)
        assert strategy.name == "direct"

    def test_regression_triggers_strategy_skip(self, mock_task):
        """Regression detection should influence strategy choice."""
        detector = RegressionDetector()
        resilience = TDDResilienceGate()

        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 1
        ctx.add_tdd_error("Recurring error pattern", "red")

        ctx.attempt_number = 2
        # Same error - regression
        result = detector.check(ctx, "Recurring error pattern")

        if result.is_regression:
            # Should skip to next strategy instead of retrying same approach
            ctx.attempt_number = 3  # Skip ahead
            ctx.strategies_tried.append("direct")
            strategy = resilience.get_strategy(ctx)
            assert strategy.name == "search"  # Escalated
