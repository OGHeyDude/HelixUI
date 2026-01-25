"""Tests for IterationContext (ADR-015 Self-Healing Pipeline Phase 1).

Test coverage:
- IterationContext creation and initialization
- Error signature extraction and normalization
- Regression detection (ping-pong prevention)
- Checkpoint save/load/clear
- State transition limits (zombie prevention)
- Cost budget enforcement (tiered)
- Context pruning for token limits
- Feedback prompt building
"""

import json
import pytest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from orchestrator.context import (
    IterationContext,
    TDDError,
    QARejection,
    CodeReference,
    BUDGET_TRIVIAL,
    BUDGET_STANDARD,
    BUDGET_COMPLEX,
    get_budget_for_complexity,
)


@pytest.fixture
def mock_task():
    """Create a mock TaskModel for testing."""
    task = MagicMock()
    task.id = "TASK-001"
    task.description = "Implement feature X"
    return task


@pytest.fixture
def context(mock_task):
    """Create a basic IterationContext for testing."""
    return IterationContext(task=mock_task)


@pytest.fixture
def tmp_context_dir(tmp_path, monkeypatch):
    """Set up temporary directory for checkpoint files."""
    context_dir = tmp_path / ".claude" / "context"
    context_dir.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


class TestIterationContextCreation:
    """Tests for IterationContext initialization."""

    def test_iteration_context_creation(self, mock_task):
        """IterationContext should initialize with correct defaults."""
        ctx = IterationContext(task=mock_task)

        assert ctx.task == mock_task
        assert ctx.attempt_number == 0
        assert ctx.max_attempts == 5
        assert ctx.tdd_errors == []
        assert ctx.qa_rejections == []
        assert ctx.strategies_tried == []
        assert ctx.current_strategy == "direct"
        assert ctx.relevant_adrs == []
        assert ctx.relevant_specs == []
        assert ctx.similar_code == []
        assert ctx.feedback_for_dev is None
        assert ctx.history_summary == ""
        assert ctx.error_signatures == set()
        assert ctx.token_cost == 0.0
        assert ctx.max_token_budget == 0.50  # Default trivial budget
        assert ctx.total_transitions == 0
        assert ctx.max_total_transitions == 15
        assert ctx.checkpoint_path is None
        assert ctx.last_checkpoint is None
        assert ctx.current_state == "PLAN"

    def test_iteration_context_custom_values(self, mock_task):
        """IterationContext should accept custom initialization values."""
        ctx = IterationContext(
            task=mock_task,
            attempt_number=3,
            max_attempts=10,
            max_token_budget=BUDGET_COMPLEX,
            current_state="DEV"
        )

        assert ctx.attempt_number == 3
        assert ctx.max_attempts == 10
        assert ctx.max_token_budget == BUDGET_COMPLEX
        assert ctx.current_state == "DEV"


class TestErrorSignatureExtraction:
    """Tests for error signature normalization."""

    def test_error_signature_extraction(self, context):
        """Error signatures should be normalized for matching."""
        error1 = "TypeError at line 42: undefined is not a function"
        error2 = "TypeError at line 99: undefined is not a function"

        sig1 = context._extract_error_signature(error1)
        sig2 = context._extract_error_signature(error2)

        # Line numbers should be normalized
        assert sig1 == sig2
        assert "line n" in sig1.lower()

    def test_error_signature_path_normalization(self, context):
        """File paths with line numbers should be normalized."""
        error1 = "/path/to/file.py:123: SyntaxError"
        error2 = "/path/to/file.py:456: SyntaxError"

        sig1 = context._extract_error_signature(error1)
        sig2 = context._extract_error_signature(error2)

        assert sig1 == sig2

    def test_error_signature_truncation(self, context):
        """Long errors should be truncated to 100 chars."""
        long_error = "A" * 200

        sig = context._extract_error_signature(long_error)

        assert len(sig) == 100

    def test_error_signature_whitespace_normalization(self, context):
        """Whitespace should be collapsed."""
        error1 = "Error:   multiple   spaces"
        error2 = "Error: multiple spaces"

        sig1 = context._extract_error_signature(error1)
        sig2 = context._extract_error_signature(error2)

        assert sig1 == sig2


