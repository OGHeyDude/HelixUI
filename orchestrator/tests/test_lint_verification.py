"""Integration tests for lint verification detection (ADR-020).

Tests REAL detection of lint verification for non-code artifacts.
NO MOCKS - uses actual filesystem.

Coverage:
- Markdown file detection returns lint type with markdownlint
- YAML file detection returns lint type with yamllint
- JSON file detection returns lint type with json.tool
- VerificationSpec structure validation for lint type
- Detection works across different artifact types
"""

import tempfile
from pathlib import Path

import pytest

from orchestrator.planning.context_resolver import ContextResolver
from orchestrator.models.context import VerificationSpec


class TestLintVerificationDetection:
    """Integration tests for lint verification detection (ADR-020)."""

    @pytest.fixture
    def temp_project(self):
        """Create a temporary project directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            yield project_root

    @pytest.fixture
    def resolver(self, temp_project):
        """Create a ContextResolver with temp project root."""
        return ContextResolver(project_root=temp_project)

    def test_markdown_file_returns_lint_spec(self, resolver):
        """Verify .md files get markdownlint verification."""
        # Target a markdown file
        target_file = "README.md"

        # Resolve context (includes verification detection)
        context_packet = resolver.resolve(
            task_description="Create README",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec
        assert context_packet.verification is not None
        assert isinstance(context_packet.verification, VerificationSpec)

        # Should detect markdownlint
        verification = context_packet.verification
        assert verification.type == "lint"
        assert "markdownlint" in verification.command
        assert target_file in verification.command
        assert verification.linter == "markdownlint"
        assert verification.success_exit_code == 0

    def test_yaml_file_returns_lint_spec(self, resolver):
        """Verify .yaml files get yamllint verification."""
        # Target a YAML file
        target_file = "config.yaml"

        context_packet = resolver.resolve(
            task_description="Create config",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec with yamllint
        assert context_packet.verification is not None
        verification = context_packet.verification
        assert verification.type == "lint"
        assert "yamllint" in verification.command
        assert target_file in verification.command
        assert verification.linter == "yamllint"
        assert verification.success_exit_code == 0

    def test_yml_extension_returns_lint_spec(self, resolver):
        """Verify .yml extension also gets yamllint."""
        target_file = "docker-compose.yml"

        context_packet = resolver.resolve(
            task_description="Create docker-compose",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec with yamllint
        assert context_packet.verification is not None
        verification = context_packet.verification
        assert verification.type == "lint"
        assert "yamllint" in verification.command
        assert verification.linter == "yamllint"

    def test_json_file_returns_lint_spec(self, resolver):
        """Verify .json files get json.tool verification."""
        target_file = "package.json"

        context_packet = resolver.resolve(
            task_description="Create package.json",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec with json.tool
        assert context_packet.verification is not None
        verification = context_packet.verification
        assert verification.type == "command"
        assert verification.command == "python -m json.tool"
        assert verification.linter == "json.tool"
        assert verification.success_exit_code == 0

    def test_verification_spec_structure_for_markdown(self, resolver):
        """Verify VerificationSpec structure is valid for markdown lint (ADR-020 compliance)."""
        target_file = "docs/api.md"

        context_packet = resolver.resolve(
            task_description="Create API docs",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        verification = context_packet.verification
        assert verification is not None

        # Validate VerificationSpec structure (ADR-020 compliance)
        assert verification.type == "lint"
        assert isinstance(verification.command, str)
        assert len(verification.command) > 0
        assert verification.success_exit_code == 0
        assert verification.linter == "markdownlint"
        # Lint specs may not have timeout_secs, framework, file_pattern, or location
        # Those are specific to test frameworks (ADR-019)

    def test_verification_spec_structure_for_yaml(self, resolver):
        """Verify VerificationSpec structure is valid for YAML lint."""
        target_file = ".github/workflows/ci.yml"

        context_packet = resolver.resolve(
            task_description="Create CI workflow",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        verification = context_packet.verification
        assert verification is not None

        # Validate structure
        assert verification.type == "lint"
        assert "yamllint" in verification.command
        assert verification.success_exit_code == 0
        assert verification.linter == "yamllint"

    def test_verification_spec_structure_for_json(self, resolver):
        """Verify VerificationSpec structure is valid for JSON lint."""
        target_file = "config/settings.json"

        context_packet = resolver.resolve(
            task_description="Create settings",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        verification = context_packet.verification
        assert verification is not None

        # Validate structure
        assert verification.type == "command"
        assert verification.command == "python -m json.tool"
        assert verification.success_exit_code == 0
        assert verification.linter == "json.tool"

    @pytest.mark.parametrize(
        "target_file,expected_linter",
        [
            ("README.md", "markdownlint"),
            ("docs/guide.md", "markdownlint"),
            ("config.yaml", "yamllint"),
            ("config.yml", "yamllint"),
            (".github/workflows/test.yml", "yamllint"),
            ("package.json", "json.tool"),
            ("data/config.json", "json.tool"),
        ],
    )
    def test_correct_linter_per_filetype(self, resolver, target_file, expected_linter):
        """Parametrized test checking all non-code extensions get correct linters."""
        context = resolver.resolve(
            task_description=f"Create {target_file}",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification with correct linter
        assert context.verification is not None
        assert context.verification.linter == expected_linter
        # Type is "lint" for markdown/yaml, "command" for json
        assert context.verification.type in ("lint", "command")
        assert context.verification.success_exit_code == 0

    def test_markdown_in_subdirectory(self, resolver):
        """Verify markdown detection works for files in subdirectories."""
        target_file = "wiki/architecture/design.md"

        context = resolver.resolve(
            task_description="Create design doc",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        assert context.verification is not None
        assert context.verification.linter == "markdownlint"

    def test_yaml_config_in_subdirectory(self, resolver):
        """Verify YAML detection works for files in subdirectories."""
        target_file = ".claude/PM/SSoT/ROADMAP.yaml"

        context = resolver.resolve(
            task_description="Create roadmap",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        assert context.verification is not None
        assert context.verification.linter == "yamllint"

    def test_python_files_do_not_get_lint_type(self, resolver):
        """Verify Python files get test verification, not lint."""
        # Python files should get pytest (ADR-019), not lint
        target_file = "module.py"

        context = resolver.resolve(
            task_description="Create module",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification, but NOT lint type
        if context.verification:
            # Should be test framework (ADR-019)
            assert context.verification.type == "command"
            assert context.verification.framework is not None
            # Should not have linter field or should be None
            assert context.verification.linter is None

    def test_code_files_have_framework_not_linter(self, temp_project):
        """Verify code files get framework field, not linter field."""
        # Create pytest.ini to trigger pytest detection
        pytest_ini = temp_project / "pytest.ini"
        pytest_ini.write_text("[pytest]\ntestpaths = tests\n")

        resolver = ContextResolver(project_root=temp_project)

        # Python file
        py_context = resolver.resolve(
            task_description="Create Python module",
            target_file="module.py",
            dependencies=[],
            all_tasks=[],
        )

        # Should have framework, not linter
        assert py_context.verification is not None
        assert py_context.verification.framework == "pytest"
        assert py_context.verification.linter is None

    def test_lint_files_have_linter_not_framework(self, resolver):
        """Verify lint files get linter field, not framework field."""
        # Markdown file
        md_context = resolver.resolve(
            task_description="Create README",
            target_file="README.md",
            dependencies=[],
            all_tasks=[],
        )

        # Should have linter, not framework
        assert md_context.verification is not None
        assert md_context.verification.linter == "markdownlint"
        assert md_context.verification.framework is None

    def test_unknown_extension_returns_none(self, resolver):
        """Verify unknown file types return None verification."""
        # Random extension
        target_file = "data.xyz"

        context = resolver.resolve(
            task_description="Create data file",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have no verification for unknown types
        assert context.verification is None

    def test_uppercase_extensions_handled(self, resolver):
        """Verify uppercase extensions are detected (case-insensitive)."""
        # Uppercase .MD extension
        target_file = "README.MD"

        context = resolver.resolve(
            task_description="Create README",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should still detect markdown
        assert context.verification is not None
        assert context.verification.linter == "markdownlint"


class TestLintVerificationIntegration:
    """Integration tests for full lint verification flow (ADR-020).

    Tests the complete flow from detection to validation.
    """

    @pytest.fixture
    def temp_project(self):
        """Create a temporary project directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            yield project_root

    def test_detect_and_validate_markdown_structure(self, temp_project):
        """Integration: detect markdown lint spec, then validate file structure."""
        resolver = ContextResolver(project_root=temp_project)

        # Resolve verification spec
        context = resolver.resolve(
            task_description="Create README with required sections",
            target_file="README.md",
            dependencies=[],
            all_tasks=[],
        )

        verification = context.verification
        assert verification is not None
        assert "markdownlint" in verification.command
        assert "README.md" in verification.command

        # Create a markdown file
        readme = temp_project / "README.md"
        readme.write_text("""# Project Title

## Overview
This is the overview section.

## Installation
Install instructions here.

## Usage
Usage instructions here.
""")

        # Verify file exists and has basic structure
        assert readme.exists()
        content = readme.read_text()
        assert "# Project Title" in content
        assert "## Overview" in content
        assert "## Installation" in content
        assert "## Usage" in content

    def test_detect_and_validate_yaml_syntax(self, temp_project):
        """Integration: detect YAML lint spec, then validate file syntax."""
        resolver = ContextResolver(project_root=temp_project)

        # Resolve verification spec
        context = resolver.resolve(
            task_description="Create config.yaml",
            target_file="config.yaml",
            dependencies=[],
            all_tasks=[],
        )

        verification = context.verification
        assert verification is not None
        assert "yamllint" in verification.command
        assert "config.yaml" in verification.command

        # Create a valid YAML file
        config = temp_project / "config.yaml"
        config.write_text("""---
app:
  name: test-app
  port: 8080
  debug: true

database:
  host: localhost
  port: 5432
""")

        # Verify file exists and is valid YAML
        assert config.exists()
        import yaml
        content = yaml.safe_load(config.read_text())
        assert content["app"]["name"] == "test-app"
        assert content["database"]["port"] == 5432

    def test_detect_and_validate_json_syntax(self, temp_project):
        """Integration: detect JSON lint spec, then validate file syntax."""
        import json

        resolver = ContextResolver(project_root=temp_project)

        # Resolve verification spec
        context = resolver.resolve(
            task_description="Create package.json",
            target_file="package.json",
            dependencies=[],
            all_tasks=[],
        )

        verification = context.verification
        assert verification is not None
        assert verification.command == "python -m json.tool"

        # Create a valid JSON file
        package = temp_project / "package.json"
        package.write_text("""{
  "name": "test-package",
  "version": "1.0.0",
  "dependencies": {
    "express": "^4.18.0"
  }
}
""")

        # Verify file exists and is valid JSON
        assert package.exists()
        content = json.loads(package.read_text())
        assert content["name"] == "test-package"
        assert content["version"] == "1.0.0"

    def test_multiple_artifact_types_in_same_project(self, temp_project):
        """Verify different artifact types get correct verification in same project."""
        resolver = ContextResolver(project_root=temp_project)

        # Test markdown
        md_context = resolver.resolve(
            task_description="Create docs",
            target_file="docs/README.md",
            dependencies=[],
            all_tasks=[],
        )
        assert md_context.verification.linter == "markdownlint"

        # Test YAML
        yaml_context = resolver.resolve(
            task_description="Create config",
            target_file="config.yaml",
            dependencies=[],
            all_tasks=[],
        )
        assert yaml_context.verification.linter == "yamllint"

        # Test JSON
        json_context = resolver.resolve(
            task_description="Create manifest",
            target_file="manifest.json",
            dependencies=[],
            all_tasks=[],
        )
        assert json_context.verification.linter == "json.tool"

    def test_verification_spec_has_exit_code_semantics(self, temp_project):
        """Verify all lint specs follow ADR-020 exit code semantics (0=pass, non-zero=fail)."""
        resolver = ContextResolver(project_root=temp_project)

        test_cases = [
            "README.md",
            "config.yaml",
            "data.json",
        ]

        for target_file in test_cases:
            context = resolver.resolve(
                task_description=f"Create {target_file}",
                target_file=target_file,
                dependencies=[],
                all_tasks=[],
            )

            # All lint specs must have success_exit_code = 0
            assert context.verification is not None
            assert context.verification.success_exit_code == 0, (
                f"{target_file} verification must use exit code 0 for success"
            )
