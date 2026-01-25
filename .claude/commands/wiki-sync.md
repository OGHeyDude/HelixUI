---
version: V3.1.0
status: current
timestamp: 2026-01-18
tags: [command, documentation, wiki, maintenance, parallel-agents, adr-016]
description: "Archetype-aware wiki sync with Doc-PR workflow (ADR-016 compliant, doc-tests enabled)"

# Proxy configuration
proxies:
  updaters: { port: 2412, model: "Flash" }
  librarian: { port: 2411, model: "Pro" }
  link_checker: { port: 2413, model: "Flash-Lite" }

# Limits
limits:
  max_concurrent_agents: 6
  max_lines_per_page: 50
  max_lines_new_concept: 20
  three_for_one: true

# Archetype automation rules (from ADR-016)
archetype_rules:
  reference: { auto_update: true, agent_mode: "APPLY" }
  recipe: { auto_update: true, agent_mode: "APPLY" }
  architecture: { auto_update: false, agent_mode: "SUGGEST" }
  concept: { auto_update: false, agent_mode: "SUGGEST" }

# File-to-Wiki mapping (Git-Smarts)
file_wiki_map:
  "orchestrator/*.py": ["wiki/workflow/", "wiki/architecture/workflow-loop/"]
  "orchestrator/planning/": ["wiki/architecture/workflow-loop/components/planning-loops.md"]
  "orchestrator/daemon/": ["wiki/architecture/workflow-loop/components/daemon.md"]
  "orchestrator/hd/": ["wiki/architecture/dialogue-loop/"]
  "orchestrator/wiki/": ["wiki/architecture/adr-016-wiki-governance.md"]
  ".claude/skills/": ["wiki/reference/skills.md"]
  ".claude/commands/": ["wiki/reference/cli-reference.md"]
  ".claude/PM/SSoT/": ["wiki/architecture/state-management/"]

# Session folder
session_root: ".claude/PM/wiki-sync/${session-slug}/"
---

# /wiki-sync - Archetype-Aware Wiki Maintenance

**Philosophy:** Diff-first, archetype-aware, Doc-PR workflow.

**V3.0 Changes (ADR-016):**
- Archetype-aware automation (architecture/concept = SUGGEST only)
- Coverage matrix integration
- Doc-PR creation instead of direct commits
- Skip filter for `[skip-wiki-sync]` commits

---

## Quick Start

```markdown
/wiki-sync

PHASES: [10, 11, 12, 13]     # Phases to sync (default: last 4 completed)
DRY_RUN: false               # Preview without applying
CREATE_PR: true              # Create Doc-PR (default: true)
```

Agent count is automatic - one per affected wiki page.

---

## How It Works (10 Steps)

