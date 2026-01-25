"""Build and manage WIKI_COVERAGE.yaml for documentation tracking.

Scans the codebase to identify which source modules have documentation
and tracks coverage status per ADR-016.
"""

import hashlib
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from orchestrator.wiki.models import (
    CoverageEntry,
    CoverageStatus,
    WikiArchetype,
    WikiCoverage,
)
from orchestrator.wiki.header_parser import parse_wiki_page


# Default paths
DEFAULT_COVERAGE_PATH = ".claude/PM/SSoT/WIKI_COVERAGE.yaml"
DEFAULT_WIKI_ROOT = "wiki"
DEFAULT_ORCHESTRATOR_ROOT = "orchestrator"

# Critical modules that require documentation
CRITICAL_PATTERNS = [
    "orchestrator/*.py",  # Top-level orchestrator
    "orchestrator/planning/*.py",
    "orchestrator/daemon/*.py",
    "orchestrator/core/*.py",
    "orchestrator/hd/*.py",
    "orchestrator/runners/*.py",
]

# Excluded patterns (tests, __init__, etc.)
EXCLUDE_PATTERNS = [
    "**/tests/**",
    "**/__init__.py",
    "**/__pycache__/**",
]


def compute_source_hash(file_paths: list[str], base_path: Optional[Path] = None) -> str:
    """Compute combined SHA256 hash of source files.

    Args:
        file_paths: List of relative file paths.
        base_path: Base directory for resolving paths.

    Returns:
        First 7 characters of SHA256 hex digest.
    """
    if base_path is None:
        base_path = Path.cwd()

    content = ""
    for fp in sorted(file_paths):
        full_path = base_path / fp
        if full_path.exists():
            content += full_path.read_text(encoding="utf-8", errors="ignore")

    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:7]


def find_critical_modules(base_path: Optional[Path] = None) -> list[str]:
    """Find all critical source modules that should have documentation.

    Args:
        base_path: Base directory to search from.

    Returns:
        List of relative module paths.
    """
    if base_path is None:
        base_path = Path.cwd()

    modules = []
    orchestrator_path = base_path / DEFAULT_ORCHESTRATOR_ROOT

    if not orchestrator_path.exists():
        return modules

    # Find all Python files
    for py_file in orchestrator_path.rglob("*.py"):
        rel_path = py_file.relative_to(base_path)
        str_path = str(rel_path)

        # Skip excluded patterns
        if "__pycache__" in str_path:
            continue
        if "/tests/" in str_path or str_path.endswith("__init__.py"):
            continue

        modules.append(str_path)

    return sorted(modules)


def find_doc_for_module(
    module_path: str, wiki_pages: dict[str, "WikiPage"]
) -> Optional[str]:
    """Find documentation page for a source module.

    Checks:
    1. Wiki page headers with module in related_files
    2. Wiki content mentioning the module

    Args:
        module_path: Path to source module.
        wiki_pages: Dict of wiki path -> WikiPage.

    Returns:
        Wiki page path if found, None otherwise.
    """
    module_name = Path(module_path).stem

    # First pass: check related_files in headers
    for wiki_path, page in wiki_pages.items():
        if page.header and module_path in page.header.related_files:
            return wiki_path

    # Second pass: check content for module references
    for wiki_path, page in wiki_pages.items():
        if module_path in page.content or module_name in page.content:
            return wiki_path

    return None


def scan_wiki_pages(wiki_root: Optional[Path] = None) -> dict[str, "WikiPage"]:
    """Scan all wiki pages and parse their headers.

    Args:
        wiki_root: Root directory of wiki (defaults to wiki/).

    Returns:
        Dict mapping wiki path to WikiPage.
    """
    if wiki_root is None:
        wiki_root = Path.cwd() / DEFAULT_WIKI_ROOT

    if not wiki_root.exists():
        return {}

    pages = {}
    for md_file in wiki_root.rglob("*.md"):
        try:
            page = parse_wiki_page(str(md_file))
            pages[page.path] = page
        except Exception:
            # Skip unparseable files
            continue

    return pages


