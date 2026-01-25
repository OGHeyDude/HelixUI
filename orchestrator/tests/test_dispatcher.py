"""Comprehensive tests for orchestrator/dispatcher.py.

Tests cover:
- TASK_TYPE_ROUTING mapping validation
- HealthCheckResult dataclass behavior
- AllProxiesHealthResult dataclass and computed properties
- DispatchResult dataclass behavior
- ParsedResponse dataclass behavior
- check_proxy_health() function with various scenarios
- check_all_proxies() function
- ModelDispatcher class initialization
- route_to_model() routing logic
- send_request() with success and failure cases
- parse_response() for all formats
- Error handling: timeouts, connection failures, retries
- Fallback and degraded mode scenarios
"""

import json
import os
import time
import pytest
from unittest.mock import patch, MagicMock, Mock
from dataclasses import FrozenInstanceError

import httpx

from orchestrator.dispatcher import (
    # Exceptions
    UnknownTaskTypeError,
    ParseError,
    # Dataclasses
    HealthCheckResult,
    AllProxiesHealthResult,
    DispatchResult,
    ParsedResponse,
    # Constants
    TASK_TYPE_ROUTING,
    # Functions
    check_proxy_health,
    check_all_proxies,
    # Classes
    ModelDispatcher,
)
from orchestrator.config import ConfigError, ModelConfig
from orchestrator.prompts import TemplateNotFoundError


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def clean_env():
    """Ensure env vars are clean before and after each test."""
    env_vars = ["HC_FLASH_PORT", "HC_PRO_PORT", "HC_OPUS_PORT"]
    original = {var: os.environ.get(var) for var in env_vars}

    for var in env_vars:
        if var in os.environ:
            del os.environ[var]

    yield

    for var, value in original.items():
        if value is None:
            os.environ.pop(var, None)
        else:
            os.environ[var] = value


@pytest.fixture
def mock_healthy_response():
    """Mock httpx response for a healthy proxy."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    return mock_response


@pytest.fixture
def mock_successful_chat_response():
    """Mock httpx response for a successful chat completion."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "Test response content"
                }
            }
        ]
    }
    return mock_response


@pytest.fixture
def mock_httpx_client():
    """Mock httpx.Client for controlled testing."""
    with patch("orchestrator.dispatcher.httpx.Client") as mock_client:
        yield mock_client


@pytest.fixture
def dispatcher_no_health_check():
    """Create a dispatcher without health check."""
    return ModelDispatcher(check_health=False)


@pytest.fixture
def tdd_prompt_vars():
    """Valid prompt variables for tdd_worker."""
    return {
        "task_description": "Implement a sum function",
        "target_file": "sum.py",
        "phase": "green",
        "strategy": "incremental",  # ADR-000 strategy field
        "strategy_hints": "",  # ADR-000 strategy hints
        "constraints": "",  # Empty constraints (task has none)
        "pattern_examples": "",  # Empty pattern examples
        "code": "def sum(a, b): pass",
        "test_results": "No tests yet",
        "previous_error": "",
        "enriched_context": "Context: Working on basic arithmetic functions",
        "modification_anchor": "",  # Empty for non-WIRE tasks
    }


@pytest.fixture
def qa_prompt_vars():
    """Valid prompt variables for qa_review."""
    return {
        "task_description": "Review sum function",
        "code": "def sum(a, b): return a + b",
        "test_results": "All tests passed",
        "integration_context": "",  # Empty for unit tests
    }


@pytest.fixture
def strategic_prompt_vars():
    """Valid prompt variables for strategic_filter."""
    return {
        "task_description": "Validate task alignment",
        "northstar": "Build a calculator app",
        "roadmap_context": "Phase 1: Core features",
        "files_changed": "calculator.py",
        "work_summary": "Implemented basic addition",
        "current_phase": "Phase 1",
    }


@pytest.fixture
def memory_prompt_vars():
    """Valid prompt variables for memory_update."""
    return {
        "session_context": "Working on calculator",
        "completed_tasks": "- Implemented sum function",
        "decisions": "- Use pytest for testing",
        "verification_results": "All claims verified (100% pass)",
    }


# =============================================================================
# TASK_TYPE_ROUTING Constant Tests
# =============================================================================


class TestTaskTypeRouting:
    """Tests for TASK_TYPE_ROUTING constant."""

    def test_tdd_worker_routes_to_flash(self):
        """tdd_worker task routes to flash model."""
        assert TASK_TYPE_ROUTING["tdd_worker"] == "flash"

    def test_qa_review_routes_to_pro(self):
        """qa_review task routes to pro model."""
        assert TASK_TYPE_ROUTING["qa_review"] == "pro"

    def test_strategic_filter_routes_to_opus(self):
        """strategic_filter task routes to opus model."""
        assert TASK_TYPE_ROUTING["strategic_filter"] == "opus"

    def test_memory_update_routes_to_opus(self):
        """memory_update task routes to opus model."""
        assert TASK_TYPE_ROUTING["memory_update"] == "opus"

    def test_ticket_validation_routes_to_flash(self):
        """ticket_validation task routes to flash model."""
        assert TASK_TYPE_ROUTING["ticket_validation"] == "flash"

    def test_all_task_types_present(self):
        """TASK_TYPE_ROUTING contains all expected task types."""
        expected_types = {
            "tdd_worker",
            "qa_review",
            "strategic_filter",
            "memory_update",
            "ticket_validation",
        }
        assert set(TASK_TYPE_ROUTING.keys()) == expected_types

    def test_routing_count(self):
        """TASK_TYPE_ROUTING has exactly 5 mappings."""
        assert len(TASK_TYPE_ROUTING) == 5

    def test_all_routes_are_valid_models(self):
        """All routes point to valid model names."""
        valid_models = {"flash", "pro", "opus"}
        for task_type, model in TASK_TYPE_ROUTING.items():
            assert model in valid_models, f"{task_type} routes to invalid model {model}"

    def test_flash_handles_fast_tasks(self):
        """Flash model handles fast execution tasks."""
        flash_tasks = [k for k, v in TASK_TYPE_ROUTING.items() if v == "flash"]
        assert "tdd_worker" in flash_tasks
        assert "ticket_validation" in flash_tasks

    def test_pro_handles_qa_tasks(self):
        """Pro model handles quality assurance tasks."""
        pro_tasks = [k for k, v in TASK_TYPE_ROUTING.items() if v == "pro"]
        assert "qa_review" in pro_tasks

    def test_opus_handles_strategic_tasks(self):
        """Opus model handles strategic/complex tasks."""
        opus_tasks = [k for k, v in TASK_TYPE_ROUTING.items() if v == "opus"]
        assert "strategic_filter" in opus_tasks
        assert "memory_update" in opus_tasks


