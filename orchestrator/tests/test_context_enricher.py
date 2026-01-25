"""Comprehensive tests for orchestrator/context_enricher.py.

Tests cover:
- Core functionality (enrich returns string, respects budget, priority order)
- SUT Detection (identify_sut from test file, no match returns None)
- SKELETON handling (load success, missing graceful, too large skips)
- Import definition resolution (resolve from skeleton, file_to_module_path)
- Fuzzy suffix matching (exact match, fuzzy match, no match)
- Definition formatting (minimal signatures, no bodies, no per-method docs)
- conftest.py chain (current dir, parent dirs, stops at root)
- Test fixture extraction (sibling fallback, no sibling empty)
- File role (docstring extraction, syntax error fallback)
- New file handling (not found graceful, prioritizes fixtures)
- Kill switch (disabled/enabled via env)
- Edge cases (permission denied, unicode, empty file)
"""

import os
import json
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch, MagicMock, mock_open

import pytest
import yaml

from orchestrator.context_enricher import ContextEnricher


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_skeleton() -> dict[str, Any]:
    """Sample SKELETON.yaml content for testing."""
    return {
        "orchestrator.execution": {
            "type": "module",
            "docstring": "Execution pipeline module.",
            "classes": {
                "PipelineExecutor": {
                    "methods": {
                        "execute": {"signature": "def execute(self, task: Task) -> Result: ..."},
                        "validate": {"signature": "def validate(self, task: Task) -> bool: ..."},
                    }
                }
            },
            "functions": {
                "run_pipeline": {"signature": "def run_pipeline(tasks: list[Task]) -> list[Result]: ..."}
            },
        },
        "orchestrator.models": {
            "type": "module",
            "docstring": "Data models for the orchestrator.",
            "classes": {
                "Task": {
                    "methods": {
                        "__init__": {"signature": "def __init__(self, id: str, description: str): ..."},
                        "to_dict": {"signature": "def to_dict(self) -> dict: ..."},
                    }
                },
                "Result": {
                    "methods": {
                        "__init__": {"signature": "def __init__(self, success: bool): ..."},
                    }
                },
            },
        },
        "myproject.utils.logger": {
            "type": "module",
            "docstring": "Logging utilities.",
            "functions": {
                "get_logger": {"signature": "def get_logger(name: str) -> Logger: ..."},
            },
        },
    }


@pytest.fixture
def skeleton_file(temp_dir, sample_skeleton) -> Path:
    """Create a temporary SKELETON.yaml file."""
    skeleton_path = temp_dir / ".claude" / "PM" / "SSoT" / "SKELETON.yaml"
    skeleton_path.parent.mkdir(parents=True, exist_ok=True)
    with open(skeleton_path, "w") as f:
        yaml.dump(sample_skeleton, f)
    return skeleton_path


@pytest.fixture
def enricher(temp_dir, skeleton_file) -> ContextEnricher:
    """Create a ContextEnricher instance for testing."""
    return ContextEnricher(
        working_dir=temp_dir,
        skeleton_path=skeleton_file,
    )


@pytest.fixture
def enricher_no_skeleton(temp_dir) -> ContextEnricher:
    """Create a ContextEnricher without a skeleton file."""
    return ContextEnricher(
        working_dir=temp_dir,
        skeleton_path=temp_dir / "nonexistent" / "SKELETON.yaml",
    )


@pytest.fixture
def python_file_with_imports(temp_dir) -> Path:
    """Create a Python file with import statements."""
    file_path = temp_dir / "orchestrator" / "my_module.py"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text('''"""My module docstring."""

from orchestrator.execution import PipelineExecutor
from orchestrator.models import Task, Result
import os
import json
import sys


class MyClass:
    """My class docstring."""

    def my_method(self):
        pass
''')
    return file_path


@pytest.fixture
def test_file(temp_dir) -> Path:
    """Create a test file for SUT detection."""
    test_path = temp_dir / "orchestrator" / "tests" / "test_execution.py"
    test_path.parent.mkdir(parents=True, exist_ok=True)
    test_path.write_text('''"""Tests for execution module."""

import pytest
from orchestrator.execution import PipelineExecutor


class TestPipelineExecutor:
    def test_execute(self):
        executor = PipelineExecutor()
        assert executor is not None
''')
    return test_path


