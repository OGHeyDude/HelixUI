---
version: V1.0.0
status: current
timestamp: 2026-01-17
tags: [command, documentation, wiki, governance, audit, adr-016]
description: "Wiki governance compliance audit - validates headers, archetypes, links, and coverage"

# Proxy configuration
proxies:
  auditor: { port: 2411, model: "Pro" }
  link_checker: { port: 2413, model: "Flash-Lite" }

# Severity levels
severity:
  ERROR: "Must fix before merge"
  WARNING: "Should fix soon"
  INFO: "Consider addressing"
---

# /wiki-audit - Wiki Governance Audit

**Purpose:** Enforce ADR-016 governance - validate headers, archetypes, links, and coverage.

---

## Quick Start

```markdown
/wiki-audit

SCOPE: all                   # all | architecture | reference | recipe | concept
FIX_MODE: false              # Auto-fix minor issues (missing dates, etc.)
OUTPUT: WIKI_AUDIT_REPORT.md
```

---

## How It Works

```text
/wiki-audit
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 1: HEADER COMPLIANCE                        │
│                                                    │
│  For each wiki page:                               │
│    - Has YAML frontmatter? (---...---)             │
│    - All required fields present?                  │
│      • id, title, archetype, status, owner         │
│    - id format valid? (WIKI-XXX)                   │
│    - archetype valid? (architecture|recipe|etc)    │
│                                                    │
│  Severity: ERROR                                   │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 2: ARCHETYPE COMPLIANCE                     │
│                                                    │
│  For each page, validate archetype rules:          │
│                                                    │
│  architecture:                                     │
│    - Has ADR link?                                 │
│    - Has Mermaid diagram?                          │
│    - Code blocks ≤15 lines?                        │
│                                                    │
│  reference:                                        │
│    - Has related_files?                            │
│    - Has I/O tables?                               │
│    - Has source link?                              │
│                                                    │
│  recipe:                                           │
│    - Has Prerequisites checklist?                  │
│    - Has numbered Steps?                           │
│    - Has Validation section?                       │
│                                                    │
│  concept:                                          │
│    - Has Definition?                               │
│    - Has Metaphor?                                 │
│    - Has glossary links?                           │
│                                                    │
│  Severity: WARNING                                 │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 3: LINK INTEGRITY                           │
│                                                    │
│  Scan all pages for:                               │
│    - Broken internal links (#anchors)              │
│    - Broken file references                        │
│    - Dead external URLs (optional)                 │
│    - Orphaned pages (no inbound links)             │
│                                                    │
│  Severity: ERROR (internal), WARNING (external)    │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 4: COVERAGE GAPS                            │
│                                                    │
│  Load WIKI_COVERAGE.yaml:                          │
│    - MISSING modules (no docs)                     │
│    - OUTDATED modules (hash mismatch)              │
│    - PENDING_ARCHIVE (source deleted)              │
│                                                    │
│  Severity: INFO (MISSING), WARNING (OUTDATED)      │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 5: STALENESS                                │
│                                                    │
│  For pages with related_files:                     │
│    - Compare source_hash to current file hash      │
│    - Flag if mismatch (content drifted)            │
│                                                    │
│  For all pages:                                    │
│    - Flag if updated > 6 months ago                │
│                                                    │
│  Severity: WARNING                                 │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 6: GLOSSARY CONSISTENCY                     │
│                                                    │
│  Scan all pages for technical terms:               │
│    - Term used but not in glossary?                │
│    - Term in glossary but never referenced?        │
│    - Inconsistent term usage?                      │
│                                                    │
│  Severity: WARNING                                 │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  CHECK 7: CODE BLOCK VALIDITY                      │
│                                                    │
│  For all code blocks:                              │
│    - Syntax errors? (basic lint)                   │
│    - Language specified? (```python vs ```)        │
│    - References to non-existent files/functions?   │
│                                                    │
│  Severity: ERROR (syntax), WARNING (no language)   │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  GENERATE REPORT                                   │
│                                                    │
│  Output: WIKI_AUDIT_REPORT.md                      │
│    - Summary scores                                │
│    - Issues by severity                            │
│    - Pages passing/failing                         │
│    - Recommendations                               │
└────────────────────────────────────────────────────┘
```

---

## Checks Reference

| Check | Description | Severity |
|-------|-------------|----------|
| Header compliance | All required YAML fields present | ERROR |
| Archetype compliance | Content matches declared archetype | WARNING |
| Link integrity | All internal links resolve | ERROR |
| Orphan detection | Pages with no inbound links | WARNING |
| Source staleness | source_hash mismatches current | WARNING |
| Age staleness | Not updated in 6 months | WARNING |
| Coverage gaps | MISSING entries in matrix | INFO |
| Glossary consistency | Terms used match glossary | WARNING |
| Code block validity | Syntax errors in examples | ERROR |

---

## Report: WIKI_AUDIT_REPORT.md

