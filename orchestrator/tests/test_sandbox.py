"""Tests for sandbox module (ADR-021 Phase 0).

Tests the tiered execution strategy:
- Tier 1: RestrictedPython for simple filter operations
- Tier 2: HC-Open proxy if running
- Tier 3: Docker container for full isolation
"""

import pytest
from unittest.mock import patch, MagicMock
from orchestrator.sandbox.models import ProbeResult
from orchestrator.sandbox import SafeExecutor


class TestProbeResult:
    """Test ProbeResult dataclass."""

    def test_probe_result_creation_success(self):
        result = ProbeResult(
            success=True,
            output="['file1.py', 'file2.py']",
            tier_used="restricted"
        )
        assert result.success is True
        assert result.output == "['file1.py', 'file2.py']"
        assert result.error is None
        assert result.tier_used == "restricted"

    def test_probe_result_creation_failure(self):
        result = ProbeResult(
            success=False,
            output="",
            error="NameError: name 'os' is not defined",
            tier_used="restricted"
        )
        assert result.success is False
        assert result.error == "NameError: name 'os' is not defined"


class TestIsSimpleFilter:
    """Test _is_simple_filter detection logic."""

    def test_simple_list_comprehension_is_simple(self):
        executor = SafeExecutor()
        code = "[f for f in files if f.endswith('.py')]"
        assert executor._is_simple_filter(code) is True

    def test_simple_filter_function_is_simple(self):
        executor = SafeExecutor()
        code = "list(filter(lambda x: 'test' in x, files))"
        assert executor._is_simple_filter(code) is True

    def test_string_operations_are_simple(self):
        executor = SafeExecutor()
        code = "result = [f.split('/')[-1] for f in files]"
        assert executor._is_simple_filter(code) is True

    def test_import_statement_is_not_simple(self):
        executor = SafeExecutor()
        code = "import os\nos.listdir('.')"
        assert executor._is_simple_filter(code) is False

    def test_from_import_is_not_simple(self):
        executor = SafeExecutor()
        code = "from pathlib import Path\nPath('.').glob('*.py')"
        assert executor._is_simple_filter(code) is False

    def test_open_function_is_not_simple(self):
        executor = SafeExecutor()
        code = "open('/etc/passwd').read()"
        assert executor._is_simple_filter(code) is False

    def test_exec_function_is_not_simple(self):
        executor = SafeExecutor()
        code = "exec('print(1)')"
        assert executor._is_simple_filter(code) is False

    def test_eval_function_is_not_simple(self):
        executor = SafeExecutor()
        code = "eval('2+2')"
        assert executor._is_simple_filter(code) is False

    def test_subprocess_is_not_simple(self):
        executor = SafeExecutor()
        code = "subprocess.run(['ls'])"
        assert executor._is_simple_filter(code) is False

    def test_dunder_attributes_not_simple(self):
        executor = SafeExecutor()
        code = "__builtins__['open']('/etc/passwd')"
        assert executor._is_simple_filter(code) is False

    def test_file_write_not_simple(self):
        executor = SafeExecutor()
        code = "f.write('data')"
        assert executor._is_simple_filter(code) is False

    def test_network_requests_not_simple(self):
        executor = SafeExecutor()
        code = "requests.get('http://example.com')"
        assert executor._is_simple_filter(code) is False


