"""Comprehensive tests for retry_policy.py and escalation.py.

Tests cover:
- RetryPolicy: retry limits, exponential backoff, error tracking, reset
- EscalationPolicy: threshold triggers, recommendations, callbacks, diagnosis
"""

import pytest
from datetime import datetime
from unittest.mock import MagicMock, patch
from dataclasses import dataclass

from orchestrator.retry_policy import RetryPolicy
from orchestrator.escalation import EscalationPolicy, EscalationResult


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def default_policy():
    """Default RetryPolicy with standard settings."""
    return RetryPolicy()


@pytest.fixture
def custom_policy():
    """RetryPolicy with custom settings for testing backoff."""
    return RetryPolicy(max_attempts=3, base_delay=2.0, max_delay=10.0)


@pytest.fixture
def escalation_policy():
    """Default EscalationPolicy."""
    return EscalationPolicy()


@pytest.fixture
def mock_dispatcher():
    """Mock ModelDispatcher for Pro diagnosis tests."""
    dispatcher = MagicMock()
    result = MagicMock()
    result.success = True
    result.response = "Diagnosis: The error is caused by missing imports."
    dispatcher.send_request.return_value = result
    return dispatcher


# =============================================================================
# RETRY POLICY - INITIALIZATION TESTS
# =============================================================================


class TestRetryPolicyInit:
    """Tests for RetryPolicy initialization."""

    def test_default_max_attempts(self, default_policy):
        """Default max_attempts is 5."""
        assert default_policy.max_attempts == 5

    def test_default_base_delay(self, default_policy):
        """Default base_delay is 1.0."""
        assert default_policy.base_delay == 1.0

    def test_default_max_delay(self, default_policy):
        """Default max_delay is 30.0."""
        assert default_policy.max_delay == 30.0

    def test_custom_max_attempts(self):
        """Custom max_attempts is set correctly."""
        policy = RetryPolicy(max_attempts=10)
        assert policy.max_attempts == 10

    def test_custom_base_delay(self):
        """Custom base_delay is set correctly."""
        policy = RetryPolicy(base_delay=0.5)
        assert policy.base_delay == 0.5

    def test_custom_max_delay(self):
        """Custom max_delay is set correctly."""
        policy = RetryPolicy(max_delay=60.0)
        assert policy.max_delay == 60.0

    def test_initial_state_attempt_count(self, default_policy):
        """Initial attempt count is 0."""
        assert default_policy.get_retry_count() == 0

    def test_initial_state_error_history(self, default_policy):
        """Initial error history is empty."""
        assert default_policy.get_error_history() == []

    def test_initial_state_is_complete(self, default_policy):
        """Initial is_complete is False."""
        assert default_policy.is_complete is False

    def test_initial_state_last_error(self, default_policy):
        """Initial last_error is None."""
        assert default_policy.last_error is None


# =============================================================================
# RETRY POLICY - SHOULD_RETRY TESTS
# =============================================================================


class TestRetryPolicyShouldRetry:
    """Tests for should_retry() method."""

    def test_should_retry_initially_true(self, default_policy):
        """should_retry returns True initially."""
        assert default_policy.should_retry() is True

    def test_should_retry_after_one_failure(self, default_policy):
        """should_retry returns True after one failure."""
        default_policy.record_attempt(success=False, error="Error 1")
        assert default_policy.should_retry() is True

    def test_should_retry_at_max_minus_one(self, default_policy):
        """should_retry returns True at max_attempts - 1."""
        for i in range(4):
            default_policy.record_attempt(success=False, error=f"Error {i+1}")
        assert default_policy.should_retry() is True

    def test_should_retry_at_max_attempts(self, default_policy):
        """should_retry returns False at max_attempts."""
        for i in range(5):
            default_policy.record_attempt(success=False, error=f"Error {i+1}")
        assert default_policy.should_retry() is False

    def test_should_retry_after_success(self, default_policy):
        """should_retry returns False after success."""
        default_policy.record_attempt(success=True)
        assert default_policy.should_retry() is False

    def test_should_retry_false_after_success_even_with_attempts_left(self):
        """should_retry returns False after success even with attempts left."""
        policy = RetryPolicy(max_attempts=10)
        policy.record_attempt(success=False, error="Error 1")
        policy.record_attempt(success=True)
        assert policy.should_retry() is False

    @pytest.mark.parametrize("max_attempts", [1, 2, 3, 5, 10, 100])
    def test_should_retry_respects_max_attempts(self, max_attempts):
        """should_retry respects various max_attempts values."""
        policy = RetryPolicy(max_attempts=max_attempts)
        for i in range(max_attempts):
            assert policy.should_retry() is True
            policy.record_attempt(success=False, error=f"Error {i+1}")
        assert policy.should_retry() is False