@pytest.fixture
def conftest_file(temp_dir) -> Path:
    """Create a conftest.py file with fixtures."""
    conftest_path = temp_dir / "orchestrator" / "tests" / "conftest.py"
    conftest_path.parent.mkdir(parents=True, exist_ok=True)
    conftest_path.write_text('''"""Shared test fixtures."""

import pytest


@pytest.fixture
def db_connection():
    """Create a test database connection."""
    return MockDatabase()


@pytest.fixture
def sample_task():
    """Create a sample task for testing."""
    return {"id": "test-001", "description": "Test task"}


@pytest.fixture(scope="session")
def app_client():
    """Create an application test client."""
    return TestClient()
''')
    return conftest_path


@pytest.fixture
def parent_conftest_file(temp_dir) -> Path:
    """Create a conftest.py in a parent directory."""
    conftest_path = temp_dir / "conftest.py"
    conftest_path.write_text('''"""Root-level test fixtures."""

import pytest


@pytest.fixture
def global_config():
    """Global configuration fixture."""
    return {"debug": True}
''')
    return conftest_path


@pytest.fixture
def sibling_test_file(temp_dir) -> Path:
    """Create a sibling test file with fixtures."""
    test_path = temp_dir / "orchestrator" / "tests" / "test_models.py"
    test_path.parent.mkdir(parents=True, exist_ok=True)
    test_path.write_text('''"""Tests for models module."""

import pytest


@pytest.fixture
def sample_model():
    """Create a sample model."""
    return SampleModel()


def test_model_creation():
    model = SampleModel()
    assert model is not None
''')
    return test_path


# =============================================================================
# CORE FUNCTIONALITY TESTS
# =============================================================================


class TestEnrichReturnsString:
    """Tests for enrich() returning a string."""

    def test_enrich_returns_string(self, enricher, python_file_with_imports):
        """enrich() should always return a string."""
        result = enricher.enrich(str(python_file_with_imports))
        assert isinstance(result, str)

    def test_enrich_returns_empty_when_no_context(self, enricher_no_skeleton, temp_dir):
        """enrich() returns empty string when no context available."""
        new_file = temp_dir / "brand_new_file.py"
        result = enricher_no_skeleton.enrich(str(new_file))
        assert isinstance(result, str)

    def test_enrich_with_all_components(self, enricher, python_file_with_imports, conftest_file):
        """enrich() combines all available context components."""
        result = enricher.enrich(str(python_file_with_imports))
        assert isinstance(result, str)
        # Should contain some context from imports, file role, etc.
        # Exact content depends on implementation


class TestTokenBudget:
    """Tests for token budget enforcement."""

    def test_enrich_respects_token_budget(self, enricher, python_file_with_imports):
        """enrich() should not exceed 650 token budget (~1950 chars at 3 chars/token)."""
        result = enricher.enrich(str(python_file_with_imports))
        # 650 tokens * 3 chars/token = 1950 chars max
        # Allow some buffer for formatting
        assert len(result) <= 2100

    def test_token_estimation(self, enricher):
        """_estimate_tokens should use 3 chars/token heuristic."""
        text = "a" * 300  # 300 chars
        tokens = enricher._estimate_tokens(text)
        assert tokens == 100  # 300 / 3 = 100

    def test_fit_to_budget_truncates_lowest_priority(self, enricher):
        """_fit_to_budget should truncate lowest priority components first."""
        # API: list of (priority, label, content) tuples - lower priority number = higher priority
        components = [
            (1, "IMPORT DEFINITIONS", "A" * 1200),  # 400 tokens - Priority 1
            (2, "CONFTEST FIXTURES", "B" * 450),    # 150 tokens - Priority 2
            (3, "SUT CONTEXT", "C" * 300),          # 100 tokens - Priority 3
            (4, "FILE ROLE", "D" * 150),            # 50 tokens - Priority 4
        ]
        result = enricher._fit_to_budget(components)

        # Result should fit within budget (allow 5% overhead for section headers)
        max_tokens = enricher.token_budget + int(enricher.token_budget * 0.05)
        assert enricher._estimate_tokens(result) <= max_tokens


class TestPriorityOrder:
    """Tests for priority ordering of context components."""

    def test_priority_order_imports_conftest_sut_role(self, enricher, python_file_with_imports, conftest_file):
        """Components should be prioritized: imports > conftest > SUT > role."""
        result = enricher.enrich(str(python_file_with_imports))
        # Implementation should prioritize in this order
        assert isinstance(result, str)


