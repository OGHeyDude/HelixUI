"""Anti-hallucination gate for H-Claude planning.

Verifies technical claims in tasks trace to source documents:
- File paths exist in SKELETON.yaml or are marked as "create"
- Libraries mentioned exist in package.json or requirements.txt
- Flags invented details with [UNVERIFIED] tag
- Blocks if threshold of unverified claims exceeded (default: 2)

BMad-inspired validation to prevent AI-generated hallucinations from
entering the execution pipeline.
"""

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

import yaml


class ClaimType(str, Enum):
    """Types of verifiable claims."""
    FILE_PATH = "file_path"
    DEPENDENCY = "dependency"
    MODULE = "module"
    FUNCTION = "function"
    CLASS = "class"


@dataclass
class Claim:
    """A single verifiable claim in a task.

    Attributes:
        type: Type of claim (file_path, dependency, module, etc.)
        value: The claimed value (path, library name, etc.)
        verified: Whether claim traces to source
        source: Source of verification (SKELETON, requirements.txt, etc.)
        context: Where in task this claim was found
    """
    type: ClaimType
    value: str
    verified: bool = False
    source: Optional[str] = None
    context: Optional[str] = None


@dataclass
class HallucinationReport:
    """Result of hallucination check.

    Attributes:
        verified_claims: Claims that trace to source documents
        unverified_claims: Claims that could not be verified
        blocked: Whether task should be blocked
        threshold: Max unverified claims before blocking
        summary: Human-readable summary
    """
    verified_claims: list[Claim] = field(default_factory=list)
    unverified_claims: list[Claim] = field(default_factory=list)
    blocked: bool = False
    threshold: int = 2
    summary: str = ""

    @property
    def total_claims(self) -> int:
        return len(self.verified_claims) + len(self.unverified_claims)

    @property
    def verification_rate(self) -> float:
        if self.total_claims == 0:
            return 1.0
        return len(self.verified_claims) / self.total_claims


class HallucinationCheckError(Exception):
    """Raised when hallucination check fails."""
    pass


