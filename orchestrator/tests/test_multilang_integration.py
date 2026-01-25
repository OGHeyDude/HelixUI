"""Integration tests for multi-language TDD pipeline.

Tests the complete flow from language detection through runner execution
for both Python (pytest) and TypeScript (vitest) projects.
"""

import pytest
import tempfile
from pathlib import Path

from orchestrator.runners.factory import get_runner, UnsupportedLanguageError
from orchestrator.runners.detection import detect_language, Language, RunnerType
from orchestrator.runners.pytest_runner import PytestRunner
from orchestrator.runners.vitest_runner import VitestRunner
from orchestrator.runners.base import TestStatus


class TestLanguageDetectionIntegration:
    """Integration tests for language detection pipeline."""

    def test_python_file_detected_as_pytest(self):
        """Python files should route to PytestRunner."""
        info = detect_language("tests/test_example.py")
        assert info.language == Language.PYTHON
        assert info.runner_hint == RunnerType.PYTEST

    def test_typescript_file_detected_as_vitest(self):
        """TypeScript files should route to VitestRunner."""
        info = detect_language("src/example.test.ts")
        assert info.language == Language.TYPESCRIPT
        assert info.runner_hint == RunnerType.VITEST

    def test_tsx_file_detected_as_vitest(self):
        """TSX files should route to VitestRunner."""
        info = detect_language("components/Button.test.tsx")
        assert info.language == Language.TYPESCRIPT
        assert info.runner_hint == RunnerType.VITEST

    def test_javascript_file_detected_as_vitest(self):
        """JavaScript files should route to VitestRunner."""
        info = detect_language("lib/utils.test.js")
        assert info.language == Language.JAVASCRIPT
        assert info.runner_hint == RunnerType.VITEST


class TestRunnerFactoryIntegration:
    """Integration tests for runner factory."""

    def test_factory_returns_pytest_for_python(self):
        """Factory should return PytestRunner for .py files."""
        runner = get_runner("test_example.py")
        assert isinstance(runner, PytestRunner)
        assert runner.name == "pytest"

    def test_factory_returns_vitest_for_typescript(self):
        """Factory should return VitestRunner for .ts files."""
        runner = get_runner("example.test.ts")
        assert isinstance(runner, VitestRunner)
        assert runner.name == "vitest"

    def test_factory_raises_for_unknown_extension(self):
        """Factory should raise for unsupported file types."""
        with pytest.raises(UnsupportedLanguageError):
            get_runner("example.rb")  # Ruby not supported

    def test_factory_caches_runners(self):
        """Factory should cache and reuse runner instances."""
        runner1 = get_runner("test1.py")
        runner2 = get_runner("test2.py")
        # Both should be the same cached instance
        assert runner1 is runner2


class TestPytestRunnerIntegration:
    """Integration tests for PytestRunner with real test execution."""

    @pytest.fixture
    def temp_python_project(self, tmp_path):
        """Create a temporary Python project with a simple test."""
        test_file = tmp_path / "test_sample.py"
        test_file.write_text("""
def test_passing():
    assert 1 + 1 == 2

def test_also_passing():
    assert True
""")
        return tmp_path, test_file

    @pytest.fixture
    def failing_python_test(self, tmp_path):
        """Create a temporary Python test that fails."""
        test_file = tmp_path / "test_fail.py"
        test_file.write_text("""
def test_failing():
    assert 1 == 2
""")
        return tmp_path, test_file

    def test_pytest_runner_passes_valid_tests(self, temp_python_project):
        """PytestRunner should correctly run passing tests."""
        project_dir, test_file = temp_python_project
        runner = PytestRunner()
        result = runner.run_tests(str(test_file), working_dir=project_dir)

        assert result.status == TestStatus.PASSED
        assert result.exit_code == 0
        assert result.passed_count >= 1

    def test_pytest_runner_detects_failures(self, failing_python_test):
        """PytestRunner should correctly detect test failures."""
        project_dir, test_file = failing_python_test
        runner = PytestRunner()
        result = runner.run_tests(str(test_file), working_dir=project_dir)

        assert result.status == TestStatus.FAILED
        assert result.exit_code == 1
        assert result.failed_count >= 1

    def test_pytest_runner_timeout(self, tmp_path):
        """PytestRunner should timeout long-running tests."""
        test_file = tmp_path / "test_slow.py"
        test_file.write_text("""
import time

def test_slow():
    time.sleep(60)  # Will timeout
""")
        runner = PytestRunner(default_timeout=1)
        result = runner.run_tests(str(test_file), working_dir=tmp_path, timeout_seconds=1)

        assert result.status == TestStatus.TIMEOUT
        assert result.exit_code == -1

    def test_pytest_runner_handles_missing_file(self):
        """PytestRunner should handle missing test files gracefully."""
        runner = PytestRunner()
        result = runner.run_tests("/nonexistent/test_file.py")

        assert result.status == TestStatus.ERROR
        assert "not found" in result.error_message.lower()