```markdown
# Wiki Audit Report

**Generated:** 2026-01-17T14:30:00Z
**Wiki Root:** wiki/
**Total Pages:** 124
**Coverage:** 91 modules tracked

## Summary

| Severity | Count |
|----------|-------|
| ERROR | 3 |
| WARNING | 12 |
| INFO | 5 |

**Overall Score:** 87/100 (Good)

---

## Errors (Must Fix)

### Header Compliance

| Page | Issue |
|------|-------|
| wiki/workflow/old-page.md | Missing YAML frontmatter |
| wiki/reference/api.md | Invalid id format: API-001 |
| wiki/setup/quick.md | Missing required field: archetype |

### Link Integrity

| Page | Broken Link | Target |
|------|-------------|--------|
| wiki/reference/cli.md | #old-section | Does not exist |
| wiki/architecture/tdd.md | ../missing.md | File not found |

---

## Warnings (Should Fix)

### Archetype Compliance

| Page | Archetype | Issue |
|------|-----------|-------|
| wiki/architecture/daemon.md | architecture | Missing Mermaid diagram |
| wiki/reference/config.md | reference | No I/O tables |
| wiki/setup/install.md | recipe | No Validation section |

### Source Staleness

| Page | source_hash | Current | Last Updated |
|------|-------------|---------|--------------|
| wiki/architecture/tdd.md | a1b2c3d | x9y8z7w | 2026-01-10 |
| wiki/reference/cli.md | e4f5g6h | p3q4r5s | 2026-01-05 |

### Orphaned Pages

| Page | Reason |
|------|--------|
| wiki/archive/old-feature.md | No inbound links |
| wiki/reference/deprecated.md | No inbound links |

---

## Info (Consider Addressing)

### Coverage Gaps

| Module | Priority | Suggested Archetype |
|--------|----------|---------------------|
| orchestrator/context_enricher.py | LOW | reference |
| orchestrator/utils.py | LOW | reference |

---

## Passing Pages

124 total pages checked:
- ✅ 109 pages fully compliant
- ⚠️ 12 pages with warnings
- ❌ 3 pages with errors

---

## Recommendations

1. **Immediate:** Fix 3 header compliance errors
2. **Soon:** Add missing diagrams to 2 architecture pages
3. **Consider:** Document 2 MISSING modules
4. **Low Priority:** Update 5 stale pages

---

**Audit Version:** V1.0.0
**ADR-016 Compliant:** Yes
```

---

## Archetype-Specific Rules

### Architecture Pages

| Rule | Check | Severity |
|------|-------|----------|
| ADR Link | Contains link to `ADRs/ADR-*.md` | WARNING |
| Diagram Required | Has at least one Mermaid block | WARNING |
| Code Limit | All code blocks ≤15 lines | WARNING |
| No Implementation | No detailed code examples | INFO |

### Reference Pages

| Rule | Check | Severity |
|------|-------|----------|
| Related Files | `related_files` in header not empty | ERROR |
| I/O Tables | Contains markdown table with columns | WARNING |
| Source Link | Contains `*.py:N-M` or source file link | WARNING |
| Examples | Has executable code examples | INFO |

### Recipe Pages

| Rule | Check | Severity |
|------|-------|----------|
| Prerequisites | Has `## Prerequisites` with checklist | WARNING |
| Numbered Steps | Has `## Steps` with ordered list | WARNING |
| Validation | Has `## Validation` section | WARNING |

### Concept Pages

| Rule | Check | Severity |
|------|-------|----------|
| Definition | Has `## Definition` section | WARNING |
| Metaphor | Has `## Metaphor` or analogy section | WARNING |
| Glossary Links | Links to glossary.md | INFO |

---

## Fix Mode

When `FIX_MODE: true`, auto-fix minor issues:

| Issue | Auto-Fix Action |
|-------|-----------------|
| Missing `updated` date | Set to today |
| Missing `created` date | Set to today |
| Empty `owner` | Set to "orchestrator-team" |
| Missing `status` | Set to "stable" |

**Never auto-fixed:**
- Missing id (requires unique generation)
- Wrong archetype (requires human judgment)
- Broken links (requires content decision)
- Code errors (requires code review)

---

## Usage Examples

```bash
# Full audit
/wiki-audit

# Audit only architecture pages
/wiki-audit SCOPE: architecture

# Auto-fix minor issues
/wiki-audit FIX_MODE: true

# Check specific page
/wiki-audit wiki/reference/cli-reference.md
```

---

## Integration with wiki-sync

```text
WORKFLOW:
  /wiki-sync → generates updates
       ↓
  /wiki-audit → validates result
       ↓
  Doc-PR → merge if audit passes
```

Run `/wiki-audit` after `/wiki-sync` to ensure changes maintain compliance.

---

## Related Commands

| Command | When to Use |
|---------|-------------|
| `/wiki-sync` | Update wiki from code changes |
| `/wiki-audit` | Validate governance compliance |
| `/red-team` | Deep investigation |
| `/hc-glass` | Quick code review |

---

## Anti-Patterns

**DON'T:**
- Ignore ERROR severity issues
- Skip audit before merge
- Auto-fix archetype assignments
- Disable checks to pass audit

**DO:**
- Run audit regularly (weekly minimum)
- Fix errors before creating PRs
- Review warnings during sprint planning
- Use INFO items for backlog

---

**V1.0.0** | ADR-016 Governance Enforcement