# =============================================================================
# RETRY POLICY - RECORD_ATTEMPT TESTS
# =============================================================================


class TestRetryPolicyRecordAttempt:
    """Tests for record_attempt() method."""

    def test_record_success_sets_complete(self, default_policy):
        """Recording success sets is_complete to True."""
        default_policy.record_attempt(success=True)
        assert default_policy.is_complete is True

    def test_record_success_increments_count(self, default_policy):
        """Recording success increments attempt count."""
        default_policy.record_attempt(success=True)
        assert default_policy.get_retry_count() == 1

    def test_record_failure_increments_count(self, default_policy):
        """Recording failure increments attempt count."""
        default_policy.record_attempt(success=False, error="Error")
        assert default_policy.get_retry_count() == 1

    def test_record_failure_does_not_complete(self, default_policy):
        """Recording failure does not set is_complete."""
        default_policy.record_attempt(success=False, error="Error")
        assert default_policy.is_complete is False

    def test_record_failure_with_error_adds_to_history(self, default_policy):
        """Recording failure with error adds to error history."""
        default_policy.record_attempt(success=False, error="Test error")
        assert "Test error" in default_policy.get_error_history()

    def test_record_failure_without_error_no_history_entry(self, default_policy):
        """Recording failure without error does not add to history."""
        default_policy.record_attempt(success=False)
        assert default_policy.get_error_history() == []

    def test_multiple_failures_accumulate_errors(self, default_policy):
        """Multiple failures accumulate error history."""
        errors = ["Error 1", "Error 2", "Error 3"]
        for error in errors:
            default_policy.record_attempt(success=False, error=error)
        assert default_policy.get_error_history() == errors

    def test_last_error_returns_most_recent(self, default_policy):
        """last_error returns the most recent error."""
        default_policy.record_attempt(success=False, error="First error")
        default_policy.record_attempt(success=False, error="Second error")
        assert default_policy.last_error == "Second error"

    def test_success_after_failures_is_complete(self, default_policy):
        """Success after failures still sets is_complete."""
        default_policy.record_attempt(success=False, error="Error 1")
        default_policy.record_attempt(success=False, error="Error 2")
        default_policy.record_attempt(success=True)
        assert default_policy.is_complete is True
        assert default_policy.get_retry_count() == 3


# =============================================================================
# RETRY POLICY - EXPONENTIAL BACKOFF TESTS
# =============================================================================


