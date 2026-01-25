"""Tests for wiki audit module (ADR-016 compliance)."""

import pytest
from datetime import date, timedelta
from pathlib import Path
import tempfile

from orchestrator.wiki.models import WikiArchetype, WikiHeader, WikiPage, WikiStatus
from orchestrator.wiki.audit import (
    AuditFinding,
    AuditReport,
    AuditSeverity,
    check_header_compliance,
    check_archetype_compliance,
    check_staleness,
    check_expiry,
    check_code_block_syntax,
    run_wiki_audit,
)


class TestAuditFinding:
    """Test AuditFinding dataclass."""

    def test_finding_str(self):
        """Test string representation."""
        finding = AuditFinding(
            check="header_compliance",
            severity=AuditSeverity.ERROR,
            file_path="architecture/foo.md",
            message="Missing YAML frontmatter",
        )
        assert "[ERROR]" in str(finding)
        assert "architecture/foo.md" in str(finding)
        assert "Missing YAML frontmatter" in str(finding)

    def test_finding_with_line_number(self):
        """Test string with line number."""
        finding = AuditFinding(
            check="code_block_syntax",
            severity=AuditSeverity.ERROR,
            file_path="reference/cli.md",
            line_number=42,
            message="Python syntax error",
        )
        assert ":42:" in str(finding)

    def test_finding_to_dict(self):
        """Test dictionary conversion."""
        finding = AuditFinding(
            check="link_integrity",
            severity=AuditSeverity.WARNING,
            file_path="index.md",
            message="Broken link",
            suggestion="Fix the link target",
        )
        d = finding.to_dict()
        assert d["check"] == "link_integrity"
        assert d["severity"] == "warning"
        assert d["suggestion"] == "Fix the link target"


class TestAuditReport:
    """Test AuditReport dataclass."""

    def test_empty_report(self):
        """Empty report has no errors."""
        report = AuditReport(wiki_root="wiki")
        assert report.error_count == 0
        assert report.warning_count == 0
        assert not report.has_errors

    def test_report_with_findings(self):
        """Report with mixed findings."""
        report = AuditReport(wiki_root="wiki")
        report.add_finding(AuditFinding(
            check="test",
            severity=AuditSeverity.ERROR,
            file_path="a.md",
            message="Error 1",
        ))
        report.add_finding(AuditFinding(
            check="test",
            severity=AuditSeverity.WARNING,
            file_path="b.md",
            message="Warning 1",
        ))
        report.add_finding(AuditFinding(
            check="test",
            severity=AuditSeverity.INFO,
            file_path="c.md",
            message="Info 1",
        ))

        assert report.error_count == 1
        assert report.warning_count == 1
        assert report.info_count == 1
        assert report.has_errors

    def test_report_to_markdown(self):
        """Report generates markdown output."""
        report = AuditReport(wiki_root="wiki", pages_scanned=10)
        report.add_finding(AuditFinding(
            check="header_compliance",
            severity=AuditSeverity.ERROR,
            file_path="foo.md",
            message="Missing header",
        ))

        md = report.to_markdown()
        assert "# Wiki Audit Report" in md
        assert "Pages Scanned:** 10" in md
        assert "Errors (Must Fix)" in md
        assert "foo.md" in md

    def test_get_findings_by_severity(self):
        """Filter findings by severity."""
        report = AuditReport(wiki_root="wiki")
        report.add_finding(AuditFinding(
            check="a", severity=AuditSeverity.ERROR, file_path="1.md", message="e1"
        ))
        report.add_finding(AuditFinding(
            check="b", severity=AuditSeverity.ERROR, file_path="2.md", message="e2"
        ))
        report.add_finding(AuditFinding(
            check="c", severity=AuditSeverity.WARNING, file_path="3.md", message="w1"
        ))

        errors = report.get_findings_by_severity(AuditSeverity.ERROR)
        assert len(errors) == 2


