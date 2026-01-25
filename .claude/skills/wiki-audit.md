---
deprecated: true
moved_to: .claude/prompts/skills/wiki-audit.md
removal_version: "2.0.0"
---

> **DEPRECATED**: This file has moved to `.claude/prompts/skills/wiki-audit.md`
> This redirect will be removed in v2.0. Please update your references.

# /wiki-audit

Wiki governance compliance audit - validates headers, archetypes, links, and coverage.

## Purpose

Runs comprehensive health checks on wiki documentation per ADR-016. Reports errors that must be fixed (CI blockers) and warnings that should be addressed.

## Trigger

HD invokes this skill when:
- User requests: "audit wiki", "check wiki health", "wiki compliance"
- Scheduled weekly (automated)
- Pre-release verification

## Checks Performed

| Check | Description | Severity |
|-------|-------------|----------|
| `header_compliance` | All required YAML fields present | ERROR |
| `archetype_compliance` | Content matches declared archetype | WARNING |
| `link_integrity` | All internal links resolve | ERROR |
| `orphan_detection` | Pages with no inbound links | WARNING |
| `staleness` | source_hash mismatches | WARNING |
| `coverage_gaps` | MISSING entries in matrix | INFO |
| `expiry` | Pages not updated in 6 months | WARNING |
| `code_block_syntax` | Syntax errors in examples | ERROR |

## CLI Usage

```bash
# Run full audit
python -m orchestrator.cli wiki audit

# Save report to file
python -m orchestrator.cli wiki audit --output WIKI_AUDIT_REPORT.md

# Exit with error if issues found (for CI)
python -m orchestrator.cli wiki audit --exit-on-errors

# Run specific checks only
python -m orchestrator.cli wiki audit --checks header_compliance,link_integrity

# Custom wiki root
python -m orchestrator.cli wiki audit --wiki-root wiki
```

## Output

### Terminal Summary

```
Wiki Audit Summary
  Pages scanned: 42
  Errors:        3
  Warnings:      7
  Info:          2

Errors (must fix):
  - architecture/foo.md: Missing YAML frontmatter
  - reference/bar.md: Python syntax error in code block
  - workflow/baz.md: Broken link: [guide](missing.md)

Warnings (should fix):
  - architecture/qux.md: Architecture page missing Mermaid diagram
  - reference/quux.md: Page not updated in 7 months
  ... and 5 more
```

### Report File (markdown)

```markdown
# Wiki Audit Report

**Wiki Root:** wiki
**Scan Date:** 2026-01-18
**Pages Scanned:** 42

## Summary

- **Errors:** 3
- **Warnings:** 7
- **Info:** 2

## Errors (Must Fix)

- `architecture/foo.md`: Missing YAML frontmatter
  - Fix: Add YAML header with id, title, archetype fields
...
```

## Archetype Compliance Rules

### Architecture Pages
- MUST link to an ADR
- MUST have at least one Mermaid diagram
- Code blocks MUST be <= 15 lines

### Recipe Pages
- Steps MUST be numbered (1. 2. 3.)
- MUST have prerequisites checklist

### Reference Pages
- MUST have `related_files` in header
- SHOULD have I/O tables

### Concept Pages
- MUST have Definition section
- SHOULD have Metaphor section

## Integration

### As HD Skill

```
User: audit the wiki
HD: [invokes /wiki-audit]
HD: Wiki audit found 3 errors and 7 warnings.

    Errors (must fix before merge):
    - architecture/foo.md: Missing header
    - reference/bar.md: Broken syntax
    - workflow/baz.md: Dead link

    Would you like me to help fix these?
```

### In CI/CD

```yaml
# .github/workflows/wiki-audit.yml
- name: Wiki Audit
  run: python -m orchestrator.cli wiki audit --exit-on-errors
```

## Python API

```python
from pathlib import Path
from orchestrator.wiki.audit import run_wiki_audit

report = run_wiki_audit(
    wiki_root=Path("wiki"),
    project_root=Path("."),
    checks=["header_compliance", "link_integrity"],  # optional
    expiry_months=6,
)

if report.has_errors:
    print(report.to_markdown())

# Save report
report.save("WIKI_AUDIT_REPORT.md")
```

## Remediation

When audit finds issues:

1. **Missing Headers**: Run `hc wiki migrate` to add YAML frontmatter
2. **Broken Links**: Fix link targets or remove dead links
3. **Staleness**: Run `/wiki-sync` to update from source
4. **Archetype Violations**: Edit content to match archetype rules
5. **Syntax Errors**: Fix code blocks

## Session State

No persistent session state. Audit is stateless and idempotent.

## Anti-Patterns

| Don't | Do Instead |
|-------|------------|
| Ignore INFO findings | Track them for gradual improvement |
| Auto-fix architecture pages | Flag for human review |
| Run audit without coverage.yaml | Generate coverage first |
| Block on warnings | Only block on errors |

## Related

- [ADR-016: Wiki Governance](../.claude/PM/SSoT/ADRs/ADR-016-wiki-governance.md)
- `/wiki-sync` - Synchronization pipeline
- `hc wiki coverage` - Generate coverage matrix
- `hc wiki check-links` - Link-only check

---
*Skill Version: 1.0.0*
*Architecture: ADR-016 Wiki Governance*