class TestHCOpenAvailability:
    """Test _hc_open_available detection."""

    @patch('orchestrator.sandbox.executor.httpx.get')
    def test_hc_open_unavailable_when_connection_refused(self, mock_get):
        import httpx
        mock_get.side_effect = httpx.ConnectError("Connection refused")

        executor = SafeExecutor()
        # When connection is refused, should return False
        assert executor._hc_open_available() is False

    @patch('orchestrator.sandbox.executor.httpx.get')
    def test_hc_open_available_when_server_responds(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_get.return_value = mock_response

        executor = SafeExecutor()
        assert executor._hc_open_available() is True
        mock_get.assert_called_once()

    @patch('orchestrator.sandbox.executor.httpx.get')
    def test_hc_open_unavailable_on_connection_error(self, mock_get):
        import httpx
        mock_get.side_effect = httpx.ConnectError("Connection refused")

        executor = SafeExecutor()
        assert executor._hc_open_available() is False


class TestRunRestricted:
    """Test _run_restricted execution."""

    def test_run_simple_filter_success(self):
        executor = SafeExecutor()
        code = "[f for f in files if f.endswith('.py')]"
        context_files = ["main.py", "test.py", "README.md"]

        result = executor._run_restricted(code, context_files)

        assert result.success is True
        assert result.tier_used == "restricted"
        # Output should contain the filtered list
        assert "main.py" in result.output
        assert "test.py" in result.output
        assert "README.md" not in result.output

    def test_run_restricted_blocks_import(self):
        executor = SafeExecutor()
        code = "import os"
        context_files = []

        result = executor._run_restricted(code, context_files)

        assert result.success is False
        assert result.tier_used == "restricted"
        assert result.error is not None

    def test_run_restricted_blocks_open(self):
        executor = SafeExecutor()
        code = "open('/etc/passwd').read()"
        context_files = []

        result = executor._run_restricted(code, context_files)

        assert result.success is False
        assert result.tier_used == "restricted"
        assert result.error is not None

    def test_run_restricted_with_complex_filter(self):
        executor = SafeExecutor()
        code = """
result = []
for f in files:
    if 'test' in f and f.endswith('.py'):
        result.append(f.upper())
result
"""
        context_files = ["test_main.py", "main.py", "test_utils.py"]

        result = executor._run_restricted(code, context_files)

        assert result.success is True
        assert "TEST_MAIN.PY" in result.output
        assert "TEST_UTILS.PY" in result.output


class TestRunViaProxy:
    """Test _run_via_proxy execution through HC-Open."""

    @patch('orchestrator.sandbox.executor.httpx.post')
    def test_run_via_proxy_success(self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "output": "['result1', 'result2']",
            "error": None
        }
        mock_post.return_value = mock_response

        executor = SafeExecutor()
        result = executor._run_via_proxy("some_code", ["file1.py"])

        assert result.success is True
        assert result.tier_used == "hc_open"
        assert "result1" in result.output

    @patch('orchestrator.sandbox.executor.httpx.post')
    def test_run_via_proxy_failure(self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"
        mock_post.return_value = mock_response

        executor = SafeExecutor()
        result = executor._run_via_proxy("some_code", ["file1.py"])

        assert result.success is False
        assert result.tier_used == "hc_open"
        assert result.error is not None


class TestRunInDocker:
    """Test _run_in_docker execution (mocked)."""

    @patch('orchestrator.sandbox.executor.SafeExecutor._start_container')
    @patch('orchestrator.sandbox.executor.SafeExecutor._execute_in_container')
    def test_run_in_docker_starts_container_on_first_call(
        self, mock_execute, mock_start
    ):
        mock_container = MagicMock()
        mock_start.return_value = mock_container
        mock_execute.return_value = ProbeResult(
            success=True,
            output="docker output",
            tier_used="docker"
        )

        executor = SafeExecutor()
        result = executor._run_in_docker("code", ["file.py"])

        mock_start.assert_called_once()
        assert result.success is True
        assert result.tier_used == "docker"

    @patch('orchestrator.sandbox.executor.SafeExecutor._start_container')
    @patch('orchestrator.sandbox.executor.SafeExecutor._execute_in_container')
    def test_run_in_docker_reuses_container(
        self, mock_execute, mock_start
    ):
        mock_container = MagicMock()
        mock_start.return_value = mock_container
        mock_execute.return_value = ProbeResult(
            success=True,
            output="output",
            tier_used="docker"
        )

        executor = SafeExecutor()
        executor._run_in_docker("code1", ["file.py"])
        executor._run_in_docker("code2", ["file.py"])

        # Container should only be started once
        mock_start.assert_called_once()

    def test_container_config_has_limits(self):
        executor = SafeExecutor()
        config = executor._get_container_config()

        # Verify resource limits per ADR-021
        assert config["mem_limit"] == "256m"
        assert config["network_disabled"] is True
        assert config["read_only"] is True
        assert "pids_limit" in config


class TestExecuteTiered:
    """Test the main execute() method with tiered fallback."""

    def test_execute_uses_restricted_for_simple_code(self):
        executor = SafeExecutor()
        code = "[f for f in files if f.endswith('.py')]"
        context_files = ["main.py", "test.py"]

        result = executor.execute(code, context_files)

        assert result.tier_used == "restricted"

    @patch.object(SafeExecutor, '_is_simple_filter', return_value=False)
    @patch.object(SafeExecutor, '_hc_open_available', return_value=True)
    @patch.object(SafeExecutor, '_run_via_proxy')
    def test_execute_falls_back_to_hc_open(
        self, mock_proxy, mock_available, mock_simple
    ):
        mock_proxy.return_value = ProbeResult(
            success=True, output="result", tier_used="hc_open"
        )

        executor = SafeExecutor()
        result = executor.execute("complex code", ["file.py"])

        assert result.tier_used == "hc_open"
        mock_proxy.assert_called_once()

    @patch.object(SafeExecutor, '_is_simple_filter', return_value=False)
    @patch.object(SafeExecutor, '_hc_open_available', return_value=False)
    @patch.object(SafeExecutor, '_run_in_docker')
    def test_execute_falls_back_to_docker(
        self, mock_docker, mock_available, mock_simple
    ):
        mock_docker.return_value = ProbeResult(
            success=True, output="result", tier_used="docker"
        )

        executor = SafeExecutor()
        result = executor.execute("complex code", ["file.py"])

        assert result.tier_used == "docker"
        mock_docker.assert_called_once()


class TestCleanup:
    """Test cleanup functionality."""

    @patch('orchestrator.sandbox.executor.SafeExecutor._start_container')
    def test_cleanup_stops_container(self, mock_start):
        mock_container = MagicMock()
        mock_start.return_value = mock_container

        executor = SafeExecutor()
        executor._container = mock_container
        executor._cleanup()

        mock_container.stop.assert_called_once()
        mock_container.remove.assert_called_once()
        assert executor._container is None

    def test_cleanup_handles_no_container(self):
        executor = SafeExecutor()
        # Should not raise when no container exists
        executor._cleanup()