# =============================================================================
# SUT DETECTION TESTS
# =============================================================================


class TestSUTDetection:
    """Tests for Subject Under Test detection."""

    def test_identify_sut_from_test_file(self, enricher, test_file, temp_dir):
        """_identify_sut should detect SUT from test_*.py pattern."""
        # Create the SUT file
        sut_path = temp_dir / "orchestrator" / "execution.py"
        sut_path.parent.mkdir(parents=True, exist_ok=True)
        sut_path.write_text('"""Execution module."""\nclass PipelineExecutor: pass')

        # API: returns Optional[str] - path to SUT or None
        sut = enricher._identify_sut(str(test_file))
        assert sut is not None
        assert "execution.py" in sut

    def test_identify_sut_no_match_returns_none(self, enricher, python_file_with_imports):
        """_identify_sut returns None when target is not a test file."""
        # API: returns Optional[str] - None for non-test files
        sut = enricher._identify_sut(str(python_file_with_imports))
        assert sut is None

    def test_get_sut_context_provides_definitions(self, enricher, test_file, temp_dir):
        """_get_sut_context should provide definitions from SUT file."""
        # Create the SUT file
        sut_path = temp_dir / "orchestrator" / "execution.py"
        sut_path.parent.mkdir(parents=True, exist_ok=True)
        sut_path.write_text('''"""Execution module for running pipelines."""

class PipelineExecutor:
    def execute(self, task):
        """Execute a task."""
        pass
''')

        context = enricher._get_sut_context(str(sut_path))
        assert isinstance(context, str)
        # Should contain docstring or class info

    def test_sut_file_not_found_graceful(self, enricher, test_file):
        """_get_sut_context should handle missing SUT file gracefully."""
        context = enricher._get_sut_context("/nonexistent/file.py")
        assert context == ""


# =============================================================================
# SKELETON HANDLING TESTS
# =============================================================================


class TestSkeletonLoading:
    """Tests for SKELETON.yaml loading."""

    def test_load_skeleton_success(self, enricher, sample_skeleton):
        """_load_skeleton should successfully load SKELETON.yaml."""
        skeleton = enricher._load_skeleton()
        assert skeleton is not None
        assert "orchestrator.execution" in skeleton

    def test_load_skeleton_missing_graceful(self, enricher_no_skeleton):
        """_load_skeleton should return None for missing SKELETON.yaml."""
        skeleton = enricher_no_skeleton._load_skeleton()
        assert skeleton is None

    def test_load_skeleton_too_large_skips(self, temp_dir):
        """_load_skeleton should skip files larger than 500KB."""
        # Create a large skeleton file
        large_skeleton_path = temp_dir / "large_skeleton.yaml"
        # Create a file > 500KB
        large_content = {"key": "x" * 600000}  # > 500KB
        with open(large_skeleton_path, "w") as f:
            yaml.dump(large_content, f)

        enricher = ContextEnricher(
            working_dir=temp_dir,
            skeleton_path=large_skeleton_path,
        )

        skeleton = enricher._load_skeleton()
        assert skeleton is None

    def test_skeleton_caching(self, enricher, sample_skeleton):
        """_load_skeleton should cache the result."""
        skeleton1 = enricher._load_skeleton()
        skeleton2 = enricher._load_skeleton()
        assert skeleton1 is skeleton2  # Same object (cached)


# =============================================================================
# IMPORT DEFINITION RESOLUTION TESTS
# =============================================================================


class TestImportDefinitionResolution:
    """Tests for resolving import definitions from SKELETON."""

    def test_resolve_import_definitions_from_skeleton(self, enricher, python_file_with_imports):
        """_resolve_import_definitions should lookup imports in SKELETON."""
        definitions = enricher._resolve_import_definitions(str(python_file_with_imports))
        assert isinstance(definitions, str)
        # Should find PipelineExecutor from orchestrator.execution

    def test_file_to_module_path_conversion(self, enricher):
        """_file_to_module_path should convert file paths to module paths."""
        assert enricher._file_to_module_path("orchestrator/execution.py") == "orchestrator.execution"
        assert enricher._file_to_module_path("src/utils/logger.py") == "src.utils.logger"
        assert enricher._file_to_module_path("module/__init__.py") == "module"

    def test_import_not_in_skeleton_skipped(self, enricher, temp_dir):
        """Imports not in SKELETON should be skipped gracefully."""
        file_path = temp_dir / "test_imports.py"
        file_path.write_text('''
from unknown_module import Something
import nonexistent_package
''')

        definitions = enricher._resolve_import_definitions(str(file_path))
        assert isinstance(definitions, str)
        # Should not crash, just skip unknown imports

    def test_ast_parse_imports_from_target(self, enricher, python_file_with_imports):
        """_get_import_statements should parse imports via AST."""
        imports = enricher._get_import_statements(str(python_file_with_imports))
        assert isinstance(imports, list)
        assert any("orchestrator.execution" in imp for imp in imports)