class TestRetryPolicyBackoff:
    """Tests for exponential backoff logic."""

    def test_backoff_zero_on_first_attempt(self, default_policy):
        """Backoff is 0 before any attempts."""
        assert default_policy.get_backoff_delay() == 0

    def test_backoff_base_delay_after_first_failure(self, default_policy):
        """Backoff is base_delay after first failure."""
        default_policy.record_attempt(success=False, error="Error 1")
        # After 1 attempt: base_delay * 2^0 = 1.0
        assert default_policy.get_backoff_delay() == 1.0

    def test_backoff_doubles_after_second_failure(self, default_policy):
        """Backoff doubles after second failure."""
        default_policy.record_attempt(success=False, error="Error 1")
        default_policy.record_attempt(success=False, error="Error 2")
        # After 2 attempts: base_delay * 2^1 = 2.0
        assert default_policy.get_backoff_delay() == 2.0

    def test_backoff_quadruples_after_third_failure(self, default_policy):
        """Backoff quadruples after third failure."""
        default_policy.record_attempt(success=False, error="Error 1")
        default_policy.record_attempt(success=False, error="Error 2")
        default_policy.record_attempt(success=False, error="Error 3")
        # After 3 attempts: base_delay * 2^2 = 4.0
        assert default_policy.get_backoff_delay() == 4.0

    @pytest.mark.parametrize(
        "attempts,expected_delay",
        [
            (1, 1.0),   # 1 * 2^0 = 1
            (2, 2.0),   # 1 * 2^1 = 2
            (3, 4.0),   # 1 * 2^2 = 4
            (4, 8.0),   # 1 * 2^3 = 8
            (5, 16.0),  # 1 * 2^4 = 16
        ],
    )
    def test_backoff_exponential_growth(self, attempts, expected_delay):
        """Backoff follows exponential growth pattern."""
        policy = RetryPolicy(max_attempts=10, base_delay=1.0, max_delay=100.0)
        for i in range(attempts):
            policy.record_attempt(success=False, error=f"Error {i+1}")
        assert policy.get_backoff_delay() == expected_delay

    def test_backoff_respects_max_delay(self):
        """Backoff is capped at max_delay."""
        policy = RetryPolicy(max_attempts=10, base_delay=1.0, max_delay=5.0)
        for i in range(5):
            policy.record_attempt(success=False, error=f"Error {i+1}")
        # After 5 attempts: 1 * 2^4 = 16, but capped at 5.0
        assert policy.get_backoff_delay() == 5.0

    def test_backoff_with_custom_base_delay(self, custom_policy):
        """Backoff uses custom base_delay."""
        custom_policy.record_attempt(success=False, error="Error 1")
        # After 1 attempt: 2.0 * 2^0 = 2.0
        assert custom_policy.get_backoff_delay() == 2.0

    def test_backoff_caps_at_custom_max_delay(self, custom_policy):
        """Backoff caps at custom max_delay."""
        custom_policy.record_attempt(success=False, error="Error 1")
        custom_policy.record_attempt(success=False, error="Error 2")
        custom_policy.record_attempt(success=False, error="Error 3")
        # After 3 attempts: 2.0 * 2^2 = 8.0, below max of 10.0
        assert custom_policy.get_backoff_delay() == 8.0

    def test_backoff_exact_max_delay_boundary(self):
        """Backoff at exact max_delay boundary."""
        policy = RetryPolicy(max_attempts=5, base_delay=2.0, max_delay=8.0)
        for i in range(3):
            policy.record_attempt(success=False, error=f"Error {i+1}")
        # After 3 attempts: 2.0 * 2^2 = 8.0, exactly at max
        assert policy.get_backoff_delay() == 8.0

    def test_backoff_over_max_delay_boundary(self):
        """Backoff capped when over max_delay."""
        policy = RetryPolicy(max_attempts=5, base_delay=2.0, max_delay=8.0)
        for i in range(4):
            policy.record_attempt(success=False, error=f"Error {i+1}")
        # After 4 attempts: 2.0 * 2^3 = 16.0, but capped at 8.0
        assert policy.get_backoff_delay() == 8.0


# =============================================================================
# RETRY POLICY - RESET TESTS
# =============================================================================


