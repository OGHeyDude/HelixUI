"""Integration tests for language-agnostic TDD verification (ADR-019).

Tests REAL detection and execution of language-specific verification commands.
NO MOCKS - uses actual filesystem, actual subprocess calls.

Coverage:
- Python verification detection (pytest)
- VerificationSpec structure validation
- Real command execution with exit codes
"""

import subprocess
import tempfile
from pathlib import Path

import pytest

from orchestrator.planning.context_resolver import ContextResolver
from orchestrator.models.context import VerificationSpec


class TestLanguageAgnosticTDD:
    """Integration tests for language-agnostic TDD path."""

    @pytest.fixture
    def temp_project(self):
        """Create a temporary project directory with pytest config."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create pytest.ini to signal pytest usage
            pytest_ini = project_root / "pytest.ini"
            pytest_ini.write_text("[pytest]\ntestpaths = tests\n")

            # Create tests directory
            tests_dir = project_root / "tests"
            tests_dir.mkdir()

            yield project_root

    @pytest.fixture
    def resolver(self, temp_project):
        """Create a ContextResolver with temp project root."""
        return ContextResolver(project_root=temp_project)

    def test_python_verification_detected(self, resolver):
        """Verify context_resolver detects pytest for .py files."""
        # Target a Python file
        target_file = "src/example.py"

        # Resolve context (includes verification detection)
        context_packet = resolver.resolve(
            task_description="Create example module",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec
        assert context_packet.verification is not None
        assert isinstance(context_packet.verification, VerificationSpec)

        # Should detect pytest
        verification = context_packet.verification
        assert verification.framework == "pytest"
        assert verification.command == "pytest"

    def test_python_verification_spec_valid(self, resolver):
        """Verify returned VerificationSpec has correct structure and fields."""
        target_file = "module.py"

        context_packet = resolver.resolve(
            task_description="Create module",
            target_file=target_file,
            dependencies=[],
            all_tasks=[],
        )

        verification = context_packet.verification
        assert verification is not None

        # Validate VerificationSpec structure (ADR-019 compliance)
        assert verification.type == "command"
        assert verification.command == "pytest"
        assert verification.success_exit_code == 0
        assert verification.framework == "pytest"
        assert verification.file_pattern == "test_*.py"
        assert verification.location == "tests/"
        assert verification.timeout_secs >= 0

    def test_python_command_execution(self, temp_project):
        """Actually run a simple pytest command and check exit code."""
        # Create a simple passing test file
        tests_dir = temp_project / "tests"
        tests_dir.mkdir(exist_ok=True)

        test_file = tests_dir / "test_sample.py"
        test_file.write_text("""
def test_always_passes():
    assert True
""")

        # Run pytest command (REAL subprocess call, NO MOCK)
        # Use python3 -m pytest to avoid PATH issues
        result = subprocess.run(
            ["python3", "-m", "pytest", str(tests_dir), "-v"],
            cwd=temp_project,
            capture_output=True,
            text=True,
        )

        # Verify successful exit code
        assert result.returncode == 0, f"pytest failed: {result.stdout}\n{result.stderr}"
        assert "test_always_passes PASSED" in result.stdout or "1 passed" in result.stdout

    def test_python_command_execution_with_failure(self, temp_project):
        """Run pytest with a failing test and verify non-zero exit code."""
        tests_dir = temp_project / "tests"
        tests_dir.mkdir(exist_ok=True)

        test_file = tests_dir / "test_failing.py"
        test_file.write_text("""
def test_always_fails():
    assert False, "This test intentionally fails"
""")

        # Run pytest command - expect failure
        # Use python3 -m pytest to avoid PATH issues
        result = subprocess.run(
            ["python3", "-m", "pytest", str(tests_dir), "-v"],
            cwd=temp_project,
            capture_output=True,
            text=True,
        )

        # Verify non-zero exit code (test failure)
        assert result.returncode != 0
        assert "test_always_fails FAILED" in result.stdout or "1 failed" in result.stdout

    def test_detection_with_pyproject_toml(self):
        """Verify pytest detection works with pyproject.toml config."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create pyproject.toml with pytest config
            pyproject = project_root / "pyproject.toml"
            pyproject.write_text("""
[tool.pytest.ini_options]
testpaths = ["tests"]
python_files = ["test_*.py"]
""")

            resolver = ContextResolver(project_root=project_root)

            # Should detect pytest from pyproject.toml
            context = resolver.resolve(
                task_description="Test",
                target_file="module.py",
                dependencies=[],
                all_tasks=[],
            )

            assert context.verification is not None
            assert context.verification.framework == "pytest"

    def test_detection_with_tests_directory(self):
        """Verify pytest is default when tests/ directory exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create tests directory (no config files)
            tests_dir = project_root / "tests"
            tests_dir.mkdir()

            resolver = ContextResolver(project_root=project_root)

            # Should default to pytest when tests/ exists
            context = resolver.resolve(
                task_description="Test",
                target_file="module.py",
                dependencies=[],
                all_tasks=[],
            )

            assert context.verification is not None
            assert context.verification.framework == "pytest"

    def test_non_python_files_return_none_or_different_spec(self, resolver):
        """Verify non-Python files get appropriate verification or None."""
        # JavaScript file
        js_context = resolver.resolve(
            task_description="Test",
            target_file="module.js",
            dependencies=[],
            all_tasks=[],
        )

        # Should either have no verification (no package.json)
        # or have different framework
        if js_context.verification:
            assert js_context.verification.framework != "pytest"

    def test_verification_spec_command_execution_integration(self, temp_project):
        """Integration: resolve spec, then execute the command it specifies."""
        # Create resolver
        resolver = ContextResolver(project_root=temp_project)

        # Resolve verification spec
        context = resolver.resolve(
            task_description="Test module",
            target_file="mymodule.py",
            dependencies=[],
            all_tasks=[],
        )

        verification = context.verification
        assert verification is not None

        # Create a simple passing test
        tests_dir = temp_project / verification.location
        tests_dir.mkdir(exist_ok=True)

        test_file = tests_dir / "test_integration.py"
        test_file.write_text("""