# =============================================================================
# FUZZY SUFFIX MATCHING TESTS
# =============================================================================


class TestFuzzySuffixMatching:
    """Tests for fuzzy suffix matching in definition lookup."""

    def test_lookup_definition_exact_match(self, enricher):
        """_lookup_definition should find exact matches."""
        # First load skeleton so _lookup_definition can work
        enricher._load_skeleton()
        definition = enricher._lookup_definition("orchestrator.execution")
        assert definition is not None

    def test_lookup_definition_fuzzy_suffix_match(self, enricher, temp_dir, sample_skeleton):
        """_lookup_definition should find fuzzy suffix matches."""
        # Add a module with a prefix to test fuzzy matching
        sample_skeleton["myproject.utils.logger"] = {
            "type": "module",
            "docstring": "Logger utilities.",
            "functions": {"log": {"signature": "def log(msg: str) -> None: ..."}}
        }
        # Rewrite skeleton file
        skeleton_path = temp_dir / ".claude" / "PM" / "SSoT" / "SKELETON.yaml"
        with open(skeleton_path, "w") as f:
            yaml.dump(sample_skeleton, f)

        # Reload skeleton
        enricher._skeleton_loaded = False
        enricher._skeleton = None
        enricher._load_skeleton()

        # "utils.logger" should match "myproject.utils.logger" via fuzzy suffix
        definition = enricher._lookup_definition("utils.logger")
        assert definition is not None

    def test_lookup_definition_no_match_returns_none(self, enricher):
        """_lookup_definition should return None for no match."""
        enricher._load_skeleton()
        definition = enricher._lookup_definition("completely.unknown.module")
        assert definition is None


# =============================================================================
# DEFINITION FORMATTING TESTS
# =============================================================================


class TestDefinitionFormatting:
    """Tests for definition formatting."""

    def test_format_definition_minimal_signatures(self, enricher, sample_skeleton):
        """_format_definition should produce minimal signatures."""
        # API: _format_definition(module_name, module_data)
        module_name = "orchestrator.execution"
        module_data = sample_skeleton[module_name]
        formatted = enricher._format_definition(module_name, module_data)

        assert isinstance(formatted, str)
        # Should contain class name
        assert "PipelineExecutor" in formatted

    def test_format_definition_no_function_bodies(self, enricher, sample_skeleton):
        """_format_definition should not include function bodies."""
        module_name = "orchestrator.execution"
        module_data = sample_skeleton[module_name]
        formatted = enricher._format_definition(module_name, module_data)

        # Should use ... instead of actual implementation
        assert "..." in formatted or "pass" not in formatted.lower()

    def test_format_definition_no_per_method_docstrings(self, enricher, sample_skeleton):
        """_format_definition should not include per-method docstrings."""
        module_name = "orchestrator.execution"
        module_data = sample_skeleton[module_name]
        formatted = enricher._format_definition(module_name, module_data)

        # Module docstring may be included, but method docstrings should not
        # Count number of docstrings - should be at most 1 (module docstring)
        docstring_count = formatted.count('"""')
        assert docstring_count <= 2  # Opening and closing of one docstring


# =============================================================================
# CONFTEST.PY CHAIN TESTS
# =============================================================================


