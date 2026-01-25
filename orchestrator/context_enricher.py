"""Context Enricher for TDD Workers.

ADR Hierarchy (Context Injection):
- ADR-000: The Constitution - WHY rich context matters (philosophy)
- ADR-018: The Data Model - WHAT ContextPacket contains (schema, contracts)
- ADR-021: The Resolution - HOW to populate packets (Scout integration here)

This module provides targeted context enrichment for Flash TDD prompts,
implementing ADR-000's "rich context" mandate using ADR-021's resolution
strategy (Scout queries, caching).

NOTE: This enricher provides RUNTIME context for TDD workers. For PLANNING-TIME
context (task queue preparation), see orchestrator/planning/context_resolver.py
which produces ADR-018's ContextPacket structure.

Context Strategy (per ADR-000, ADR-021):
1. SSoT Context - SKELETON, ROADMAP phase, NORTHSTAR goals, relevant ADRs
2. Import definitions - prevents API hallucinations
3. Conftest fixtures - ensures shared fixture use
4. SUT context - when target is test, get code context
5. Related code - Scout queries for relevant patterns (ADR-021)

Usage:
    enricher = ContextEnricher(
        working_dir=Path("/project"),
        skeleton_path=Path(".claude/PM/SSoT/SKELETON.yaml"),
    )
    context = enricher.enrich("src/auth.py", task_description="Implement auth")

References:
- ADR-000: Global Context, Atomic Action (The Constitution)
- ADR-018: Context Packets for Agent Execution (Data Model - used at planning time)
- ADR-021: Recursive Context Strategy (Resolution - Scout integration)
"""

import ast
import json
import re
from datetime import datetime
import logging
from pathlib import Path
from typing import Any, Optional

import yaml

# Wire in Scout (ADR-021) - previously orphaned
from orchestrator.scout import GrepScout
from orchestrator.context.scout_cache import ScoutCache

logger = logging.getLogger(__name__)

# Token budget configuration - per ADR-000: provide RELEVANT context, not a quota
# Removed artificial 650 limit - let context be as rich as needed
DEFAULT_TOKEN_BUDGET = 25000  # Allow rich context per ADR-000
CHARS_PER_TOKEN = 3  # Conservative estimate for code

# Budget allocation by priority (soft targets, not hard limits)
BUDGET_SSOT_CONTEXT = 5000  # SKELETON, ROADMAP, NORTHSTAR, ADRs
BUDGET_IMPORT_DEFINITIONS = 3000
BUDGET_CONFTEST_FIXTURES = 1000
BUDGET_SUT_CONTEXT = 2000
BUDGET_RELATED_CODE = 5000  # Scout-queried patterns

# SKELETON size limit (skip if larger to avoid memory issues)
MAX_SKELETON_SIZE_KB = 500


