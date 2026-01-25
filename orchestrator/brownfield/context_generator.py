"""Brownfield Context Generator for H-Claude.

Generates risk-aware context for existing codebases by analyzing:
- Existing patterns (frameworks, naming conventions, file structure)
- Integration boundaries (modules, services, APIs)
- Don't-touch zones (critical paths, core infrastructure)
- Backward compatibility requirements

The output is a token-efficient markdown document (BROWNFIELD_CONTEXT.md)
that provides planning agents with codebase intelligence.

Reference: BMad Implementation Plan Feature 5
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional, Any


class BrownfieldError(Exception):
    """Base exception for brownfield context generation errors."""


class PatternType(str, Enum):
    """Types of patterns detected in a codebase."""
    FRAMEWORK = "framework"
    NAMING = "naming"
    STRUCTURE = "structure"
    TESTING = "testing"
    LOGGING = "logging"
    ERROR_HANDLING = "error_handling"


class BoundaryType(str, Enum):
    """Types of integration boundaries."""
    MODULE = "module"
    SERVICE = "service"
    API = "api"
    DATABASE = "database"
    EXTERNAL = "external"


class CriticalPathType(str, Enum):
    """Types of critical/don't-touch zones."""
    AUTH = "auth"
    PAYMENT = "payment"
    DATA_PERSISTENCE = "data_persistence"
    SECURITY = "security"
    CORE_INFRASTRUCTURE = "core_infrastructure"
    CONFIG = "config"


@dataclass
class Pattern:
    """Represents a detected pattern in the codebase.

    Attributes:
        type: Category of pattern (framework, naming, etc.)
        name: Pattern identifier (e.g., "FastAPI", "snake_case")
        evidence: Files/locations where pattern was detected
        confidence: Detection confidence (0.0-1.0)
        details: Additional pattern-specific information
    """
    type: PatternType
    name: str
    evidence: list[str] = field(default_factory=list)
    confidence: float = 1.0
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Boundary:
    """Represents an integration boundary in the codebase.

    Attributes:
        type: Category of boundary (module, service, API, etc.)
        name: Boundary identifier (e.g., "user_service", "payments_api")
        entry_points: Files/functions that serve as entry points
        dependencies: External dependencies this boundary relies on
        consumers: Other modules/services that consume this boundary
    """
    type: BoundaryType
    name: str
    entry_points: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    consumers: list[str] = field(default_factory=list)


@dataclass
class CriticalPath:
    """Represents a don't-touch zone in the codebase.

    Critical paths are areas that should not be modified without
    careful review due to their impact on core functionality.

    Attributes:
        type: Category of critical path (auth, payment, etc.)
        files: Files that comprise this critical path
        reason: Why this is considered critical
        dependencies: Other code that depends on this path
        test_coverage: Known test files covering this path
    """
    type: CriticalPathType
    files: list[str] = field(default_factory=list)
    reason: str = ""
    dependencies: list[str] = field(default_factory=list)
    test_coverage: list[str] = field(default_factory=list)


@dataclass
class BrownfieldContext:
    """Complete brownfield context for a codebase.

    Aggregates all detected patterns, boundaries, and critical paths
    into a single context object for planning agents.

    Attributes:
        project_root: Root directory of the analyzed project
        generated_at: When the context was generated
        patterns: Detected patterns in the codebase
        boundaries: Integration boundaries identified
        critical_paths: Don't-touch zones
        backward_compat: Backward compatibility requirements
        tech_stack: Detected technology stack summary
        file_count: Total files analyzed
        hotspots: High-churn files from git history
    """
    project_root: str
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    patterns: list[Pattern] = field(default_factory=list)
    boundaries: list[Boundary] = field(default_factory=list)
    critical_paths: list[CriticalPath] = field(default_factory=list)
    backward_compat: list[str] = field(default_factory=list)
    tech_stack: dict[str, str] = field(default_factory=dict)
    file_count: int = 0
    hotspots: list[dict[str, Any]] = field(default_factory=list)