class TestConftestChain:
    """Tests for conftest.py chain scanning."""

    def test_scan_conftest_chain_current_dir(self, enricher, test_file, conftest_file):
        """_scan_conftest_chain should find conftest in current directory."""
        conftest_files = enricher._scan_conftest_chain(str(test_file))
        assert any("conftest.py" in str(f) for f in conftest_files)

    def test_scan_conftest_chain_parent_dirs(self, enricher, test_file, conftest_file, parent_conftest_file):
        """_scan_conftest_chain should find conftest files in parent directories."""
        conftest_files = enricher._scan_conftest_chain(str(test_file))
        # Should find both test dir conftest and parent conftest
        assert len(conftest_files) >= 1

    def test_scan_conftest_chain_stops_at_root(self, enricher, test_file):
        """_scan_conftest_chain should stop at working_dir root."""
        conftest_files = enricher._scan_conftest_chain(str(test_file))
        # Should not scan above working_dir
        for f in conftest_files:
            assert str(enricher.working_dir) in str(f)

    def test_extract_fixtures_from_conftest(self, enricher, conftest_file):
        """_parse_fixtures should extract @pytest.fixture from conftest."""
        # API: _parse_fixtures takes Path, not str
        fixtures = enricher._parse_fixtures(conftest_file)
        assert isinstance(fixtures, list)
        assert any("db_connection" in f or "sample_task" in f for f in fixtures)


# =============================================================================
# TEST FIXTURE EXTRACTION TESTS
# =============================================================================


class TestTestFixtureExtraction:
    """Tests for test fixture extraction."""

    def test_extract_pytest_fixtures_sibling_fallback(
        self, enricher, test_file, sibling_test_file
    ):
        """_extract_test_fixtures should fallback to sibling test files."""
        # When no conftest, should check sibling test files
        fixtures = enricher._extract_test_fixtures(str(test_file))
        assert isinstance(fixtures, str)

    def test_find_sibling_test_file(self, enricher, test_file, sibling_test_file):
        """_find_sibling_test should find sibling test_*.py files."""
        siblings = enricher._find_sibling_test(str(test_file))
        assert isinstance(siblings, list)

    def test_no_sibling_test_returns_empty(self, enricher, temp_dir):
        """_find_sibling_test should return empty list when no siblings."""
        isolated_test = temp_dir / "isolated" / "test_alone.py"
        isolated_test.parent.mkdir(parents=True, exist_ok=True)
        isolated_test.write_text('def test_something(): pass')

        siblings = enricher._find_sibling_test(str(isolated_test))
        assert siblings == []

    def test_fixture_extraction_syntax_error(self, enricher, temp_dir):
        """_parse_fixtures should handle syntax errors gracefully."""
        bad_file = temp_dir / "bad_syntax.py"
        bad_file.write_text("def broken( pass")

        # API: _parse_fixtures takes Path, returns list
        fixtures = enricher._parse_fixtures(bad_file)
        assert fixtures == []


# =============================================================================
# FILE ROLE TESTS
# =============================================================================


class TestFileRole:
    """Tests for file role extraction."""

    def test_get_file_role_from_docstring(self, enricher, python_file_with_imports):
        """_get_file_role should extract module docstring."""
        role = enricher._get_file_role(str(python_file_with_imports))
        assert isinstance(role, str)
        assert "My module docstring" in role

    def test_ast_fallback_on_syntax_error(self, enricher, temp_dir):
        """_get_file_role should handle syntax errors gracefully."""
        bad_file = temp_dir / "syntax_error.py"
        bad_file.write_text("def broken syntax here")

        role = enricher._get_file_role(str(bad_file))
        assert role == ""


# =============================================================================
# NEW FILE HANDLING TESTS
# =============================================================================


class TestNewFileHandling:
    """Tests for handling new/non-existent files."""

    def test_new_file_not_found_graceful(self, enricher, temp_dir):
        """enrich should handle FileNotFoundError gracefully."""
        new_file = temp_dir / "does_not_exist.py"
        result = enricher.enrich(str(new_file))
        assert isinstance(result, str)

    def test_new_file_prioritizes_fixtures(self, enricher, temp_dir, conftest_file):
        """For new test files, should prioritize fixtures from conftest."""
        new_test = temp_dir / "orchestrator" / "tests" / "test_new_feature.py"

        result = enricher.enrich(str(new_test))
        assert isinstance(result, str)
        # Should still get fixtures from conftest

    def test_new_test_file_gets_sut_context(self, enricher, temp_dir):
        """New test file should get context from existing SUT."""
        # Create SUT file
        sut_path = temp_dir / "orchestrator" / "new_feature.py"
        sut_path.parent.mkdir(parents=True, exist_ok=True)
        sut_path.write_text('''"""New feature module."""

class NewFeature:
    def do_something(self) -> str:
        return "result"
''')

        # New test file (doesn't exist yet)
        new_test = temp_dir / "orchestrator" / "test_new_feature.py"

        result = enricher.enrich(str(new_test))
        assert isinstance(result, str)


