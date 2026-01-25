"""
Wiki Coverage Tracking

Manages the WIKI_COVERAGE.yaml matrix per ADR-016.
Tracks which modules are documented, which are missing, and which are stale.

Usage:
    from pathlib import Path
    from orchestrator.wiki_governance.coverage import CoverageGenerator

    # Initialize generator
    generator = CoverageGenerator(Path.cwd())

    # Scan codebase for Python modules
    modules = generator.scan_codebase("orchestrator")
    print(f"Found {len(modules)} modules")

    # Scan wiki for documentation
    wiki_pages = generator.scan_wiki("wiki")
    print(f"Found {len(wiki_pages)} wiki pages")

    # Generate coverage matrix
    matrix = generator.generate_coverage_matrix(wiki_dir="wiki")
    print(f"Coverage: {matrix.covered}/{matrix.total_modules}")

    # Save to file
    generator.save_matrix(".claude/PM/SSoT/WIKI_COVERAGE.yaml")

    # Compute hash for staleness detection
    hash_val = generator.compute_source_hash(["orchestrator/cli.py"])
    freshness = generator.check_freshness(hash_val, ["orchestrator/cli.py"])
    print(f"Freshness: {freshness}")  # "FRESH" or "OUTDATED"
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional
import hashlib
import yaml


class CoverageStatus(Enum):
    """Documentation coverage status for a module."""
    COVERED = "COVERED"           # Doc exists, hash matches
    MISSING = "MISSING"           # No documentation
    OUTDATED = "OUTDATED"         # Hash mismatch
    PENDING_ARCHIVE = "PENDING_ARCHIVE"  # Source deleted


@dataclass
class ModuleCoverage:
    """
    Coverage information for a single module.

    Attributes:
        module_path: Path to source module
        status: Coverage status
        doc_path: Path to wiki page (if exists)
        doc_archetype: Archetype of wiki page
        source_hash: Content hash of source file(s)
        priority: Priority level for missing docs
        suggested_archetype: Suggested archetype if missing
        stale_since: Date when became outdated
    """
    module_path: str
    status: CoverageStatus
    doc_path: Optional[str] = None
    doc_archetype: Optional[str] = None
    source_hash: Optional[str] = None
    priority: Optional[str] = None
    suggested_archetype: Optional[str] = None
    stale_since: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to dictionary for YAML serialization."""
        data = {"status": self.status.value}
        if self.doc_path:
            data["doc_path"] = self.doc_path
        if self.doc_archetype:
            data["doc_archetype"] = self.doc_archetype
        if self.source_hash:
            data["source_hash"] = self.source_hash
        if self.priority:
            data["priority"] = self.priority
        if self.suggested_archetype:
            data["suggested_archetype"] = self.suggested_archetype
        if self.stale_since:
            data["stale_since"] = self.stale_since
        return data


@dataclass
class DeletedModule:
    """Information about a deleted module."""
    module_path: str
    deleted_date: str
    former_doc: str
    action: str  # archive | delete | merged_into


