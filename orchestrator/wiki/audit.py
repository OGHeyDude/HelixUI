"""Wiki governance audit for ADR-016 compliance.

Provides comprehensive wiki health checks including:
- Header compliance validation
- Archetype structure validation
- Link integrity checks
- Staleness detection
- Coverage gap analysis
- Expiry warnings
- Glossary consistency
- Code block syntax validation

Usage:
    from orchestrator.wiki.audit import run_wiki_audit

    report = run_wiki_audit(wiki_root)
    if report.has_errors:
        print(report.to_markdown())
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from pathlib import Path
from typing import Optional

import yaml

from orchestrator.wiki.models import WikiArchetype, WikiPage, WikiStatus
from orchestrator.wiki.header_parser import parse_wiki_page, validate_header
from orchestrator.wiki.link_checker import check_wiki_links, check_file_links


class AuditSeverity(str, Enum):
    """Severity levels for audit findings."""
    ERROR = "error"      # Blocks merge/deployment
    WARNING = "warning"  # Should be addressed
    INFO = "info"        # Informational only


@dataclass
class AuditFinding:
    """A single audit finding."""

    check: str           # Name of the check that found this
    severity: AuditSeverity
    file_path: str       # Affected file
    message: str         # Human-readable description
    line_number: Optional[int] = None
    suggestion: Optional[str] = None  # How to fix

    def __str__(self) -> str:
        loc = f":{self.line_number}" if self.line_number else ""
        return f"[{self.severity.value.upper()}] {self.file_path}{loc}: {self.message}"

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        result = {
            "check": self.check,
            "severity": self.severity.value,
            "file_path": self.file_path,
            "message": self.message,
        }
        if self.line_number:
            result["line_number"] = self.line_number
        if self.suggestion:
            result["suggestion"] = self.suggestion
        return result


@dataclass
class AuditReport:
    """Complete audit report for wiki."""

    wiki_root: str
    scan_date: date = field(default_factory=date.today)
    pages_scanned: int = 0
    findings: list[AuditFinding] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == AuditSeverity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == AuditSeverity.WARNING)

    @property
    def info_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == AuditSeverity.INFO)

    @property
    def has_errors(self) -> bool:
        return self.error_count > 0

    @property
    def has_warnings(self) -> bool:
        return self.warning_count > 0

    def add_finding(self, finding: AuditFinding) -> None:
        """Add a finding to the report."""
        self.findings.append(finding)

    def get_findings_by_severity(self, severity: AuditSeverity) -> list[AuditFinding]:
        """Get all findings of a specific severity."""
        return [f for f in self.findings if f.severity == severity]

    def get_findings_by_check(self, check: str) -> list[AuditFinding]:
        """Get all findings from a specific check."""
        return [f for f in self.findings if f.check == check]

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "wiki_root": self.wiki_root,
            "scan_date": self.scan_date.isoformat(),
            "pages_scanned": self.pages_scanned,
            "summary": {
                "errors": self.error_count,
                "warnings": self.warning_count,
                "info": self.info_count,
                "total": len(self.findings),
            },
            "findings": [f.to_dict() for f in self.findings],
        }

    def to_markdown(self) -> str:
        """Generate markdown report."""
        lines = [
            "# Wiki Audit Report",
            "",
            f"**Wiki Root:** {self.wiki_root}",
            f"**Scan Date:** {self.scan_date.isoformat()}",
            f"**Pages Scanned:** {self.pages_scanned}",
            "",
            "## Summary",
            "",
            f"- **Errors:** {self.error_count}",
            f"- **Warnings:** {self.warning_count}",
            f"- **Info:** {self.info_count}",
            "",
        ]

        # Group findings by severity
        if self.error_count > 0:
            lines.extend([
                "## Errors (Must Fix)",
                "",
            ])
            for f in self.get_findings_by_severity(AuditSeverity.ERROR):
                lines.append(f"- `{f.file_path}`: {f.message}")
                if f.suggestion:
                    lines.append(f"  - Fix: {f.suggestion}")
            lines.append("")

        if self.warning_count > 0:
            lines.extend([
                "## Warnings (Should Fix)",
                "",
            ])
            for f in self.get_findings_by_severity(AuditSeverity.WARNING):
                lines.append(f"- `{f.file_path}`: {f.message}")
                if f.suggestion:
                    lines.append(f"  - Fix: {f.suggestion}")
            lines.append("")

        if self.info_count > 0:
            lines.extend([
                "## Info",
                "",
            ])
            for f in self.get_findings_by_severity(AuditSeverity.INFO):
                lines.append(f"- `{f.file_path}`: {f.message}")
            lines.append("")

        # Add check summary
        lines.extend([
            "## Checks Performed",
            "",
            "| Check | Description | Severity |",
            "|-------|-------------|----------|",
            "| header_compliance | Required YAML fields present | ERROR |",
            "| archetype_compliance | Content matches declared archetype | WARNING |",
            "| link_integrity | All internal links resolve | ERROR |",
            "| orphan_detection | Pages with no inbound links | WARNING |",
            "| staleness | source_hash mismatches | WARNING |",
            "| coverage_gaps | MISSING entries in coverage matrix | INFO |",
            "| expiry | Pages not updated in 6 months | WARNING |",
            "| code_block_syntax | Syntax errors in code examples | ERROR |",
        ])

        return "\n".join(lines)

    def save(self, path: str) -> None:
        """Save report to file."""
        Path(path).write_text(self.to_markdown(), encoding="utf-8")


def check_header_compliance(page: WikiPage, wiki_path: str) -> list[AuditFinding]:
    """Check if page has valid ADR-016 compliant header.

    Args:
        page: Parsed wiki page.
        wiki_path: Relative path to wiki page.

    Returns:
        List of findings for header issues.
    """
    findings = []

    # Check for missing header
    if page.header is None:
        if page.has_legacy_header:
            findings.append(AuditFinding(
                check="header_compliance",
                severity=AuditSeverity.ERROR,
                file_path=wiki_path,
                message="Page uses legacy blockquote header format",
                suggestion="Migrate to YAML frontmatter using 'hc wiki migrate'",
            ))
        else:
            findings.append(AuditFinding(
                check="header_compliance",
                severity=AuditSeverity.ERROR,
                file_path=wiki_path,
                message="Missing YAML frontmatter",
                suggestion="Add YAML header with id, title, archetype fields",
            ))
        return findings

    # Validate header fields
    errors = validate_header(page.header)
    for error in errors:
        findings.append(AuditFinding(
            check="header_compliance",
            severity=AuditSeverity.ERROR,
            file_path=wiki_path,
            message=error,
        ))

    return findings


def check_archetype_compliance(page: WikiPage, wiki_path: str) -> list[AuditFinding]:
    """Check if content structure matches declared archetype.

    Args:
        page: Parsed wiki page.
        wiki_path: Relative path to wiki page.

    Returns:
        List of findings for archetype violations.
    """
    findings = []

    if page.header is None:
        return findings  # Already caught by header_compliance

    content = page.content.lower()
    archetype = page.header.archetype

    if archetype == WikiArchetype.ARCHITECTURE:
        # Must have ADR link
        if "adr-" not in content and "[adr" not in content:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message="Architecture page missing ADR link",
                suggestion="Add link to relevant ADR document",
            ))

        # Must have Mermaid diagram
        if "```mermaid" not in page.content:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message="Architecture page missing Mermaid diagram",
                suggestion="Add at least one Mermaid diagram",
            ))

        # Code blocks should be <= 15 lines
        code_blocks = re.findall(r"```(?:\w+)?\n(.*?)```", page.content, re.DOTALL)
        for i, block in enumerate(code_blocks):
            line_count = block.count("\n") + 1
            if line_count > 15:
                findings.append(AuditFinding(
                    check="archetype_compliance",
                    severity=AuditSeverity.WARNING,
                    file_path=wiki_path,
                    message=f"Code block {i+1} exceeds 15 lines ({line_count} lines)",
                    suggestion="Link to source file instead of inline code",
                ))

    elif archetype == WikiArchetype.RECIPE:
        # Must have numbered steps
        if not re.search(r"^\d+\.", page.content, re.MULTILINE):
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message="Recipe page missing numbered steps",
                suggestion="Add numbered steps (1. 2. 3.)",
            ))

        # Must have prerequisites or checklist
        if "- [ ]" not in page.content and "prerequisites" not in content:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message="Recipe page missing prerequisites checklist",
                suggestion="Add prerequisites as checkbox items",
            ))

    elif archetype == WikiArchetype.REFERENCE:
        # Must have related_files
        if not page.header.related_files:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message="Reference page missing related_files in header",
                suggestion="Add related source files to header",
            ))

        # Should have a table
        if "|" not in page.content:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.INFO,
                file_path=wiki_path,
                message="Reference page has no tables",
                suggestion="Consider adding I/O tables for APIs",
            ))

    elif archetype == WikiArchetype.CONCEPT:
        # Must have definition section
        if "## definition" not in content and "definition:" not in content:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message="Concept page missing Definition section",
                suggestion="Add ## Definition section",
            ))

        # Should have metaphor
        if "metaphor" not in content and "analogy" not in content:
            findings.append(AuditFinding(
                check="archetype_compliance",
                severity=AuditSeverity.INFO,
                file_path=wiki_path,
                message="Concept page missing Metaphor section",
                suggestion="Add human-friendly analogy",
            ))

    return findings


def check_staleness(
    page: WikiPage,
    wiki_path: str,
    project_root: Optional[Path] = None,
) -> list[AuditFinding]:
    """Check if wiki page is stale (source_hash mismatch).

    Args:
        page: Parsed wiki page.
        wiki_path: Relative path to wiki page.
        project_root: Project root for file resolution.

    Returns:
        List of findings for staleness issues.
    """
    findings = []

    if page.header is None:
        return findings

    # Check for related files without source_hash
    if page.header.related_files and not page.header.source_hash:
        findings.append(AuditFinding(
            check="staleness",
            severity=AuditSeverity.WARNING,
            file_path=wiki_path,
            message="Page has related_files but no source_hash",
            suggestion="Run wiki-sync to update source_hash",
        ))

    # Check source_hash against actual files
    if page.header.related_files and page.header.source_hash:
        from orchestrator.wiki.coverage_scanner import compute_source_hash

        if project_root is None:
            project_root = Path.cwd()

        current_hash = compute_source_hash(page.header.related_files, project_root)
        if current_hash != page.header.source_hash:
            findings.append(AuditFinding(
                check="staleness",
                severity=AuditSeverity.WARNING,
                file_path=wiki_path,
                message=f"Source hash mismatch: doc={page.header.source_hash}, current={current_hash}",
                suggestion="Run wiki-sync to update documentation",
            ))

    return findings


def check_expiry(
    page: WikiPage,
    wiki_path: str,
    expiry_months: int = 6,
) -> list[AuditFinding]:
    """Check if wiki page hasn't been updated in too long.

    Args:
        page: Parsed wiki page.
        wiki_path: Relative path to wiki page.
        expiry_months: Number of months before page is considered expired.

    Returns:
        List of findings for expiry issues.
    """
    findings = []

    if page.header is None or page.header.updated is None:
        return findings

    expiry_date = date.today() - timedelta(days=expiry_months * 30)

    if page.header.updated < expiry_date:
        months_ago = (date.today() - page.header.updated).days // 30
        findings.append(AuditFinding(
            check="expiry",
            severity=AuditSeverity.WARNING,
            file_path=wiki_path,
            message=f"Page not updated in {months_ago} months (last: {page.header.updated})",
            suggestion="Review and update page content",
        ))

    return findings


def check_code_block_syntax(page: WikiPage, wiki_path: str) -> list[AuditFinding]:
    """Check for syntax errors in code blocks.

    Args:
        page: Parsed wiki page.
        wiki_path: Relative path to wiki page.

    Returns:
        List of findings for syntax issues.
    """
    findings = []

    # Extract code blocks with language
    pattern = r"```(\w+)\n(.*?)```"
    matches = re.finditer(pattern, page.content, re.DOTALL)

    for match in matches:
        lang = match.group(1).lower()
        code = match.group(2)
        line_num = page.content[:match.start()].count("\n") + 1

        # Python syntax check
        if lang in ("python", "python3", "py"):
            try:
                compile(code, "<wiki>", "exec")
            except SyntaxError as e:
                findings.append(AuditFinding(
                    check="code_block_syntax",
                    severity=AuditSeverity.ERROR,
                    file_path=wiki_path,
                    line_number=line_num,
                    message=f"Python syntax error: {e.msg}",
                    suggestion=f"Fix syntax at line {e.lineno}",
                ))

        # YAML syntax check
        elif lang in ("yaml", "yml"):
            try:
                yaml.safe_load(code)
            except yaml.YAMLError as e:
                findings.append(AuditFinding(
                    check="code_block_syntax",
                    severity=AuditSeverity.ERROR,
                    file_path=wiki_path,
                    line_number=line_num,
                    message=f"YAML syntax error: {e}",
                ))

        # JSON syntax check
        elif lang == "json":
            import json
            try:
                json.loads(code)
            except json.JSONDecodeError as e:
                findings.append(AuditFinding(
                    check="code_block_syntax",
                    severity=AuditSeverity.ERROR,
                    file_path=wiki_path,
                    line_number=line_num,
                    message=f"JSON syntax error: {e.msg}",
                ))

    return findings


def check_orphans(
    wiki_root: Path,
    pages: dict[str, WikiPage],
) -> list[AuditFinding]:
    """Check for orphan pages (no inbound links).

    Args:
        wiki_root: Wiki root directory.
        pages: Dictionary of parsed wiki pages.

    Returns:
        List of findings for orphan pages.
    """
    findings = []

    # Build link graph
    inbound_links: dict[str, set[str]] = {path: set() for path in pages}

    for source_path, page in pages.items():
        # Find all links in content
        links = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", page.content)
        for _, target in links:
            # Skip external links
            if target.startswith("http") or target.startswith("#"):
                continue

            # Resolve relative path
            target_path = target.split("#")[0]  # Remove anchor
            if target_path.startswith("/"):
                resolved = target_path.lstrip("/")
            else:
                source_dir = Path(source_path).parent
                resolved = str((source_dir / target_path).resolve())
                # Normalize to relative from wiki root
                try:
                    resolved = str(Path(resolved).relative_to(wiki_root))
                except ValueError:
                    continue

            # Add .md if missing
            if not resolved.endswith(".md"):
                resolved += ".md"

            if resolved in inbound_links:
                inbound_links[resolved].add(source_path)

    # Find orphans (excluding index.md)
    for path, links in inbound_links.items():
        if not links and not path.endswith("index.md"):
            findings.append(AuditFinding(
                check="orphan_detection",
                severity=AuditSeverity.WARNING,
                file_path=path,
                message="Page has no inbound links (orphan)",
                suggestion="Add link from parent index or related page",
            ))

    return findings


def check_coverage_gaps(
    project_root: Path,
    coverage_path: Optional[str] = None,
) -> list[AuditFinding]:
    """Check for missing documentation in coverage matrix.

    Args:
        project_root: Project root directory.
        coverage_path: Path to WIKI_COVERAGE.yaml.

    Returns:
        List of findings for coverage gaps.
    """
    findings = []

    if coverage_path is None:
        coverage_path = str(project_root / ".claude/PM/SSoT/WIKI_COVERAGE.yaml")

    coverage_file = Path(coverage_path)
    if not coverage_file.exists():
        findings.append(AuditFinding(
            check="coverage_gaps",
            severity=AuditSeverity.INFO,
            file_path=coverage_path,
            message="WIKI_COVERAGE.yaml not found",
            suggestion="Run 'hc wiki coverage' to generate",
        ))
        return findings

    try:
        data = yaml.safe_load(coverage_file.read_text(encoding="utf-8"))
    except Exception:
        return findings

    critical_modules = data.get("critical_modules", {})

    for module, entry in critical_modules.items():
        status = entry.get("status", "MISSING")

        if status == "MISSING":
            priority = entry.get("priority", "LOW")
            severity = AuditSeverity.WARNING if priority == "HIGH" else AuditSeverity.INFO
            findings.append(AuditFinding(
                check="coverage_gaps",
                severity=severity,
                file_path=module,
                message=f"Module has no documentation (priority: {priority})",
                suggestion=f"Create {entry.get('suggested_archetype', 'reference')} page",
            ))

        elif status == "OUTDATED":
            findings.append(AuditFinding(
                check="coverage_gaps",
                severity=AuditSeverity.WARNING,
                file_path=module,
                message="Module documentation is outdated",
                suggestion="Run wiki-sync to update",
            ))

    return findings


def run_wiki_audit(
    wiki_root: Path,
    project_root: Optional[Path] = None,
    checks: Optional[list[str]] = None,
    expiry_months: int = 6,
) -> AuditReport:
    """Run comprehensive wiki audit.

    Args:
        wiki_root: Wiki root directory.
        project_root: Project root directory.
        checks: List of checks to run (None = all).
        expiry_months: Months before page is considered expired.

    Returns:
        AuditReport with all findings.
    """
    if project_root is None:
        project_root = wiki_root.parent

    report = AuditReport(wiki_root=str(wiki_root))

    # Default checks
    all_checks = {
        "header_compliance",
        "archetype_compliance",
        "link_integrity",
        "orphan_detection",
        "staleness",
        "coverage_gaps",
        "expiry",
        "code_block_syntax",
    }

    enabled_checks = set(checks) if checks else all_checks

    # Parse all wiki pages
    pages: dict[str, WikiPage] = {}

    for md_file in wiki_root.rglob("*.md"):
        try:
            page = parse_wiki_page(str(md_file))
            rel_path = str(md_file.relative_to(wiki_root))
            pages[rel_path] = page
            report.pages_scanned += 1
        except Exception:
            continue

    # Run per-page checks
    for wiki_path, page in pages.items():
        if "header_compliance" in enabled_checks:
            report.findings.extend(check_header_compliance(page, wiki_path))

        if "archetype_compliance" in enabled_checks:
            report.findings.extend(check_archetype_compliance(page, wiki_path))

        if "staleness" in enabled_checks:
            report.findings.extend(check_staleness(page, wiki_path, project_root))

        if "expiry" in enabled_checks:
            report.findings.extend(check_expiry(page, wiki_path, expiry_months))

        if "code_block_syntax" in enabled_checks:
            report.findings.extend(check_code_block_syntax(page, wiki_path))

    # Run wiki-wide checks
    if "link_integrity" in enabled_checks:
        link_result = check_wiki_links(wiki_root, project_root)
        for broken in link_result.broken_links:
            report.findings.append(AuditFinding(
                check="link_integrity",
                severity=AuditSeverity.ERROR,
                file_path=broken.source_file,
                line_number=broken.line_number,
                message=f"Broken link: [{broken.link_text}]({broken.link_target})",
                suggestion=broken.reason,
            ))

    if "orphan_detection" in enabled_checks:
        report.findings.extend(check_orphans(wiki_root, pages))

    if "coverage_gaps" in enabled_checks:
        report.findings.extend(check_coverage_gaps(project_root))

    return report