class HallucinationChecker:
    """Verify technical claims trace to source documents.

    Uses SKELETON.yaml for file/module/class/function verification.
    Uses requirements.txt and package.json for dependency verification.

    Attributes:
        skeleton: Parsed SKELETON.yaml content
        python_deps: Set of Python dependencies
        node_deps: Set of Node.js dependencies
        threshold: Max unverified claims before blocking
    """

    # Patterns to extract claims from task descriptions
    FILE_PATTERNS = [
        r'`([^`]+\.[a-z]{2,4})`',  # backtick paths: `foo.py`
        r'"([^"]+\.[a-z]{2,4})"',  # quoted paths: "foo.py"
        r"'([^']+\.[a-z]{2,4})'",  # single-quoted: 'foo.py'
        r'(?:in|to|from|file)\s+(\S+\.[a-z]{2,4})',  # "in foo.py"
        r'target_file["\']?\s*[:=]\s*["\']?([^"\'}\s,]+)',  # target_file: foo.py
    ]

    DEPENDENCY_PATTERNS = [
        r'import\s+(\w+)',  # import statements
        r'from\s+(\w+)',    # from imports
        r'(?:use|using|requires?)\s+["`\']?(\w+)["`\']?',  # use/require
        r'pip install\s+(\S+)',  # pip install
        r'npm install\s+(\S+)',  # npm install
    ]

    MODULE_PATTERNS = [
        r'orchestrator\.(\w+(?:\.\w+)*)',  # orchestrator.foo.bar
        r'from orchestrator\.(\w+(?:\.\w+)*)',  # from orchestrator.x
    ]

    # Extensions that indicate implementation files
    IMPL_EXTENSIONS = {'.py', '.ts', '.tsx', '.js', '.jsx', '.go', '.rs'}

    # Python standard library modules (not in requirements.txt)
    STDLIB_MODULES = {
        'os', 'sys', 'json', 're', 'typing', 'pathlib', 'dataclasses',
        'enum', 'datetime', 'time', 'hashlib', 'logging', 'argparse',
        'tempfile', 'shutil', 'subprocess', 'collections', 'itertools',
        'functools', 'contextlib', 'unittest', 'copy', 'io', 'abc',
        'asyncio', 'concurrent', 'threading', 'multiprocessing',
    }

    def __init__(
        self,
        skeleton_path: Optional[Path] = None,
        package_paths: Optional[list[Path]] = None,
        threshold: int = 2,
    ):
        """Initialize checker with source documents.

        Args:
            skeleton_path: Path to SKELETON.yaml
            package_paths: List of paths to requirements.txt/package.json files
            threshold: Max unverified claims before blocking (default: 2)
        """
        self.threshold = threshold
        self.skeleton: dict = {}
        self.skeleton_files: set[str] = set()
        self.skeleton_modules: set[str] = set()
        self.skeleton_classes: set[str] = set()
        self.skeleton_functions: set[str] = set()
        self.python_deps: set[str] = set()
        self.node_deps: set[str] = set()

        if skeleton_path:
            self._load_skeleton(skeleton_path)

        if package_paths:
            for path in package_paths:
                self._load_package_manifest(path)

    def _load_skeleton(self, path: Path) -> None:
        """Load and parse SKELETON.yaml.

        Extracts:
        - File paths from module paths
        - Module names
        - Class names
        - Function names
        """
        if not path.exists():
            return

        try:
            content = path.read_text()
            self.skeleton = yaml.safe_load(content) or {}
        except yaml.YAMLError:
            return

        modules = self.skeleton.get('modules', {})
        for module_name, module_info in modules.items():
            # Track module names
            self.skeleton_modules.add(module_name)

            # Extract file path from module info
            if isinstance(module_info, dict):
                file_path = module_info.get('path', '')
                if file_path:
                    self.skeleton_files.add(file_path)
                    # Also add the path without leading slashes for matching
                    self.skeleton_files.add(file_path.lstrip('./'))

                # Extract classes
                classes = module_info.get('classes', {})
                if isinstance(classes, dict):
                    for class_name in classes.keys():
                        self.skeleton_classes.add(class_name)
                        # Also track fully qualified names
                        self.skeleton_classes.add(f"{module_name}.{class_name}")

                # Extract functions
                functions = module_info.get('functions', [])
                if isinstance(functions, list):
                    for func in functions:
                        # Function might be string or have signature
                        if isinstance(func, str):
                            # Extract just the name from signature
                            func_name = func.split('(')[0].strip()
                            self.skeleton_functions.add(func_name)
                            self.skeleton_functions.add(f"{module_name}.{func_name}")

    def _load_package_manifest(self, path: Path) -> None:
        """Load requirements.txt or package.json.

        Args:
            path: Path to manifest file
        """
        if not path.exists():
            return

        content = path.read_text()

        if path.name == 'requirements.txt' or path.suffix == '.txt':
            self._parse_requirements_txt(content)
        elif path.name == 'package.json' or path.suffix == '.json':
            self._parse_package_json(content)

    def _parse_requirements_txt(self, content: str) -> None:
        """Parse requirements.txt format.

        Handles:
        - package>=version
        - package==version
        - package
        - Comments (#)
        - Options (-e, -r)
        """
        for line in content.split('\n'):
            line = line.strip()

            # Skip comments, empty lines, options
            if not line or line.startswith('#') or line.startswith('-'):
                continue

            # Extract package name (before any version specifier)
            match = re.match(r'^([a-zA-Z0-9_-]+)', line)
            if match:
                pkg_name = match.group(1).lower()
                # Normalize: pyyaml -> yaml (common alias)
                self.python_deps.add(pkg_name)
                # Also add without hyphens (httpx, not http-x)
                self.python_deps.add(pkg_name.replace('-', '_'))

    def _parse_package_json(self, content: str) -> None:
        """Parse package.json format."""
        try:
            data = json.loads(content)

            # Get dependencies
            deps = data.get('dependencies', {})
            for pkg in deps.keys():
                # Remove scope if present (@org/pkg -> pkg)
                name = pkg.split('/')[-1] if '/' in pkg else pkg
                self.node_deps.add(name.lower())

            # Get devDependencies
            dev_deps = data.get('devDependencies', {})
            for pkg in dev_deps.keys():
                name = pkg.split('/')[-1] if '/' in pkg else pkg
                self.node_deps.add(name.lower())

        except json.JSONDecodeError:
            pass

    def check(self, task: dict) -> HallucinationReport:
        """Check task for potential hallucinations.

        Args:
            task: Task dict with id, description, target_file, etc.

        Returns:
            HallucinationReport with verified and unverified claims
        """
        verified = []
        unverified = []

        # Get all text to search
        description = task.get('description', '')
        target_file = task.get('target_file', '')
        goal = task.get('goal', '')
        files = task.get('files', [])

        all_text = f"{description} {goal}"

        # Check target_file
        if target_file:
            claim = self._verify_file_path(target_file, 'target_file')
            if claim.verified:
                verified.append(claim)
            else:
                # Check if it's marked for creation
                if self._is_create_file(description, target_file):
                    claim.verified = True
                    claim.source = "marked_for_creation"
                    verified.append(claim)
                else:
                    unverified.append(claim)

        # Check files list
        for file_path in files:
            claim = self._verify_file_path(file_path, 'files[]')
            if claim.verified:
                verified.append(claim)
            else:
                if self._is_create_file(description, file_path):
                    claim.verified = True
                    claim.source = "marked_for_creation"
                    verified.append(claim)
                else:
                    unverified.append(claim)

        # Extract and check file paths from text
        for claim in self._extract_file_claims(all_text):
            if claim.verified:
                verified.append(claim)
            else:
                if self._is_create_file(description, claim.value):
                    claim.verified = True
                    claim.source = "marked_for_creation"
                    verified.append(claim)
                else:
                    unverified.append(claim)

        # Check dependencies mentioned
        for claim in self._extract_dependency_claims(all_text):
            if claim.verified:
                verified.append(claim)
            else:
                unverified.append(claim)

        # Check module references
        for claim in self._extract_module_claims(all_text):
            if claim.verified:
                verified.append(claim)
            else:
                unverified.append(claim)

        # Deduplicate claims
        verified = self._deduplicate_claims(verified)
        unverified = self._deduplicate_claims(unverified)

        # Determine if blocked
        blocked = len(unverified) > self.threshold

        # Build summary
        summary = self._build_summary(verified, unverified, blocked)

        return HallucinationReport(
            verified_claims=verified,
            unverified_claims=unverified,
            blocked=blocked,
            threshold=self.threshold,
            summary=summary,
        )

    def verify_file_paths(self, paths: list[str]) -> list[Claim]:
        """Verify file paths exist in SKELETON or marked as 'create'.

        Args:
            paths: List of file paths to verify

        Returns:
            List of claims with verification status
        """
        claims = []
        for path in paths:
            claims.append(self._verify_file_path(path, 'explicit'))
        return claims

    def verify_dependencies(self, deps: list[str]) -> list[Claim]:
        """Verify libraries exist in package.json/requirements.txt.

        Args:
            deps: List of dependency names to verify

        Returns:
            List of claims with verification status
        """
        claims = []
        for dep in deps:
            claim = Claim(
                type=ClaimType.DEPENDENCY,
                value=dep,
                context='explicit',
            )
            dep_lower = dep.lower().replace('-', '_')

            if dep_lower in self.STDLIB_MODULES:
                claim.verified = True
                claim.source = 'stdlib'
            elif dep_lower in self.python_deps or dep in self.python_deps:
                claim.verified = True
                claim.source = 'requirements.txt'
            elif dep_lower in self.node_deps or dep in self.node_deps:
                claim.verified = True
                claim.source = 'package.json'

            claims.append(claim)
        return claims

    def _verify_file_path(self, path: str, context: str) -> Claim:
        """Verify a single file path.

        Args:
            path: File path to verify
            context: Where the path was found

        Returns:
            Claim with verification status
        """
        claim = Claim(
            type=ClaimType.FILE_PATH,
            value=path,
            context=context,
        )

        # Normalize path for comparison
        normalized = path.lstrip('./')

        # Check against skeleton files
        if normalized in self.skeleton_files or path in self.skeleton_files:
            claim.verified = True
            claim.source = 'SKELETON.yaml'
            return claim

        # Check if path matches a module pattern
        # e.g., orchestrator/planning/foo.py matches orchestrator.planning.foo
        path_as_module = normalized.replace('/', '.').replace('.py', '')
        if path_as_module in self.skeleton_modules:
            claim.verified = True
            claim.source = 'SKELETON.yaml (module)'
            return claim

        # Check common test file patterns
        if '/tests/' in path or path.startswith('tests/'):
            # Test files are often not in skeleton but follow convention
            impl_path = path.replace('/tests/', '/').replace('test_', '')
            impl_normalized = impl_path.lstrip('./')
            if impl_normalized in self.skeleton_files:
                claim.verified = True
                claim.source = 'SKELETON.yaml (test convention)'
                return claim

        return claim

    def _is_create_file(self, description: str, path: str) -> bool:
        """Check if file is marked for creation in description.

        Args:
            description: Task description text
            path: File path to check

        Returns:
            True if path is marked for creation
        """
        description_lower = description.lower()
        path_lower = path.lower()

        # Look for creation patterns near the file path
        create_patterns = [
            f'create.*{re.escape(path_lower)}',
            f'add.*{re.escape(path_lower)}',
            f'new.*{re.escape(path_lower)}',
            f'{re.escape(path_lower)}.*create',
            f'{re.escape(path_lower)}.*new',
        ]

        for pattern in create_patterns:
            if re.search(pattern, description_lower, re.IGNORECASE):
                return True

        # Check for general creation context
        if 'create' in description_lower and path_lower in description_lower:
            return True

        return False

    def _extract_file_claims(self, text: str) -> list[Claim]:
        """Extract file path claims from text.

        Args:
            text: Text to search for file paths

        Returns:
            List of file path claims
        """
        claims = []
        seen = set()

        for pattern in self.FILE_PATTERNS:
            for match in re.finditer(pattern, text):
                path = match.group(1)
                if path in seen:
                    continue
                seen.add(path)

                # Only check paths with known extensions
                ext = Path(path).suffix
                if ext and ext in self.IMPL_EXTENSIONS:
                    claims.append(self._verify_file_path(path, 'description'))

        return claims

    def _extract_dependency_claims(self, text: str) -> list[Claim]:
        """Extract dependency claims from text.

        Args:
            text: Text to search for dependencies

        Returns:
            List of dependency claims
        """
        claims = []
        seen = set()

        for pattern in self.DEPENDENCY_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                dep = match.group(1)
                if dep in seen:
                    continue
                seen.add(dep)

                claim = Claim(
                    type=ClaimType.DEPENDENCY,
                    value=dep,
                    context='description',
                )

                dep_lower = dep.lower().replace('-', '_')

                # Check against known sources
                if dep_lower in self.STDLIB_MODULES:
                    claim.verified = True
                    claim.source = 'stdlib'
                elif dep_lower in self.python_deps or dep in self.python_deps:
                    claim.verified = True
                    claim.source = 'requirements.txt'
                elif dep_lower in self.node_deps or dep in self.node_deps:
                    claim.verified = True
                    claim.source = 'package.json'
                # Check if it's a project module
                elif dep in self.skeleton_modules or f"orchestrator.{dep}" in self.skeleton_modules:
                    claim.verified = True
                    claim.source = 'SKELETON.yaml (module)'

                claims.append(claim)

        return claims

    def _extract_module_claims(self, text: str) -> list[Claim]:
        """Extract module reference claims from text.

        Args:
            text: Text to search for module references

        Returns:
            List of module claims
        """
        claims = []
        seen = set()

        for pattern in self.MODULE_PATTERNS:
            for match in re.finditer(pattern, text):
                module = match.group(1)
                full_module = f"orchestrator.{module}"

                if full_module in seen:
                    continue
                seen.add(full_module)

                claim = Claim(
                    type=ClaimType.MODULE,
                    value=full_module,
                    context='description',
                )

                if full_module in self.skeleton_modules:
                    claim.verified = True
                    claim.source = 'SKELETON.yaml'
                elif module in self.skeleton_modules:
                    claim.verified = True
                    claim.source = 'SKELETON.yaml'

                claims.append(claim)

        return claims

    def _deduplicate_claims(self, claims: list[Claim]) -> list[Claim]:
        """Remove duplicate claims, keeping verified versions.

        Args:
            claims: List of claims to deduplicate

        Returns:
            Deduplicated list
        """
        seen: dict[str, Claim] = {}

        for claim in claims:
            key = f"{claim.type}:{claim.value}"
            if key in seen:
                # Keep verified version if exists
                if claim.verified and not seen[key].verified:
                    seen[key] = claim
            else:
                seen[key] = claim

        return list(seen.values())

    def _build_summary(
        self,
        verified: list[Claim],
        unverified: list[Claim],
        blocked: bool,
    ) -> str:
        """Build human-readable summary.

        Args:
            verified: List of verified claims
            unverified: List of unverified claims
            blocked: Whether task is blocked

        Returns:
            Formatted summary string
        """
        lines = []

        status = "BLOCKED" if blocked else "PASS"
        lines.append(f"Status: {status}")
        lines.append(f"Verified: {len(verified)} | Unverified: {len(unverified)}")
        lines.append(f"Threshold: {self.threshold}")

        if unverified:
            lines.append("")
            lines.append("Unverified claims:")
            for claim in unverified:
                lines.append(f"  [UNVERIFIED] {claim.type.value}: {claim.value}")

        return "\n".join(lines)