class TestRegressionDetection:
    """Tests for ping-pong/regression detection."""

    def test_regression_detection(self, context):
        """Should detect when same error occurs again."""
        error1 = "TypeError: Cannot read property 'x' of undefined"
        error2 = "ReferenceError: y is not defined"

        # Add first error
        context.add_tdd_error(error1, "green")

        # Same error should be detected as regression
        assert context.detect_regression(error1) is True

        # Different error should not be regression
        assert context.detect_regression(error2) is False

    def test_regression_detection_with_line_variations(self, context):
        """Regression should be detected even with different line numbers."""
        error1 = "TypeError at line 10: undefined is not a function"
        error2 = "TypeError at line 20: undefined is not a function"

        context.add_tdd_error(error1, "green")

        # Same error with different line should still be regression
        assert context.detect_regression(error2) is True

    def test_add_tdd_error_updates_history(self, context):
        """Adding TDD error should update history summary."""
        context.attempt_number = 1
        context.add_tdd_error("Test failed: expected 5 got 4", "green")

        assert len(context.tdd_errors) == 1
        assert "Attempt 1" in context.history_summary
        assert "TDD green failed" in context.history_summary

    def test_add_qa_rejection_updates_history(self, context):
        """Adding QA rejection should update history summary."""
        context.attempt_number = 2
        context.add_qa_rejection(["Missing error handling", "No tests"], "logic")

        assert len(context.qa_rejections) == 1
        assert "Attempt 2" in context.history_summary
        assert "QA rejected (logic)" in context.history_summary


class TestCheckpointPersistence:
    """Tests for checkpoint save/load operations."""

    def test_checkpoint_save_load(self, mock_task, tmp_context_dir):
        """Checkpoint should persist and restore context state."""
        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 3
        ctx.current_state = "DEV"
        ctx.strategies_tried = ["direct", "search"]
        ctx.token_cost = 0.25
        ctx.add_tdd_error("Test failed", "green")
        ctx.add_qa_rejection(["Missing validation"], "logic")

        # Save checkpoint
        ctx.save_checkpoint()
        assert ctx.checkpoint_path.exists()

        # Load checkpoint
        loaded = IterationContext.load_checkpoint(mock_task)

        assert loaded is not None
        assert loaded.attempt_number == 3
        assert loaded.current_state == "DEV"
        assert loaded.strategies_tried == ["direct", "search"]
        assert loaded.token_cost == 0.25
        assert len(loaded.tdd_errors) == 1
        assert len(loaded.qa_rejections) == 1

    def test_checkpoint_clear(self, mock_task, tmp_context_dir):
        """Clear checkpoint should remove the checkpoint file."""
        ctx = IterationContext(task=mock_task)
        ctx.save_checkpoint()

        assert ctx.checkpoint_path.exists()

        ctx.clear_checkpoint()

        assert not ctx.checkpoint_path.exists()

    def test_load_checkpoint_nonexistent(self, mock_task, tmp_context_dir):
        """Loading non-existent checkpoint should return None."""
        result = IterationContext.load_checkpoint(mock_task)
        assert result is None

    def test_checkpoint_creates_directory(self, mock_task, tmp_context_dir):
        """Save should create parent directories if needed."""
        ctx = IterationContext(task=mock_task)
        ctx.checkpoint_path = tmp_context_dir / "new" / "path" / "checkpoint.json"

        ctx.save_checkpoint()

        assert ctx.checkpoint_path.exists()

    def test_checkpoint_preserves_error_signatures(self, mock_task, tmp_context_dir):
        """Error signatures should survive checkpoint round-trip."""
        ctx = IterationContext(task=mock_task)
        ctx.add_tdd_error("Error A", "green")
        ctx.add_tdd_error("Error B", "red")

        original_signatures = ctx.error_signatures.copy()

        ctx.save_checkpoint()
        loaded = IterationContext.load_checkpoint(mock_task)

        assert loaded.error_signatures == original_signatures