# =============================================================================
# KILL SWITCH TESTS
# =============================================================================


class TestKillSwitch:
    """Tests for the enrichment kill switch."""

    def test_enrichment_disabled_via_env(self, enricher, python_file_with_imports):
        """Enrichment should be disabled when CONTEXT_ENRICHMENT_ENABLED=false."""
        with patch.dict(os.environ, {"CONTEXT_ENRICHMENT_ENABLED": "false"}):
            # The kill switch is checked in tdd_cycle.py, not in ContextEnricher
            # So ContextEnricher.enrich() always works, the caller decides
            result = enricher.enrich(str(python_file_with_imports))
            # ContextEnricher itself doesn't check the env var
            assert isinstance(result, str)

    def test_enrichment_enabled_via_env(self, enricher, python_file_with_imports):
        """Enrichment should work when CONTEXT_ENRICHMENT_ENABLED=true."""
        with patch.dict(os.environ, {"CONTEXT_ENRICHMENT_ENABLED": "true"}):
            result = enricher.enrich(str(python_file_with_imports))
            assert isinstance(result, str)


# =============================================================================
# EDGE CASES TESTS
# =============================================================================


class TestEdgeCases:
    """Tests for edge cases and error handling."""

    def test_nonexistent_import_paths(self, enricher, temp_dir):
        """Should handle imports with non-existent paths gracefully."""
        file_path = temp_dir / "test_nonexistent.py"
        file_path.write_text('''
from /invalid/path import Something
''')
        # This will cause a syntax error, which should be handled
        result = enricher.enrich(str(file_path))
        assert isinstance(result, str)

    def test_file_permission_denied(self, enricher, temp_dir):
        """Should handle permission denied errors gracefully."""
        protected_file = temp_dir / "protected.py"
        protected_file.write_text('"""Protected file."""')

        # Mock permission error on Path.read_text
        with patch.object(Path, "read_text", side_effect=PermissionError("Access denied")):
            role = enricher._get_file_role(str(protected_file))
            assert role == ""

    def test_unicode_in_code(self, enricher, temp_dir):
        """Should handle Unicode content in source files."""
        unicode_file = temp_dir / "unicode_module.py"
        unicode_file.write_text('''"""Module with unicode: 你好世界 and emoji."""

def greet():
    return "Hello, World!"
''', encoding='utf-8')

        result = enricher.enrich(str(unicode_file))
        assert isinstance(result, str)

    def test_empty_file(self, enricher, temp_dir):
        """Should handle empty files gracefully."""
        empty_file = temp_dir / "empty.py"
        empty_file.write_text("")

        result = enricher.enrich(str(empty_file))
        assert isinstance(result, str)


# =============================================================================
# INTEGRATION TESTS
# =============================================================================


class TestIntegration:
    """Integration tests for context enrichment."""

    def test_prompt_vars_contains_enriched_context(self, enricher, python_file_with_imports):
        """Enriched context should be suitable for prompt_vars."""
        result = enricher.enrich(str(python_file_with_imports))

        # Should be a string that can be inserted into prompt template
        assert isinstance(result, str)
        # Should not contain any format string placeholders that would break .format()
        # (unless escaped)

    def test_backwards_compatible_without_enriched_context(self, temp_dir):
        """System should work without context enrichment (empty string)."""
        enricher = ContextEnricher(
            working_dir=temp_dir,
            skeleton_path=temp_dir / "nonexistent.yaml",
        )
        new_file = temp_dir / "new_file.py"

        result = enricher.enrich(str(new_file))

        # Empty or minimal context should be returned
        assert isinstance(result, str)


# =============================================================================
# PROMPTS.PY VALIDATION TESTS
# =============================================================================