# =============================================================================
# HealthCheckResult Dataclass Tests
# =============================================================================


class TestHealthCheckResult:
    """Tests for HealthCheckResult dataclass."""

    def test_create_healthy_result(self):
        """HealthCheckResult can represent a healthy proxy."""
        result = HealthCheckResult(healthy=True, latency_ms=50, error=None)
        assert result.healthy is True
        assert result.latency_ms == 50
        assert result.error is None

    def test_create_unhealthy_result(self):
        """HealthCheckResult can represent an unhealthy proxy."""
        result = HealthCheckResult(
            healthy=False, latency_ms=100, error="Connection refused"
        )
        assert result.healthy is False
        assert result.latency_ms == 100
        assert result.error == "Connection refused"

    def test_healthy_result_with_zero_latency(self):
        """HealthCheckResult can have zero latency (immediate response)."""
        result = HealthCheckResult(healthy=True, latency_ms=0, error=None)
        assert result.latency_ms == 0

    def test_unhealthy_result_with_timeout_error(self):
        """HealthCheckResult can capture timeout errors."""
        result = HealthCheckResult(
            healthy=False, latency_ms=5000, error="Timeout after 5000ms"
        )
        assert result.healthy is False
        assert "Timeout" in result.error

    def test_result_equality(self):
        """Two HealthCheckResults with same values are equal."""
        r1 = HealthCheckResult(healthy=True, latency_ms=50, error=None)
        r2 = HealthCheckResult(healthy=True, latency_ms=50, error=None)
        assert r1 == r2

    def test_result_inequality_healthy(self):
        """HealthCheckResults with different healthy values are not equal."""
        r1 = HealthCheckResult(healthy=True, latency_ms=50, error=None)
        r2 = HealthCheckResult(healthy=False, latency_ms=50, error=None)
        assert r1 != r2

    def test_result_inequality_latency(self):
        """HealthCheckResults with different latency are not equal."""
        r1 = HealthCheckResult(healthy=True, latency_ms=50, error=None)
        r2 = HealthCheckResult(healthy=True, latency_ms=100, error=None)
        assert r1 != r2

    def test_result_inequality_error(self):
        """HealthCheckResults with different errors are not equal."""
        r1 = HealthCheckResult(healthy=False, latency_ms=50, error="Error A")
        r2 = HealthCheckResult(healthy=False, latency_ms=50, error="Error B")
        assert r1 != r2

    def test_result_is_mutable(self):
        """HealthCheckResult is a regular dataclass (mutable)."""
        result = HealthCheckResult(healthy=True, latency_ms=50, error=None)
        result.healthy = False
        assert result.healthy is False


# =============================================================================
# AllProxiesHealthResult Dataclass Tests
# =============================================================================


class TestAllProxiesHealthResult:
    """Tests for AllProxiesHealthResult dataclass."""

    def test_create_all_healthy(self):
        """AllProxiesHealthResult with all healthy proxies."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=True, latency_ms=20, error=None)
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.flash.healthy is True
        assert result.pro.healthy is True
        assert result.opus.healthy is True

    def test_create_partial_healthy(self):
        """AllProxiesHealthResult with some unhealthy proxies."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.flash.healthy is True
        assert result.pro.healthy is False
        assert result.opus.healthy is True

    def test_create_all_unhealthy(self):
        """AllProxiesHealthResult with all unhealthy proxies."""
        flash = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=False, latency_ms=0, error="Down")

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.flash.healthy is False
        assert result.pro.healthy is False
        assert result.opus.healthy is False