```text
/wiki-sync
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 0: FILTER                                    │
│                                                    │
│  Skip if:                                          │
│    - Commit message contains [skip-wiki-sync]      │
│    - Only wiki/** files changed                    │
│    - Only WIKI_COVERAGE.yaml changed               │
│                                                    │
│  Output: PROCEED or SKIP                           │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 1: EXTRACT CHANGES (HC)                      │
│                                                    │
│  Read ROADMAP.yaml → completed tasks               │
│  Read source files for each task                   │
│  Output: CHANGES.yaml                              │
│    - task titles + NEW_CONCEPT flag                │
│    - files created/modified                        │
│    - source code snippets (for agent context)      │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 2: COVERAGE CHECK (HC)                       │
│                                                    │
│  For each changed file:                            │
│    - If in WIKI_COVERAGE.yaml → check hash         │
│    - If new core module → flag as MISSING          │
│    - If deleted → mark PENDING_ARCHIVE             │
│                                                    │
│  Output: COVERAGE_DELTA.yaml                       │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 3: MAP TO WIKI + ARCHETYPE (HC)              │
│                                                    │
│  Two-pass mapping:                                 │
│    1. file_wiki_map (known associations)           │
│    2. Header related_files (reverse lookup)        │
│    3. grep fallback (concept keywords)             │
│                                                    │
│  For each page, read YAML header → get archetype   │
│                                                    │
│  Output: AFFECTED_PAGES.yaml                       │
│    - path                                          │
│    - archetype (from header)                       │
│    - auto_update: true/false                       │
│    - agent_mode: APPLY/SUGGEST                     │
│    - relevant changes                              │
│    - source files to inject                        │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 4: PARALLEL DRAFT GENERATION (Flash)         │
│                                                    │
│  One agent per affected page (max 6 concurrent)    │
│  Each receives:                                    │
│    - The wiki page path                            │
│    - SOURCE CODE of changed files (injected)       │
│    - agent_mode: APPLY or SUGGEST                  │
│    - 3-for-1 rule (or MVD for NEW_CONCEPT)         │
│    - 50-line cap                                   │
│                                                    │
│  Output per agent:                                 │
│    - APPLY mode → DRAFT with edits                 │
│    - SUGGEST mode → DRAFT to DRAFTS/ folder        │
│    - NO_CHANGES (page already accurate)            │
│    - NEEDS_HUMAN (too complex)                     │
│                                                    │
│  Output: DRAFTS/*.md for architecture/concept      │
│  Output: UPDATES/*.diff for reference/recipe       │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 5: LIBRARIAN AGGREGATION (Pro)               │
│                                                    │
│  Single Pro agent reviews all drafts:              │
│    - Check for conflicts (same section twice)      │
│    - Ensure tone consistency                       │
│    - Validate archetype compliance                 │
│    - Merge glossary updates                        │
│    - Generate unified changeset                    │
│                                                    │
│  Output: UNIFIED_CHANGES.yaml                      │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 6: DOC-TESTS                                 │
│                                                    │
│  For Reference and Recipe pages only:              │
│    - Extract code blocks (```python, ```bash)      │
│    - Execute in sandbox with 30s timeout           │
│    - Compare output to expected (if declared)      │
│    - If fail → mark page as NEEDS_HUMAN            │
│                                                    │
│  Markers:                                          │
│    <!-- doctest: skip --> = skip this block        │
│    <!-- doctest: no-exec --> = display only        │
│    <!-- doctest: expected-output --> = assertion   │
│                                                    │
│  Output: DOCTEST_RESULTS.yaml                      │
│                                                    │
│  CLI: python -m orchestrator.wiki.doctest.cli run  │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 7: LINK INTEGRITY CHECK (Flash-Lite)         │
│                                                    │
│  Scan all changed pages for:                       │
│    - Broken internal links (#anchors)              │
│    - References to deleted headers                 │
│    - Orphaned pages (no inbound links)             │
│                                                    │
│  Output: LINK_ISSUES.yaml                          │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 8: CREATE DOC-PR                             │
│                                                    │
│  Branch: docs/wiki-sync-{timestamp}                │
│  Commit: [skip-wiki-sync] Wiki sync for {hash}     │
│                                                    │
│  PR includes:                                      │
│    - All APPLY changes (Reference, Recipe)         │
│    - Drafts for review (Architecture, Concept)     │
│    - Coverage matrix updates                       │
│    - Report summary in PR description              │
│                                                    │
│  Labels:                                           │
│    - auto-merge: if only Reference/Recipe changes  │
│    - needs-review: if Architecture/Concept changes │
│    - doctest-failed: if any doc-tests failed       │
└────────────────────────────────────────────────────┘
    │
    ▼
┌────────────────────────────────────────────────────┐
│  STEP 9: REPORT                                    │
│                                                    │
│  WIKI_SYNC_REPORT.md:                              │
│    - Pages auto-updated (APPLY mode)               │
│    - Pages flagged for review (SUGGEST mode)       │
│    - Coverage changes                              │
│    - Link issues found                             │
│    - Doc-PR link                                   │
└────────────────────────────────────────────────────┘
```

---

## Archetype Rules (ADR-016)

| Archetype | Auto-Update | Agent Mode | Human Action |
|-----------|-------------|------------|--------------|
| `reference` | YES | APPLY | Review in PR |
| `recipe` | YES | APPLY | Review in PR |
| `architecture` | NO | SUGGEST | Must approve draft |
| `concept` | NO | SUGGEST | Must approve draft |

**APPLY Mode:** Agent edits page directly, creates diff.
**SUGGEST Mode:** Agent creates draft in `DRAFTS/` folder, no direct edits.

---

## Agent Rules

### The 3-for-1 Rule

> For every line you add, identify 3 lines to remove or condense.
> If you can't find 3, reconsider adding the line.

**Exception - NEW_CONCEPT:** If documenting a genuinely new feature (flagged `new_concept: true` in CHANGES.yaml), the 3-for-1 rule is suspended. Instead, apply **Minimal Viable Doc (MVD)**: max 20 lines per new concept.

### The 50-Line Cap

If changes exceed 50 lines, agent outputs:

```yaml
status: NEEDS_HUMAN
reason: "Changes exceed 50-line limit"
summary: "What needs to change and why"
```

HD reviews these manually.

### Link Integrity