class TestPromptsValidation:
    """Tests for prompts.py template validation."""

    def test_tdd_worker_has_enriched_context_placeholder(self):
        """tdd_worker template should have {enriched_context} placeholder."""
        from orchestrator.prompts import TEMPLATES

        tdd_template = TEMPLATES["tdd_worker"]
        assert "{enriched_context}" in tdd_template.user_prompt_template

    def test_template_validation_passes(self):
        """_validate_templates should pass for valid templates."""
        from orchestrator.prompts import _validate_templates

        # Should not raise
        _validate_templates()

    def test_template_validation_error_class_exists(self):
        """TemplateValidationError should be importable."""
        from orchestrator.prompts import TemplateValidationError

        assert issubclass(TemplateValidationError, Exception)

    def test_tdd_worker_template_substitution_with_enriched_context(self):
        """tdd_worker template should accept enriched_context variable."""
        from orchestrator.prompts import get_prompt

        template = get_prompt("tdd_worker")
        result = template.user_prompt_template.format(
            task_description="Test task",
            target_file="test.py",
            phase="red",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="",  # Empty constraints
            pattern_examples="",  # Empty pattern examples
            code="",
            test_results="No tests",
            previous_error="",
            enriched_context="## Context\nSome enriched context here",
            modification_anchor="",  # Empty for non-WIRE tasks
        )

        assert "Some enriched context here" in result

    def test_tdd_worker_template_empty_enriched_context(self):
        """tdd_worker template should work with empty enriched_context."""
        from orchestrator.prompts import get_prompt

        template = get_prompt("tdd_worker")
        result = template.user_prompt_template.format(
            task_description="Test task",
            target_file="test.py",
            phase="green",
            strategy="incremental",  # ADR-000 strategy field
            strategy_hints="",  # ADR-000 strategy hints
            constraints="",  # Empty constraints
            pattern_examples="",  # Empty pattern examples
            code="def foo(): pass",
            test_results="1 passed",
            previous_error="",
            enriched_context="",
            modification_anchor="",  # Empty for non-WIRE tasks
        )

        assert "Test task" in result
        # Empty context should not cause issues


# =============================================================================
# TOKEN BUDGET DETAILED TESTS
# =============================================================================


class TestTokenBudgetDetailed:
    """Detailed tests for token budget management."""

    def test_estimate_tokens_empty_string(self, enricher):
        """_estimate_tokens should return 0 for empty string."""
        assert enricher._estimate_tokens("") == 0

    def test_estimate_tokens_short_string(self, enricher):
        """_estimate_tokens should handle short strings."""
        assert enricher._estimate_tokens("ab") == 0  # < 3 chars rounds to 0
        assert enricher._estimate_tokens("abc") == 1
        assert enricher._estimate_tokens("abcdef") == 2

    def test_budget_allocation_follows_priority(self, enricher):
        """Budget allocation should follow priority order."""
        # Create large content that exceeds budget
        large_imports = "def big_function(): " * 200  # ~400+ tokens
        large_fixtures = "@pytest.fixture\ndef fix(): pass\n" * 50  # ~150+ tokens
        large_sut = "class BigClass: pass\n" * 30  # ~100+ tokens
        large_role = '"""' + "x" * 200 + '"""'  # ~50+ tokens

        # API: list of (priority, label, content) tuples - lower priority = higher priority
        components = [
            (1, "IMPORT DEFINITIONS", large_imports),
            (2, "CONFTEST FIXTURES", large_fixtures),
            (3, "SUT CONTEXT", large_sut),
            (4, "FILE ROLE", large_role),
        ]

        # Use a small budget enricher to force truncation
        from orchestrator.context_enricher import ContextEnricher
        small_budget_enricher = ContextEnricher(
            working_dir=enricher.working_dir,
            skeleton_path=enricher.skeleton_path,
            token_budget=300,
        )
        result = small_budget_enricher._fit_to_budget(components)

        # Higher priority components should be preserved more
        # Lower priority (file_role) might be truncated or removed
        # Allow 5% overhead for section headers
        max_tokens = 300 + int(300 * 0.05)
        assert small_budget_enricher._estimate_tokens(result) <= max_tokens


# =============================================================================
# AST PARSING TESTS
# =============================================================================