class ContextEnricher:
    """Enriches TDD worker prompts with rich context per ADR-000.

    Per ADR-000 (Software Factory Constitution):
    "Never ask an agent to code without showing it the map of the territory."

    Provides:
    - SSoT context: SKELETON, ROADMAP phase, NORTHSTAR goals, relevant ADRs
    - Import definitions from SKELETON
    - Test fixtures from conftest chain
    - SUT context when working on tests
    - Related code via Scout queries (ADR-021)

    Attributes:
        working_dir: Base directory for resolving relative paths.
        skeleton_path: Path to SKELETON.yaml for import resolution.
        ssot_path: Path to SSoT directory.
        token_budget: Soft budget for enriched context (not a hard limit).
    """

    def __init__(
        self,
        working_dir: Path,
        skeleton_path: Optional[Path] = None,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
    ) -> None:
        """Initialize ContextEnricher.

        Args:
            working_dir: Base directory for resolving relative paths.
            skeleton_path: Path to SKELETON.yaml. If None, uses default location.
            token_budget: Soft budget for enriched context (default: 25000 per ADR-000).
        """
        self.working_dir = Path(working_dir)
        self.skeleton_path = skeleton_path or (
            self.working_dir / ".claude" / "PM" / "SSoT" / "SKELETON.yaml"
        )
        self.ssot_path = self.working_dir / ".claude" / "PM" / "SSoT"
        self.token_budget = token_budget
        self._skeleton: Optional[dict[str, Any]] = None
        self._skeleton_loaded = False

        # Initialize Scout (ADR-021) - wire the orphaned component
        self._scout = GrepScout()
        self._cache = ScoutCache(
            db_path=str(self.working_dir / ".claude" / "context" / "rag_cache.db")
        )

    def enrich(self, target_file: str, task_description: str = "") -> str:
        """Generate enriched context for a target file per ADR-000.

        Main entry point. Collects context from multiple sources following
        ADR-000: "Never ask an agent to code without showing it the map."

        Args:
            target_file: Path to the file being worked on (relative to working_dir).
            task_description: Task description for Scout queries (optional).

        Returns:
            Formatted string of enriched context.
        """
        # Collect context components with their priorities (lower = higher priority)
        components: list[tuple[int, str, str]] = []

        # Priority 0: SSoT Context - THE MAP (per ADR-000)
        ssot_context = self._get_ssot_context(task_description)
        if ssot_context:
            components.append((0, "SYSTEM CONTEXT (SSoT)", ssot_context))

        # Priority 1: Import definitions from SKELETON
        import_defs = self._resolve_import_definitions(target_file)
        if import_defs:
            components.append((1, "IMPORT DEFINITIONS", import_defs))

        # Priority 2: Test fixtures from conftest.py chain
        fixtures = self._extract_test_fixtures(target_file)
        if fixtures:
            components.append((2, "AVAILABLE TEST FIXTURES", fixtures))

        # Priority 3: SUT context (when target is a test file)
        sut_context = self._get_sut_context(target_file)
        if sut_context:
            components.append((3, "SUBJECT UNDER TEST", sut_context))

        # Priority 4: Related code via Scout queries (ADR-021)
        if task_description:
            related = self._scout_related_code(target_file, task_description)
            if related:
                components.append((4, "RELATED CODE PATTERNS", related))

        # Priority 5: File role from module docstring
        file_role = self._get_file_role(target_file)
        if file_role:
            components.append((5, "FILE PURPOSE", file_role))

        if not components:
            return ""

        # Fit to budget (sorted by priority - lower number = higher priority)
        return self._fit_to_budget(components)

    def _get_ssot_context(self, task_description: str = "") -> str:
        """Get SSoT context: SKELETON summary, ROADMAP phase, NORTHSTAR goals, relevant ADRs.

        Per ADR-000: "What does this agent need to do this job?"
        - WHERE: SKELETON (codebase map)
        - HOW: ROADMAP (current phase)
        - WHAT: NORTHSTAR (goals this relates to)
        - WHY: Relevant ADRs (decisions)

        Args:
            task_description: Task description for filtering relevant ADRs.

        Returns:
            Formatted SSoT context string.
        """
        parts: list[str] = []

        # 1. SKELETON summary (codebase structure)
        skeleton = self._load_skeleton()
        if skeleton:
            # Provide structure summary, not full content
            modules = list(skeleton.keys())[:20]  # Top modules
            parts.append("## Codebase Structure (SKELETON)")
            parts.append(f"Modules: {', '.join(modules)}")
            if len(skeleton) > 20:
                parts.append(f"... and {len(skeleton) - 20} more modules")
            parts.append("")

        # 2. ROADMAP phase (current execution context)
        roadmap_phase = self._get_roadmap_phase()
        if roadmap_phase:
            parts.append("## Current Phase (ROADMAP)")
            parts.append(roadmap_phase)
            parts.append("")

        # 3. NORTHSTAR goals (what we're building towards)
        northstar_goals = self._get_northstar_goals()
        if northstar_goals:
            parts.append("## Project Goals (NORTHSTAR)")
            parts.append(northstar_goals)
            parts.append("")

        # 4. Relevant ADRs (decisions that apply)
        if task_description:
            relevant_adrs = self._get_relevant_adrs(task_description)
            if relevant_adrs:
                parts.append("## Relevant Decisions (ADRs)")
                parts.append(relevant_adrs)
                parts.append("")

        return "\n".join(parts).strip()

    def _get_roadmap_phase(self) -> str:
        """Load current phase from ROADMAP.yaml."""
        roadmap_path = self.ssot_path / "ROADMAP.yaml"
        if not roadmap_path.exists():
            return ""

        try:
            content = roadmap_path.read_text(encoding="utf-8")
            roadmap = yaml.safe_load(content)

            # Find active phase (status: in_progress or active)
            phases = roadmap.get("phases", [])
            for phase in phases:
                status = phase.get("status", "")
                if status in ("in_progress", "active", "current"):
                    name = phase.get("name", "Unknown")
                    goals = phase.get("goals", [])
                    return f"Phase: {name}\nGoals: {', '.join(goals[:3])}"

            return ""
        except (yaml.YAMLError, KeyError, AttributeError) as e:
            logger.warning(f"Failed to parse ROADMAP: {e}")
            return ""

    def _get_northstar_goals(self) -> str:
        """Load goals from NORTHSTAR.md."""
        northstar_path = self.ssot_path / "NORTHSTAR.md"
        if not northstar_path.exists():
            return ""

        try:
            content = northstar_path.read_text(encoding="utf-8")
            # Extract goals section (between ## Goals and next ##)
            lines = content.split("\n")
            goals: list[str] = []
            in_goals = False

            for line in lines:
                if "## Goals" in line or "## Activated Work" in line:
                    in_goals = True
                    continue
                if in_goals and line.startswith("## "):
                    break
                if in_goals and line.strip().startswith("- "):
                    goals.append(line.strip())
                    if len(goals) >= 5:  # Limit to top 5 goals
                        break

            return "\n".join(goals) if goals else ""
        except Exception as e:
            logger.warning(f"Failed to parse NORTHSTAR: {e}")
            return ""

    def _get_relevant_adrs(self, task_description: str) -> str:
        """Use Scout to find ADRs relevant to the task.

        Per ADR-021: Agentic RAG - dynamically query for relevant context.

        Args:
            task_description: Task description to search for.

        Returns:
            Relevant ADR excerpts.
        """
        adrs_path = self.ssot_path / "ADRs"
        if not adrs_path.exists():
            return ""

        # Check cache first
        cache_key = f"adrs:{task_description[:50]}"
        cached = self._cache.get(cache_key, [str(adrs_path)])
        if cached:
            return cached

        # Extract keywords from task description
        keywords = self._extract_keywords(task_description)
        if not keywords:
            return ""

        results: list[str] = []
        for keyword in keywords[:3]:  # Limit keyword searches
            if self._scout.is_available():
                matches = self._scout.search(keyword, str(adrs_path))
                for match in matches[:2]:  # Top 2 matches per keyword
                    adr_file = Path(match["file"]).name
                    content = match["content"].strip()
                    if content and len(content) > 10:
                        results.append(f"[{adr_file}] {content}")

        result = "\n".join(results[:5])  # Limit to 5 excerpts

        # Cache for 1 hour
        if result:
            self._cache.set(cache_key, result, [str(adrs_path)], ttl_seconds=3600)

        return result

    def _scout_related_code(self, target_file: str, task_description: str) -> str:
        """Use Scout to find related code patterns in the codebase.

        Per ADR-021: Agentic RAG for dynamic context retrieval.

        Args:
            target_file: Target file path.
            task_description: Task description to search for.

        Returns:
            Related code excerpts.
        """
        if not self._scout.is_available():
            return ""

        # Check cache first
        cache_key = f"code:{target_file}:{task_description[:30]}"
        cached = self._cache.get(cache_key, [target_file])
        if cached:
            return cached

        keywords = self._extract_keywords(task_description)
        if not keywords:
            return ""

        results: list[str] = []
        for keyword in keywords[:2]:  # Limit searches
            matches = self._scout.search(
                keyword, str(self.working_dir / "orchestrator")
            )
            for match in matches[:3]:  # Top 3 matches
                file_path = match["file"]
                line_num = match["line"]
                content = match["content"].strip()
                if content and file_path != target_file:
                    results.append(f"{file_path}:{line_num}: {content}")

        result = "\n".join(results[:5])  # Limit excerpts

        if result:
            self._cache.set(cache_key, result, [target_file], ttl_seconds=1800)

        return result

    def _extract_keywords(self, text: str) -> list[str]:
        """Extract meaningful keywords from text for Scout searches."""
        # Remove common words and extract potential identifiers
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "may", "might", "must", "shall",
            "can", "need", "to", "of", "in", "for", "on", "with", "at",
            "by", "from", "as", "this", "that", "these", "those", "it",
            "and", "or", "but", "if", "then", "else", "when", "where",
            "which", "who", "whom", "whose", "what", "how", "why",
            "implement", "create", "add", "write", "make", "build",
            "test", "function", "class", "method", "file",
        }

        words = text.lower().split()
        keywords = []
        for word in words:
            # Clean punctuation
            word = "".join(c for c in word if c.isalnum() or c == "_")
            if len(word) > 2 and word not in stop_words:
                keywords.append(word)

        return list(dict.fromkeys(keywords))[:5]  # Dedupe, limit to 5

    def _identify_sut(self, target_file: str) -> Optional[str]:
        """Identify Subject Under Test from a test file pattern.

        Args:
            target_file: Path to the file (e.g., "tests/test_auth.py").

        Returns:
            Path to SUT file if target is a test file, None otherwise.
        """
        path = Path(target_file)
        filename = path.name

        # Check for test_*.py pattern
        if filename.startswith("test_") and filename.endswith(".py"):
            # Strip test_ prefix to get SUT name
            sut_name = filename[5:]  # Remove "test_"

            # Try to find SUT in common locations
            parent = path.parent
            candidates = [
                parent / sut_name,  # Same directory
                parent.parent / "src" / sut_name,  # src sibling
                parent.parent / sut_name,  # Parent directory
            ]

            for candidate in candidates:
                full_path = self.working_dir / candidate
                if full_path.exists():
                    return str(candidate)

        # Check for *.test.py pattern (less common in Python)
        if filename.endswith(".test.py"):
            sut_name = filename[:-8] + ".py"  # Remove .test
            sut_path = path.parent / sut_name
            if (self.working_dir / sut_path).exists():
                return str(sut_path)

        return None

    def _get_sut_context(self, target_file: str) -> str:
        """Get context from the Subject Under Test.

        When the target is a test file, provides the file role and key
        definitions from the actual code being tested.

        Args:
            target_file: Path to the target file.

        Returns:
            Formatted SUT context string, or empty string.
        """
        sut_file = self._identify_sut(target_file)
        if not sut_file:
            return ""

        parts: list[str] = []

        # Get SUT's file role
        sut_role = self._get_file_role(sut_file)
        if sut_role:
            parts.append(f"# {sut_file}")
            parts.append(sut_role)

        # Get SUT definitions from SKELETON
        module_path = self._file_to_module_path(sut_file)
        definition = self._lookup_definition(module_path)
        if definition:
            parts.append(definition)

        return "\n".join(parts)

    def _load_skeleton(self) -> Optional[dict[str, Any]]:
        """Lazy load SKELETON.yaml with size check.

        Returns:
            Parsed SKELETON data, or None if unavailable/too large.
        """
        if self._skeleton_loaded:
            return self._skeleton

        self._skeleton_loaded = True

        if not self.skeleton_path.exists():
            logger.debug("SKELETON.yaml not found at %s", self.skeleton_path)
            return None

        # Check file size
        size_kb = self.skeleton_path.stat().st_size / 1024
        if size_kb > MAX_SKELETON_SIZE_KB:
            logger.warning(
                "SKELETON.yaml too large (%.1fKB > %dKB), skipping",
                size_kb,
                MAX_SKELETON_SIZE_KB,
            )
            return None

        try:
            content = self.skeleton_path.read_text(encoding="utf-8")
            self._skeleton = yaml.safe_load(content)
            logger.debug("Loaded SKELETON.yaml (%.1fKB)", size_kb)
            return self._skeleton
        except yaml.YAMLError as e:
            logger.warning("Failed to parse SKELETON.yaml: %s", e)
            return None
        except PermissionError:
            logger.warning("Permission denied reading SKELETON.yaml")
            return None

    def _file_to_module_path(self, file_path: str) -> str:
        """Convert file path to module dotted path.

        Args:
            file_path: File path like "orchestrator/execution.py".

        Returns:
            Module path like "orchestrator.execution".
        """
        path = file_path.replace("/", ".").replace("\\", ".")
        if path.endswith(".py"):
            path = path[:-3]
        if path.endswith(".__init__"):
            path = path[:-9]
        return path

    def _resolve_import_definitions(self, target_file: str) -> str:
        """Resolve imports to their definitions from SKELETON.

        Args:
            target_file: Path to the target file.

        Returns:
            Formatted definitions string for imported modules.
        """
        imports = self._get_import_statements(target_file)
        if not imports:
            return ""

        definitions: list[str] = []
        for module_path in imports:
            definition = self._lookup_definition(module_path)
            if definition:
                definitions.append(f"# {module_path}")
                definitions.append(definition)
                definitions.append("")  # Blank line separator

        return "\n".join(definitions).strip()

    def _get_import_statements(self, target_file: str) -> list[str]:
        """Parse target file for import statements using AST.

        Args:
            target_file: Path to the target file.

        Returns:
            List of module paths from imports.
        """
        full_path = self.working_dir / target_file

        # Handle new file case gracefully (common in TDD)
        if not full_path.exists():
            return []

        try:
            content = full_path.read_text(encoding="utf-8")
        except PermissionError:
            logger.warning("Permission denied reading %s", target_file)
            return []

        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            logger.warning("AST parse failed for %s: %s", target_file, e)
            return []

        modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    modules.append(node.module)

        return modules

    def _lookup_definition(self, module_path: str) -> Optional[str]:
        """Look up module definition in SKELETON with fuzzy suffix matching.

        Args:
            module_path: Dotted module path like "utils.logger".

        Returns:
            Formatted definition string, or None if not found.
        """
        skeleton = self._load_skeleton()
        if not skeleton:
            return None

        # SKELETON structure: module names are top-level keys (no "modules" wrapper)
        modules = skeleton

        # Try exact match first
        if module_path in modules:
            return self._format_definition(module_path, modules[module_path])

        # Fuzzy suffix match: "utils.logger" matches "myproject.utils.logger"
        for key in modules:
            if key.endswith(module_path) or key.endswith("." + module_path):
                return self._format_definition(key, modules[key])

        return None

    def _format_definition(self, module_name: str, module_data: dict[str, Any]) -> str:
        """Format module definition as minimal signatures.

        Output format (no bodies, no per-method docstrings):
            class ClassName:
                def method(self, arg: Type) -> ReturnType: ...

        Args:
            module_name: Name of the module for context.
            module_data: SKELETON module data dict.

        Returns:
            Formatted definition string.
        """
        lines: list[str] = []

        # Classes with method signatures
        if "classes" in module_data:
            for class_name, class_data in module_data["classes"].items():
                lines.append(f"class {class_name}:")

                # Add class docstring if present (brief)
                if "docstring" in class_data and class_data["docstring"]:
                    docstring = class_data["docstring"]
                    # Truncate long docstrings
                    if len(docstring) > 100:
                        docstring = docstring[:97] + "..."
                    lines.append(f'    """{docstring}"""')

                # Add method signatures
                if "methods" in class_data:
                    for method in class_data["methods"]:
                        lines.append(f"    def {method}: ...")

                lines.append("")  # Blank line after class

        # Standalone functions
        if "functions" in module_data:
            for func in module_data["functions"]:
                lines.append(f"def {func}: ...")

        return "\n".join(lines).strip()

    def _extract_test_fixtures(self, target_file: str) -> str:
        """Orchestrate fixture collection from conftest chain and siblings.

        Args:
            target_file: Path to the target file.

        Returns:
            Formatted fixtures string.
        """
        fixtures: list[str] = []

        # Priority 1: Scan conftest.py chain (walks up directories)
        conftest_fixtures = self._scan_conftest_chain(target_file)
        if conftest_fixtures:
            fixtures.extend(conftest_fixtures)

        # Priority 2: Fallback to sibling test file
        if not fixtures:
            sibling_fixtures = self._find_sibling_test(target_file)
            if sibling_fixtures:
                fixtures.extend(sibling_fixtures)

        if not fixtures:
            return ""

        return "\n".join(fixtures)

    def _scan_conftest_chain(self, target_file: str) -> list[str]:
        """Walk up directories to find ALL conftest.py files.

        Args:
            target_file: Path to the target file.

        Returns:
            List of fixture definitions from all conftest files.
        """
        fixtures: list[str] = []

        # Start from target file's directory
        target_dir = (self.working_dir / target_file).parent

        # Walk up to working_dir (but not beyond)
        current = target_dir
        while current >= self.working_dir:
            conftest_path = current / "conftest.py"
            if conftest_path.exists():
                conftest_fixtures = self._parse_fixtures(conftest_path)
                if conftest_fixtures:
                    rel_path = conftest_path.relative_to(self.working_dir)
                    fixtures.append(f"# {rel_path}")
                    fixtures.extend(conftest_fixtures)
                    fixtures.append("")  # Blank line separator

            # Move up one directory
            if current == self.working_dir:
                break
            current = current.parent

        return fixtures

    def _parse_fixtures(self, file_path: Path) -> list[str]:
        """Extract @pytest.fixture decorated functions via AST.

        Args:
            file_path: Path to Python file.

        Returns:
            List of fixture signature strings.
        """
        try:
            content = file_path.read_text(encoding="utf-8")
        except PermissionError:
            logger.warning("Permission denied reading %s", file_path)
            return []

        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            logger.warning("AST parse failed for %s: %s", file_path, e)
            return []

        fixtures: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                # Check for @pytest.fixture decorator
                for decorator in node.decorator_list:
                    is_fixture = False
                    if isinstance(decorator, ast.Name) and decorator.id == "fixture":
                        is_fixture = True
                    elif isinstance(decorator, ast.Attribute) and decorator.attr == "fixture":
                        is_fixture = True
                    elif isinstance(decorator, ast.Call):
                        func = decorator.func
                        if isinstance(func, ast.Name) and func.id == "fixture":
                            is_fixture = True
                        elif isinstance(func, ast.Attribute) and func.attr == "fixture":
                            is_fixture = True

                    if is_fixture:
                        # Format fixture signature
                        sig = self._format_fixture_signature(node)
                        fixtures.append(sig)
                        break

        return fixtures

    def _format_fixture_signature(self, node: ast.FunctionDef) -> str:
        """Format a pytest fixture function signature.

        Args:
            node: AST FunctionDef node.

        Returns:
            Formatted signature like "@fixture def db() -> Database: ..."
        """
        args = ast.unparse(node.args)
        returns = ""
        if node.returns:
            returns = f" -> {ast.unparse(node.returns)}"

        return f"@fixture def {node.name}({args}){returns}: ..."

    def _find_sibling_test(self, target_file: str) -> list[str]:
        """Find sibling test file and extract fixtures as fallback.

        Args:
            target_file: Path to the target file.

        Returns:
            List of fixture definitions from sibling test file.
        """
        path = Path(target_file)

        # If target is already a test file, skip
        if path.name.startswith("test_"):
            return []

        # Look for test_*.py in same directory
        target_dir = self.working_dir / path.parent
        if not target_dir.exists():
            return []

        for test_file in target_dir.glob("test_*.py"):
            fixtures = self._parse_fixtures(test_file)
            if fixtures:
                rel_path = test_file.relative_to(self.working_dir)
                return [f"# Fixtures from {rel_path}"] + fixtures

        return []

    def _get_file_role(self, target_file: str) -> str:
        """Extract module docstring via AST.

        Args:
            target_file: Path to the target file.

        Returns:
            Module docstring or empty string.
        """
        full_path = self.working_dir / target_file

        # Handle new file case gracefully (common in TDD)
        if not full_path.exists():
            return ""

        try:
            content = full_path.read_text(encoding="utf-8")
        except PermissionError:
            logger.warning("Permission denied reading %s", target_file)
            return ""

        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            logger.warning("AST parse failed for %s: %s", target_file, e)
            return ""

        docstring = ast.get_docstring(tree)
        if docstring:
            # Truncate long docstrings
            if len(docstring) > 200:
                docstring = docstring[:197] + "..."
            return docstring

        return ""

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count using character heuristic.

        Args:
            text: Text to estimate.

        Returns:
            Estimated token count.
        """
        return len(text) // CHARS_PER_TOKEN

    def _fit_to_budget(
        self,
        components: list[tuple[int, str, str]],
    ) -> str:
        """Fit components to token budget using priority-based truncation.

        Components are sorted by priority (lower = higher priority).
        Lower priority items are truncated first.

        Args:
            components: List of (priority, label, content) tuples.

        Returns:
            Formatted context string within budget.
        """
        # Sort by priority (lower number = higher priority)
        components.sort(key=lambda x: x[0])

        result_parts: list[str] = []
        remaining_tokens = self.token_budget

        for priority, label, content in components:
            content_tokens = self._estimate_tokens(content)

            if content_tokens <= remaining_tokens:
                # Full content fits
                result_parts.append(f"### {label}\n{content}")
                remaining_tokens -= content_tokens
            elif remaining_tokens > 50:  # Only add if we have meaningful space
                # Truncate content to fit
                available_chars = remaining_tokens * CHARS_PER_TOKEN
                truncated = content[:available_chars - 20] + "\n... (truncated)"
                result_parts.append(f"### {label}\n{truncated}")
                remaining_tokens = 0
            # else: skip this component entirely

            if remaining_tokens <= 0:
                break

        if not result_parts:
            return ""

        return "\n\n".join(result_parts)

    def resolve_symbol(self, anchor: str) -> tuple[str, int, int]:
        """Resolve symbol anchor to file path and line range.

        Converts symbol anchors (file#type:name) to actual line numbers
        at runtime by parsing the AST.

        Args:
            anchor: Symbol anchor like "file.py#def:function_name"

        Returns:
            Tuple of (file_path, start_line, end_line)

        Raises:
            ValueError: If anchor format is invalid or symbol not found
        """
        # Parse anchor format: file_path#type:name
        if "#" not in anchor:
            raise ValueError(f"Invalid anchor format (missing #): {anchor}")

        file_part, symbol_part = anchor.split("#", 1)

        if ":" not in symbol_part:
            raise ValueError(f"Invalid symbol format (missing :): {anchor}")

        symbol_type, symbol_name = symbol_part.split(":", 1)

        valid_types = ("def", "class", "method", "const")
        if symbol_type not in valid_types:
            raise ValueError(
                f"Invalid symbol type '{symbol_type}'. Must be one of: {valid_types}"
            )

        # Resolve file path
        full_path = self.working_dir / file_part
        if not full_path.exists():
            raise ValueError(f"File not found: {file_part}")

        # Only Python files supported for now
        if not file_part.endswith(".py"):
            raise ValueError(f"Only Python files supported, got: {file_part}")

        try:
            source = full_path.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except SyntaxError as e:
            raise ValueError(f"Failed to parse {file_part}: {e}")

        start, end = self._find_symbol_in_python(tree, symbol_type, symbol_name)

        if start == 0:
            raise ValueError(f"Symbol not found: {symbol_type}:{symbol_name} in {file_part}")

        return (file_part, start, end)

    def _find_symbol_in_python(
        self, tree: ast.AST, symbol_type: str, symbol_name: str
    ) -> tuple[int, int]:
        """Find symbol location in Python AST.

        Args:
            tree: Parsed AST.
            symbol_type: One of 'def', 'class', 'method', 'const'
            symbol_name: Name of the symbol (for method: ClassName.method_name)

        Returns:
            Tuple of (start_line, end_line), or (0, 0) if not found
        """
        for node in ast.iter_child_nodes(tree):
            # Top-level function
            if symbol_type == "def":
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name == symbol_name:
                        return self._get_node_line_range(node)

            # Class definition
            elif symbol_type == "class":
                if isinstance(node, ast.ClassDef):
                    if node.name == symbol_name:
                        return self._get_node_line_range(node)

            # Method within class
            elif symbol_type == "method":
                if "." in symbol_name:
                    class_name, method_name = symbol_name.split(".", 1)
                    if isinstance(node, ast.ClassDef) and node.name == class_name:
                        for item in ast.iter_child_nodes(node):
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                if item.name == method_name:
                                    return self._get_node_line_range(item)

            # Module-level constant
            elif symbol_type == "const":
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == symbol_name:
                            return self._get_node_line_range(node)
                elif isinstance(node, ast.AnnAssign):
                    if isinstance(node.target, ast.Name) and node.target.id == symbol_name:
                        return self._get_node_line_range(node)

        return (0, 0)

    def _get_node_line_range(self, node: ast.AST) -> tuple[int, int]:
        """Get line range for an AST node.

        Args:
            node: AST node with lineno and end_lineno attributes.

        Returns:
            Tuple of (start_line, end_line)
        """
        start = getattr(node, "lineno", 0)
        end = getattr(node, "end_lineno", start)
        return (start, end)

    def compile_project_state(self, output_path: Optional[Path] = None) -> dict:
        """Compile SSoT files into structured project state.

        On-demand compilation - no file watcher needed.

        Args:
            output_path: Where to write JSON. Default: .claude/project_state.json

        Returns:
            Dict containing compiled project state.
        """
        output_path = output_path or (self.working_dir / ".claude" / "project_state.json")

        state = {
            "project": self._compile_project_meta(),
            "northstar": self._compile_northstar_state(),
            "roadmap": self._compile_roadmap_state(),
            "backlog": self._compile_backlog_state(),
            "decisions": self._compile_adr_state(),
            "activity": self._compile_activity_state(),
            "last_compiled": datetime.now().isoformat(),
        }

        # Write to file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(state, indent=2))

        return state

    def _compile_project_meta(self) -> dict:
        """Extract project metadata."""
        return {
            "name": self.working_dir.name,
            "version": "0.1.0",
            "last_updated": datetime.now().isoformat(),
        }

    def _compile_northstar_state(self) -> dict:
        """Parse NORTHSTAR.md into structured state."""
        northstar_file = self.ssot_path / "NORTHSTAR.md"
        if not northstar_file.exists():
            return {
                "vision": "",
                "goals": [],
                "active_features": [],
                "completed_count": 0,
                "total_count": 0,
            }

        try:
            content = northstar_file.read_text(encoding="utf-8")
        except OSError:
            return {
                "vision": "",
                "goals": [],
                "active_features": [],
                "completed_count": 0,
                "total_count": 0,
            }

        # Extract features (- [ ] or - [x] patterns)
        feature_pattern = r"-\s*\[([ xX])\]\s*(.+?)(?:\s*→\s*\[([^\]]+)\])?"
        features = []
        completed = 0

        for match in re.finditer(feature_pattern, content):
            checkbox, name, link = match.groups()
            is_complete = checkbox.lower() == "x"
            if is_complete:
                completed += 1
            features.append({
                "name": name.strip()[:50],
                "status": "complete" if is_complete else "active",
                "linked_doc": link,
            })

        # Get goals
        goals_text = self._get_northstar_goals()
        goals = []
        if goals_text:
            goals = [g.strip().lstrip("- ") for g in goals_text.split("\n") if g.strip()][:5]

        return {
            "vision": goals_text[:200] if goals_text else "",
            "goals": goals,
            "active_features": [f for f in features if f["status"] == "active"][:10],
            "completed_count": completed,
            "total_count": len(features),
        }

    def _compile_roadmap_state(self) -> dict:
        """Parse ROADMAP.yaml into structured state."""
        roadmap_file = self.ssot_path / "ROADMAP.yaml"
        if not roadmap_file.exists():
            return {
                "current_phase": "",
                "phases": [],
                "total_phases": 0,
                "completed_phases": 0,
            }

        try:
            data = yaml.safe_load(roadmap_file.read_text(encoding="utf-8"))
            phases = data.get("phases", [])

            current = None
            completed = 0
            phase_list = []

            for p in phases:
                status = p.get("status", "pending")
                if status in ("active", "in_progress", "current"):
                    current = p.get("id", "")
                if status == "complete":
                    completed += 1
                phase_list.append({
                    "id": p.get("id", ""),
                    "name": p.get("name", ""),
                    "status": status,
                })

            return {
                "current_phase": current or "",
                "phases": phase_list[:20],
                "total_phases": len(phases),
                "completed_phases": completed,
            }
        except Exception:
            return {
                "current_phase": "",
                "phases": [],
                "total_phases": 0,
                "completed_phases": 0,
            }

    def _compile_backlog_state(self) -> list:
        """Parse UserStories/*.md files."""
        stories_dir = self.ssot_path / "UserStories"
        if not stories_dir.exists():
            return []

        items = []
        for f in stories_dir.glob("*.md"):
            try:
                content = f.read_text(encoding="utf-8")
                id_match = re.match(r"(US-\d+)", f.stem)
                title_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)

                items.append({
                    "id": id_match.group(1) if id_match else f.stem,
                    "title": title_match.group(1)[:50] if title_match else f.stem,
                    "file_path": str(f.relative_to(self.working_dir)),
                })
            except OSError:
                continue

        return items[:50]

    def _compile_adr_state(self) -> dict:
        """Parse ADRs/*.md files."""
        adrs_dir = self.ssot_path / "ADRs"
        if not adrs_dir.exists():
            return {}

        decisions = {}
        for f in adrs_dir.glob("ADR-*.md"):
            try:
                content = f.read_text(encoding="utf-8")
                id_match = re.match(r"(ADR-\d+)", f.stem)
                title_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)

                adr_id = id_match.group(1) if id_match else f.stem
                decisions[adr_id] = {
                    "id": adr_id,
                    "title": title_match.group(1)[:50] if title_match else adr_id,
                    "file_path": str(f.relative_to(self.working_dir)),
                }
            except OSError:
                continue

        return decisions

    def _compile_activity_state(self) -> dict:
        """Get current activity from daemon state."""
        heartbeat_file = self.working_dir / ".claude" / "daemon-heartbeat.json"
        if heartbeat_file.exists():
            try:
                data = json.loads(heartbeat_file.read_text(encoding="utf-8"))
                return {
                    "daemon_state": data.get("state", "unknown"),
                    "current_task": data.get("current_task"),
                    "last_heartbeat": data.get("last_heartbeat"),
                }
            except Exception:
                pass
        return {"daemon_state": "unknown", "current_task": None, "last_heartbeat": None}