> **Never delete headers (## or ###) or named anchors.**
> Other wiki pages may link to `#that-header`. Condensing is fine; removing headers breaks the wiki.

If you must restructure, preserve the original header as an anchor:

```markdown
## Old Header Name {#old-header-name}
<!-- Preserved for inbound links -->

(Content now lives in [New Section](#new-section))
```

### Examples Over Prose

```text
PREFER                          AVOID
────────────────────────────────────────────────────
Code example                    "You can do X by..."
Mermaid diagram                 "The flow goes from A to B..."
Table with examples             Bullet list of concepts
Link to glossary term           Inline definition
```

### NO_CHANGES Is Valid

If nothing meaningful changed for a page, output `NO_CHANGES`. Don't invent edits.

---

## Session Folder

```text
.claude/PM/wiki-sync/${session-slug}/
├── CHANGES.yaml           # Step 1 output
├── COVERAGE_DELTA.yaml    # Step 2 output
├── AFFECTED_PAGES.yaml    # Step 3 output
├── UPDATES/               # Step 4 outputs (APPLY mode)
│   ├── cli-reference.md.diff
│   └── ...
├── DRAFTS/                # Step 4 outputs (SUGGEST mode)
│   ├── planning-loops.md.draft
│   └── ...
├── UNIFIED_CHANGES.yaml   # Step 5 output
├── LINK_ISSUES.yaml       # Step 7 output (if any)
└── WIKI_SYNC_REPORT.md    # Step 9 final report
```

---

## Example AFFECTED_PAGES.yaml (V3.0)

```yaml
meta:
  total_pages: 4
  generated: 2026-01-17T14:31:00Z

pages:
  - path: wiki/architecture/workflow-loop/components/planning-loops.md
    archetype: architecture        # ← From YAML header
    auto_update: false             # ← NO direct edits
    agent_mode: SUGGEST            # ← Output drafts only
    changes:
      - "STRATEGIC_BRIEF schema added (PHASE-011)"
      - "Atomizer 3-criteria validation (PHASE-011)"
    new_concepts: true
    priority: high
    source_files:
      - .claude/planning/prompts/strategist.md
      - .claude/planning/prompts/atomizer.md
    mapping_source: file_wiki_map

  - path: wiki/reference/cli-reference.md
    archetype: reference           # ← From YAML header
    auto_update: true              # ← Direct edits OK
    agent_mode: APPLY              # ← Edit directly
    changes:
      - "New --plan flag (PHASE-011)"
    new_concepts: false
    priority: medium
    source_files:
      - orchestrator/planning/__init__.py
    mapping_source: file_wiki_map

  - path: wiki/reference/glossary.md
    archetype: reference
    auto_update: true
    agent_mode: APPLY
    changes:
      - "New terms: Strategist, Atomizer, STRATEGIC_BRIEF"
    new_concepts: true
    priority: medium
    source_files: []
    mapping_source: grep
```

---

## Agent Prompt Template (V3.0)

Each Flash updater receives:

````markdown
## Your Task

Update this wiki page with recent changes. Be surgical.

**Page:** ${PAGE_PATH}
**Archetype:** ${ARCHETYPE}
**Mode:** ${AGENT_MODE}

**Source Code Context:**
Reference these files to ensure documentation matches reality:

```
${SOURCE_FILE_1}
---
${SOURCE_FILE_2}
```

**Changes to incorporate:**
${CHANGES_LIST}

## Rules

1. **Mode-specific behavior:**
   - APPLY: Make edits directly, create diff
   - SUGGEST: Create draft in DRAFTS/ folder, explain proposed changes

2. **3-for-1 / MVD**:
   - NEW_CONCEPT: Apply MVD rule (max 20 lines per concept)
   - MAINTENANCE: Apply 3-for-1 rule (add 1, remove 3)

3. **50-line cap**: If you need more, output NEEDS_HUMAN instead.

4. **Link Integrity**: NEVER delete headers (## or ###). Other pages link to them.

5. **Examples > prose**: Add code/diagrams, not paragraphs.

6. **NO_CHANGES**: If the page already covers this accurately, say so.

7. **Source Truth**: Documentation MUST match the source code provided.

## Output Format

If making edits (APPLY mode):
```yaml
status: UPDATED
mode: APPLY
archetype: ${ARCHETYPE}
lines_added: N
lines_removed: N
headers_preserved: [list of headers you kept]
summary: "One sentence"
```

If creating draft (SUGGEST mode):
```yaml
status: DRAFT_CREATED
mode: SUGGEST
archetype: ${ARCHETYPE}
draft_path: DRAFTS/${FILENAME}.draft
summary: "What changes are proposed"
rationale: "Why these changes are needed"
```

If no changes needed:
```yaml
status: NO_CHANGES
reason: "Page already covers X accurately per source code"
```

If too complex:
```yaml
status: NEEDS_HUMAN
reason: "Exceeds 50-line cap OR requires architectural decision"
summary: "What needs to change"
proposed_sections: [list of sections to update]
```
````

---

## Doc-PR Format

```markdown
## Wiki Sync: ${COMMIT_HASH}

### Summary
- **Auto-updated:** ${N} pages (reference/recipe)
- **Needs review:** ${M} pages (architecture/concept)
- **Coverage:** ${C} modules documented

### Changes

#### Applied (Reference/Recipe)
| Page | Mode | +Lines | -Lines | Summary |
|------|------|--------|--------|---------|
| cli-reference.md | APPLY | 4 | 12 | Added --plan flag |

#### Drafts for Review (Architecture/Concept)
| Page | Draft | Summary |
|------|-------|---------|
| planning-loops.md | [View Draft](DRAFTS/planning-loops.md.draft) | New Strategist/Atomizer sections |

### Labels
- [ ] `auto-merge` - Only Reference/Recipe changes
- [ ] `needs-review` - Architecture/Concept changes present
- [ ] `doctest-failed` - Doc-tests failed (blocks merge)

---
🤖 Generated by wiki-sync V3.0.0
```

---

## Report: WIKI_SYNC_REPORT.md

```markdown
# Wiki Sync Report

**Session:** wiki_sync_20260117_143000
**Phases:** 10, 11, 12, 13
**Pages scanned:** 124
**Pages affected:** 6

## Auto-Updated (APPLY Mode)

| Page | Archetype | +Lines | -Lines | Summary |
|------|-----------|--------|--------|---------|
| cli-reference.md | reference | 4 | 12 | Added --plan |
| glossary.md | reference | 8 | 0 | New terms |

## Drafts Created (SUGGEST Mode)

| Page | Archetype | Draft Location | Summary |
|------|-----------|----------------|---------|
| planning-loops.md | architecture | DRAFTS/planning-loops.md.draft | Strategist/Atomizer |
| daemon.md | architecture | DRAFTS/daemon.md.draft | Watcher updates |

## No Changes Needed

| Page | Reason |
|------|--------|
| queue-json.md | Already documents dependencies field |

## Needs HD Review

| Page | Reason |
|------|--------|
| two-loops.md | Exceeds 50-line cap |

## Coverage Delta

| Module | Old Status | New Status |
|--------|------------|------------|
| orchestrator/wiki/models.py | MISSING | COVERED |
| orchestrator/old_runner.py | COVERED | PENDING_ARCHIVE |

## Link Issues

| File | Issue | Action Required |
|------|-------|-----------------|
| cli-reference.md | Broken #old-section | Update to #new-section |

## Doc-PR

**Branch:** docs/wiki-sync-20260117
**PR:** https://github.com/org/repo/pull/XXX
**Labels:** needs-review

## Rollback

Diffs saved in: .claude/PM/wiki-sync/wiki_sync_20260117_143000/UPDATES/
```

---

## Why This Design

| Question | Answer |
|----------|--------|
| Why archetype-aware? | Architecture docs require human judgment (ADR-016) |
| Why SUGGEST mode for architecture? | Prevent AI from degrading high-level docs |
| Why Doc-PR workflow? | Single review point, atomic changes |
| Why coverage check? | Track documentation completeness |
| Why skip filter? | Prevent infinite loops from wiki commits |
| Why inject source code? | Agents document reality, not assumptions |
| Why 50-line cap? | Large changes need human judgment |

---

## Related Commands

| Command | When to Use |
|---------|-------------|
| `/wiki-audit` | Governance compliance check |
| `/red-team` | Deep audit (zombies, ghosts) |
| `/wiki-sync` | Incremental maintenance after phases |
| `/hc-glass` | Quick code review |

---

## Anti-Patterns

**DON'T:**
- Bypass archetype rules
- Auto-commit architecture changes
- Rewrite entire pages
- Add explanatory paragraphs
- Create new wiki pages without coverage entry
- Invent changes when page is current

**DO:**
- Respect archetype boundaries
- Create drafts for architecture/concept
- Delete redundant content first
- Add mermaid diagrams
- Update source_hash in headers
- Output NO_CHANGES when appropriate

---

**V3.0.0** | ADR-016 compliant: archetype awareness, coverage check, Doc-PR workflow