class TestHeaderCompliance:
    """Test header compliance checks."""

    def test_missing_header(self):
        """Detect missing YAML header."""
        page = WikiPage(
            path="test.md",
            header=None,
            content="# Just content\n\nNo header.",
            has_legacy_header=False,
        )
        findings = check_header_compliance(page, "test.md")
        assert len(findings) == 1
        assert findings[0].severity == AuditSeverity.ERROR
        assert "Missing YAML frontmatter" in findings[0].message

    def test_legacy_header(self):
        """Detect legacy blockquote header."""
        page = WikiPage(
            path="test.md",
            header=None,
            content="> **Path:** test.md\n\n# Content",
            has_legacy_header=True,
        )
        findings = check_header_compliance(page, "test.md")
        assert len(findings) == 1
        assert "legacy blockquote" in findings[0].message

    def test_valid_header(self):
        """Valid header passes."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test Page",
            archetype=WikiArchetype.REFERENCE,
            related_files=["foo.py"],
            source_hash="abc1234",
        )
        page = WikiPage(path="test.md", header=header, content="# Test")
        findings = check_header_compliance(page, "test.md")
        assert len(findings) == 0

    def test_invalid_id_format(self):
        """Detect invalid ID format."""
        header = WikiHeader(
            id="INVALID-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        page = WikiPage(path="test.md", header=header, content="# Test")
        findings = check_header_compliance(page, "test.md")
        assert len(findings) > 0
        assert any("WIKI-" in f.message for f in findings)


class TestArchetypeCompliance:
    """Test archetype compliance checks."""

    def test_architecture_missing_adr_link(self):
        """Architecture page needs ADR link."""
        header = WikiHeader(
            id="WIKI-001",
            title="Architecture",
            archetype=WikiArchetype.ARCHITECTURE,
        )
        page = WikiPage(
            path="arch.md",
            header=header,
            content="# Architecture\n\nNo ADR link here.",
        )
        findings = check_archetype_compliance(page, "arch.md")
        assert any("ADR link" in f.message for f in findings)

    def test_architecture_missing_diagram(self):
        """Architecture page needs Mermaid diagram."""
        header = WikiHeader(
            id="WIKI-001",
            title="Architecture",
            archetype=WikiArchetype.ARCHITECTURE,
        )
        page = WikiPage(
            path="arch.md",
            header=header,
            content="# Architecture\n\nSee [ADR-001](adr-001.md)\n\nNo diagram.",
        )
        findings = check_archetype_compliance(page, "arch.md")
        assert any("Mermaid diagram" in f.message for f in findings)

    def test_architecture_long_code_block(self):
        """Architecture code blocks should be <= 15 lines."""
        header = WikiHeader(
            id="WIKI-001",
            title="Architecture",
            archetype=WikiArchetype.ARCHITECTURE,
        )
        long_code = "line\n" * 20
        content = f"# Arch\n\nSee [ADR-001](adr-001.md)\n\n```mermaid\ngraph\n```\n\n```python\n{long_code}```"
        page = WikiPage(path="arch.md", header=header, content=content)
        findings = check_archetype_compliance(page, "arch.md")
        assert any("exceeds 15 lines" in f.message for f in findings)

    def test_recipe_missing_numbered_steps(self):
        """Recipe page needs numbered steps."""
        header = WikiHeader(
            id="WIKI-001",
            title="Recipe",
            archetype=WikiArchetype.RECIPE,
        )
        page = WikiPage(
            path="recipe.md",
            header=header,
            content="# Recipe\n\nPrerequisites:\n- [ ] Item\n\nJust prose, no steps.",
        )
        findings = check_archetype_compliance(page, "recipe.md")
        assert any("numbered steps" in f.message for f in findings)

    def test_recipe_valid(self):
        """Valid recipe page passes."""
        header = WikiHeader(
            id="WIKI-001",
            title="Recipe",
            archetype=WikiArchetype.RECIPE,
        )
        page = WikiPage(
            path="recipe.md",
            header=header,
            content="# Recipe\n\n- [ ] Prereq\n\n1. First step\n2. Second step",
        )
        findings = check_archetype_compliance(page, "recipe.md")
        assert len(findings) == 0

    def test_reference_missing_related_files(self):
        """Reference page needs related_files."""
        header = WikiHeader(
            id="WIKI-001",
            title="Reference",
            archetype=WikiArchetype.REFERENCE,
            related_files=[],
        )
        page = WikiPage(
            path="ref.md",
            header=header,
            content="# Reference\n\n| Col | Val |\n|-----|-----|",
        )
        findings = check_archetype_compliance(page, "ref.md")
        assert any("related_files" in f.message for f in findings)

    def test_concept_missing_definition(self):
        """Concept page needs definition."""
        header = WikiHeader(
            id="WIKI-001",
            title="Concept",
            archetype=WikiArchetype.CONCEPT,
        )
        page = WikiPage(
            path="concept.md",
            header=header,
            content="# Concept\n\nNo definition section.",
        )
        findings = check_archetype_compliance(page, "concept.md")
        assert any("Definition" in f.message for f in findings)


class TestStaleness:
    """Test staleness checks."""

    def test_missing_source_hash(self):
        """Warn if related_files without source_hash."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
            related_files=["foo.py"],
            source_hash=None,
        )
        page = WikiPage(path="test.md", header=header, content="# Test")
        findings = check_staleness(page, "test.md")
        assert len(findings) == 1
        assert "no source_hash" in findings[0].message