class TestAllProxiesHealthResultOverallStatus:
    """Tests for AllProxiesHealthResult.overall_status property."""

    def test_all_healthy_status(self):
        """overall_status is 'all_healthy' when all proxies healthy."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=True, latency_ms=20, error=None)
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "all_healthy"

    def test_degraded_one_unhealthy(self):
        """overall_status is 'degraded' when one proxy unhealthy."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "degraded"

    def test_degraded_two_unhealthy(self):
        """overall_status is 'degraded' when two proxies unhealthy."""
        flash = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "degraded"

    def test_offline_all_unhealthy(self):
        """overall_status is 'offline' when all proxies unhealthy."""
        flash = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=False, latency_ms=0, error="Down")

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "offline"

    def test_only_flash_healthy(self):
        """overall_status is 'degraded' when only flash healthy."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=False, latency_ms=0, error="Down")

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "degraded"

    def test_only_pro_healthy(self):
        """overall_status is 'degraded' when only pro healthy."""
        flash = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        pro = HealthCheckResult(healthy=True, latency_ms=20, error=None)
        opus = HealthCheckResult(healthy=False, latency_ms=0, error="Down")

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "degraded"

    def test_only_opus_healthy(self):
        """overall_status is 'degraded' when only opus healthy."""
        flash = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert result.overall_status == "degraded"


class TestAllProxiesHealthResultSummary:
    """Tests for AllProxiesHealthResult.summary property."""

    def test_summary_all_healthy(self):
        """summary shows OK with latency for healthy proxies."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=True, latency_ms=20, error=None)
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        summary = result.summary

        assert "Flash: OK (10ms)" in summary
        assert "Pro: OK (20ms)" in summary
        assert "Opus: OK (30ms)" in summary

    def test_summary_all_unhealthy(self):
        """summary shows FAIL with error for unhealthy proxies."""
        flash = HealthCheckResult(healthy=False, latency_ms=0, error="Connection refused")
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Timeout")
        opus = HealthCheckResult(healthy=False, latency_ms=0, error="Server error")

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        summary = result.summary

        assert "Flash: FAIL (Connection refused)" in summary
        assert "Pro: FAIL (Timeout)" in summary
        assert "Opus: FAIL (Server error)" in summary

    def test_summary_mixed_status(self):
        """summary correctly shows mixed healthy/unhealthy status."""
        flash = HealthCheckResult(healthy=True, latency_ms=15, error=None)
        pro = HealthCheckResult(healthy=False, latency_ms=0, error="Down")
        opus = HealthCheckResult(healthy=True, latency_ms=25, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        summary = result.summary

        assert "Flash: OK (15ms)" in summary
        assert "Pro: FAIL (Down)" in summary
        assert "Opus: OK (25ms)" in summary

    def test_summary_format_pipe_separated(self):
        """summary uses pipe separator between proxy statuses."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=True, latency_ms=20, error=None)
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        assert " | " in result.summary

    def test_summary_order_flash_pro_opus(self):
        """summary maintains Flash, Pro, Opus order."""
        flash = HealthCheckResult(healthy=True, latency_ms=10, error=None)
        pro = HealthCheckResult(healthy=True, latency_ms=20, error=None)
        opus = HealthCheckResult(healthy=True, latency_ms=30, error=None)

        result = AllProxiesHealthResult(flash=flash, pro=pro, opus=opus)
        summary = result.summary

        flash_pos = summary.find("Flash")
        pro_pos = summary.find("Pro")
        opus_pos = summary.find("Opus")

        assert flash_pos < pro_pos < opus_pos


# =============================================================================
# DispatchResult Dataclass Tests
# =============================================================================


class TestDispatchResult:
    """Tests for DispatchResult dataclass."""

    def test_create_successful_result(self):
        """DispatchResult can represent a successful dispatch."""
        result = DispatchResult(
            success=True,
            response="Model response",
            latency_ms=150,
            model_used="flash",
            error=None,
        )
        assert result.success is True
        assert result.response == "Model response"
        assert result.latency_ms == 150
        assert result.model_used == "flash"
        assert result.error is None

    def test_create_failed_result(self):
        """DispatchResult can represent a failed dispatch."""
        result = DispatchResult(
            success=False,
            response="",
            latency_ms=5000,
            model_used="pro",
            error="Request timeout",
        )
        assert result.success is False
        assert result.response == ""
        assert result.latency_ms == 5000
        assert result.model_used == "pro"
        assert result.error == "Request timeout"

    def test_successful_result_empty_response(self):
        """DispatchResult can have empty response on success (edge case)."""
        result = DispatchResult(
            success=True,
            response="",
            latency_ms=50,
            model_used="flash",
            error=None,
        )
        assert result.success is True
        assert result.response == ""

    def test_result_equality(self):
        """Two DispatchResults with same values are equal."""
        r1 = DispatchResult(success=True, response="Test", latency_ms=50, model_used="flash", error=None)
        r2 = DispatchResult(success=True, response="Test", latency_ms=50, model_used="flash", error=None)
        assert r1 == r2

    def test_result_inequality(self):
        """DispatchResults with different values are not equal."""
        r1 = DispatchResult(success=True, response="Test", latency_ms=50, model_used="flash", error=None)
        r2 = DispatchResult(success=False, response="Test", latency_ms=50, model_used="flash", error=None)
        assert r1 != r2

    def test_model_used_field(self):
        """DispatchResult includes model_used field."""
        result = DispatchResult(
            success=True,
            response="Test",
            latency_ms=100,
            model_used="opus",
            error=None,
        )
        assert result.model_used == "opus"


# =============================================================================
# ParsedResponse Dataclass Tests
# =============================================================================


class TestParsedResponse:
    """Tests for ParsedResponse dataclass."""

    def test_create_text_response(self):
        """ParsedResponse can hold text content."""
        result = ParsedResponse(
            content="Plain text content",
            format="text",
            warnings=[],
        )
        assert result.content == "Plain text content"
        assert result.format == "text"
        assert result.warnings == []

    def test_create_code_response(self):
        """ParsedResponse can hold code content."""
        result = ParsedResponse(
            content="def foo(): pass",
            format="code",
            warnings=[],
        )
        assert result.format == "code"
        assert "def foo" in result.content

    def test_create_json_response(self):
        """ParsedResponse can hold JSON content."""
        result = ParsedResponse(
            content='{"key": "value"}',
            format="json",
            warnings=[],
        )
        assert result.format == "json"

    def test_create_decision_response(self):
        """ParsedResponse can hold decision content."""
        result = ParsedResponse(
            content="APPROVED",
            format="decision",
            warnings=[],
        )
        assert result.content == "APPROVED"
        assert result.format == "decision"

    def test_response_with_warnings(self):
        """ParsedResponse can include warnings."""
        result = ParsedResponse(
            content="Some content",
            format="code",
            warnings=["No code blocks found", "Using raw response"],
        )
        assert len(result.warnings) == 2
        assert "No code blocks found" in result.warnings

    def test_response_equality(self):
        """Two ParsedResponses with same values are equal."""
        r1 = ParsedResponse(content="Test", format="text", warnings=[])
        r2 = ParsedResponse(content="Test", format="text", warnings=[])
        assert r1 == r2


# =============================================================================
# Exception Classes Tests
# =============================================================================


class TestUnknownTaskTypeError:
    """Tests for UnknownTaskTypeError exception."""

    def test_exception_can_be_raised(self):
        """UnknownTaskTypeError can be raised and caught."""
        with pytest.raises(UnknownTaskTypeError):
            raise UnknownTaskTypeError("Unknown task type")

    def test_exception_message(self):
        """UnknownTaskTypeError preserves error message."""
        with pytest.raises(UnknownTaskTypeError) as exc_info:
            raise UnknownTaskTypeError("Invalid type: foobar")
        assert "foobar" in str(exc_info.value)

    def test_exception_inheritance(self):
        """UnknownTaskTypeError inherits from Exception."""
        assert issubclass(UnknownTaskTypeError, Exception)


class TestParseError:
    """Tests for ParseError exception."""

    def test_exception_can_be_raised(self):
        """ParseError can be raised and caught."""
        with pytest.raises(ParseError):
            raise ParseError("Failed to parse")

    def test_exception_message(self):
        """ParseError preserves error message."""
        with pytest.raises(ParseError) as exc_info:
            raise ParseError("Invalid JSON: {broken")
        assert "Invalid JSON" in str(exc_info.value)

    def test_exception_inheritance(self):
        """ParseError inherits from Exception."""
        assert issubclass(ParseError, Exception)


# =============================================================================
# check_proxy_health() Function Tests
# =============================================================================


class TestCheckProxyHealth:
    """Tests for check_proxy_health() function."""

    def test_healthy_proxy(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health returns healthy=True for responsive proxy."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("flash")

        assert result.healthy is True
        assert result.error is None
        assert result.latency_ms >= 0

    def test_unhealthy_timeout(self, clean_env, mock_httpx_client):
        """check_proxy_health returns healthy=False on timeout."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.side_effect = httpx.TimeoutException("Timed out")
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("flash", timeout=1.0)

        assert result.healthy is False
        assert "Timeout" in result.error
        assert "flash" in result.error

    def test_unhealthy_connection_error(self, clean_env, mock_httpx_client):
        """check_proxy_health returns healthy=False on connection error."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.side_effect = httpx.ConnectError("Connection refused")
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("pro")

        assert result.healthy is False
        assert "Connection failed" in result.error
        assert "pro" in result.error

    def test_unhealthy_generic_error(self, clean_env, mock_httpx_client):
        """check_proxy_health handles unexpected errors gracefully."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.side_effect = RuntimeError("Unexpected error")
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("opus")

        assert result.healthy is False
        assert "Error" in result.error
        assert "opus" in result.error

    def test_check_flash_proxy(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health works for flash model."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("flash")
        assert result.healthy is True

    def test_check_pro_proxy(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health works for pro model."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("pro")
        assert result.healthy is True

    def test_check_opus_proxy(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health works for opus model."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("opus")
        assert result.healthy is True

    def test_latency_measurement(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health measures latency correctly."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("flash")

        # Latency should be non-negative
        assert result.latency_ms >= 0

    def test_custom_timeout(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health respects custom timeout."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        result = check_proxy_health("flash", timeout=10.0)

        # Should use custom timeout
        mock_httpx_client.assert_called_once_with(timeout=10.0)

    def test_default_timeout(self, clean_env, mock_httpx_client, mock_healthy_response):
        """check_proxy_health uses default 5.0s timeout."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.get.return_value = mock_healthy_response
        mock_httpx_client.return_value = mock_client_instance

        check_proxy_health("flash")

        mock_httpx_client.assert_called_once_with(timeout=5.0)

    def test_invalid_model_raises_config_error(self, clean_env):
        """check_proxy_health raises ConfigError for invalid model."""
        with pytest.raises(ConfigError):
            check_proxy_health("invalid_model")


# =============================================================================
# check_all_proxies() Function Tests
# =============================================================================


class TestCheckAllProxies:
    """Tests for check_all_proxies() function."""

    def test_returns_all_proxies_result(self, clean_env):
        """check_all_proxies returns AllProxiesHealthResult."""
        with patch("orchestrator.dispatcher.check_proxy_health") as mock_check:
            mock_check.return_value = HealthCheckResult(
                healthy=True, latency_ms=10, error=None
            )

            result = check_all_proxies()

            assert isinstance(result, AllProxiesHealthResult)
            assert result.flash is not None
            assert result.pro is not None
            assert result.opus is not None

    def test_checks_all_three_models(self, clean_env):
        """check_all_proxies checks flash, pro, and opus."""
        with patch("orchestrator.dispatcher.check_proxy_health") as mock_check:
            mock_check.return_value = HealthCheckResult(
                healthy=True, latency_ms=10, error=None
            )

            check_all_proxies()

            # Should be called exactly 3 times
            assert mock_check.call_count == 3

            # Extract model names from calls
            called_models = [call[0][0] for call in mock_check.call_args_list]
            assert "flash" in called_models
            assert "pro" in called_models
            assert "opus" in called_models

    def test_all_healthy(self, clean_env):
        """check_all_proxies returns all_healthy when all proxies OK."""
        with patch("orchestrator.dispatcher.check_proxy_health") as mock_check:
            mock_check.return_value = HealthCheckResult(
                healthy=True, latency_ms=10, error=None
            )

            result = check_all_proxies()

            assert result.overall_status == "all_healthy"

    def test_degraded_mode(self, clean_env):
        """check_all_proxies returns degraded when some proxies down."""
        def mock_health(model_name, timeout=5.0):
            if model_name == "flash":
                return HealthCheckResult(healthy=True, latency_ms=10, error=None)
            else:
                return HealthCheckResult(healthy=False, latency_ms=0, error="Down")

        with patch("orchestrator.dispatcher.check_proxy_health", side_effect=mock_health):
            result = check_all_proxies()

            assert result.overall_status == "degraded"

    def test_offline_mode(self, clean_env):
        """check_all_proxies returns offline when all proxies down."""
        with patch("orchestrator.dispatcher.check_proxy_health") as mock_check:
            mock_check.return_value = HealthCheckResult(
                healthy=False, latency_ms=0, error="Connection refused"
            )

            result = check_all_proxies()

            assert result.overall_status == "offline"

    def test_custom_timeout_passed_to_checks(self, clean_env):
        """check_all_proxies passes custom timeout to individual checks."""
        with patch("orchestrator.dispatcher.check_proxy_health") as mock_check:
            mock_check.return_value = HealthCheckResult(
                healthy=True, latency_ms=10, error=None
            )

            check_all_proxies(timeout=15.0)

            for call in mock_check.call_args_list:
                assert call[1]["timeout"] == 15.0


# =============================================================================
# ModelDispatcher Initialization Tests
# =============================================================================


class TestModelDispatcherInit:
    """Tests for ModelDispatcher initialization."""

    def test_init_without_health_check(self, clean_env):
        """ModelDispatcher can be created without health check."""
        dispatcher = ModelDispatcher(check_health=False)
        assert dispatcher._health_status is None

    def test_init_with_health_check(self, clean_env):
        """ModelDispatcher performs health check on init by default."""
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=True, latency_ms=10, error=None),
                pro=HealthCheckResult(healthy=True, latency_ms=20, error=None),
                opus=HealthCheckResult(healthy=True, latency_ms=30, error=None),
            )

            dispatcher = ModelDispatcher(check_health=True)

            mock_check.assert_called_once()
            assert dispatcher._health_status is not None

    def test_default_timeout(self, clean_env):
        """ModelDispatcher has default 30s timeout."""
        dispatcher = ModelDispatcher(check_health=False)
        assert dispatcher.timeout == 30.0

    def test_custom_timeout(self, clean_env):
        """ModelDispatcher accepts custom timeout."""
        dispatcher = ModelDispatcher(check_health=False, timeout=60.0)
        assert dispatcher.timeout == 60.0


# =============================================================================
# ModelDispatcher.route_to_model() Tests
# =============================================================================


class TestModelDispatcherRouteToModel:
    """Tests for ModelDispatcher.route_to_model() method."""

    def test_route_tdd_worker_to_flash(self, dispatcher_no_health_check):
        """route_to_model routes tdd_worker to flash."""
        model = dispatcher_no_health_check.route_to_model("tdd_worker")
        assert model == "flash"

    def test_route_qa_review_to_pro(self, dispatcher_no_health_check):
        """route_to_model routes qa_review to pro."""
        model = dispatcher_no_health_check.route_to_model("qa_review")
        assert model == "pro"

    def test_route_strategic_filter_to_opus(self, dispatcher_no_health_check):
        """route_to_model routes strategic_filter to opus."""
        model = dispatcher_no_health_check.route_to_model("strategic_filter")
        assert model == "opus"

    def test_route_memory_update_to_opus(self, dispatcher_no_health_check):
        """route_to_model routes memory_update to opus."""
        model = dispatcher_no_health_check.route_to_model("memory_update")
        assert model == "opus"

    def test_route_ticket_validation_to_flash(self, dispatcher_no_health_check):
        """route_to_model routes ticket_validation to flash."""
        model = dispatcher_no_health_check.route_to_model("ticket_validation")
        assert model == "flash"

    def test_unknown_task_type_raises_error(self, dispatcher_no_health_check):
        """route_to_model raises UnknownTaskTypeError for invalid task type."""
        with pytest.raises(UnknownTaskTypeError) as exc_info:
            dispatcher_no_health_check.route_to_model("invalid_task")

        assert "Unknown task type: 'invalid_task'" in str(exc_info.value)

    def test_error_message_lists_valid_types(self, dispatcher_no_health_check):
        """UnknownTaskTypeError message lists valid task types."""
        with pytest.raises(UnknownTaskTypeError) as exc_info:
            dispatcher_no_health_check.route_to_model("invalid")

        error_msg = str(exc_info.value)
        assert "tdd_worker" in error_msg
        assert "qa_review" in error_msg
        assert "strategic_filter" in error_msg
        assert "memory_update" in error_msg

    def test_empty_task_type_raises_error(self, dispatcher_no_health_check):
        """route_to_model raises error for empty string."""
        with pytest.raises(UnknownTaskTypeError):
            dispatcher_no_health_check.route_to_model("")

    def test_case_sensitive_task_types(self, dispatcher_no_health_check):
        """route_to_model is case-sensitive."""
        with pytest.raises(UnknownTaskTypeError):
            dispatcher_no_health_check.route_to_model("TDD_WORKER")

        with pytest.raises(UnknownTaskTypeError):
            dispatcher_no_health_check.route_to_model("Tdd_Worker")


# =============================================================================
# ModelDispatcher.send_request() Success Tests
# =============================================================================


class TestModelDispatcherSendRequestSuccess:
    """Tests for ModelDispatcher.send_request() successful scenarios."""

    def test_successful_tdd_request(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request returns success for tdd_worker task."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "def sum(a, b): return a + b"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        assert result.success is True
        assert "sum" in result.response
        assert result.error is None

    def test_successful_qa_request(
        self, dispatcher_no_health_check, qa_prompt_vars, mock_httpx_client
    ):
        """send_request returns success for qa_review task."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "APPROVED\n\nCode looks good."
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request("qa_review", qa_prompt_vars)

        assert result.success is True
        assert "APPROVED" in result.response

    def test_successful_strategic_request(
        self, dispatcher_no_health_check, strategic_prompt_vars, mock_httpx_client
    ):
        """send_request returns success for strategic_filter task."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "APPROVED: Aligns with NorthStar goals"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "strategic_filter", strategic_prompt_vars
        )

        assert result.success is True

    def test_successful_memory_request(
        self, dispatcher_no_health_check, memory_prompt_vars, mock_httpx_client
    ):
        """send_request returns success for memory_update task."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "## Session Summary\nImplemented sum function."
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "memory_update", memory_prompt_vars
        )

        assert result.success is True

    def test_latency_tracked_on_success(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request tracks latency on successful request."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "response content"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        assert result.latency_ms >= 0


# =============================================================================
# ModelDispatcher.send_request() Failure Tests
# =============================================================================


class TestModelDispatcherSendRequestFailure:
    """Tests for ModelDispatcher.send_request() failure scenarios."""

    def test_unknown_task_type_failure(self, dispatcher_no_health_check):
        """send_request raises UnknownTaskTypeError for invalid task type."""
        with pytest.raises(UnknownTaskTypeError):
            dispatcher_no_health_check.send_request("invalid_task", {})

    def test_missing_prompt_variable(self, dispatcher_no_health_check, mock_httpx_client):
        """send_request returns failure when prompt variable missing."""
        incomplete_vars = {"task_description": "Test"}  # Missing code, test_results

        result = dispatcher_no_health_check.send_request("tdd_worker", incomplete_vars)

        assert result.success is False
        assert "Missing prompt variable" in result.error

    def test_timeout_failure(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request returns failure on timeout."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.TimeoutException("Timed out")
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert "timeout" in result.error.lower()

    def test_connection_error_failure(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request returns failure on connection error."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.ConnectError("Connection refused")
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert "Connection failed" in result.error

    def test_http_error_status(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request returns failure on non-200 HTTP status."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert "500" in result.error

    def test_http_401_unauthorized(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request returns failure on 401 Unauthorized."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_response.text = "Unauthorized"
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert "401" in result.error

    def test_http_429_rate_limit(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request returns failure on 429 Rate Limit."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_response.text = "Too Many Requests"
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert "429" in result.error

    def test_generic_exception_failure(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request handles unexpected exceptions gracefully."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = RuntimeError("Unexpected failure")
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert "error" in result.error.lower()


# =============================================================================
# ModelDispatcher.send_request() Retry Tests
# =============================================================================


class TestModelDispatcherSendRequestRetry:
    """Tests for ModelDispatcher.send_request() retry logic."""

    def test_retry_on_transient_failure(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request retries on transient failures."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        # First call fails, second succeeds
        mock_response_success = MagicMock()
        mock_response_success.status_code = 200
        mock_response_success.json.return_value = {
            "response": "Success after retry"
        }

        mock_client_instance.post.side_effect = [
            httpx.TimeoutException("First timeout"),
            mock_response_success,
        ]
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=2
        )

        assert result.success is True
        assert "Success after retry" in result.response

    def test_max_retries_exhausted(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request fails after exhausting retries."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.TimeoutException("Always timeout")
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=2
        )

        assert result.success is False
        # Should have been called 3 times (initial + 2 retries)
        assert mock_client_instance.post.call_count == 3

    def test_no_retry_when_max_retries_zero(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request doesn't retry when max_retries=0."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.TimeoutException("Timeout")
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars, max_retries=0
        )

        assert result.success is False
        assert mock_client_instance.post.call_count == 1

    def test_default_max_retries(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request uses default max_retries=2."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.ConnectError("Always fail")
        mock_httpx_client.return_value = mock_client_instance

        dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        # Default is 2 retries, so 3 total calls
        assert mock_client_instance.post.call_count == 3

    def test_exponential_backoff(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request uses exponential backoff between retries."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.TimeoutException("Timeout")
        mock_httpx_client.return_value = mock_client_instance

        with patch("orchestrator.dispatcher.time.sleep") as mock_sleep:
            dispatcher_no_health_check.send_request(
                "tdd_worker", tdd_prompt_vars, max_retries=2
            )

            # Should have slept twice (after first and second failures)
            assert mock_sleep.call_count == 2

            # Verify exponential backoff: 0.5 * 2^0 = 0.5, 0.5 * 2^1 = 1.0
            calls = mock_sleep.call_args_list
            assert calls[0][0][0] == 0.5  # First backoff
            assert calls[1][0][0] == 1.0  # Second backoff


# =============================================================================
# ModelDispatcher.send_request() Request Format Tests
# =============================================================================


class TestModelDispatcherSendRequestFormat:
    """Tests for ModelDispatcher.send_request() request format."""

    def test_prompt_endpoint_payload(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request sends payload to /prompt endpoint."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "response content"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        call_args = mock_client_instance.post.call_args
        payload = call_args[1]["json"]

        assert "prompt" in payload
        assert "workdir" in payload

    def test_payload_has_combined_prompt(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """send_request payload includes combined system and user prompt."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "response content"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        call_args = mock_client_instance.post.call_args
        payload = call_args[1]["json"]
        prompt = payload["prompt"]

        # Combined prompt should contain both system and user content
        assert isinstance(prompt, str)
        assert len(prompt) > 0

    def test_correct_endpoint_url(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client, clean_env
    ):
        """send_request posts to correct endpoint URL."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "response content"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        call_args = mock_client_instance.post.call_args
        url = call_args[0][0]

        assert "http://localhost:2412/prompt" == url

    def test_prompt_variables_formatted(
        self, dispatcher_no_health_check, mock_httpx_client
    ):
        """send_request formats prompt variables into template."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "response content"
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        custom_vars = {
            "task_description": "UNIQUE_TASK_DESCRIPTION",
            "target_file": "test.py",
            "phase": "green",
            "strategy": "incremental",  # ADR-000 strategy field
            "strategy_hints": "",  # ADR-000 strategy hints
            "constraints": "",
            "pattern_examples": "",
            "code": "UNIQUE_CODE",
            "test_results": "UNIQUE_TEST_RESULTS",
            "previous_error": "",
            "enriched_context": "Context",
            "modification_anchor": "",  # Empty for non-WIRE tasks
        }

        dispatcher_no_health_check.send_request("tdd_worker", custom_vars)

        call_args = mock_client_instance.post.call_args
        payload = call_args[1]["json"]
        prompt = payload["prompt"]

        assert "UNIQUE_TASK_DESCRIPTION" in prompt
        assert "UNIQUE_CODE" in prompt
        assert "UNIQUE_TEST_RESULTS" in prompt


# =============================================================================
# ModelDispatcher.parse_response() Text Format Tests
# =============================================================================


class TestModelDispatcherParseResponseText:
    """Tests for ModelDispatcher.parse_response() with text format."""

    def test_parse_text_returns_unchanged(self, dispatcher_no_health_check):
        """parse_response returns text unchanged."""
        raw = "This is plain text response."
        result = dispatcher_no_health_check.parse_response(raw, "text")

        assert result.content == raw
        assert result.format == "text"
        assert result.warnings == []

    def test_parse_text_with_special_characters(self, dispatcher_no_health_check):
        """parse_response handles special characters in text."""
        raw = "Text with special chars: @#$%^&*()"
        result = dispatcher_no_health_check.parse_response(raw, "text")

        assert result.content == raw

    def test_parse_text_multiline(self, dispatcher_no_health_check):
        """parse_response handles multiline text."""
        raw = "Line 1\nLine 2\nLine 3"
        result = dispatcher_no_health_check.parse_response(raw, "text")

        assert result.content == raw
        assert "\n" in result.content

    def test_parse_text_empty(self, dispatcher_no_health_check):
        """parse_response handles empty text."""
        result = dispatcher_no_health_check.parse_response("", "text")

        assert result.content == ""
        assert result.format == "text"


# =============================================================================
# ModelDispatcher.parse_response() Code Format Tests
# =============================================================================


class TestModelDispatcherParseResponseCode:
    """Tests for ModelDispatcher.parse_response() with code format."""

    def test_parse_code_from_markdown_block(self, dispatcher_no_health_check):
        """parse_response extracts code from markdown code blocks."""
        raw = """Here's the code:
```python
def foo():
    return 42
```
"""
        result = dispatcher_no_health_check.parse_response(raw, "code")

        assert result.format == "code"
        assert "def foo():" in result.content
        assert "return 42" in result.content

    def test_parse_code_multiple_blocks(self, dispatcher_no_health_check):
        """parse_response extracts multiple code blocks."""
        raw = """```python
def foo():
    pass
```

And another:

```python
def bar():
    pass
```
"""
        result = dispatcher_no_health_check.parse_response(raw, "code")

        assert "def foo():" in result.content
        assert "def bar():" in result.content

    def test_parse_code_no_language_specifier(self, dispatcher_no_health_check):
        """parse_response extracts code without language specifier."""
        raw = """```
plain code block
```
"""
        result = dispatcher_no_health_check.parse_response(raw, "code")

        assert "plain code block" in result.content

    def test_parse_code_no_blocks_warning(self, dispatcher_no_health_check):
        """parse_response warns when no code blocks found."""
        raw = "No code blocks here, just text."
        result = dispatcher_no_health_check.parse_response(raw, "code")

        assert result.content == raw
        assert len(result.warnings) > 0
        assert "No code blocks found" in result.warnings[0]

    def test_parse_code_returns_raw_when_no_blocks(self, dispatcher_no_health_check):
        """parse_response returns raw text when no code blocks found."""
        raw = "def foo(): pass  # inline code, not a block"
        result = dispatcher_no_health_check.parse_response(raw, "code")

        assert result.content == raw

    def test_parse_code_javascript_block(self, dispatcher_no_health_check):
        """parse_response handles JavaScript code blocks."""
        raw = """```javascript
function hello() {
    console.log('Hello');
}
```
"""
        result = dispatcher_no_health_check.parse_response(raw, "code")

        assert "function hello()" in result.content


# =============================================================================
# ModelDispatcher.parse_response() JSON Format Tests
# =============================================================================


class TestModelDispatcherParseResponseJson:
    """Tests for ModelDispatcher.parse_response() with JSON format."""

    def test_parse_json_direct(self, dispatcher_no_health_check):
        """parse_response parses direct JSON."""
        raw = '{"key": "value", "number": 42}'
        result = dispatcher_no_health_check.parse_response(raw, "json")

        assert result.format == "json"
        parsed = json.loads(result.content)
        assert parsed["key"] == "value"
        assert parsed["number"] == 42

    def test_parse_json_from_markdown_block(self, dispatcher_no_health_check):
        """parse_response extracts JSON from markdown block."""
        raw = """Here's the JSON:
```json
{"status": "ok", "data": [1, 2, 3]}
```
"""
        result = dispatcher_no_health_check.parse_response(raw, "json")

        parsed = json.loads(result.content)
        assert parsed["status"] == "ok"
        assert parsed["data"] == [1, 2, 3]

    def test_parse_json_nested(self, dispatcher_no_health_check):
        """parse_response handles nested JSON."""
        raw = '{"outer": {"inner": {"deep": true}}}'
        result = dispatcher_no_health_check.parse_response(raw, "json")

        parsed = json.loads(result.content)
        assert parsed["outer"]["inner"]["deep"] is True

    def test_parse_json_array(self, dispatcher_no_health_check):
        """parse_response handles JSON arrays."""
        raw = '[1, 2, 3, "four"]'
        result = dispatcher_no_health_check.parse_response(raw, "json")

        parsed = json.loads(result.content)
        assert parsed == [1, 2, 3, "four"]

    def test_parse_json_invalid_raises_error(self, dispatcher_no_health_check):
        """parse_response raises ParseError for invalid JSON."""
        raw = "This is not JSON at all"
        with pytest.raises(ParseError) as exc_info:
            dispatcher_no_health_check.parse_response(raw, "json")

        assert "Could not parse JSON" in str(exc_info.value)

    def test_parse_json_malformed_raises_error(self, dispatcher_no_health_check):
        """parse_response raises ParseError for malformed JSON."""
        raw = '{"key": "missing closing brace"'
        with pytest.raises(ParseError):
            dispatcher_no_health_check.parse_response(raw, "json")

    def test_parse_json_from_bad_markdown_block(self, dispatcher_no_health_check):
        """parse_response raises ParseError when JSON block contains invalid JSON."""
        raw = """```json
{not valid json}
```
"""
        with pytest.raises(ParseError):
            dispatcher_no_health_check.parse_response(raw, "json")


# =============================================================================
# ModelDispatcher.parse_response() Decision Format Tests
# =============================================================================


class TestModelDispatcherParseResponseDecision:
    """Tests for ModelDispatcher.parse_response() with decision format."""

    def test_parse_decision_approved(self, dispatcher_no_health_check):
        """parse_response extracts APPROVED decision."""
        raw = "After review, this code is APPROVED for merge."
        result = dispatcher_no_health_check.parse_response(raw, "decision")

        assert result.content == "APPROVED"
        assert result.format == "decision"

    def test_parse_decision_rejected(self, dispatcher_no_health_check):
        """parse_response extracts REJECTED decision."""
        raw = "Status: REJECTED\nReason: Missing tests"
        result = dispatcher_no_health_check.parse_response(raw, "decision")

        assert result.content == "REJECTED"

    def test_parse_decision_needs_refinement(self, dispatcher_no_health_check):
        """parse_response extracts NEEDS_REFINEMENT decision."""
        raw = "Decision: NEEDS_REFINEMENT - please address comments"
        result = dispatcher_no_health_check.parse_response(raw, "decision")

        assert result.content == "NEEDS_REFINEMENT"

    def test_parse_decision_case_insensitive(self, dispatcher_no_health_check):
        """parse_response decision matching is case-insensitive."""
        raw_lower = "approved"
        raw_mixed = "ApProVeD"

        result1 = dispatcher_no_health_check.parse_response(raw_lower, "decision")
        result2 = dispatcher_no_health_check.parse_response(raw_mixed, "decision")

        assert result1.content == "APPROVED"
        assert result2.content == "APPROVED"

    def test_parse_decision_no_match_raises_error(self, dispatcher_no_health_check):
        """parse_response raises ParseError when no decision found."""
        raw = "I'm not sure what to decide here."
        with pytest.raises(ParseError) as exc_info:
            dispatcher_no_health_check.parse_response(raw, "decision")

        assert "Could not extract decision" in str(exc_info.value)

    def test_parse_decision_approved_priority_over_rejected(
        self, dispatcher_no_health_check
    ):
        """parse_response returns APPROVED when both APPROVED and REJECTED present."""
        # This tests the order of checking in the implementation
        raw = "This should be APPROVED not REJECTED"
        result = dispatcher_no_health_check.parse_response(raw, "decision")

        # Implementation checks APPROVED first
        assert result.content == "APPROVED"

    def test_parse_decision_rejected_when_no_approved(self, dispatcher_no_health_check):
        """parse_response returns REJECTED when only REJECTED present."""
        raw = "Status: REJECTED. Please fix the issues."
        result = dispatcher_no_health_check.parse_response(raw, "decision")

        assert result.content == "REJECTED"


# =============================================================================
# ModelDispatcher.parse_response() Unknown Format Tests
# =============================================================================


class TestModelDispatcherParseResponseUnknown:
    """Tests for ModelDispatcher.parse_response() with unknown format."""

    def test_unknown_format_raises_error(self, dispatcher_no_health_check):
        """parse_response raises ParseError for unknown format."""
        with pytest.raises(ParseError) as exc_info:
            dispatcher_no_health_check.parse_response("content", "xml")

        assert "Unknown format" in str(exc_info.value)

    def test_empty_format_raises_error(self, dispatcher_no_health_check):
        """parse_response raises ParseError for empty format string."""
        with pytest.raises(ParseError):
            dispatcher_no_health_check.parse_response("content", "")

    def test_numeric_format_raises_error(self, dispatcher_no_health_check):
        """parse_response raises ParseError for non-string-like format."""
        # This would be caught at type checking, but tests runtime behavior
        with pytest.raises(ParseError):
            dispatcher_no_health_check.parse_response("content", "123")


# =============================================================================
# Model Routing Verification Tests
# =============================================================================


class TestModelRoutingVerification:
    """Tests to verify model routing matches documented policy."""

    def test_fast_tasks_route_to_flash(self, dispatcher_no_health_check):
        """Fast execution tasks route to Flash (fastest model)."""
        fast_tasks = ["tdd_worker", "ticket_validation"]
        for task in fast_tasks:
            model = dispatcher_no_health_check.route_to_model(task)
            assert model == "flash", f"{task} should route to flash"

    def test_qa_tasks_route_to_pro(self, dispatcher_no_health_check):
        """Quality assurance tasks route to Pro (balanced model)."""
        qa_tasks = ["qa_review"]
        for task in qa_tasks:
            model = dispatcher_no_health_check.route_to_model(task)
            assert model == "pro", f"{task} should route to pro"

    def test_strategic_tasks_route_to_opus(self, dispatcher_no_health_check):
        """Strategic/complex tasks route to Opus (most capable model)."""
        strategic_tasks = ["strategic_filter", "memory_update"]
        for task in strategic_tasks:
            model = dispatcher_no_health_check.route_to_model(task)
            assert model == "opus", f"{task} should route to opus"


# =============================================================================
# Integration Tests
# =============================================================================


class TestDispatcherIntegration:
    """Integration tests for dispatcher components working together."""

    def test_full_tdd_workflow(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client, clean_env
    ):
        """Full TDD workflow: dispatch and parse code response."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": """Here's the implementation:
```python
def sum(a, b):
    return a + b
```
"""
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        # Dispatch request
        dispatch_result = dispatcher_no_health_check.send_request(
            "tdd_worker", tdd_prompt_vars
        )
        assert dispatch_result.success is True

        # Parse response
        parse_result = dispatcher_no_health_check.parse_response(
            dispatch_result.response, "code"
        )
        assert "def sum(a, b):" in parse_result.content

    def test_full_qa_workflow(
        self, dispatcher_no_health_check, qa_prompt_vars, mock_httpx_client, clean_env
    ):
        """Full QA workflow: dispatch and parse decision response."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": """## Decision: APPROVED

## Summary
Code passes all quality checks.

## Passed Checks
- Logic is sound
- No security issues
"""
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        # Dispatch request
        dispatch_result = dispatcher_no_health_check.send_request(
            "qa_review", qa_prompt_vars
        )
        assert dispatch_result.success is True

        # Parse response
        parse_result = dispatcher_no_health_check.parse_response(
            dispatch_result.response, "decision"
        )
        assert parse_result.content == "APPROVED"

    def test_health_check_affects_status(self, clean_env):
        """Dispatcher health check updates internal status."""
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
                pro=HealthCheckResult(healthy=True, latency_ms=20, error=None),
                opus=HealthCheckResult(healthy=True, latency_ms=30, error=None),
            )

            dispatcher = ModelDispatcher(check_health=True)

            assert dispatcher._health_status is not None
            assert dispatcher._health_status.flash.healthy is False
            assert dispatcher._health_status.overall_status == "degraded"


# =============================================================================
# Edge Cases and Boundary Tests
# =============================================================================


class TestDispatcherEdgeCases:
    """Edge cases and boundary condition tests."""

    def test_very_long_response(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """Dispatcher handles very long responses."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        long_content = "x" * 100000  # 100KB response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": long_content
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        assert result.success is True
        assert len(result.response) == 100000

    def test_unicode_in_response(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """Dispatcher handles Unicode content."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        unicode_content = "Unicode: 你好世界 🎉 αβγ"
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": unicode_content
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        assert result.success is True
        assert "你好世界" in result.response
        assert "🎉" in result.response

    def test_empty_response_content(
        self, dispatcher_no_health_check, tdd_prompt_vars, mock_httpx_client
    ):
        """Dispatcher handles empty response content."""
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": ""
        }
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        result = dispatcher_no_health_check.send_request("tdd_worker", tdd_prompt_vars)

        assert result.success is True
        assert result.response == ""

    def test_whitespace_only_decision_raises_error(self, dispatcher_no_health_check):
        """Whitespace-only response fails decision parsing."""
        with pytest.raises(ParseError):
            dispatcher_no_health_check.parse_response("   \n\t  ", "decision")

    def test_json_with_unicode(self, dispatcher_no_health_check):
        """JSON parsing handles Unicode."""
        raw = '{"message": "こんにちは", "emoji": "🚀"}'
        result = dispatcher_no_health_check.parse_response(raw, "json")

        parsed = json.loads(result.content)
        assert parsed["message"] == "こんにちは"
        assert parsed["emoji"] == "🚀"


# =============================================================================
# Concurrent/Parallel Request Tests (Mock-based)
# =============================================================================


class TestDispatcherConcurrency:
    """Tests for concurrent/parallel request behavior."""

    def test_multiple_dispatchers_independent(self, clean_env):
        """Multiple dispatcher instances are independent."""
        d1 = ModelDispatcher(check_health=False, timeout=10.0)
        d2 = ModelDispatcher(check_health=False, timeout=20.0)

        assert d1.timeout == 10.0
        assert d2.timeout == 20.0
        assert d1 is not d2

    def test_dispatcher_stateless_routing(self, dispatcher_no_health_check):
        """Routing is stateless - same input always gives same output."""
        for _ in range(100):
            assert dispatcher_no_health_check.route_to_model("tdd_worker") == "flash"
            assert dispatcher_no_health_check.route_to_model("qa_review") == "pro"
            assert dispatcher_no_health_check.route_to_model("strategic_filter") == "opus"


# =============================================================================
# Degraded Mode / Fallback Tests
# =============================================================================


class TestDegradedMode:
    """Tests for system behavior in degraded mode."""

    def test_degraded_status_when_flash_down(self, clean_env):
        """System reports degraded when Flash is down."""
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
                pro=HealthCheckResult(healthy=True, latency_ms=20, error=None),
                opus=HealthCheckResult(healthy=True, latency_ms=30, error=None),
            )

            dispatcher = ModelDispatcher(check_health=True)
            assert dispatcher._health_status.overall_status == "degraded"

    def test_degraded_status_when_pro_down(self, clean_env):
        """System reports degraded when Pro is down."""
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=True, latency_ms=10, error=None),
                pro=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
                opus=HealthCheckResult(healthy=True, latency_ms=30, error=None),
            )

            dispatcher = ModelDispatcher(check_health=True)
            assert dispatcher._health_status.overall_status == "degraded"

    def test_degraded_status_when_opus_down(self, clean_env):
        """System reports degraded when Opus is down."""
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=True, latency_ms=10, error=None),
                pro=HealthCheckResult(healthy=True, latency_ms=20, error=None),
                opus=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
            )

            dispatcher = ModelDispatcher(check_health=True)
            assert dispatcher._health_status.overall_status == "degraded"

    def test_offline_status_all_down(self, clean_env):
        """System reports offline when all proxies down."""
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
                pro=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
                opus=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
            )

            dispatcher = ModelDispatcher(check_health=True)
            assert dispatcher._health_status.overall_status == "offline"

    def test_request_still_attempted_in_degraded_mode(
        self, tdd_prompt_vars, mock_httpx_client, clean_env
    ):
        """Requests are still attempted even in degraded mode."""
        # First set up degraded health status
        with patch("orchestrator.dispatcher.check_all_proxies") as mock_check:
            mock_check.return_value = AllProxiesHealthResult(
                flash=HealthCheckResult(healthy=False, latency_ms=0, error="Down"),
                pro=HealthCheckResult(healthy=True, latency_ms=20, error=None),
                opus=HealthCheckResult(healthy=True, latency_ms=30, error=None),
            )

            dispatcher = ModelDispatcher(check_health=True)

        # Now set up the mock for the actual request
        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.side_effect = httpx.ConnectError("Flash is down")
        mock_httpx_client.return_value = mock_client_instance

        # Request should still be attempted (and fail)
        result = dispatcher.send_request("tdd_worker", tdd_prompt_vars, max_retries=0)

        assert result.success is False
        mock_client_instance.post.assert_called_once()