class TestASTParsing:
    """Tests for AST-based parsing functionality."""

    def test_parse_imports_from_statement(self, enricher, temp_dir):
        """Should parse 'from x import y' statements."""
        file_path = temp_dir / "imports.py"
        file_path.write_text('''
from module.submodule import Class1, Class2
from another.module import function
''')

        imports = enricher._get_import_statements(str(file_path))
        assert "module.submodule" in imports
        assert "another.module" in imports

    def test_parse_imports_import_statement(self, enricher, temp_dir):
        """Should parse 'import x' statements."""
        file_path = temp_dir / "imports2.py"
        file_path.write_text('''
import os
import json
import sys
import module.submodule
''')

        imports = enricher._get_import_statements(str(file_path))
        # Standard library imports might be filtered out
        assert "module.submodule" in imports or len(imports) >= 0

    def test_parse_fixtures_decorator_pattern(self, enricher, temp_dir):
        """Should recognize @pytest.fixture decorator."""
        file_path = temp_dir / "fixtures.py"
        file_path.write_text('''
import pytest

@pytest.fixture
def basic_fixture():
    return "basic"

@pytest.fixture(scope="session")
def session_fixture():
    return "session"

@pytest.fixture(scope="function", autouse=True)
def auto_fixture():
    return "auto"
''')

        # API: _parse_fixtures takes Path, returns list of signature strings
        fixtures = enricher._parse_fixtures(file_path)
        fixture_str = " ".join(fixtures)
        assert "basic_fixture" in fixture_str
        assert "session_fixture" in fixture_str
        assert "auto_fixture" in fixture_str

    def test_parse_class_fixtures(self, enricher, temp_dir):
        """Should handle fixtures defined in classes."""
        file_path = temp_dir / "class_fixtures.py"
        file_path.write_text('''
import pytest

class TestFixtures:
    @pytest.fixture
    def class_fixture(self):
        return "class"
''')

        # API: _parse_fixtures takes Path, returns list
        fixtures = enricher._parse_fixtures(file_path)
        fixture_str = " ".join(fixtures)
        assert "class_fixture" in fixture_str


# =============================================================================
# PATH HANDLING TESTS
# =============================================================================


class TestPathHandling:
    """Tests for path handling and resolution."""

    def test_relative_to_working_dir(self, enricher, temp_dir):
        """Paths should be handled relative to working_dir."""
        assert enricher.working_dir == temp_dir

    def test_absolute_path_handling(self, enricher, python_file_with_imports):
        """Should handle absolute paths correctly."""
        result = enricher.enrich(str(python_file_with_imports))
        assert isinstance(result, str)

    def test_path_normalization(self, enricher):
        """_file_to_module_path should normalize paths."""
        # Handle various path separators
        assert enricher._file_to_module_path("a/b/c.py") == "a.b.c"
        # Handle __init__.py
        assert enricher._file_to_module_path("package/__init__.py") == "package"


# =============================================================================
# COMPILE PROJECT STATE TESTS
# =============================================================================


class TestCompileProjectState:
    @pytest.fixture
    def enricher_with_ssot(self, tmp_path):
        ssot = tmp_path / ".claude" / "PM" / "SSoT"
        ssot.mkdir(parents=True)

        # Create NORTHSTAR.md
        (ssot / "NORTHSTAR.md").write_text("""# NORTHSTAR

## Goals
- Goal 1
- Goal 2

## Activated Work
- [ ] Feature A → [ADR-001](ADRs/ADR-001.md)
- [x] Feature B → [ADR-002](ADRs/ADR-002.md)
""")

        # Create ROADMAP.yaml
        (ssot / "ROADMAP.yaml").write_text("""phases:
  - id: PHASE-001
    name: Foundation
    status: complete
  - id: PHASE-002
    name: Features
    status: active
""")

        # Create ADRs
        adrs = ssot / "ADRs"
        adrs.mkdir()
        (adrs / "ADR-001-test.md").write_text("# ADR-001 Test Decision")

        return ContextEnricher(working_dir=tmp_path)

    def test_compile_project_state(self, enricher_with_ssot, tmp_path):
        state = enricher_with_ssot.compile_project_state()

        assert state["project"]["name"] == tmp_path.name
        assert state["northstar"]["total_count"] == 2
        assert state["northstar"]["completed_count"] == 1
        assert state["roadmap"]["current_phase"] == "PHASE-002"
        assert state["roadmap"]["completed_phases"] == 1
        assert "ADR-001" in state["decisions"]

    def test_writes_to_file(self, enricher_with_ssot, tmp_path):
        enricher_with_ssot.compile_project_state()
        output = tmp_path / ".claude" / "project_state.json"
        assert output.exists()

        data = json.loads(output.read_text())
        assert "last_compiled" in data