class TestExpiry:
    """Test expiry checks."""

    def test_recently_updated(self):
        """Recently updated page passes."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
            updated=date.today(),
        )
        page = WikiPage(path="test.md", header=header, content="# Test")
        findings = check_expiry(page, "test.md")
        assert len(findings) == 0

    def test_expired_page(self):
        """Page not updated in 6+ months fails."""
        old_date = date.today() - timedelta(days=200)
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
            updated=old_date,
        )
        page = WikiPage(path="test.md", header=header, content="# Test")
        findings = check_expiry(page, "test.md")
        assert len(findings) == 1
        assert "not updated" in findings[0].message


class TestCodeBlockSyntax:
    """Test code block syntax checks."""

    def test_valid_python(self):
        """Valid Python code passes."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        page = WikiPage(
            path="test.md",
            header=header,
            content="# Test\n\n```python\nx = 1 + 2\nprint(x)\n```",
        )
        findings = check_code_block_syntax(page, "test.md")
        assert len(findings) == 0

    def test_invalid_python(self):
        """Invalid Python syntax detected."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        page = WikiPage(
            path="test.md",
            header=header,
            content="# Test\n\n```python\ndef broken(\n```",
        )
        findings = check_code_block_syntax(page, "test.md")
        assert len(findings) == 1
        assert findings[0].severity == AuditSeverity.ERROR
        assert "syntax error" in findings[0].message.lower()

    def test_invalid_yaml(self):
        """Invalid YAML syntax detected."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        page = WikiPage(
            path="test.md",
            header=header,
            content="# Test\n\n```yaml\nkey: [invalid\n```",
        )
        findings = check_code_block_syntax(page, "test.md")
        assert len(findings) == 1
        assert findings[0].severity == AuditSeverity.ERROR

    def test_invalid_json(self):
        """Invalid JSON syntax detected."""
        header = WikiHeader(
            id="WIKI-001",
            title="Test",
            archetype=WikiArchetype.REFERENCE,
        )
        page = WikiPage(
            path="test.md",
            header=header,
            content='# Test\n\n```json\n{"key": }\n```',
        )
        findings = check_code_block_syntax(page, "test.md")
        assert len(findings) == 1


class TestRunWikiAudit:
    """Test full wiki audit execution."""

    def test_audit_empty_wiki(self):
        """Audit empty wiki directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            wiki_root = Path(tmpdir) / "wiki"
            wiki_root.mkdir()

            report = run_wiki_audit(wiki_root)
            assert report.pages_scanned == 0

    def test_audit_with_valid_page(self):
        """Audit wiki with valid page."""
        with tempfile.TemporaryDirectory() as tmpdir:
            wiki_root = Path(tmpdir) / "wiki"
            wiki_root.mkdir()

            # Create valid page
            content = """---
id: WIKI-001
title: "Test Page"
archetype: recipe
status: stable
owner: test-team
created: 2026-01-17
updated: 2026-01-17
---

# Test Page

Prerequisites:
- [ ] Item 1

1. Step one
2. Step two
"""
            (wiki_root / "test.md").write_text(content)

            report = run_wiki_audit(wiki_root)
            assert report.pages_scanned == 1
            # Only orphan warning expected (no inbound links)
            assert report.error_count == 0

    def test_audit_with_invalid_page(self):
        """Audit wiki with invalid page."""
        with tempfile.TemporaryDirectory() as tmpdir:
            wiki_root = Path(tmpdir) / "wiki"
            wiki_root.mkdir()

            # Create invalid page (no header)
            (wiki_root / "broken.md").write_text("# No Header\n\nJust content.")

            report = run_wiki_audit(wiki_root)
            assert report.pages_scanned == 1
            assert report.error_count > 0
            assert any("Missing YAML" in f.message for f in report.findings)

    def test_audit_selective_checks(self):
        """Run only selected checks."""
        with tempfile.TemporaryDirectory() as tmpdir:
            wiki_root = Path(tmpdir) / "wiki"
            wiki_root.mkdir()

            # Create page missing header
            (wiki_root / "test.md").write_text("# Test")

            # Only run header compliance
            report = run_wiki_audit(wiki_root, checks=["header_compliance"])

            # Should have header error but no link check errors
            header_findings = report.get_findings_by_check("header_compliance")
            link_findings = report.get_findings_by_check("link_integrity")

            assert len(header_findings) > 0
            assert len(link_findings) == 0