def check_task_hallucinations(
    task: dict,
    skeleton_path: Optional[Path] = None,
    requirements_path: Optional[Path] = None,
    package_json_path: Optional[Path] = None,
    threshold: int = 2,
) -> HallucinationReport:
    """Convenience function to check a single task.

    Args:
        task: Task dict to check
        skeleton_path: Path to SKELETON.yaml
        requirements_path: Path to requirements.txt
        package_json_path: Path to package.json
        threshold: Max unverified claims before blocking

    Returns:
        HallucinationReport with results
    """
    package_paths = []
    if requirements_path:
        package_paths.append(requirements_path)
    if package_json_path:
        package_paths.append(package_json_path)

    checker = HallucinationChecker(
        skeleton_path=skeleton_path,
        package_paths=package_paths if package_paths else None,
        threshold=threshold,
    )

    return checker.check(task)


def check_all_tasks_hallucinations(
    tasks: list[dict],
    skeleton_path: Optional[Path] = None,
    requirements_path: Optional[Path] = None,
    package_json_path: Optional[Path] = None,
    threshold: int = 2,
) -> tuple[bool, list[HallucinationReport]]:
    """Check all tasks for hallucinations.

    Args:
        tasks: List of task dicts
        skeleton_path: Path to SKELETON.yaml
        requirements_path: Path to requirements.txt
        package_json_path: Path to package.json
        threshold: Max unverified claims before blocking

    Returns:
        Tuple of (all_passed, list of reports)
    """
    package_paths = []
    if requirements_path:
        package_paths.append(requirements_path)
    if package_json_path:
        package_paths.append(package_json_path)

    checker = HallucinationChecker(
        skeleton_path=skeleton_path,
        package_paths=package_paths if package_paths else None,
        threshold=threshold,
    )

    reports = []
    all_passed = True

    for task in tasks:
        report = checker.check(task)
        reports.append(report)
        if report.blocked:
            all_passed = False

    return all_passed, reports