def scan_coverage(
    base_path: Optional[Path] = None,
    wiki_root: Optional[Path] = None,
) -> WikiCoverage:
    """Scan codebase and wiki to build coverage matrix.

    Args:
        base_path: Base directory of project.
        wiki_root: Root directory of wiki.

    Returns:
        WikiCoverage with all entries populated.
    """
    if base_path is None:
        base_path = Path.cwd()
    if wiki_root is None:
        wiki_root = base_path / DEFAULT_WIKI_ROOT

    # Find all critical modules
    modules = find_critical_modules(base_path)

    # Scan wiki pages
    wiki_pages = scan_wiki_pages(wiki_root)

    # Build coverage entries
    coverage = WikiCoverage(last_scan=date.today())
    covered_count = 0
    missing_count = 0

    for module in modules:
        doc_path = find_doc_for_module(module, wiki_pages)

        if doc_path:
            page = wiki_pages[doc_path]
            archetype = page.archetype

            # Compute current hash
            source_hash = compute_source_hash([module], base_path)

            # Check if outdated
            if page.header and page.header.source_hash:
                if page.header.source_hash != source_hash:
                    status = CoverageStatus.OUTDATED
                else:
                    status = CoverageStatus.COVERED
            else:
                status = CoverageStatus.COVERED

            entry = CoverageEntry(
                module_path=module,
                status=status,
                doc_path=doc_path,
                doc_archetype=archetype,
                source_hash=source_hash,
            )
            covered_count += 1
        else:
            # Suggest archetype based on module
            suggested = _suggest_archetype(module)
            priority = _determine_priority(module)

            entry = CoverageEntry(
                module_path=module,
                status=CoverageStatus.MISSING,
                priority=priority,
                suggested_archetype=suggested,
            )
            missing_count += 1

        coverage.critical_modules[module] = entry

    coverage.total_modules = len(modules)
    coverage.covered = covered_count
    coverage.missing = missing_count

    return coverage


def _suggest_archetype(module_path: str) -> WikiArchetype:
    """Suggest archetype for a module based on its path."""
    path_lower = module_path.lower()

    if "cli" in path_lower or "config" in path_lower:
        return WikiArchetype.REFERENCE
    if "runner" in path_lower or "executor" in path_lower:
        return WikiArchetype.ARCHITECTURE
    if "daemon" in path_lower or "watcher" in path_lower:
        return WikiArchetype.ARCHITECTURE

    return WikiArchetype.REFERENCE


def _determine_priority(module_path: str) -> str:
    """Determine documentation priority for a module."""
    path_lower = module_path.lower()

    # High priority: core execution, daemon, planning
    if any(p in path_lower for p in ["execution", "daemon", "tdd", "planning"]):
        return "HIGH"

    # Medium priority: runners, cli, config
    if any(p in path_lower for p in ["runner", "cli", "config", "core"]):
        return "MEDIUM"

    return "LOW"


def load_coverage(path: Optional[str] = None) -> Optional[WikiCoverage]:
    """Load WIKI_COVERAGE.yaml from disk.

    Args:
        path: Path to coverage file.

    Returns:
        WikiCoverage or None if file doesn't exist.
    """
    if path is None:
        path = DEFAULT_COVERAGE_PATH

    coverage_path = Path(path)
    if not coverage_path.exists():
        return None

    try:
        data = yaml.safe_load(coverage_path.read_text(encoding="utf-8"))
        if not data:
            return None

        meta = data.get("meta", {})
        coverage = WikiCoverage(
            last_scan=date.fromisoformat(meta.get("last_scan", date.today().isoformat())),
            total_modules=meta.get("total_modules", 0),
            covered=meta.get("covered", 0),
            missing=meta.get("missing", 0),
        )

        # Parse critical modules
        for module, entry_data in data.get("critical_modules", {}).items():
            status = CoverageStatus(entry_data.get("status", "MISSING"))
            archetype = None
            if entry_data.get("doc_archetype"):
                archetype = WikiArchetype(entry_data["doc_archetype"])
            suggested = None
            if entry_data.get("suggested_archetype"):
                suggested = WikiArchetype(entry_data["suggested_archetype"])

            coverage.critical_modules[module] = CoverageEntry(
                module_path=module,
                status=status,
                doc_path=entry_data.get("doc_path"),
                doc_archetype=archetype,
                source_hash=entry_data.get("source_hash"),
                priority=entry_data.get("priority"),
                suggested_archetype=suggested,
            )

        return coverage
    except Exception:
        return None


def save_coverage(coverage: WikiCoverage, path: Optional[str] = None) -> None:
    """Save WIKI_COVERAGE.yaml to disk.

    Args:
        coverage: WikiCoverage to save.
        path: Output path.
    """
    if path is None:
        path = DEFAULT_COVERAGE_PATH

    coverage_path = Path(path)
    coverage_path.parent.mkdir(parents=True, exist_ok=True)

    data = coverage.to_dict()

    # Add header comment
    yaml_content = "# Documentation Coverage Matrix\n"
    yaml_content += "# Generated by: orchestrator.wiki.coverage_scanner\n"
    yaml_content += "# Rule: Cannot merge PR adding core module without updating this\n\n"
    yaml_content += yaml.dump(data, default_flow_style=False, sort_keys=False)

    coverage_path.write_text(yaml_content, encoding="utf-8")