def test_integration():
    assert 1 + 1 == 2
""")

        # Execute the command from VerificationSpec
        # Use python3 -m pytest to avoid PATH issues
        cmd = ["python3", "-m", "pytest"] if verification.command == "pytest" else verification.command.split()
        result = subprocess.run(
            cmd,
            cwd=temp_project,
            capture_output=True,
            text=True,
        )

        # Verify success using the spec's expected exit code
        assert result.returncode == verification.success_exit_code


class TestMultiLanguageDetection:
    """Integration tests for multi-language verification detection (ADR-019).

    Tests REAL detection across TypeScript, Go, Rust, and Python.
    NO MOCKS - uses actual filesystem and config files.
    """

    @pytest.fixture
    def typescript_project(self):
        """Create a temporary TypeScript project with package.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create package.json with vitest
            package_json = project_root / "package.json"
            package_json.write_text("""
{
  "name": "test-project",
  "version": "1.0.0",
  "devDependencies": {
    "vitest": "^1.0.0"
  }
}
""")

            # Create src directory for test location
            src_dir = project_root / "src"
            src_dir.mkdir()

            yield project_root

    @pytest.fixture
    def go_project(self):
        """Create a temporary Go project with go.mod."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create go.mod to signal Go project
            go_mod = project_root / "go.mod"
            go_mod.write_text("""
module example.com/testproject