class TestRetryPolicyReset:
    """Tests for reset() method."""

    def test_reset_clears_attempt_count(self, default_policy):
        """Reset clears attempt count."""
        default_policy.record_attempt(success=False, error="Error 1")
        default_policy.record_attempt(success=False, error="Error 2")
        default_policy.reset()
        assert default_policy.get_retry_count() == 0

    def test_reset_clears_error_history(self, default_policy):
        """Reset clears error history."""
        default_policy.record_attempt(success=False, error="Error 1")
        default_policy.record_attempt(success=False, error="Error 2")
        default_policy.reset()
        assert default_policy.get_error_history() == []

    def test_reset_clears_completion_status(self, default_policy):
        """Reset clears is_complete."""
        default_policy.record_attempt(success=True)
        default_policy.reset()
        assert default_policy.is_complete is False

    def test_reset_allows_retry_again(self, default_policy):
        """Reset allows should_retry to return True again."""
        for i in range(5):
            default_policy.record_attempt(success=False, error=f"Error {i+1}")
        assert default_policy.should_retry() is False
        default_policy.reset()
        assert default_policy.should_retry() is True

    def test_reset_preserves_max_attempts_setting(self, default_policy):
        """Reset preserves max_attempts setting."""
        default_policy.reset()
        assert default_policy.max_attempts == 5

    def test_reset_preserves_base_delay_setting(self, custom_policy):
        """Reset preserves base_delay setting."""
        custom_policy.reset()
        assert custom_policy.base_delay == 2.0

    def test_reset_backoff_returns_to_zero(self, default_policy):
        """Reset makes backoff return 0."""
        default_policy.record_attempt(success=False, error="Error 1")
        default_policy.reset()
        assert default_policy.get_backoff_delay() == 0


# =============================================================================
# RETRY POLICY - EDGE CASES
# =============================================================================


class TestRetryPolicyEdgeCases:
    """Edge case tests for RetryPolicy."""

    def test_max_attempts_one(self):
        """Policy with max_attempts=1 allows only one try."""
        policy = RetryPolicy(max_attempts=1)
        assert policy.should_retry() is True
        policy.record_attempt(success=False, error="Error")
        assert policy.should_retry() is False

    def test_zero_base_delay(self):
        """Policy with zero base_delay has no delay."""
        policy = RetryPolicy(base_delay=0.0)
        policy.record_attempt(success=False, error="Error")
        assert policy.get_backoff_delay() == 0.0

    def test_error_history_is_copy(self, default_policy):
        """get_error_history returns a copy, not the original."""
        default_policy.record_attempt(success=False, error="Error 1")
        history = default_policy.get_error_history()
        history.append("Injected error")
        assert "Injected error" not in default_policy.get_error_history()

    def test_multiple_successes_does_not_crash(self, default_policy):
        """Recording multiple successes does not crash."""
        default_policy.record_attempt(success=True)
        default_policy.record_attempt(success=True)  # Should not crash
        assert default_policy.get_retry_count() == 2
        assert default_policy.is_complete is True

    def test_empty_error_string_not_recorded(self, default_policy):
        """Empty error string is NOT recorded (falsy check in source)."""
        default_policy.record_attempt(success=False, error="")
        # Empty string is falsy, so it's not added to history
        assert default_policy.get_error_history() == []

    def test_whitespace_error_string_is_recorded(self, default_policy):
        """Whitespace-only error string IS recorded (truthy)."""
        default_policy.record_attempt(success=False, error="   ")
        assert default_policy.get_error_history() == ["   "]

    def test_very_long_error_message(self, default_policy):
        """Very long error messages are recorded."""
        long_error = "X" * 10000
        default_policy.record_attempt(success=False, error=long_error)
        assert default_policy.last_error == long_error


# =============================================================================
# RETRY POLICY - REALISTIC USAGE PATTERNS
# =============================================================================


class TestRetryPolicyUsagePatterns:
    """Tests simulating realistic usage patterns."""

    def test_typical_success_on_third_try(self, default_policy):
        """Typical pattern: success on third try."""
        default_policy.record_attempt(success=False, error="Transient error 1")
        assert default_policy.should_retry() is True
        default_policy.record_attempt(success=False, error="Transient error 2")
        assert default_policy.should_retry() is True
        default_policy.record_attempt(success=True)
        assert default_policy.is_complete is True
        assert default_policy.get_retry_count() == 3
        assert len(default_policy.get_error_history()) == 2

    def test_all_retries_exhausted(self, default_policy):
        """All retries exhausted with no success."""
        for i in range(5):
            assert default_policy.should_retry() is True
            default_policy.record_attempt(success=False, error=f"Error {i+1}")
        assert default_policy.should_retry() is False
        assert default_policy.is_complete is False
        assert default_policy.get_retry_count() == 5

    def test_retry_loop_pattern(self):
        """Test typical retry loop pattern from docstring."""
        policy = RetryPolicy(max_attempts=3)
        attempts = 0
        success = False

        while policy.should_retry():
            attempts += 1
            if attempts < 3:
                policy.record_attempt(success=False, error=f"Attempt {attempts} failed")
            else:
                policy.record_attempt(success=True)
                success = True

        assert success is True
        assert attempts == 3
        assert policy.is_complete is True