@dataclass
class CoverageMatrix:
    """
    Complete coverage matrix per ADR-016.

    Structure:
    - meta: Statistics and metadata
    - critical_modules: Core modules with coverage info
    - deleted_modules: Tracking for deleted source files
    """
    last_scan: str
    total_modules: int
    covered: int
    missing: int
    critical_modules: Dict[str, ModuleCoverage] = field(default_factory=dict)
    deleted_modules: Dict[str, DeletedModule] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert to dictionary for YAML output."""
        return {
            "meta": {
                "last_scan": self.last_scan,
                "total_modules": self.total_modules,
                "covered": self.covered,
                "missing": self.missing,
            },
            "critical_modules": {
                path: cov.to_dict()
                for path, cov in self.critical_modules.items()
            },
            "deleted_modules": {
                path: {
                    "deleted_date": mod.deleted_date,
                    "former_doc": mod.former_doc,
                    "action": mod.action,
                }
                for path, mod in self.deleted_modules.items()
            },
        }


class CoverageGenerator:
    """
    Generates and maintains the WIKI_COVERAGE.yaml matrix.

    Responsibilities:
    - Scan codebase for modules
    - Check which have documentation
    - Compute source hashes
    - Detect staleness
    - Track deletions
    """

    def __init__(self, project_root: Path):
        """
        Initialize coverage generator.

        Args:
            project_root: Root directory of the project
        """
        self.project_root = Path(project_root)
        self.coverage_matrix: Optional[CoverageMatrix] = None

    def compute_source_hash(self, file_paths: List[str]) -> str:
        """
        Compute combined hash of source files.

        Per ADR-016, uses content-based verification instead of timestamps.

        Args:
            file_paths: List of source file paths

        Returns:
            First 7 chars of SHA256 hash
        """
        content = ""
        for file_path in sorted(file_paths):
            full_path = self.project_root / file_path
            if full_path.exists():
                with open(full_path, "r", encoding="utf-8") as f:
                    content += f.read()

        return hashlib.sha256(content.encode()).hexdigest()[:7]

    def scan_codebase(
        self,
        module_dir: str = "orchestrator",
        exclude_patterns: Optional[List[str]] = None,
    ) -> List[str]:
        """
        Scan for Python modules in the codebase.

        Args:
            module_dir: Directory to scan
            exclude_patterns: Patterns to exclude (e.g., __pycache__, tests)

        Returns:
            List of module paths relative to project root
        """
        exclude_patterns = exclude_patterns or [
            "__pycache__",
            "tests",
            ".pyc",
            "__init__.py",  # Usually not documented separately
            ".pytest_cache",
            ".git",
        ]
        modules = []

        module_path = self.project_root / module_dir
        if not module_path.exists():
            return modules

        for py_file in module_path.rglob("*.py"):
            # Skip excluded patterns
            if any(pattern in str(py_file) for pattern in exclude_patterns):
                continue

            rel_path = py_file.relative_to(self.project_root)
            modules.append(str(rel_path))

        return sorted(modules)

    def scan_modules(
        self,
        module_dir: str = "orchestrator",
        exclude_patterns: Optional[List[str]] = None,
    ) -> List[str]:
        """
        Alias for scan_codebase for backward compatibility.

        Args:
            module_dir: Directory to scan
            exclude_patterns: Patterns to exclude

        Returns:
            List of module paths relative to project root
        """
        return self.scan_codebase(module_dir, exclude_patterns)

    def scan_wiki(
        self,
        wiki_dir: str = "wiki",
    ) -> Dict[str, Dict[str, any]]:
        """
        Scan existing wiki pages and extract metadata.

        Args:
            wiki_dir: Wiki directory path

        Returns:
            Dictionary mapping wiki page paths to their metadata
            {
                "wiki/architecture/foo.md": {
                    "archetype": "architecture",
                    "related_files": ["orchestrator/foo.py"],
                    "source_hash": "abc123d",
                    "status": "stable"
                }
            }
        """
        wiki_pages = {}
        wiki_path = self.project_root / wiki_dir

        if not wiki_path.exists():
            return wiki_pages

        for md_file in wiki_path.rglob("*.md"):
            rel_path = str(md_file.relative_to(self.project_root))

            try:
                with open(md_file, "r", encoding="utf-8") as f:
                    content = f.read()

                # Extract YAML frontmatter
                metadata = self._extract_frontmatter(content)

                if metadata:
                    wiki_pages[rel_path] = metadata

            except Exception as e:
                # Skip files that can't be read
                continue

        return wiki_pages

    def _extract_frontmatter(self, content: str) -> Optional[Dict[str, any]]:
        """
        Extract YAML frontmatter from markdown content.

        Args:
            content: Markdown file content

        Returns:
            Dictionary of frontmatter fields, or None if no frontmatter
        """
        if not content.startswith("---"):
            return None

        # Find the closing ---
        parts = content.split("---", 2)
        if len(parts) < 3:
            return None

        frontmatter_text = parts[1].strip()

        try:
            metadata = yaml.safe_load(frontmatter_text)
            return metadata if isinstance(metadata, dict) else None
        except yaml.YAMLError:
            return None

    def generate_coverage_matrix(
        self,
        wiki_dir: str = "wiki",
        coverage_path: Optional[str] = None,
    ) -> CoverageMatrix:
        """
        Generate coverage matrix from current state.

        Compares codebase modules against wiki documentation to determine
        coverage status (COVERED, MISSING, OUTDATED, PENDING_ARCHIVE).

        Args:
            wiki_dir: Wiki directory path
            coverage_path: Existing coverage file to load (if any)

        Returns:
            CoverageMatrix with current coverage state
        """
        # Load existing coverage if available
        if coverage_path and Path(coverage_path).exists():
            existing = self._load_matrix(coverage_path)
        else:
            existing = None

        # Scan for modules and wiki pages
        modules = self.scan_codebase()
        wiki_pages = self.scan_wiki(wiki_dir)

        # Build reverse lookup: module -> wiki pages that document it
        module_to_wiki: Dict[str, List[tuple[str, dict]]] = {}
        for wiki_path, metadata in wiki_pages.items():
            related_files = metadata.get("related_files", [])
            if related_files:
                for module in related_files:
                    if module not in module_to_wiki:
                        module_to_wiki[module] = []
                    module_to_wiki[module].append((wiki_path, metadata))

        # Build coverage entries
        critical_modules = {}
        for module_path in modules:
            # Determine priority based on module location/name
            priority = self._determine_priority(module_path)

            # Check if this module is documented
            if module_path in module_to_wiki:
                # Module is documented - check freshness
                wiki_path, metadata = module_to_wiki[module_path][0]  # Use first match
                wiki_hash = metadata.get("source_hash")
                current_hash = self.compute_source_hash([module_path])

                if wiki_hash and wiki_hash == current_hash:
                    status = CoverageStatus.COVERED
                    stale_since = None
                else:
                    status = CoverageStatus.OUTDATED
                    # Preserve stale_since from existing coverage if available
                    if existing and module_path in existing.critical_modules:
                        old_cov = existing.critical_modules[module_path]
                        if old_cov.status == CoverageStatus.OUTDATED:
                            stale_since = old_cov.stale_since
                        else:
                            stale_since = datetime.now().strftime("%Y-%m-%d")
                    else:
                        stale_since = datetime.now().strftime("%Y-%m-%d")

                coverage = ModuleCoverage(
                    module_path=module_path,
                    status=status,
                    doc_path=wiki_path,
                    doc_archetype=metadata.get("archetype"),
                    source_hash=current_hash,
                    priority=priority,
                    stale_since=stale_since,
                )
            else:
                # Module is not documented
                coverage = ModuleCoverage(
                    module_path=module_path,
                    status=CoverageStatus.MISSING,
                    priority=priority,
                    suggested_archetype=self._suggest_archetype(module_path),
                )

            critical_modules[module_path] = coverage

        # Check for deleted modules (in existing coverage but not in current scan)
        deleted_modules = {}
        if existing:
            for module_path in existing.critical_modules.keys():
                if module_path not in modules:
                    # Module existed before but is now deleted
                    old_cov = existing.critical_modules[module_path]
                    deleted_modules[module_path] = DeletedModule(
                        module_path=module_path,
                        deleted_date=datetime.now().strftime("%Y-%m-%d"),
                        former_doc=old_cov.doc_path or "UNKNOWN",
                        action="PENDING_ARCHIVE",
                    )

            # Preserve existing deleted modules
            for module_path, del_mod in existing.deleted_modules.items():
                if module_path not in deleted_modules:
                    deleted_modules[module_path] = del_mod

        # Calculate stats
        covered = sum(1 for c in critical_modules.values() if c.status == CoverageStatus.COVERED)
        missing = sum(1 for c in critical_modules.values() if c.status == CoverageStatus.MISSING)
        outdated = sum(1 for c in critical_modules.values() if c.status == CoverageStatus.OUTDATED)

        self.coverage_matrix = CoverageMatrix(
            last_scan=datetime.now().strftime("%Y-%m-%d"),
            total_modules=len(modules),
            covered=covered,
            missing=missing + outdated,  # Both missing and outdated count as "not covered"
            critical_modules=critical_modules,
            deleted_modules=deleted_modules,
        )

        return self.coverage_matrix

    def generate_matrix(
        self,
        wiki_dir: str = "wiki",
        coverage_path: Optional[str] = None,
    ) -> CoverageMatrix:
        """
        Alias for generate_coverage_matrix for backward compatibility.

        Args:
            wiki_dir: Wiki directory path
            coverage_path: Existing coverage file to load (if any)

        Returns:
            CoverageMatrix with current coverage state
        """
        return self.generate_coverage_matrix(wiki_dir, coverage_path)

    def _determine_priority(self, module_path: str) -> str:
        """
        Determine documentation priority based on module location/name.

        Args:
            module_path: Path to module file

        Returns:
            Priority level: HIGH, MEDIUM, LOW
        """
        # High priority modules
        high_priority_patterns = [
            "cli.py",
            "execution.py",
            "/daemon/",
            "/hd/",
            "escalation.py",
            "config.py",
        ]

        # Low priority modules
        low_priority_patterns = [
            "/tests/",
            "__init__.py",
            "/_",  # Private modules
        ]

        module_lower = module_path.lower()

        for pattern in high_priority_patterns:
            if pattern in module_lower:
                return "HIGH"

        for pattern in low_priority_patterns:
            if pattern in module_lower:
                return "LOW"

        return "MEDIUM"

    def _suggest_archetype(self, module_path: str) -> str:
        """
        Suggest appropriate archetype for an undocumented module.

        Args:
            module_path: Path to module file

        Returns:
            Suggested archetype: architecture, reference, recipe, or concept
        """
        module_lower = module_path.lower()

        # CLI and config are typically reference docs
        if any(p in module_lower for p in ["cli.py", "config.py", "validator.py"]):
            return "reference"

        # Core orchestration logic is typically architecture
        if any(p in module_lower for p in ["execution.py", "daemon/", "/hd/"]):
            return "architecture"

        # Most other modules default to reference
        return "reference"

    def save_matrix(self, output_path: str) -> None:
        """
        Save coverage matrix to YAML file.

        Args:
            output_path: Path to write WIKI_COVERAGE.yaml
        """
        if not self.coverage_matrix:
            raise ValueError("No coverage matrix generated. Call generate_matrix() first.")

        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, "w", encoding="utf-8") as f:
            yaml.dump(
                self.coverage_matrix.to_dict(),
                f,
                default_flow_style=False,
                sort_keys=False,
            )

    def _load_matrix(self, coverage_path: str) -> CoverageMatrix:
        """Load existing coverage matrix from file."""
        with open(coverage_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        # Parse loaded data (stub - basic loading)
        meta = data.get("meta", {})
        critical = data.get("critical_modules", {})
        deleted = data.get("deleted_modules", {})

        critical_modules = {}
        for path, cov_data in critical.items():
            critical_modules[path] = ModuleCoverage(
                module_path=path,
                status=CoverageStatus(cov_data.get("status", "MISSING")),
                doc_path=cov_data.get("doc_path"),
                doc_archetype=cov_data.get("doc_archetype"),
                source_hash=cov_data.get("source_hash"),
            )

        deleted_modules = {}
        for path, del_data in deleted.items():
            deleted_modules[path] = DeletedModule(
                module_path=path,
                deleted_date=del_data.get("deleted_date", ""),
                former_doc=del_data.get("former_doc", ""),
                action=del_data.get("action", "PENDING_ARCHIVE"),
            )

        return CoverageMatrix(
            last_scan=meta.get("last_scan", ""),
            total_modules=meta.get("total_modules", 0),
            covered=meta.get("covered", 0),
            missing=meta.get("missing", 0),
            critical_modules=critical_modules,
            deleted_modules=deleted_modules,
        )

    def check_freshness(self, wiki_header_hash: str, related_files: List[str]) -> str:
        """
        Check if wiki page is up-to-date with source files.

        Args:
            wiki_header_hash: source_hash from wiki page header
            related_files: List of source files the wiki documents

        Returns:
            "FRESH" if hashes match, "OUTDATED" otherwise
        """
        current_hash = self.compute_source_hash(related_files)
        return "FRESH" if wiki_header_hash == current_hash else "OUTDATED"
