---
deprecated: true
moved_to: .claude/prompts/skills/wiki-sync.md
removal_version: "2.0.0"
---

> **DEPRECATED**: This file has moved to `.claude/prompts/skills/wiki-sync.md`
> This redirect will be removed in v2.0. Please update your references.

# /wiki-sync

Archetype-aware wiki synchronization with Doc-PR workflow (ADR-016 compliant).

## Purpose

Synchronizes wiki documentation with source code changes. Implements the full ADR-016 maintenance pipeline:
1. Extract changes from git diff
2. Map files to wiki pages
3. Generate drafts in parallel
4. Aggregate with Librarian
5. Run doc-tests
6. Create Doc-PR

## Trigger

HD invokes this skill when:
- User requests documentation update: "sync wiki", "update docs"
- Stage 6.5 triggers after a doc-worthy task completion (ADR-009)
- Commit-based CI triggers on push to main

## Prerequisites

- Wiki directory exists at `wiki/`
- WIKI_COVERAGE.yaml exists at `.claude/PM/SSoT/WIKI_COVERAGE.yaml`
- Git repository with recent commits

## Execution

### Step 0: Filter

Skip if:
- Commit message contains `[skip-wiki-sync]`
- Only `wiki/**` files changed

```bash
# Check for skip tag
git log -1 --format="%s" | grep -q "\[skip-wiki-sync\]" && exit 0
```

### Step 1: Extract Changes

Parse git diff to identify:
- Files added, modified, deleted
- Function/class changes
- New exports

Output: `$PM/wiki-sync/{session}/CHANGES.yaml`

```yaml
changes:
  added:
    - orchestrator/foo.py
  modified:
    - orchestrator/bar.py
  deleted:
    - orchestrator/old.py
  symbols_changed:
    - "orchestrator.bar.new_function"
    - "orchestrator.bar.OldClass (renamed to NewClass)"
```

### Step 2: Coverage Check

For each changed file:
- If in WIKI_COVERAGE.yaml -> check hash
- If new core module -> flag as MISSING
- If deleted -> mark PENDING_ARCHIVE

Output: `$PM/wiki-sync/{session}/COVERAGE_DELTA.yaml`

### Step 3: Map to Wiki Pages

Two-pass mapping:
1. `related_files` in wiki headers (explicit)
2. AST symbol search (function/class names in wiki content)

Output: `$PM/wiki-sync/{session}/AFFECTED_PAGES.yaml`

```yaml
affected_pages:
  - path: wiki/architecture/tdd-runner.md
    archetype: architecture
    relevant_changes:
      - orchestrator/tdd_cycle.py (modified)
    auto_update: false  # architecture requires review
```

### Step 4: Parallel Draft Generation

One agent per affected page (max 6 concurrent).

Each agent receives:
- Wiki page content
- Source code of changed files (injected)
- Archetype-specific rules
- Relevant changes

Archetype rules:
- `reference` / `recipe`: Mode APPLY (direct changes)
- `architecture` / `concept`: Mode SUGGEST (draft only)

Output: `$PM/wiki-sync/{session}/DRAFTS/*.md`

### Step 5: Librarian Aggregation

Single Pro agent reviews all drafts:
- Check for conflicts
- Ensure tone consistency
- Validate archetype compliance
- Merge glossary updates

Output: `$PM/wiki-sync/{session}/UNIFIED_CHANGES.yaml`

### Step 6: Doc-Test Verification

For Reference and Recipe pages only:
- Extract code blocks (```python, ```bash)
- Execute in sandbox
- Mark failures as NEEDS_HUMAN

Output: `$PM/wiki-sync/{session}/DOCTEST_RESULTS.yaml`

### Step 7: Link Integrity Check

Scan all changed pages for:
- Broken internal links
- References to deleted headers
- Orphaned pages

Output: `$PM/wiki-sync/{session}/LINK_CHECK.yaml`

### Step 8: Create Doc-PR

Branch: `docs/wiki-sync-{timestamp}`
Commit: `[skip-wiki-sync] Wiki sync for {commit_hash}`

PR labels:
- `auto-merge`: only Reference/Recipe changes
- `needs-review`: Architecture/Concept changes
- `doctest-failed`: doc-tests failed

### Step 9: Notify HD (ADR-022)

If needs-review OR doctest-failed:
- Write APPROVAL escalation to ESCALATION.md

Else (auto-merge):
- Write to execution.log only

Output: `$PM/wiki-sync/{session}/WIKI_SYNC_REPORT.md`

## CLI Usage

```bash
# Trigger wiki sync manually
python -m orchestrator.wiki_agent.sync

# Dry-run (show what would change)
python -m orchestrator.wiki_agent.sync --dry-run

# Sync specific files only
python -m orchestrator.wiki_agent.sync --files orchestrator/tdd_cycle.py
```

## Session State

```yaml
wiki_sync:
  session_id: "2026-01-18T12:00:00"
  trigger: stage_6_5 | commit_based | manual
  status: in_progress | complete | needs_review | failed
  changes_count: 5
  pages_affected: 3
  drafts_generated: 3
  needs_human_review: true
  doc_pr_url: "https://github.com/..."
```

## Anti-Patterns

| Don't | Do Instead |
|-------|------------|
| Auto-commit to Architecture pages | Generate suggestion only |
| Skip doc-tests | Always run for Reference/Recipe |
| Create Doc-PR without Librarian pass | Always aggregate |
| Ignore link breakage | Fail fast on broken links |

## Related

- [ADR-016: Wiki Governance](../.claude/PM/SSoT/ADRs/ADR-016-wiki-governance.md)
- [ADR-009: Wiki Agent](../.claude/PM/SSoT/ADRs/ADR-009-wiki-agent.md)
- `/wiki-audit` - Governance audit command

---
*Skill Version: 1.0.0*
*Architecture: ADR-016 Wiki Governance*
*Doc-tests enabled: true*