# =============================================================================
# ESCALATION POLICY - INITIALIZATION TESTS
# =============================================================================


class TestEscalationPolicyInit:
    """Tests for EscalationPolicy initialization."""

    def test_default_dispatcher_is_none(self, escalation_policy):
        """Default dispatcher is None."""
        assert escalation_policy.dispatcher is None

    def test_default_enable_pro_diagnosis_is_false(self, escalation_policy):
        """Default enable_pro_diagnosis is False."""
        assert escalation_policy.enable_pro_diagnosis is False

    def test_default_callback_is_none(self, escalation_policy):
        """Default callback is None."""
        assert escalation_policy.on_escalation_callback is None

    def test_custom_dispatcher(self, mock_dispatcher):
        """Custom dispatcher is set correctly."""
        policy = EscalationPolicy(dispatcher=mock_dispatcher)
        assert policy.dispatcher is mock_dispatcher

    def test_enable_pro_diagnosis_flag(self, mock_dispatcher):
        """enable_pro_diagnosis flag is set correctly."""
        policy = EscalationPolicy(
            dispatcher=mock_dispatcher,
            enable_pro_diagnosis=True,
        )
        assert policy.enable_pro_diagnosis is True


# =============================================================================
# ESCALATION POLICY - ON_BLOCKED TESTS
# =============================================================================