def format_hallucination_report(report: HallucinationReport, task_id: str = "") -> str:
    """Format hallucination report as markdown.

    Args:
        report: HallucinationReport to format
        task_id: Optional task ID for header

    Returns:
        Markdown formatted string
    """
    lines = ["# Hallucination Check Report"]

    if task_id:
        lines.append(f"\n**Task:** {task_id}")

    status = "BLOCKED" if report.blocked else "PASS"
    lines.append(f"\n**Status:** {status}")
    lines.append(f"**Verified Claims:** {len(report.verified_claims)}")
    lines.append(f"**Unverified Claims:** {len(report.unverified_claims)}")
    lines.append(f"**Threshold:** {report.threshold}")
    lines.append(f"**Verification Rate:** {report.verification_rate:.0%}")

    if report.verified_claims:
        lines.append("\n## Verified Claims")
        for claim in report.verified_claims:
            lines.append(f"- **{claim.type.value}:** `{claim.value}` (source: {claim.source})")

    if report.unverified_claims:
        lines.append("\n## Unverified Claims [NEEDS REVIEW]")
        for claim in report.unverified_claims:
            lines.append(f"- **[UNVERIFIED] {claim.type.value}:** `{claim.value}`")
            if claim.context:
                lines.append(f"  - Found in: {claim.context}")

    if report.blocked:
        lines.append("\n## Action Required")
        lines.append("Task is blocked due to too many unverified claims.")
        lines.append("Either:")
        lines.append("1. Verify claims exist in SKELETON.yaml or package manifests")
        lines.append("2. Mark files for creation explicitly in task description")
        lines.append("3. Increase threshold (not recommended)")

    return "\n".join(lines)