class TestVitestRunnerIntegration:
    """Integration tests for VitestRunner configuration detection."""

    def test_vitest_runner_finds_vitest_config(self, tmp_path):
        """VitestRunner should detect vitest.config.ts."""
        config_file = tmp_path / "vitest.config.ts"
        config_file.write_text("export default {}")

        runner = VitestRunner()
        config_path = runner._find_config(tmp_path)

        assert config_path is not None
        assert config_path.name == "vitest.config.ts"

    def test_vitest_runner_finds_tsconfig(self, tmp_path):
        """VitestRunner should fall back to tsconfig.json."""
        tsconfig = tmp_path / "tsconfig.json"
        tsconfig.write_text('{"compilerOptions": {}}')

        runner = VitestRunner()
        config_path = runner._find_config(tmp_path)

        assert config_path is not None
        assert config_path.name == "tsconfig.json"

    def test_vitest_runner_prefers_vitest_config(self, tmp_path):
        """VitestRunner should prefer vitest.config over tsconfig."""
        vitest_config = tmp_path / "vitest.config.ts"
        vitest_config.write_text("export default {}")
        tsconfig = tmp_path / "tsconfig.json"
        tsconfig.write_text('{"compilerOptions": {}}')

        runner = VitestRunner()
        config_path = runner._find_config(tmp_path)

        assert config_path.name == "vitest.config.ts"

    def test_vitest_runner_validates_tsconfig(self, tmp_path):
        """VitestRunner should validate tsconfig.json is valid JSON."""
        tsconfig = tmp_path / "tsconfig.json"
        tsconfig.write_text("not valid json")

        runner = VitestRunner()
        with pytest.raises(ValueError, match="Malformed"):
            runner._load_tsconfig(tsconfig)


class TestTimeoutConfiguration:
    """Integration tests for language-specific timeout defaults."""

    def test_pytest_default_timeout(self):
        """PytestRunner should have 10s default timeout."""
        runner = PytestRunner()
        assert runner.default_timeout == 10

    def test_vitest_default_timeout(self):
        """VitestRunner should have 30s default timeout."""
        runner = VitestRunner()
        assert runner.default_timeout == 30

    def test_custom_timeout_respected(self, tmp_path):
        """Custom timeout should override defaults."""
        test_file = tmp_path / "test_quick.py"
        test_file.write_text("def test_pass(): assert True")

        runner = PytestRunner(default_timeout=5)
        assert runner.default_timeout == 5

        # Should complete before custom timeout
        result = runner.run_tests(str(test_file), working_dir=tmp_path)
        assert result.status != TestStatus.TIMEOUT


class TestEndToEndPipeline:
    """End-to-end integration tests for the full pipeline."""

    def test_full_python_pipeline(self, tmp_path):
        """Complete pipeline: detect -> factory -> run for Python."""
        # Create test file
        test_file = tmp_path / "test_e2e.py"
        test_file.write_text("""
def test_e2e_passing():
    assert True
""")

        # Detect language
        info = detect_language(str(test_file))
        assert info.language == Language.PYTHON

        # Get runner from factory
        runner = get_runner(str(test_file))
        assert isinstance(runner, PytestRunner)

        # Execute tests
        result = runner.run_tests(str(test_file), working_dir=tmp_path)
        assert result.status == TestStatus.PASSED

    def test_runner_extensions_match_detection(self):
        """Runner supported_extensions should match detection patterns."""
        pytest_runner = PytestRunner()
        vitest_runner = VitestRunner()

        # Python extensions
        for ext in pytest_runner.supported_extensions:
            info = detect_language(f"test{ext}")
            assert info.language == Language.PYTHON

        # TypeScript/JavaScript extensions
        for ext in vitest_runner.supported_extensions:
            info = detect_language(f"test{ext}")
            assert info.language in [Language.TYPESCRIPT, Language.JAVASCRIPT]