class TestEscalationPolicyOnBlocked:
    """Tests for on_blocked() method."""

    def test_returns_escalation_result(self, escalation_policy):
        """on_blocked returns an EscalationResult."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Error 1"],
            last_output="Test output",
        )
        assert isinstance(result, EscalationResult)

    def test_result_task_id(self, escalation_policy):
        """Result contains correct task_id."""
        result = escalation_policy.on_blocked(
            task_id="task_xyz",
            error_history=["Error"],
            last_output="Output",
        )
        assert result.task_id == "task_xyz"

    def test_result_escalated_is_true(self, escalation_policy):
        """Result escalated is always True."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=[],
            last_output="",
        )
        assert result.escalated is True

    def test_result_error_history(self, escalation_policy):
        """Result contains correct error_history."""
        errors = ["Error 1", "Error 2", "Error 3"]
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=errors,
            last_output="Output",
        )
        assert result.error_history == errors

    def test_result_last_output(self, escalation_policy):
        """Result contains correct last_output."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="The test output",
        )
        assert result.last_output == "The test output"

    def test_result_has_timestamp(self, escalation_policy):
        """Result has a timestamp."""
        before = datetime.now()
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        after = datetime.now()
        assert before <= result.timestamp <= after

    def test_result_has_recommendations(self, escalation_policy):
        """Result includes recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["ImportError: No module named 'foo'"],
            last_output="Output",
        )
        assert len(result.recommendations) > 0

    def test_result_has_summary(self, escalation_policy):
        """Result includes a summary."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Error 1", "Error 2"],
            last_output="Output",
        )
        assert "task_001" in result.summary
        assert "2 failed attempts" in result.summary


# =============================================================================
# ESCALATION POLICY - RECOMMENDATIONS TESTS
# =============================================================================


class TestEscalationPolicyRecommendations:
    """Tests for recommendation generation."""

    def test_import_error_recommendations(self, escalation_policy):
        """ImportError triggers import-related recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["ImportError: No module named 'requests'"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        assert "dependencies" in recs.lower() or "import" in recs.lower()

    def test_module_not_found_recommendations(self, escalation_policy):
        """ModuleNotFoundError triggers import-related recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["ModuleNotFoundError: No module named 'foo'"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        assert "dependencies" in recs.lower() or "import" in recs.lower()

    def test_type_error_recommendations(self, escalation_policy):
        """TypeError triggers type-related recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["TypeError: expected str but got int"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        assert "type" in recs.lower()

    def test_assertion_error_recommendations(self, escalation_policy):
        """AssertionError triggers assertion-related recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["AssertionError: 5 != 10"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        assert "assertion" in recs.lower() or "expected" in recs.lower()

    def test_attribute_error_recommendations(self, escalation_policy):
        """AttributeError triggers attribute-related recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["AttributeError: 'NoneType' has no attribute 'foo'"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        assert "attribute" in recs.lower()

    def test_syntax_error_recommendations(self, escalation_policy):
        """SyntaxError triggers syntax-related recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["SyntaxError: invalid syntax"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        assert "syntax" in recs.lower()

    def test_default_recommendations_no_pattern(self, escalation_policy):
        """Unknown errors get default recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Some random error message"],
            last_output="",
        )
        recs = " ".join(result.recommendations)
        # Default recommendations include "simplifying" or "patterns"
        assert "pattern" in recs.lower() or "simplif" in recs.lower()

    def test_error_in_last_output_triggers_recommendation(self, escalation_policy):
        """Errors in last_output also trigger recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Generic error"],
            last_output="TypeError: cannot concatenate str and int",
        )
        recs = " ".join(result.recommendations)
        assert "type" in recs.lower()

    def test_multiple_error_types(self, escalation_policy):
        """Multiple error types generate multiple recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=[
                "ImportError: No module named 'foo'",
                "TypeError: expected str",
            ],
            last_output="",
        )
        # Should have at least recommendations for both error types
        assert len(result.recommendations) >= 2


# =============================================================================
# ESCALATION POLICY - CALLBACK TESTS
# =============================================================================


class TestEscalationPolicyCallback:
    """Tests for escalation callback functionality."""

    def test_callback_is_called(self):
        """Callback is called on escalation."""
        callback_mock = MagicMock()
        policy = EscalationPolicy(on_escalation_callback=callback_mock)
        policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        callback_mock.assert_called_once()

    def test_callback_receives_result(self):
        """Callback receives EscalationResult."""
        captured_result = []

        def capture_callback(result):
            captured_result.append(result)

        policy = EscalationPolicy(on_escalation_callback=capture_callback)
        policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert len(captured_result) == 1
        assert isinstance(captured_result[0], EscalationResult)
        assert captured_result[0].task_id == "task_001"

    def test_callback_not_called_if_none(self, escalation_policy):
        """No callback called if none provided."""
        # Should not raise an error
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert result is not None


# =============================================================================
# ESCALATION POLICY - PRO DIAGNOSIS TESTS
# =============================================================================


class TestEscalationPolicyProDiagnosis:
    """Tests for Pro model diagnosis functionality."""

    def test_no_diagnosis_without_dispatcher(self):
        """No diagnosis without dispatcher."""
        policy = EscalationPolicy(enable_pro_diagnosis=True)
        result = policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert result.diagnosis is None

    def test_no_diagnosis_when_disabled(self, mock_dispatcher):
        """No diagnosis when enable_pro_diagnosis is False."""
        policy = EscalationPolicy(
            dispatcher=mock_dispatcher,
            enable_pro_diagnosis=False,
        )
        result = policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert result.diagnosis is None
        mock_dispatcher.send_request.assert_not_called()

    def test_diagnosis_when_enabled(self, mock_dispatcher):
        """Diagnosis is returned when enabled."""
        policy = EscalationPolicy(
            dispatcher=mock_dispatcher,
            enable_pro_diagnosis=True,
        )
        result = policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert result.diagnosis is not None
        assert "Diagnosis:" in result.diagnosis

    def test_dispatcher_called_correctly(self, mock_dispatcher):
        """Dispatcher is called with qa_review."""
        policy = EscalationPolicy(
            dispatcher=mock_dispatcher,
            enable_pro_diagnosis=True,
        )
        policy.on_blocked(
            task_id="task_001",
            error_history=["Error 1", "Error 2"],
            last_output="Test output",
        )
        mock_dispatcher.send_request.assert_called_once()
        call_args = mock_dispatcher.send_request.call_args
        assert call_args[0][0] == "qa_review"

    def test_diagnosis_failure_returns_none(self, mock_dispatcher):
        """Failed diagnosis returns None."""
        mock_dispatcher.send_request.side_effect = Exception("API error")
        policy = EscalationPolicy(
            dispatcher=mock_dispatcher,
            enable_pro_diagnosis=True,
        )
        result = policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert result.diagnosis is None

    def test_unsuccessful_response_returns_none(self, mock_dispatcher):
        """Unsuccessful response returns None for diagnosis."""
        mock_dispatcher.send_request.return_value.success = False
        policy = EscalationPolicy(
            dispatcher=mock_dispatcher,
            enable_pro_diagnosis=True,
        )
        result = policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output="Output",
        )
        assert result.diagnosis is None


