"""Context Resolver for producing ContextPackets.

ADR Hierarchy (Context Injection):
- ADR-000: The Constitution - WHY rich context matters (philosophy)
- ADR-018: The Data Model - WHAT ContextPacket contains (schema, contracts)
- ADR-021: The Resolution - HOW to populate packets (this module + Scout)

This module implements ADR-021's resolution strategy to produce
ADR-018's ContextPacket structure, fulfilling ADR-000's mandate.

The ContextResolver has a dual role:
1. DISCOVER patterns from existing code (Brownfield) - extract via AST
2. DEFINE contracts for new code (Greenfield) - invent contracts between tasks

This module resolves context for tasks, producing ContextPackets that contain:
- pattern_refs: Symbol anchors to existing patterns (Brownfield)
- contracts: Producer/consumer specs between tasks (Greenfield)
- verification: Test/lint commands for the target artifact

Symbol anchors use format: file_path#symbol_type:symbol_name
Types: def, class, method (class.method), const

References:
- ADR-000: Global Context, Atomic Action (The Constitution)
- ADR-018: Context Packets for Agent Execution (Data Model)
- ADR-021: Recursive Context Strategy (Resolution - this implements it)
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any, Optional

from orchestrator.models.context import (
    ArtifactSpec,
    Contract,
    ContractValidationResult,
    ContextPacket,
    VerificationSpec,
)


class ContextResolverError(Exception):
    """Base exception for context resolution errors."""


class ASTParseError(ContextResolverError):
    """Raised when AST parsing fails."""

    def __init__(self, file_path: str, error: str):
        self.file_path = file_path
        self.error = error
        super().__init__(f"Failed to parse {file_path}: {error}")


class ContextResolver:
    """Resolves execution context for tasks.

    For existing files (Brownfield): discovers patterns via AST parsing.
    For new files (Greenfield): defines contracts with producer tasks.
    Always: detects verification specification based on project config.

    Attributes:
        project_root: Root directory of the project.
    """

    def __init__(self, project_root: Path):
        """Initialize the ContextResolver.

        Args:
            project_root: Path to the project root directory.
        """
        self.project_root = Path(project_root)

    def resolve(
        self,
        task_description: str,
        target_file: str,
        dependencies: list[str],
        all_tasks: list[dict],
    ) -> ContextPacket:
        """Resolve context for a task.

        For existing files: discover patterns via AST.
        For new files: define contracts with dependencies.
        Always: detect verification spec.

        Args:
            task_description: Description of what the task does.
            target_file: Path to the target file (relative to project root).
            dependencies: List of task IDs this task depends on.
            all_tasks: All tasks in the phase for cross-referencing.

        Returns:
            ContextPacket with resolved context.
        """
        target_path = self.project_root / target_file

        pattern_refs: list[str] = []
        contract: Optional[Contract] = None

        if target_path.exists():
            # Brownfield: discover existing patterns
            pattern_refs = self._discover_patterns(target_path)
        else:
            # Greenfield: define contracts with producer tasks
            contract = self._define_contracts(
                task_description, all_tasks, dependencies
            )

        # Always detect verification spec
        verification = self._detect_verification_spec(target_file)

        return ContextPacket(
            pattern_refs=pattern_refs,
            dependencies=[target_file] if target_path.exists() else [],
            constraints=self._extract_constraints(task_description),
            contract=contract,
            verification=verification,
        )

    def validate_contract(
        self, task: dict, all_tasks: list[dict]
    ) -> ContractValidationResult:
        """Pre-flight validation: verify producer artifacts exist before consumer runs.

        Before dispatching a consumer task, validate that:
        1. Required artifacts from producer tasks exist
        2. Artifact format matches contract spec (basic validation)
        3. File permissions are set correctly (warning only)

        Args:
            task: The consumer task dict with context.contract.consumes
            all_tasks: All tasks to find producer task

        Returns:
            ContractValidationResult with validation details
        """
        context = task.get("context", {})
        contract = context.get("contract", {})
        consumes = contract.get("consumes", {})

        if not consumes:
            # No contract to validate
            return ContractValidationResult.success()

        artifact_path = consumes.get("artifact", "")
        from_task = consumes.get("from_task", "")
        expected_format = consumes.get("format", {})
        expected_permissions = consumes.get("permissions", "644")

        if not artifact_path:
            return ContractValidationResult.success()

        # Expand ~ to home directory
        if artifact_path.startswith("~"):
            artifact_path = str(Path(artifact_path).expanduser())
        else:
            artifact_path = str(self.project_root / artifact_path)

        missing: list[str] = []
        mismatches: list[str] = []
        warnings: list[str] = []

        # Check if artifact exists
        artifact = Path(artifact_path)
        if not artifact.exists():
            missing.append(f"{artifact_path} (from task {from_task})")
            return ContractValidationResult.failure(
                missing=missing, mismatches=mismatches, warnings=warnings
            )

        # Validate format (basic JSON check)
        if expected_format and expected_format.get("type") == "json":
            try:
                content = artifact.read_text(encoding="utf-8")
                json.loads(content)
            except json.JSONDecodeError as e:
                mismatches.append(f"{artifact_path}: Invalid JSON - {e}")
            except Exception as e:
                mismatches.append(f"{artifact_path}: Cannot read - {e}")

        # Check permissions (warning only, don't block)
        try:
            import stat
            mode = artifact.stat().st_mode
            actual_perms = oct(stat.S_IMODE(mode))[-3:]
            if actual_perms != expected_permissions:
                warnings.append(
                    f"{artifact_path}: permissions {actual_perms}, expected {expected_permissions}"
                )
        except Exception:
            pass  # Ignore permission check failures

        if missing or mismatches:
            return ContractValidationResult.failure(
                missing=missing, mismatches=mismatches, warnings=warnings
            )

        result = ContractValidationResult.success()
        result.permission_warnings = warnings
        return result

    def _discover_patterns(self, file_path: Path) -> list[str]:
        """Discover patterns from existing file via AST.

        Brownfield context: parse the file and extract symbol anchors
        for classes, functions, and constants.

        Args:
            file_path: Path to the file to analyze.

        Returns:
            List of symbol anchors (e.g., ['file.py#def:func_name']).
        """
        suffix = file_path.suffix.lower()

        if suffix == ".py":
            return self._discover_python_patterns(file_path)
        elif suffix in (".ts", ".tsx", ".js", ".jsx"):
            return self._discover_typescript_patterns(file_path)
        else:
            # For other files, return empty list
            return []

    def _discover_python_patterns(self, file_path: Path) -> list[str]:
        """Extract symbol anchors from Python file using AST.

        Args:
            file_path: Path to Python file.

        Returns:
            List of symbol anchors.
        """
        try:
            source = file_path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(file_path))
        except SyntaxError as e:
            raise ASTParseError(str(file_path), str(e))
        except Exception as e:
            raise ASTParseError(str(file_path), str(e))

        return self.extract_symbols(file_path, tree)

    def _discover_typescript_patterns(self, file_path: Path) -> list[str]:
        """Extract symbol anchors from TypeScript/JavaScript using regex.

        Since we don't have a TS AST parser, use regex patterns.

        Args:
            file_path: Path to TypeScript/JavaScript file.

        Returns:
            List of symbol anchors.
        """
        try:
            source = file_path.read_text(encoding="utf-8")
        except Exception as e:
            raise ASTParseError(str(file_path), str(e))

        relative_path = self._relative_path(file_path)
        symbols: list[str] = []

        # Function declarations: function name(...) or async function name(...)
        func_pattern = r"(?:async\s+)?function\s+(\w+)\s*\("
        for match in re.finditer(func_pattern, source):
            symbols.append(f"{relative_path}#def:{match.group(1)}")

        # Arrow functions assigned to const: const name = (...) =>
        arrow_pattern = r"(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>"
        for match in re.finditer(arrow_pattern, source):
            symbols.append(f"{relative_path}#def:{match.group(1)}")

        # Class declarations: class Name
        class_pattern = r"(?:export\s+)?class\s+(\w+)"
        for match in re.finditer(class_pattern, source):
            class_name = match.group(1)
            symbols.append(f"{relative_path}#class:{class_name}")

            # Find methods within class (indented or inside braces)
            # Look for method patterns after class declaration
            class_start = match.end()
            # Find matching brace (simplified: just look for common method patterns)
            method_pattern = rf"(?:async\s+)?(\w+)\s*\([^)]*\)\s*(?::\s*\w+)?\s*{{"
            for method_match in re.finditer(method_pattern, source[class_start:]):
                method_name = method_match.group(1)
                if method_name not in ("if", "for", "while", "switch", "catch"):
                    symbols.append(
                        f"{relative_path}#method:{class_name}.{method_name}"
                    )

        # Const exports: export const NAME =
        const_pattern = r"(?:export\s+)?const\s+([A-Z][A-Z_0-9]+)\s*="
        for match in re.finditer(const_pattern, source):
            symbols.append(f"{relative_path}#const:{match.group(1)}")

        # Interface declarations
        interface_pattern = r"(?:export\s+)?interface\s+(\w+)"
        for match in re.finditer(interface_pattern, source):
            symbols.append(f"{relative_path}#interface:{match.group(1)}")

        # Type aliases
        type_pattern = r"(?:export\s+)?type\s+(\w+)\s*="
        for match in re.finditer(type_pattern, source):
            symbols.append(f"{relative_path}#type:{match.group(1)}")

        return symbols

    def _define_contracts(
        self,
        task_description: str,
        all_tasks: list[dict],
        dependencies: list[str],
    ) -> Optional[Contract]:
        """Define contracts for greenfield task.

        Find producer tasks from dependencies and build contract
        with produces/consumes matching.

        Args:
            task_description: Description of the current task.
            all_tasks: All tasks in the phase.
            dependencies: Task IDs this task depends on.

        Returns:
            Contract with consumes spec if dependencies produce artifacts,
            or Contract with produces spec if task creates artifacts.
        """
        if not dependencies:
            # Check if this task produces an artifact
            produces = self._infer_produces(task_description)
            if produces:
                return Contract(produces=produces)
            return None

        # Build task lookup
        task_lookup = {t.get("id"): t for t in all_tasks}

        # Find what producer tasks produce
        consumes_specs: list[ArtifactSpec] = []
        for dep_id in dependencies:
            producer = task_lookup.get(dep_id)
            if not producer:
                continue

            producer_desc = producer.get("description", "")
            producer_artifact = producer.get("artifact", "")
            producer_target = producer.get("target_file", "")

            # Prefer target_file over artifact over inferred path
            # target_file is the actual output, artifact is explicit override,
            # inferred path from description is fallback (error-prone)
            artifact_path = producer_target or producer_artifact or self._infer_artifact_path(
                producer_desc
            )
            if artifact_path:
                # Infer format from artifact path (file extension), not description
                artifact_format = self._infer_format_from_path(artifact_path)
                consumes_specs.append(
                    ArtifactSpec(
                        artifact=artifact_path,
                        format=artifact_format,
                        from_task=dep_id,
                    )
                )

        # If we have consumes, create contract
        if consumes_specs:
            # For now, take the first consumes (could extend to list)
            return Contract(consumes=consumes_specs[0])

        # Check if this task produces something
        produces = self._infer_produces(task_description)
        if produces:
            return Contract(produces=produces)

        return None

    def _infer_produces(self, task_description: str) -> Optional[ArtifactSpec]:
        """Infer what artifact a task produces from its description.

        Args:
            task_description: Task description text.

        Returns:
            ArtifactSpec if an artifact can be inferred, None otherwise.
        """
        desc_lower = task_description.lower()

        # Look for "create", "generate", "write", "produce" patterns
        create_patterns = [
            r"create[s]?\s+([^\s,]+\.\w+)",
            r"generate[s]?\s+([^\s,]+\.\w+)",
            r"write[s]?\s+([^\s,]+\.\w+)",
            r"produce[s]?\s+([^\s,]+)",
        ]

        for pattern in create_patterns:
            match = re.search(pattern, desc_lower)
            if match:
                artifact_path = match.group(1)
                return ArtifactSpec(
                    artifact=artifact_path,
                    format=self._infer_format(task_description),
                )

        return None

    def _infer_artifact_path(self, description: str) -> Optional[str]:
        """Infer artifact path from task description.

        Args:
            description: Task description.

        Returns:
            Inferred artifact path or None.
        """
        # Look for file paths in description
        path_pattern = r"([~\./]?[\w\-/]+\.\w+)"
        match = re.search(path_pattern, description)
        if match:
            return match.group(1)

        # Look for common artifact keywords
        desc_lower = description.lower()
        if "config" in desc_lower:
            return "config.json"
        if "schema" in desc_lower:
            return "schema.json"
        if "auth" in desc_lower and "token" in desc_lower:
            return "~/.hc_auth"

        return None

    def _infer_format_from_path(self, file_path: str) -> dict[str, Any]:
        """Infer artifact format from file path extension.

        Args:
            file_path: Path to the artifact file.

        Returns:
            Format specification dict based on file extension.
        """
        path_lower = file_path.lower()

        # JSON files
        if path_lower.endswith(".json"):
            return {"type": "json", "schema": "object"}

        # YAML files
        if any(path_lower.endswith(ext) for ext in (".yaml", ".yml")):
            return {"type": "yaml"}

        # Python files
        if path_lower.endswith(".py"):
            return {"type": "python", "valid_syntax": True}

        # TypeScript/JavaScript files
        if any(path_lower.endswith(ext) for ext in (".ts", ".tsx", ".js", ".jsx")):
            return {"type": "typescript", "valid_syntax": True}

        # Default: text
        return {"type": "text"}

    def _infer_format(self, description: str) -> dict[str, Any]:
        """Infer artifact format from description.

        Args:
            description: Task description.

        Returns:
            Format specification dict.
        """
        desc_lower = description.lower()

        # JSON format
        if any(kw in desc_lower for kw in ("json", "config", "schema", "manifest")):
            return {"type": "json", "schema": "object"}

        # YAML format
        if any(kw in desc_lower for kw in ("yaml", "yml", "docker-compose")):
            return {"type": "yaml"}

        # Token/credential format
        if any(kw in desc_lower for kw in ("token", "auth", "credential", "secret")):
            return {"type": "json", "schema": {"token": "string"}}

        # Python module
        if ".py" in desc_lower:
            return {"type": "python", "valid_syntax": True}

        # TypeScript module
        if any(ext in desc_lower for ext in (".ts", ".tsx")):
            return {"type": "typescript", "valid_syntax": True}

        # Default: text
        return {"type": "text"}

    def _detect_verification_spec(self, target_file: str) -> Optional[VerificationSpec]:
        """Detect verification specification for the target file.

        Checks project configuration to determine test framework and linters.

        Args:
            target_file: Path to target file (relative).

        Returns:
            VerificationSpec with appropriate command, or None.
        """
        suffix = Path(target_file).suffix.lower()

        # Python files
        if suffix == ".py":
            return self._detect_python_verification()

        # TypeScript/JavaScript files
        if suffix in (".ts", ".tsx", ".js", ".jsx"):
            return self._detect_typescript_verification()

        # Go files
        if suffix == ".go":
            return self._detect_go_verification()

        # Rust files
        if suffix == ".rs":
            return self._detect_rust_verification()

        # Markdown files (.md, .rst, .adoc)
        if suffix in (".md", ".rst", ".adoc"):
            return VerificationSpec(
                type="lint",
                command=f"markdownlint {target_file}",
                linter="markdownlint",
                success_exit_code=0,
            )

        # YAML files
        if suffix in (".yaml", ".yml"):
            # Check if a specific test framework exists, otherwise use linting
            yaml_test_spec = self._detect_yaml_test_framework()
            if yaml_test_spec:
                return yaml_test_spec
            # Default to linting for YAML files
            return VerificationSpec(
                type="lint",
                command=f"yamllint {target_file}",
                linter="yamllint",
                success_exit_code=0,
            )

        # JSON files
        if suffix == ".json":
            return VerificationSpec(
                type="command",
                command="python -m json.tool",
                linter="json.tool",
                success_exit_code=0,
            )

        return None

    def _detect_python_verification(self) -> Optional[VerificationSpec]:
        """Detect Python test framework from project config.

        Returns:
            VerificationSpec for pytest or unittest.
        """
        # Check for pytest configuration
        pyproject = self.project_root / "pyproject.toml"
        pytest_ini = self.project_root / "pytest.ini"
        setup_cfg = self.project_root / "setup.cfg"

        if pyproject.exists():
            try:
                content = pyproject.read_text(encoding="utf-8")
                if "[tool.pytest" in content or "pytest" in content:
                    return VerificationSpec(
                        type="command",
                        command="pytest",
                        framework="pytest",
                        file_pattern="test_*.py",
                        location="tests/",
                    )
            except Exception:
                pass

        if pytest_ini.exists():
            return VerificationSpec(
                type="command",
                command="pytest",
                framework="pytest",
                file_pattern="test_*.py",
                location="tests/",
            )

        if setup_cfg.exists():
            try:
                content = setup_cfg.read_text(encoding="utf-8")
                if "[tool:pytest]" in content:
                    return VerificationSpec(
                        type="command",
                        command="pytest",
                        framework="pytest",
                        file_pattern="test_*.py",
                        location="tests/",
                    )
            except Exception:
                pass

        # Check for tests directory
        tests_dir = self.project_root / "tests"
        if tests_dir.exists():
            return VerificationSpec(
                type="command",
                command="pytest",
                framework="pytest",
                file_pattern="test_*.py",
                location="tests/",
            )

        # Default to pytest
        return VerificationSpec(
            type="command",
            command="pytest",
            framework="pytest",
            file_pattern="test_*.py",
        )

    def _detect_typescript_verification(self) -> Optional[VerificationSpec]:
        """Detect TypeScript/JavaScript test framework from package.json.

        Returns:
            VerificationSpec for vitest, jest, or mocha.
        """
        package_json = self.project_root / "package.json"

        if not package_json.exists():
            return None

        try:
            content = json.loads(package_json.read_text(encoding="utf-8"))
        except Exception:
            return None

        dev_deps = content.get("devDependencies", {})
        deps = content.get("dependencies", {})
        all_deps = {**deps, **dev_deps}
        scripts = content.get("scripts", {})

        # Check for vitest
        if "vitest" in all_deps:
            return VerificationSpec(
                type="command",
                command="npx vitest run",
                framework="vitest",
                file_pattern="*.test.ts",
                location="src/",
            )

        # Check for jest
        if "jest" in all_deps or "@types/jest" in all_deps:
            return VerificationSpec(
                type="command",
                command="npx jest",
                framework="jest",
                file_pattern="*.test.ts",
                location="__tests__/",
            )

        # Check for mocha
        if "mocha" in all_deps:
            return VerificationSpec(
                type="command",
                command="npx mocha",
                framework="mocha",
                file_pattern="*.spec.ts",
                location="test/",
            )

        # Check scripts for test command
        if "test" in scripts:
            test_cmd = scripts["test"]
            if "vitest" in test_cmd:
                return VerificationSpec(
                    type="command",
                    command="npm test",
                    framework="vitest",
                    file_pattern="*.test.ts",
                )
            elif "jest" in test_cmd:
                return VerificationSpec(
                    type="command",
                    command="npm test",
                    framework="jest",
                    file_pattern="*.test.ts",
                )
            else:
                return VerificationSpec(
                    type="command",
                    command="npm test",
                )

        return None

    def _detect_go_verification(self) -> Optional[VerificationSpec]:
        """Detect Go test configuration.

        Returns:
            VerificationSpec for go test.
        """
        go_mod = self.project_root / "go.mod"

        if go_mod.exists():
            return VerificationSpec(
                type="command",
                command="go test ./...",
                framework="go test",
                file_pattern="*_test.go",
            )

        return None

    def _detect_rust_verification(self) -> Optional[VerificationSpec]:
        """Detect Rust test configuration.

        Returns:
            VerificationSpec for cargo test.
        """
        cargo_toml = self.project_root / "Cargo.toml"

        if cargo_toml.exists():
            return VerificationSpec(
                type="command",
                command="cargo test",
                framework="cargo test",
                file_pattern="*_test.rs",
                location="tests/",
            )

        return None

    def _detect_yaml_test_framework(self) -> Optional[VerificationSpec]:
        """Detect if there's a specific test framework for YAML files.

        Returns:
            VerificationSpec if a test framework is found, None otherwise.
        """
        # Check for yamale schema validation
        yamale_dir = self.project_root / "schemas"
        if yamale_dir.exists():
            return VerificationSpec(
                type="command",
                command="yamale",
                framework="yamale",
                file_pattern="*.yaml",
            )

        # No specific test framework found
        return None

    def extract_symbols(
        self, file_path: Path, tree: Optional[ast.AST] = None
    ) -> list[str]:
        """Extract symbol anchors from a Python file.

        Parses the AST to find classes, functions, methods, and constants.

        Args:
            file_path: Path to Python file.
            tree: Pre-parsed AST (optional, will parse if not provided).

        Returns:
            List of symbol anchors in format 'file#type:name'.
        """
        if tree is None:
            try:
                source = file_path.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(file_path))
            except Exception as e:
                raise ASTParseError(str(file_path), str(e))

        relative_path = self._relative_path(file_path)
        symbols: list[str] = []

        for node in ast.walk(tree):
            # Top-level function definitions
            if isinstance(node, ast.FunctionDef) or isinstance(
                node, ast.AsyncFunctionDef
            ):
                # Check if it's a method (inside a class) by checking parent
                # ast.walk doesn't give us parent info, so check module-level
                pass

        # Walk with parent tracking
        symbols.extend(self._extract_from_module(tree, relative_path))

        return symbols

    def _extract_from_module(self, tree: ast.AST, relative_path: str) -> list[str]:
        """Extract symbols from module-level AST with parent tracking.

        Args:
            tree: AST module node.
            relative_path: Relative file path for anchor prefix.

        Returns:
            List of symbol anchors.
        """
        symbols: list[str] = []

        for node in ast.iter_child_nodes(tree):
            # Module-level function
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append(f"{relative_path}#def:{node.name}")

            # Module-level class
            elif isinstance(node, ast.ClassDef):
                symbols.append(f"{relative_path}#class:{node.name}")

                # Extract methods from class
                for item in ast.iter_child_nodes(node):
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        symbols.append(
                            f"{relative_path}#method:{node.name}.{item.name}"
                        )

            # Module-level assignments (constants)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        # Convention: UPPER_CASE names are constants
                        if target.id.isupper():
                            symbols.append(f"{relative_path}#const:{target.id}")

            # Annotated assignments
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Name):
                    if node.target.id.isupper():
                        symbols.append(f"{relative_path}#const:{node.target.id}")

        return symbols

    def _extract_constraints(self, task_description: str) -> list[str]:
        """Extract MUST/MUST NOT constraints from task description.

        Args:
            task_description: Task description text.

        Returns:
            List of constraint strings.
        """
        constraints: list[str] = []

        # Look for MUST patterns
        must_pattern = r"MUST\s+(?:NOT\s+)?[^.;]+[.;]?"
        for match in re.finditer(must_pattern, task_description, re.IGNORECASE):
            constraints.append(match.group(0).strip())

        return constraints

    def _relative_path(self, file_path: Path) -> str:
        """Get relative path from project root.

        Args:
            file_path: Absolute file path.

        Returns:
            Relative path string.
        """
        try:
            return str(file_path.relative_to(self.project_root))
        except ValueError:
            return str(file_path)


def resolve_context_for_task(
    project_root: Path,
    task: dict,
    all_tasks: list[dict],
) -> ContextPacket:
    """Convenience function to resolve context for a single task.

    Args:
        project_root: Project root directory.
        task: Task dict with id, description, artifact, dependencies.
        all_tasks: All tasks in the phase.

    Returns:
        ContextPacket for the task.
    """
    resolver = ContextResolver(project_root)

    return resolver.resolve(
        task_description=task.get("description", ""),
        target_file=task.get("artifact", ""),
        dependencies=task.get("dependencies", []),
        all_tasks=all_tasks,
    )