go 1.21
""")

            yield project_root

    @pytest.fixture
    def rust_project(self):
        """Create a temporary Rust project with Cargo.toml."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create Cargo.toml to signal Rust project
            cargo_toml = project_root / "Cargo.toml"
            cargo_toml.write_text("""
[package]
name = "test_project"
version = "0.1.0"
edition = "2021"

[dependencies]
""")

            # Create tests directory
            tests_dir = project_root / "tests"
            tests_dir.mkdir()

            yield project_root

    def test_typescript_detection(self, typescript_project):
        """Verify .ts/.tsx files get vitest/jest command."""
        resolver = ContextResolver(project_root=typescript_project)

        # Test .ts file
        context = resolver.resolve(
            task_description="Create TypeScript module",
            target_file="src/module.ts",
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec with vitest
        assert context.verification is not None
        assert isinstance(context.verification, VerificationSpec)
        assert context.verification.framework == "vitest"
        assert "vitest" in context.verification.command
        assert context.verification.file_pattern == "*.test.ts"

    def test_typescript_tsx_detection(self, typescript_project):
        """Verify .tsx files also get TypeScript verification."""
        resolver = ContextResolver(project_root=typescript_project)

        # Test .tsx file
        context = resolver.resolve(
            task_description="Create React component",
            target_file="src/Component.tsx",
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec
        assert context.verification is not None
        assert context.verification.framework == "vitest"

    def test_go_detection(self, go_project):
        """Verify .go files get 'go test' command."""
        resolver = ContextResolver(project_root=go_project)

        # Test .go file
        context = resolver.resolve(
            task_description="Create Go module",
            target_file="handler.go",
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec with go test
        assert context.verification is not None
        assert isinstance(context.verification, VerificationSpec)
        assert context.verification.framework == "go test"
        assert context.verification.command == "go test ./..."
        assert context.verification.file_pattern == "*_test.go"

    def test_rust_detection(self, rust_project):
        """Verify .rs files get 'cargo test' command."""
        resolver = ContextResolver(project_root=rust_project)

        # Test .rs file
        context = resolver.resolve(
            task_description="Create Rust module",
            target_file="src/lib.rs",
            dependencies=[],
            all_tasks=[],
        )

        # Should have verification spec with cargo test
        assert context.verification is not None
        assert isinstance(context.verification, VerificationSpec)
        assert context.verification.framework == "cargo test"
        assert context.verification.command == "cargo test"
        assert context.verification.file_pattern == "*_test.rs"
        assert context.verification.location == "tests/"

    @pytest.mark.parametrize(
        "extension,expected_framework,expected_command",
        [
            (".py", "pytest", "pytest"),
            (".ts", "vitest", "npx vitest run"),
            (".tsx", "vitest", "npx vitest run"),
            (".go", "go test", "go test ./..."),
            (".rs", "cargo test", "cargo test"),
        ],
    )
    def test_correct_command_per_filetype(
        self, extension, expected_framework, expected_command
    ):
        """Parametrized test checking all extensions get correct commands."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create appropriate config file based on extension
            if extension == ".py":
                # Python: create pytest.ini
                pytest_ini = project_root / "pytest.ini"
                pytest_ini.write_text("[pytest]\ntestpaths = tests\n")
            elif extension in (".ts", ".tsx"):
                # TypeScript: create package.json with vitest
                package_json = project_root / "package.json"
                package_json.write_text("""
{
  "devDependencies": {"vitest": "^1.0.0"}
}
""")
            elif extension == ".go":
                # Go: create go.mod
                go_mod = project_root / "go.mod"
                go_mod.write_text("module test\ngo 1.21\n")
            elif extension == ".rs":
                # Rust: create Cargo.toml
                cargo_toml = project_root / "Cargo.toml"
                cargo_toml.write_text("""
[package]
name = "test"
version = "0.1.0"
""")

            resolver = ContextResolver(project_root=project_root)

            # Test file with the extension
            target_file = f"module{extension}"
            context = resolver.resolve(
                task_description="Test module",
                target_file=target_file,
                dependencies=[],
                all_tasks=[],
            )

            # Should have verification with correct framework and command
            assert context.verification is not None
            assert context.verification.framework == expected_framework
            assert context.verification.command == expected_command

    def test_jest_detection_from_package_json(self):
        """Verify jest is detected when present in package.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # Create package.json with jest (not vitest)
            package_json = project_root / "package.json"
            package_json.write_text("""
{
  "name": "test-project",
  "devDependencies": {
    "jest": "^29.0.0",
    "@types/jest": "^29.0.0"
  }
}
""")

            resolver = ContextResolver(project_root=project_root)

            # Test .ts file
            context = resolver.resolve(
                task_description="Create module",
                target_file="module.ts",
                dependencies=[],
                all_tasks=[],
            )

            # Should detect jest
            assert context.verification is not None
            assert context.verification.framework == "jest"
            assert "jest" in context.verification.command

    def test_no_verification_for_typescript_without_config(self):
        """Verify TypeScript files without package.json return None verification."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # No package.json created
            resolver = ContextResolver(project_root=project_root)

            # Test .ts file
            context = resolver.resolve(
                task_description="Create module",
                target_file="module.ts",
                dependencies=[],
                all_tasks=[],
            )

            # Should have no verification without package.json
            assert context.verification is None

    def test_no_verification_for_go_without_go_mod(self):
        """Verify Go files without go.mod return None verification."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            # No go.mod created
            resolver = ContextResolver(project_root=project_root)

            # Test .go file
            context = resolver.resolve(
                task_description="Create module",
                target_file="handler.go",
                dependencies=[],
                all_tasks=[],
            )

            # Should have no verification without go.mod
            assert context.verification is None

    def test_verification_spec_structure_for_all_languages(self):
        """Verify VerificationSpec structure is valid across all languages."""
        test_cases = [
            # (extension, config_file, config_content)
            (".py", "pytest.ini", "[pytest]\n"),
            (
                ".ts",
                "package.json",
                '{"devDependencies": {"vitest": "^1.0.0"}}',
            ),
            (".go", "go.mod", "module test\ngo 1.21\n"),
            (".rs", "Cargo.toml", "[package]\nname = \"test\"\nversion = \"0.1.0\"\n"),
        ]

        for extension, config_file, config_content in test_cases:
            with tempfile.TemporaryDirectory() as tmpdir:
                project_root = Path(tmpdir)

                # Create config file
                config_path = project_root / config_file
                config_path.write_text(config_content)

                resolver = ContextResolver(project_root=project_root)

                context = resolver.resolve(
                    task_description="Test module",
                    target_file=f"module{extension}",
                    dependencies=[],
                    all_tasks=[],
                )

                # Validate VerificationSpec structure (ADR-019 compliance)
                verification = context.verification
                assert verification is not None

                # All VerificationSpecs should have these fields
                assert verification.type == "command"
                assert isinstance(verification.command, str)
                assert len(verification.command) > 0
                assert verification.success_exit_code == 0
                assert verification.timeout_secs >= 0
                assert verification.framework is not None
                assert isinstance(verification.framework, str)
                assert len(verification.framework) > 0