# =============================================================================
# ESCALATION POLICY - SUMMARY TESTS
# =============================================================================


class TestEscalationPolicySummary:
    """Tests for summary generation."""

    def test_summary_contains_task_id(self, escalation_policy):
        """Summary contains task ID."""
        result = escalation_policy.on_blocked(
            task_id="my_task_123",
            error_history=["Error"],
            last_output="Output",
        )
        assert "my_task_123" in result.summary

    def test_summary_contains_attempt_count(self, escalation_policy):
        """Summary contains attempt count."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["Error 1", "Error 2", "Error 3"],
            last_output="Output",
        )
        assert "3 failed attempts" in result.summary

    def test_summary_contains_last_error(self, escalation_policy):
        """Summary contains last error."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["First error", "Second error", "Final error here"],
            last_output="Output",
        )
        assert "Final error here" in result.summary

    def test_summary_with_empty_error_history(self, escalation_policy):
        """Summary handles empty error history."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=[],
            last_output="Output",
        )
        assert "Unknown" in result.summary

    def test_summary_contains_recommendations(self, escalation_policy):
        """Summary contains recommendations."""
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=["TypeError: error"],
            last_output="Output",
        )
        assert "Recommendations:" in result.summary


# =============================================================================
# ESCALATION RESULT DATACLASS TESTS
# =============================================================================


class TestEscalationResult:
    """Tests for EscalationResult dataclass."""

    def test_dataclass_creation(self):
        """EscalationResult can be created with required fields."""
        result = EscalationResult(
            task_id="task_001",
            escalated=True,
            error_history=["Error"],
            last_output="Output",
            timestamp=datetime.now(),
        )
        assert result.task_id == "task_001"
        assert result.escalated is True

    def test_optional_fields_default(self):
        """Optional fields have default values."""
        result = EscalationResult(
            task_id="task_001",
            escalated=True,
            error_history=[],
            last_output="",
            timestamp=datetime.now(),
        )
        assert result.diagnosis is None
        assert result.recommendations == []
        assert result.summary == ""

    def test_all_fields_set(self):
        """All fields can be set."""
        timestamp = datetime.now()
        result = EscalationResult(
            task_id="task_001",
            escalated=True,
            error_history=["Error 1", "Error 2"],
            last_output="Final output",
            timestamp=timestamp,
            diagnosis="This is a diagnosis",
            recommendations=["Rec 1", "Rec 2"],
            summary="Summary text",
        )
        assert result.task_id == "task_001"
        assert result.escalated is True
        assert result.error_history == ["Error 1", "Error 2"]
        assert result.last_output == "Final output"
        assert result.timestamp == timestamp
        assert result.diagnosis == "This is a diagnosis"
        assert result.recommendations == ["Rec 1", "Rec 2"]
        assert result.summary == "Summary text"


# =============================================================================
# INTEGRATION TESTS - RETRY + ESCALATION
# =============================================================================


class TestRetryEscalationIntegration:
    """Integration tests combining retry and escalation policies."""

    def test_retry_exhaustion_triggers_escalation(self):
        """Exhausted retries leads to escalation."""
        retry_policy = RetryPolicy(max_attempts=3)
        escalation_policy = EscalationPolicy()

        # Simulate retry loop
        for i in range(3):
            retry_policy.record_attempt(success=False, error=f"Error {i+1}")

        assert retry_policy.should_retry() is False

        # Escalate
        result = escalation_policy.on_blocked(
            task_id="task_001",
            error_history=retry_policy.get_error_history(),
            last_output="Final test output",
        )

        assert result.escalated is True
        assert result.error_history == ["Error 1", "Error 2", "Error 3"]

    def test_success_does_not_escalate(self):
        """Successful retry does not need escalation."""
        retry_policy = RetryPolicy(max_attempts=3)

        retry_policy.record_attempt(success=False, error="Error 1")
        retry_policy.record_attempt(success=True)

        assert retry_policy.is_complete is True
        # No escalation needed

    def test_reset_and_retry_cycle(self):
        """Policy can be reset and reused for new tasks."""
        retry_policy = RetryPolicy(max_attempts=2)

        # First task fails
        retry_policy.record_attempt(success=False, error="Error 1")
        retry_policy.record_attempt(success=False, error="Error 2")
        assert retry_policy.should_retry() is False

        # Reset for second task
        retry_policy.reset()
        assert retry_policy.should_retry() is True
        assert retry_policy.get_error_history() == []

        # Second task succeeds
        retry_policy.record_attempt(success=True)
        assert retry_policy.is_complete is True

    def test_escalation_callback_with_retry_errors(self):
        """Escalation callback receives retry error history."""
        retry_policy = RetryPolicy(max_attempts=2)
        captured_results = []

        def capture(result):
            captured_results.append(result)

        escalation_policy = EscalationPolicy(on_escalation_callback=capture)

        # Exhaust retries
        retry_policy.record_attempt(success=False, error="Network timeout")
        retry_policy.record_attempt(success=False, error="Connection refused")

        # Escalate
        escalation_policy.on_blocked(
            task_id="task_network",
            error_history=retry_policy.get_error_history(),
            last_output="Failed to connect",
        )

        assert len(captured_results) == 1
        assert "Network timeout" in captured_results[0].error_history
        assert "Connection refused" in captured_results[0].error_history


# =============================================================================
# STRESS / BOUNDARY TESTS
# =============================================================================


class TestBoundaryConditions:
    """Boundary and stress tests."""

    def test_large_max_attempts(self):
        """Policy works with large max_attempts."""
        policy = RetryPolicy(max_attempts=1000)
        for i in range(999):
            policy.record_attempt(success=False, error=f"Error {i+1}")
        assert policy.should_retry() is True
        policy.record_attempt(success=False, error="Error 1000")
        assert policy.should_retry() is False

    def test_very_small_delays(self):
        """Policy handles very small delays."""
        policy = RetryPolicy(base_delay=0.001, max_delay=0.01)
        policy.record_attempt(success=False, error="Error")
        delay = policy.get_backoff_delay()
        assert delay >= 0.001
        assert delay <= 0.01

    def test_large_delays(self):
        """Policy handles large delays."""
        policy = RetryPolicy(base_delay=60.0, max_delay=3600.0)
        policy.record_attempt(success=False, error="Error")
        assert policy.get_backoff_delay() == 60.0

    def test_many_errors_in_history(self):
        """Policy handles many errors in history."""
        policy = RetryPolicy(max_attempts=100)
        for i in range(100):
            policy.record_attempt(success=False, error=f"Error {i+1}")
        assert len(policy.get_error_history()) == 100

    def test_escalation_with_large_error_history(self):
        """Escalation handles large error history."""
        policy = EscalationPolicy()
        large_history = [f"Error {i}" for i in range(100)]
        result = policy.on_blocked(
            task_id="task_001",
            error_history=large_history,
            last_output="Output",
        )
        assert len(result.error_history) == 100
        assert "100 failed attempts" in result.summary

    def test_escalation_with_long_output(self):
        """Escalation handles long output strings."""
        policy = EscalationPolicy()
        long_output = "X" * 50000
        result = policy.on_blocked(
            task_id="task_001",
            error_history=["Error"],
            last_output=long_output,
        )
        assert len(result.last_output) == 50000