class TestTransitionLimit:
    """Tests for zombie prevention via transition limits."""

    def test_transition_limit(self, context):
        """Should enforce max transition limit."""
        # Initially within limit
        assert context.check_transition_limit() is True

        # Record transitions up to limit
        for i in range(14):
            context.record_transition("DEV", "REVIEW")

        assert context.check_transition_limit() is True
        assert context.total_transitions == 14

        # One more should hit the limit
        context.record_transition("REVIEW", "DECIDE")

        assert context.check_transition_limit() is False
        assert context.total_transitions == 15

    def test_record_transition_increments_counter(self, context):
        """Record transition should increment the counter."""
        assert context.total_transitions == 0

        context.record_transition("PLAN", "DEV")
        assert context.total_transitions == 1

        context.record_transition("DEV", "REVIEW")
        assert context.total_transitions == 2


class TestCostBudget:
    """Tests for tiered token budget enforcement."""

    def test_cost_budget_tiered(self, context):
        """Budget should be tiered by complexity."""
        # Default is trivial
        assert context.max_token_budget == BUDGET_TRIVIAL

        # Test budget helper
        assert get_budget_for_complexity("trivial") == BUDGET_TRIVIAL
        assert get_budget_for_complexity("standard") == BUDGET_STANDARD
        assert get_budget_for_complexity("complex") == BUDGET_COMPLEX
        assert get_budget_for_complexity("unknown") == BUDGET_COMPLEX  # Default to complex

    def test_check_cost_budget_within(self, context):
        """Should return True when within budget."""
        context.max_token_budget = 1.00
        context.token_cost = 0.50

        assert context.check_cost_budget() is True

    def test_check_cost_budget_exceeded(self, context):
        """Should return False when budget exceeded."""
        context.max_token_budget = 0.50
        context.token_cost = 0.75

        assert context.check_cost_budget() is False

    def test_add_token_cost(self, context):
        """Should accumulate token costs."""
        context.add_token_cost(0.10)
        assert context.token_cost == 0.10

        context.add_token_cost(0.25)
        assert context.token_cost == 0.35


class TestPruneContext:
    """Tests for context pruning to fit token limits."""

    def test_prune_context(self, context):
        """Should prune items to fit within max_chars."""
        items = [
            "Short item",
            "Medium length item here",
            "This is a much longer item that takes up more space",
            "Another item"
        ]

        # Prune to 50 chars - should get first 2 items
        pruned = context._prune_context(items, max_chars=35)

        assert len(pruned) == 2
        assert pruned[0] == "Short item"
        assert pruned[1] == "Medium length item here"

    def test_prune_context_empty(self, context):
        """Should handle empty list."""
        pruned = context._prune_context([], max_chars=100)
        assert pruned == []

    def test_prune_code_refs(self, context):
        """Should prune code references and shorten descriptions."""
        refs = [
            CodeReference(file="src/a.py", line=10, description="A" * 200, summary=""),
            CodeReference(file="src/b.py", line=20, description="Short", summary=""),
        ]

        pruned = context._prune_code_refs(refs, max_chars=300)

        assert len(pruned) == 2
        assert len(pruned[0].description) == 100  # Truncated
        assert pruned[1].description == "Short"  # Not truncated