class BrownfieldContextGenerator:
    """Generate risk-aware context for existing codebases.

    The generator analyzes a codebase using AST parsing and heuristics
    to detect patterns, boundaries, and critical paths. The output is
    a BrownfieldContext that can be exported to markdown.

    Example:
        >>> generator = BrownfieldContextGenerator(Path("/project"))
        >>> context = generator.analyze()
        >>> markdown = generator.export_markdown()
    """

    # Framework detection patterns
    FRAMEWORK_PATTERNS = {
        # Python frameworks
        "fastapi": {
            "imports": ["fastapi", "from fastapi"],
            "files": ["main.py", "app.py", "api.py"],
            "type": "backend"
        },
        "django": {
            "imports": ["django", "from django"],
            "files": ["manage.py", "settings.py", "wsgi.py"],
            "type": "backend"
        },
        "flask": {
            "imports": ["flask", "from flask"],
            "files": ["app.py", "wsgi.py"],
            "type": "backend"
        },
        # JavaScript/TypeScript frameworks
        "nextjs": {
            "files": ["next.config.js", "next.config.mjs", "next.config.ts"],
            "deps": ["next"],
            "type": "frontend"
        },
        "react": {
            "deps": ["react", "react-dom"],
            "type": "frontend"
        },
        "express": {
            "deps": ["express"],
            "type": "backend"
        },
        "nestjs": {
            "deps": ["@nestjs/core"],
            "type": "backend"
        },
    }

    # Critical path detection patterns
    CRITICAL_PATTERNS = {
        CriticalPathType.AUTH: [
            r"auth", r"login", r"logout", r"session", r"jwt", r"oauth",
            r"password", r"credential", r"token", r"authenticate"
        ],
        CriticalPathType.PAYMENT: [
            r"payment", r"stripe", r"paypal", r"checkout", r"billing",
            r"subscription", r"invoice", r"charge", r"refund"
        ],
        CriticalPathType.DATA_PERSISTENCE: [
            r"database", r"migration", r"model", r"repository", r"dao",
            r"orm", r"sqlalchemy", r"prisma", r"typeorm"
        ],
        CriticalPathType.SECURITY: [
            r"security", r"encrypt", r"decrypt", r"hash", r"secret",
            r"permission", r"rbac", r"acl", r"firewall"
        ],
        CriticalPathType.CORE_INFRASTRUCTURE: [
            r"config", r"bootstrap", r"startup", r"init", r"middleware",
            r"core", r"base", r"foundation"
        ],
    }

    def __init__(self, project_root: Path, max_files: int = 1000):
        """Initialize with project root.

        Args:
            project_root: Root directory of the project to analyze.
            max_files: Maximum files to scan (safety limit).
        """
        self.project_root = Path(project_root).resolve()
        self.max_files = max_files
        self._context: Optional[BrownfieldContext] = None
        self._file_cache: dict[str, str] = {}

    def analyze(self) -> BrownfieldContext:
        """Analyze codebase and generate context.

        Performs full analysis including:
        - Pattern detection (frameworks, conventions)
        - Boundary identification
        - Critical path detection
        - Git hotspot analysis

        Returns:
            BrownfieldContext with all detected information.
        """
        self._context = BrownfieldContext(
            project_root=str(self.project_root)
        )

        # Detect tech stack and patterns
        self._detect_tech_stack()

        # Count and cache files
        self._scan_files()

        # Detect patterns via AST and heuristics
        patterns = self.detect_patterns()
        self._context.patterns = patterns

        # Find integration boundaries
        boundaries = self.find_integration_boundaries()
        self._context.boundaries = boundaries

        # Identify critical paths
        critical = self.identify_dont_touch_zones()
        self._context.critical_paths = critical

        # Analyze git hotspots
        self._analyze_hotspots()

        # Detect backward compatibility requirements
        self._detect_backward_compat()

        return self._context

    def detect_patterns(self) -> list[Pattern]:
        """Detect existing patterns (frameworks, conventions).

        Uses AST parsing for Python files and regex heuristics for
        other file types to detect:
        - Framework usage
        - Naming conventions
        - File structure patterns
        - Testing patterns
        - Error handling patterns

        Returns:
            List of detected patterns.
        """
        patterns: list[Pattern] = []

        # Framework patterns (already detected in tech stack)
        if self._context and self._context.tech_stack:
            for key, value in self._context.tech_stack.items():
                if key in ("framework", "test_framework", "orm"):
                    patterns.append(Pattern(
                        type=PatternType.FRAMEWORK,
                        name=value,
                        evidence=[f"Detected from {key} configuration"],
                        confidence=0.95
                    ))

        # Naming convention detection
        naming_pattern = self._detect_naming_conventions()
        if naming_pattern:
            patterns.append(naming_pattern)

        # Structure pattern detection
        structure_patterns = self._detect_structure_patterns()
        patterns.extend(structure_patterns)

        # Testing pattern detection
        testing_pattern = self._detect_testing_patterns()
        if testing_pattern:
            patterns.append(testing_pattern)

        # Error handling pattern detection
        error_patterns = self._detect_error_handling_patterns()
        patterns.extend(error_patterns)

        # Logging pattern detection
        logging_pattern = self._detect_logging_patterns()
        if logging_pattern:
            patterns.append(logging_pattern)

        return patterns

    def find_integration_boundaries(self) -> list[Boundary]:
        """Identify module/service boundaries.

        Analyzes the codebase structure to identify:
        - Module boundaries (Python packages, JS modules)
        - Service boundaries (API endpoints, microservices)
        - Database boundaries (ORM models, migrations)
        - External integrations (third-party APIs)

        Returns:
            List of detected boundaries.
        """
        boundaries: list[Boundary] = []

        # Module boundaries from directory structure
        module_boundaries = self._detect_module_boundaries()
        boundaries.extend(module_boundaries)

        # API boundaries from route definitions
        api_boundaries = self._detect_api_boundaries()
        boundaries.extend(api_boundaries)

        # Database boundaries from models
        db_boundaries = self._detect_database_boundaries()
        boundaries.extend(db_boundaries)

        return boundaries

    def identify_dont_touch_zones(self) -> list[CriticalPath]:
        """Find critical paths that shouldn't be modified.

        Identifies areas of the codebase that require careful
        review before modification due to their impact on:
        - Authentication/Authorization
        - Payment processing
        - Data persistence
        - Security infrastructure
        - Core configuration

        Returns:
            List of critical paths.
        """
        critical_paths: list[CriticalPath] = []

        # Scan all source files for critical patterns
        for file_path in self._get_source_files():
            rel_path = str(file_path.relative_to(self.project_root))

            for crit_type, patterns in self.CRITICAL_PATTERNS.items():
                # Check filename
                filename_lower = file_path.name.lower()
                if any(re.search(p, filename_lower) for p in patterns):
                    self._add_to_critical_path(
                        critical_paths, crit_type, rel_path,
                        f"Filename matches {crit_type.value} pattern"
                    )
                    continue

                # Check file content for Python files
                if file_path.suffix == ".py":
                    try:
                        content = self._read_file(file_path)
                        if any(re.search(p, content, re.IGNORECASE) for p in patterns):
                            self._add_to_critical_path(
                                critical_paths, crit_type, rel_path,
                                f"Content matches {crit_type.value} patterns"
                            )
                    except Exception:
                        continue

        # Find test coverage for critical paths
        self._find_test_coverage(critical_paths)

        return critical_paths

    def export_markdown(self) -> str:
        """Export as BROWNFIELD_CONTEXT.md.

        Generates a token-efficient markdown document suitable
        for inclusion in planning agent context.

        Returns:
            Markdown string of the brownfield context.
        """
        if not self._context:
            self.analyze()

        ctx = self._context
        lines = [
            "# Brownfield Context",
            "",
            f"**Generated:** {ctx.generated_at}",
            f"**Project:** {ctx.project_root}",
            f"**Files Analyzed:** {ctx.file_count}",
            "",
        ]

        # Tech Stack
        if ctx.tech_stack:
            lines.extend([
                "## Tech Stack",
                "",
            ])
            for key, value in ctx.tech_stack.items():
                lines.append(f"- **{key.replace('_', ' ').title()}:** {value}")
            lines.append("")

        # Patterns
        if ctx.patterns:
            lines.extend([
                "## Detected Patterns",
                "",
            ])
            for pattern in ctx.patterns:
                conf = f" ({pattern.confidence:.0%})" if pattern.confidence < 1.0 else ""
                lines.append(f"### {pattern.type.value.title()}: {pattern.name}{conf}")
                if pattern.evidence:
                    for ev in pattern.evidence[:3]:  # Limit evidence for token efficiency
                        lines.append(f"- {ev}")
                if pattern.details:
                    for k, v in pattern.details.items():
                        lines.append(f"- {k}: {v}")
                lines.append("")

        # Integration Boundaries
        if ctx.boundaries:
            lines.extend([
                "## Integration Boundaries",
                "",
            ])
            for boundary in ctx.boundaries:
                lines.append(f"### {boundary.type.value.title()}: {boundary.name}")
                if boundary.entry_points:
                    lines.append(f"- Entry: {', '.join(boundary.entry_points[:3])}")
                if boundary.dependencies:
                    lines.append(f"- Deps: {', '.join(boundary.dependencies[:3])}")
                lines.append("")

        # Critical Paths (Don't Touch Zones)
        if ctx.critical_paths:
            lines.extend([
                "## Critical Paths (Handle with Care)",
                "",
                "These areas require careful review before modification.",
                "",
            ])
            for crit in ctx.critical_paths:
                lines.append(f"### {crit.type.value.replace('_', ' ').title()}")
                lines.append(f"**Reason:** {crit.reason}")
                if crit.files:
                    lines.append(f"**Files:** {', '.join(crit.files[:5])}")
                if crit.test_coverage:
                    lines.append(f"**Tests:** {', '.join(crit.test_coverage[:3])}")
                lines.append("")

        # Hotspots
        if ctx.hotspots:
            lines.extend([
                "## Git Hotspots (High Churn)",
                "",
                "Files with frequent changes - prioritize test coverage.",
                "",
            ])
            for hotspot in ctx.hotspots[:5]:
                lines.append(f"- `{hotspot['file']}` ({hotspot['commits']} commits)")
            lines.append("")

        # Backward Compatibility
        if ctx.backward_compat:
            lines.extend([
                "## Backward Compatibility Requirements",
                "",
            ])
            for req in ctx.backward_compat:
                lines.append(f"- {req}")
            lines.append("")

        return "\n".join(lines)

    # === Private Helper Methods ===

    def _scan_files(self) -> None:
        """Scan and count all source files."""
        count = 0
        for _ in self._get_source_files():
            count += 1
            if count >= self.max_files:
                break
        if self._context:
            self._context.file_count = count

    def _get_source_files(self) -> list[Path]:
        """Get all source files in the project."""
        extensions = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".rb"}
        files = []

        for ext in extensions:
            files.extend(self.project_root.rglob(f"*{ext}"))

        # Filter out common ignored directories
        ignored = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build"}
        return [
            f for f in files
            if not any(p in ignored for p in f.parts)
        ][:self.max_files]

    def _read_file(self, path: Path) -> str:
        """Read file with caching."""
        str_path = str(path)
        if str_path not in self._file_cache:
            try:
                self._file_cache[str_path] = path.read_text(encoding="utf-8")
            except Exception:
                self._file_cache[str_path] = ""
        return self._file_cache[str_path]

    def _detect_tech_stack(self) -> None:
        """Detect technology stack from config files."""
        if not self._context:
            return

        stack: dict[str, str] = {}

        # Python detection
        pyproject = self.project_root / "pyproject.toml"
        requirements = self.project_root / "requirements.txt"
        setup_py = self.project_root / "setup.py"

        if pyproject.exists() or requirements.exists() or setup_py.exists():
            stack["language"] = "Python"

            # Detect Python framework
            if pyproject.exists():
                content = self._read_file(pyproject)
                if "fastapi" in content.lower():
                    stack["framework"] = "FastAPI"
                elif "django" in content.lower():
                    stack["framework"] = "Django"
                elif "flask" in content.lower():
                    stack["framework"] = "Flask"

                # Detect ORM
                if "sqlalchemy" in content.lower():
                    stack["orm"] = "SQLAlchemy"
                elif "django" in content.lower():
                    stack["orm"] = "Django ORM"

                # Detect test framework
                if "pytest" in content.lower():
                    stack["test_framework"] = "pytest"

        # JavaScript/TypeScript detection
        package_json = self.project_root / "package.json"
        if package_json.exists():
            try:
                pkg = json.loads(self._read_file(package_json))
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}

                # Detect language
                if "typescript" in deps:
                    stack["language"] = "TypeScript"
                else:
                    stack["language"] = stack.get("language", "JavaScript")

                # Detect frameworks
                if "next" in deps:
                    stack["framework"] = "Next.js"
                elif "@nestjs/core" in deps:
                    stack["framework"] = "NestJS"
                elif "express" in deps:
                    stack["framework"] = "Express"
                elif "react" in deps:
                    stack["frontend"] = "React"

                # Detect test framework
                if "vitest" in deps:
                    stack["test_framework"] = "vitest"
                elif "jest" in deps:
                    stack["test_framework"] = "jest"
                elif "mocha" in deps:
                    stack["test_framework"] = "mocha"

                # Detect ORM
                if "prisma" in deps or "@prisma/client" in deps:
                    stack["orm"] = "Prisma"
                elif "typeorm" in deps:
                    stack["orm"] = "TypeORM"
                elif "sequelize" in deps:
                    stack["orm"] = "Sequelize"

            except json.JSONDecodeError:
                pass

        # Go detection
        go_mod = self.project_root / "go.mod"
        if go_mod.exists():
            stack["language"] = stack.get("language", "Go")
            stack["test_framework"] = "go test"

        # Rust detection
        cargo_toml = self.project_root / "Cargo.toml"
        if cargo_toml.exists():
            stack["language"] = stack.get("language", "Rust")
            stack["test_framework"] = "cargo test"

        self._context.tech_stack = stack

    def _detect_naming_conventions(self) -> Optional[Pattern]:
        """Detect naming convention patterns."""
        snake_count = 0
        camel_count = 0
        pascal_count = 0

        for file_path in self._get_source_files()[:100]:  # Sample for efficiency
            if file_path.suffix == ".py":
                try:
                    content = self._read_file(file_path)
                    tree = ast.parse(content)

                    for node in ast.walk(tree):
                        if isinstance(node, ast.FunctionDef):
                            name = node.name
                            if "_" in name:
                                snake_count += 1
                            elif name[0].islower() and any(c.isupper() for c in name):
                                camel_count += 1
                        elif isinstance(node, ast.ClassDef):
                            if node.name[0].isupper():
                                pascal_count += 1
                except Exception:
                    continue

        if snake_count > camel_count and snake_count > 5:
            return Pattern(
                type=PatternType.NAMING,
                name="snake_case",
                evidence=["Function names use snake_case"],
                confidence=min(1.0, snake_count / (snake_count + camel_count + 1)),
                details={"functions_analyzed": snake_count + camel_count}
            )
        elif camel_count > snake_count and camel_count > 5:
            return Pattern(
                type=PatternType.NAMING,
                name="camelCase",
                evidence=["Function names use camelCase"],
                confidence=min(1.0, camel_count / (snake_count + camel_count + 1))
            )

        return None

    def _detect_structure_patterns(self) -> list[Pattern]:
        """Detect file/directory structure patterns."""
        patterns: list[Pattern] = []

        # Check for common structure patterns
        if (self.project_root / "src").exists():
            patterns.append(Pattern(
                type=PatternType.STRUCTURE,
                name="src_layout",
                evidence=["Project uses src/ directory layout"]
            ))

        if (self.project_root / "tests").exists():
            patterns.append(Pattern(
                type=PatternType.STRUCTURE,
                name="separate_tests",
                evidence=["Tests in separate tests/ directory"]
            ))
        elif (self.project_root / "__tests__").exists():
            patterns.append(Pattern(
                type=PatternType.STRUCTURE,
                name="jest_tests_dir",
                evidence=["Tests in __tests__/ directory (Jest convention)"]
            ))

        # Check for API structure
        if (self.project_root / "api").exists() or (self.project_root / "routes").exists():
            patterns.append(Pattern(
                type=PatternType.STRUCTURE,
                name="api_routes_split",
                evidence=["API routes in dedicated directory"]
            ))

        return patterns

    def _detect_testing_patterns(self) -> Optional[Pattern]:
        """Detect testing pattern conventions."""
        test_files: list[str] = []

        # Find test files
        for f in self.project_root.rglob("test_*.py"):
            if "node_modules" not in str(f) and "__pycache__" not in str(f):
                test_files.append(str(f.relative_to(self.project_root)))

        for f in self.project_root.rglob("*.test.ts"):
            if "node_modules" not in str(f):
                test_files.append(str(f.relative_to(self.project_root)))

        for f in self.project_root.rglob("*.spec.ts"):
            if "node_modules" not in str(f):
                test_files.append(str(f.relative_to(self.project_root)))

        if test_files:
            # Determine pattern
            if any("test_" in f for f in test_files):
                pattern_name = "test_prefix"
            elif any(".test." in f for f in test_files):
                pattern_name = "dot_test_suffix"
            elif any(".spec." in f for f in test_files):
                pattern_name = "dot_spec_suffix"
            else:
                pattern_name = "mixed"

            return Pattern(
                type=PatternType.TESTING,
                name=pattern_name,
                evidence=test_files[:5],
                details={"test_file_count": len(test_files)}
            )

        return None

    def _detect_error_handling_patterns(self) -> list[Pattern]:
        """Detect error handling patterns via AST."""
        patterns: list[Pattern] = []
        custom_exception_count = 0
        http_exception_count = 0
        evidence: list[str] = []

        for file_path in self._get_source_files()[:50]:
            if file_path.suffix != ".py":
                continue

            try:
                content = self._read_file(file_path)
                tree = ast.parse(content)
                rel_path = str(file_path.relative_to(self.project_root))

                for node in ast.walk(tree):
                    # Check for custom exception classes
                    if isinstance(node, ast.ClassDef):
                        bases = [
                            getattr(b, 'id', getattr(b, 'attr', ''))
                            for b in node.bases
                        ]
                        if any("Exception" in str(b) or "Error" in str(b) for b in bases):
                            custom_exception_count += 1
                            evidence.append(f"{rel_path}#{node.name}")

                    # Check for HTTPException usage
                    if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                        func = node.exc.func
                        if hasattr(func, 'id') and func.id == "HTTPException":
                            http_exception_count += 1
                        elif hasattr(func, 'attr') and func.attr == "HTTPException":
                            http_exception_count += 1

            except Exception:
                continue

        if custom_exception_count > 2:
            patterns.append(Pattern(
                type=PatternType.ERROR_HANDLING,
                name="custom_exceptions",
                evidence=evidence[:5],
                confidence=0.9,
                details={"exception_count": custom_exception_count}
            ))

        if http_exception_count > 2:
            patterns.append(Pattern(
                type=PatternType.ERROR_HANDLING,
                name="http_exceptions",
                evidence=["Uses HTTPException for API errors"],
                details={"usage_count": http_exception_count}
            ))

        return patterns

    def _detect_logging_patterns(self) -> Optional[Pattern]:
        """Detect logging patterns."""
        structlog_count = 0
        logging_count = 0
        evidence: list[str] = []

        for file_path in self._get_source_files()[:50]:
            if file_path.suffix != ".py":
                continue

            try:
                content = self._read_file(file_path)
                rel_path = str(file_path.relative_to(self.project_root))

                if "structlog" in content:
                    structlog_count += 1
                    evidence.append(f"{rel_path}: structlog")
                if "import logging" in content or "from logging" in content:
                    logging_count += 1
                    evidence.append(f"{rel_path}: stdlib logging")

            except Exception:
                continue

        if structlog_count > 0:
            return Pattern(
                type=PatternType.LOGGING,
                name="structlog",
                evidence=evidence[:3],
                confidence=0.95
            )
        elif logging_count > 2:
            return Pattern(
                type=PatternType.LOGGING,
                name="stdlib_logging",
                evidence=evidence[:3],
                confidence=0.8
            )

        return None

    def _detect_module_boundaries(self) -> list[Boundary]:
        """Detect module boundaries from directory structure."""
        boundaries: list[Boundary] = []

        # Look for Python packages
        for init_file in self.project_root.rglob("__init__.py"):
            if "node_modules" in str(init_file) or ".venv" in str(init_file):
                continue

            pkg_dir = init_file.parent
            rel_path = pkg_dir.relative_to(self.project_root)

            # Skip root and common non-boundary dirs
            if len(rel_path.parts) == 0:
                continue
            if rel_path.parts[0] in {"tests", "test", "docs", ".git"}:
                continue

            # Find entry points (exported symbols from __init__)
            entry_points: list[str] = []
            try:
                content = self._read_file(init_file)
                tree = ast.parse(content)

                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.module:
                        for alias in node.names:
                            entry_points.append(alias.name if not alias.asname else alias.asname)
            except Exception:
                pass

            boundaries.append(Boundary(
                type=BoundaryType.MODULE,
                name=str(rel_path).replace("/", "."),
                entry_points=entry_points[:5]
            ))

        return boundaries[:10]  # Limit for token efficiency

    def _detect_api_boundaries(self) -> list[Boundary]:
        """Detect API boundaries from route definitions."""
        boundaries: list[Boundary] = []

        # Look for FastAPI routers or Express routes
        for file_path in self._get_source_files():
            rel_path = str(file_path.relative_to(self.project_root))

            if file_path.suffix == ".py":
                try:
                    content = self._read_file(file_path)

                    # FastAPI router detection
                    if "APIRouter" in content or "@app.get" in content or "@app.post" in content:
                        tree = ast.parse(content)
                        routes: list[str] = []

                        for node in ast.walk(tree):
                            if isinstance(node, ast.Call):
                                if hasattr(node.func, 'attr'):
                                    attr = node.func.attr
                                    if attr in ("get", "post", "put", "delete", "patch"):
                                        # Try to extract route path
                                        if node.args and isinstance(node.args[0], ast.Constant):
                                            routes.append(f"{attr.upper()} {node.args[0].value}")

                        if routes:
                            boundaries.append(Boundary(
                                type=BoundaryType.API,
                                name=rel_path.replace("/", "_").replace(".py", ""),
                                entry_points=routes[:5]
                            ))
                except Exception:
                    continue

        return boundaries[:10]

    def _detect_database_boundaries(self) -> list[Boundary]:
        """Detect database boundaries from model definitions."""
        boundaries: list[Boundary] = []
        models: list[str] = []

        for file_path in self._get_source_files():
            if file_path.suffix != ".py":
                continue

            try:
                content = self._read_file(file_path)
                tree = ast.parse(content)

                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        # Check for SQLAlchemy models
                        for base in node.bases:
                            base_name = getattr(base, 'id', getattr(base, 'attr', ''))
                            if base_name in ("Base", "Model", "DeclarativeBase"):
                                models.append(node.name)
                            if "Base" in str(base_name) or "Model" in str(base_name):
                                models.append(node.name)
            except Exception:
                continue

        if models:
            boundaries.append(Boundary(
                type=BoundaryType.DATABASE,
                name="orm_models",
                entry_points=models[:10],
                dependencies=["Database connection", "Migrations"]
            ))

        return boundaries

    def _add_to_critical_path(
        self,
        paths: list[CriticalPath],
        crit_type: CriticalPathType,
        file_path: str,
        reason: str
    ) -> None:
        """Add file to existing or new critical path."""
        for path in paths:
            if path.type == crit_type:
                if file_path not in path.files:
                    path.files.append(file_path)
                return

        paths.append(CriticalPath(
            type=crit_type,
            files=[file_path],
            reason=reason
        ))

    def _find_test_coverage(self, critical_paths: list[CriticalPath]) -> None:
        """Find test files that cover critical paths."""
        test_files = list(self.project_root.rglob("test_*.py"))
        test_files.extend(self.project_root.rglob("*_test.py"))
        test_files.extend(self.project_root.rglob("*.test.ts"))

        for crit in critical_paths:
            for crit_file in crit.files:
                # Find tests that might cover this file
                base_name = Path(crit_file).stem
                for test_file in test_files:
                    if base_name in test_file.name:
                        rel_test = str(test_file.relative_to(self.project_root))
                        if rel_test not in crit.test_coverage:
                            crit.test_coverage.append(rel_test)

    def _analyze_hotspots(self) -> None:
        """Analyze git history for high-churn files."""
        if not self._context:
            return

        try:
            result = subprocess.run(
                ["git", "log", "--format=format:", "--name-only", "--since=3 months ago"],
                cwd=self.project_root,
                capture_output=True,
                text=True,
                timeout=30
            )

            if result.returncode != 0:
                return

            # Count file occurrences
            file_counts: dict[str, int] = {}
            for line in result.stdout.strip().split("\n"):
                line = line.strip()
                if line and not line.startswith("."):
                    file_counts[line] = file_counts.get(line, 0) + 1

            # Sort by count and take top 10
            sorted_files = sorted(file_counts.items(), key=lambda x: -x[1])
            self._context.hotspots = [
                {"file": f, "commits": c}
                for f, c in sorted_files[:10]
                if c > 2  # Only include files with >2 commits
            ]

        except (subprocess.TimeoutExpired, FileNotFoundError, Exception):
            # Git not available or timeout - skip hotspot analysis
            pass

    def _detect_backward_compat(self) -> None:
        """Detect backward compatibility requirements."""
        if not self._context:
            return

        requirements: list[str] = []

        # Check for API versioning
        for file_path in self._get_source_files()[:50]:
            try:
                content = self._read_file(file_path)
                rel_path = str(file_path.relative_to(self.project_root))

                if re.search(r"/v[12]/", content) or "/api/v" in content:
                    requirements.append(f"API versioning in use ({rel_path})")
                    break

                if "deprecated" in content.lower():
                    requirements.append("Deprecated code paths may need migration")
                    break

            except Exception:
                continue

        # Check for database migrations
        migrations_dir = self.project_root / "migrations"
        alembic_dir = self.project_root / "alembic"
        prisma_dir = self.project_root / "prisma" / "migrations"

        if migrations_dir.exists() or alembic_dir.exists():
            requirements.append("Database migrations require sequential application")
        if prisma_dir.exists():
            requirements.append("Prisma migrations require schema compatibility")

        # Check for public interfaces
        if (self.project_root / "api").exists():
            requirements.append("Public API changes require deprecation cycle")

        self._context.backward_compat = requirements