class TestFeedbackPrompt:
    """Tests for feedback prompt generation."""

    def test_build_feedback_prompt_empty(self, context):
        """Empty context should still produce valid prompt."""
        prompt = context.build_feedback_prompt()

        assert "CONSTRAINTS:" in prompt
        assert "Do NOT reduce functional scope" in prompt

    def test_build_feedback_prompt_with_tdd_error(self, context):
        """Prompt should include TDD error details."""
        context.attempt_number = 1
        context.add_tdd_error("TypeError: undefined is not a function", "green")

        prompt = context.build_feedback_prompt()

        assert "CURRENT FAILURE - TDD ERROR (green phase)" in prompt
        assert "TypeError" in prompt

    def test_build_feedback_prompt_with_qa_rejection(self, context):
        """Prompt should include QA rejection details."""
        context.attempt_number = 2
        context.add_qa_rejection(["Missing error handling", "No input validation"], "logic")

        prompt = context.build_feedback_prompt()

        assert "CURRENT FAILURE - QA REJECTION (logic)" in prompt
        assert "Missing error handling" in prompt
        assert "No input validation" in prompt

    def test_build_feedback_prompt_with_history(self, context):
        """Prompt should include history summary."""
        context.attempt_number = 1
        context.add_tdd_error("Error 1", "red")
        context.attempt_number = 2
        context.add_tdd_error("Error 2", "green")

        prompt = context.build_feedback_prompt()

        assert "PREVIOUS ATTEMPTS" in prompt
        assert "do not repeat" in prompt.lower()

    def test_build_feedback_prompt_with_adrs(self, context):
        """Prompt should include relevant ADRs."""
        context.relevant_adrs = [
            "ADR-001: Use TypeScript for all new code",
            "ADR-002: Error handling patterns"
        ]

        prompt = context.build_feedback_prompt()

        assert "RELEVANT ADRs" in prompt
        assert "ADR-001" in prompt

    def test_build_feedback_prompt_with_similar_code(self, context):
        """Prompt should include similar code references."""
        context.similar_code = [
            CodeReference(
                file="src/utils.py",
                line=42,
                description="def validate_input(data): ...",
                summary="Input validation pattern"
            )
        ]

        prompt = context.build_feedback_prompt()

        assert "SIMILAR PATTERNS" in prompt
        assert "src/utils.py:42" in prompt


class TestMetricsAppend:
    """Tests for metrics.json dual-write functionality."""

    def test_save_checkpoint_appends_metrics(self, mock_task, tmp_context_dir):
        """Save should append to metrics.json for Retrospective Agent."""
        ctx = IterationContext(task=mock_task)
        ctx.attempt_number = 2
        ctx.current_state = "DEV"
        ctx.add_tdd_error("Test error", "green")

        ctx.save_checkpoint()

        metrics_path = tmp_context_dir / ".claude" / "metrics.json"
        assert metrics_path.exists()

        entries = json.loads(metrics_path.read_text())
        assert len(entries) == 1
        assert entries[0]["task_id"] == "TASK-001"
        assert entries[0]["state"] == "DEV"
        assert entries[0]["attempt"] == 2
        assert entries[0]["error_count"] == 1

    def test_metrics_accumulate(self, mock_task, tmp_context_dir):
        """Multiple saves should accumulate in metrics.json."""
        ctx = IterationContext(task=mock_task)

        ctx.current_state = "PLAN"
        ctx.save_checkpoint()

        ctx.current_state = "DEV"
        ctx.save_checkpoint()

        ctx.current_state = "REVIEW"
        ctx.save_checkpoint()

        metrics_path = tmp_context_dir / ".claude" / "metrics.json"
        entries = json.loads(metrics_path.read_text())

        assert len(entries) == 3
        assert entries[0]["state"] == "PLAN"
        assert entries[1]["state"] == "DEV"
        assert entries[2]["state"] == "REVIEW"


class TestDataclasses:
    """Tests for supporting dataclasses."""

    def test_tdd_error_creation(self):
        """TDDError should store all fields."""
        error = TDDError(
            attempt=1,
            error="Test failed",
            phase="green",
            timestamp=datetime.now(),
            signature="test failed"
        )

        assert error.attempt == 1
        assert error.error == "Test failed"
        assert error.phase == "green"
        assert error.signature == "test failed"

    def test_qa_rejection_creation(self):
        """QARejection should store all fields."""
        rejection = QARejection(
            attempt=2,
            issues=["Issue 1", "Issue 2"],
            category="security",
            timestamp=datetime.now()
        )

        assert rejection.attempt == 2
        assert len(rejection.issues) == 2
        assert rejection.category == "security"

    def test_code_reference_creation(self):
        """CodeReference should store all fields."""
        ref = CodeReference(
            file="src/main.py",
            line=100,
            description="Main entry point",
            summary="Entry"
        )

        assert ref.file == "src/main.py"
        assert ref.line == 100
        assert ref.summary == "Entry"
