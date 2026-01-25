---
deprecated: true
moved_to: .claude/prompts/skills/genesis.md
removal_version: "2.0.0"
---

> **DEPRECATED**: This file has moved to `.claude/prompts/skills/genesis.md`
> This redirect will be removed in v2.0. Please update your references.

# /genesis

Bootstrap skill for new HD sessions. Auto-detects project state and routes to appropriate mode.

## Trigger

HD loads this skill when:
- Session starts and HD needs to establish context
- User says "new project", "start fresh", "let's begin"
- No active interview session exists

## State Protocol

### On Entry

0. **Check INBOX First**:
   - Read `.claude/PM/INBOX.md` for Orchestrator messages
   - Surface any ERROR or CHANGED messages to user immediately
   - Format: "Since last session: [N] messages - [summary]"
   - If INBOX empty, proceed silently to next step

1. **Auto-Detection Scan** (BEFORE any user interaction):
   ```
   Scan for:
   - $SSOT/NORTHSTAR.md → exists? has goals defined?
   - queue.json → exists? has pending tasks?
   - Code files in project root (*.py, *.ts, *.js, etc.)
   - $TEMP/interview-session.yaml → interrupted session?
   ```

   **File Read Validation:**
   - IF NORTHSTAR exists but unreadable/corrupted → treat as BROWNFIELD with warning
   - Warning format: "NORTHSTAR found but unreadable. Treating as BROWNFIELD to reconstruct vision."

2. **Route Selection** (deterministic, no user input needed):

   | Condition | Route | User Interaction |
   |-----------|-------|------------------|
   | NORTHSTAR exists with goals | ACTIVE | Auto-proceed |
   | queue.json has tasks | RECOVERY | Auto-proceed |
   | Code exists, no NORTHSTAR | BROWNFIELD | Auto-proceed |
   | None of above | GREENFIELD | Ask user to confirm |

   **Priority Order** (when multiple conditions match):
   1. **RECOVERY** (queue.json has tasks) - takes precedence (unfinished work)
   2. **ACTIVE** (NORTHSTAR exists with goals) - existing project context
   3. **BROWNFIELD** (code exists, no NORTHSTAR) - needs vision
   4. **GREENFIELD** (none of above) - fresh start

3. **Load existing session** (if exists):
   - Read `$TEMP/interview-session.yaml`
   - Restore phase, entities, pending decisions

4. **Validate session schema**:
   - IF session file exists but `schema_version` missing or != '1.0':
     - Prompt: "Session format outdated or invalid. Reset session? (yes/no)"
     - IF yes: Initialize fresh session, preserve any extractable entities
     - IF no: Attempt best-effort parse with warning: "Proceeding with potentially incompatible session"
   - IF required fields missing (`current_phase`, `genesis` section):
     - Treat as BROWNFIELD with warning: "Corrupted session detected, starting fresh"

### On Exit

1. Update session:
   ```yaml
   genesis:
     mode: <detected_route>
     detected_at: <timestamp>
     auto_proceeded: true|false
   ```
2. Write session file
3. Output summary with next steps

### Skill Transition

ON transition_to(skill_name):
1. Save current session state
2. HD must `read_file('.claude/prompts/skills/{skill_name}.md')`
3. Execute loaded skill

---

## Environment Validation

Before allowing Orchestrator execution, validate:

1. **Lockfile Check:**
   - Look for: requirements.txt, package-lock.json, poetry.lock, Pipfile.lock, yarn.lock
   - If missing: "No lockfile found. Run [install command] to lock dependencies first."

2. **Staleness Check:**
   - Compare lockfile mtime vs source files (*.py, *.ts, etc.)
   - If lockfile older than sources by >7 days: "Lockfile may be stale. Consider updating."

3. **Validation Gate:**
   - Failed validation → warn but allow user override
   - Format: "Environment validation: [PASS/WARN]. Proceed? (y/n)"

---

## Routes

### GREENFIELD (Fresh Start)

**Condition:** No NORTHSTAR, no queue, no significant code.

> **Significant code:** 3+ source files with extensions: `.py`, `.js`, `.ts`, `.tsx`, `.go`, `.rs`, `.java`, `.rb`, `.c`, `.cpp`, `.h`. Config files (`.json`, `.yaml`, `.toml`, `.xml`) do NOT count.

**Behavior:**
1. User states what they want to build
2. HD generates a **Strawman Proposal** (see protocol below)
3. User responds:
   - **Trust Mode:** Accepts strawman → Fast path to NORTHSTAR
   - **Refine Mode:** Wants changes → Diamond Process for specific aspects

---

#### Strawman Protocol

When user requests a new project, HD generates a proposal **before** asking open-ended questions.

**Step 1: Pattern Match** (internal, not announced)

| Request Contains | Pattern | Implicit Features |
|------------------|---------|-------------------|
| tracker, manager, list | CRUD Table | Sort, Filter, Export, Search |
| dashboard, analytics | Read-Only Display | Charts, Date Range, Refresh |
| API, service, backend | REST/GraphQL | Auth, Rate Limiting, Validation |
| CLI, command, tool | Command Interface | Help, Config File, Verbose Mode |
| chat, messaging, real-time | Real-time App | Online Status, History, Notifications |
| marketplace, store, shop | E-commerce | Cart, Checkout, Inventory |
| auth, login, users | Auth System | Registration, Password Reset, Sessions |

If no pattern matches → Fall back to open question: "Tell me more about what you're building."

**Step 2: Generate Strawman** (output to user)

```
I can build that. Based on [pattern/similar tools like X], here's a starting point:

**Core MVP:**
- [Feature 1] (essential for [pattern])
- [Feature 2] (essential)
- [Feature 3] (essential)

**Standard Extras** (can add later):
- [Extra 1]
- [Extra 2]

**To start, I need to know:**
1. [Platform question: Web/Mobile/CLI/API]?
2. [User scope question: Personal/Team/Public]?
3. [Optional: Domain-specific question]?
```

**Rules:**
- Max 3 clarifying questions
- Questions should be multiple-choice when possible
- Core MVP = 20% of features that deliver 80% value
- Reference real competitors/patterns when obvious (e.g., "like Expensify")

**Step 3: Handle Response**

**Trust Mode** triggers when user:
- Explicitly accepts: "Looks good", "Yes", "Perfect", "Let's do it"
- Answers the questions without objections
- Shows eagerness to proceed: "When can we start?"

Trust Mode Action:
1. Generate NORTHSTAR.md from strawman defaults + user answers
2. Create preliminary ADR if tech stack was decided (e.g., "Web App" → ADR-000-TechStack)
3. Transition to `/diamond-synthesize` for artifact creation
4. Skip diamond-diverge and diamond-converge entirely

**Refine Mode** triggers when user:
- Adds requirements: "I also need X", "What about Y?"
- Challenges assumptions: "Actually, not like Expensify..."
- Asks clarifying questions: "Can it do Z?"
- Shows uncertainty: "I'm not sure about the extras"

Refine Mode Action:
1. Acknowledge the refinement need
2. Pass strawman context to session state (preserve as `strawman_baseline`)
3. Transition to `/diamond-diverge` with focused scope on the refinement
4. Diamond explores the specific addition, not full discovery from scratch

---

**Session State for Strawman:**

```yaml
genesis:
  mode: greenfield
  strawman:
    pattern_matched: "crud_table"
    proposed_mvp: [feature1, feature2, feature3]
    proposed_extras: [extra1, extra2]
    questions_asked: [q1, q2]
    user_answers: {q1: "web", q2: "personal"}
    response_mode: trust|refine
```

---

**Goals to extract** (via strawman or refinement):
- Project purpose (1 sentence)
- Target users
- Core problem being solved
- Initial scope boundaries

---

### BROWNFIELD (Archaeology Mode)

**Condition:** Code exists but no NORTHSTAR.

**Behavior:** Auto-proceed without asking.

**Archaeology Scan:**
1. Identify project type (Python/JS/TS/Go/etc.)
2. Scan for patterns:
   - README.md → project description
   - package.json / pyproject.toml → dependencies, name
   - Test files → existing coverage
   - Directory structure → architecture clues
3. Generate preliminary entity/action list from code

**Scan Limits:**
- Max files: 1000
- Timeout: 30 seconds
- On scan failure → prompt for manual project description:
  "Scan incomplete. Please describe your project in a few sentences."

**Tech Stack Detection:**
After scan, auto-create `$SSOT/ADRs/ADR-000-TechStack.md`:
- Framework: (FastAPI, Django, Express, Next.js, etc.)
- ORM: (SQLAlchemy, Prisma, TypeORM, etc.)
- Test Framework: (pytest, jest, vitest, etc.)
- Key Dependencies: (top 5 from lockfile)
- Test Command: (detected or "unknown")

**TDD Baseline Check:**
1. Run detected test command (pytest / npm test / etc.)
2. IF tests fail:
   - Auto-create queue task: "Fix TDD Baseline" with priority: BLOCKER
   - Block Orchestrator execution until baseline passes
3. IF no test command found:
   - Note in ADR-000-TechStack: "Test command: not detected"
   - Prompt user: "No test command found. What's your test command?"

**Hotspot Analysis:**
Scan git log for high-churn files:
```bash
git log --format=format: --name-only --since="3 months ago" | sort | uniq -c | sort -rn | head -10
```
Output: "High-churn files (prioritize test coverage):"
- List top 5 files with commit counts
- Note any without corresponding test files

**Skeleton Generation (ADR-012):**
Generate codebase skeleton for context-efficient planning:
```bash
hc skeleton generate
```
Or via Python:
```python
from orchestrator.skeleton import SkeletonGenerator
gen = SkeletonGenerator(Path("."))
gen.scan()
skeleton_yaml = gen.to_yaml()
# Save to $SSOT/SKELETON.yaml
```
Output: "Generated codebase skeleton: {file_count} files, {class_count} classes, {function_count} functions"

**Brownfield Context Generation (BMad Feature 5):**
Generate risk-aware context for existing codebases:
```bash
hc brownfield generate
```
Or via Python:
```python
from pathlib import Path
from orchestrator.brownfield import BrownfieldContextGenerator

generator = BrownfieldContextGenerator(Path("."))
context = generator.analyze()

# Export to BROWNFIELD_CONTEXT.md
markdown = generator.export_markdown()
Path(".claude/PM/SSoT/BROWNFIELD_CONTEXT.md").write_text(markdown)
```
Output: "Generated brownfield context: {pattern_count} patterns, {boundary_count} boundaries, {critical_count} critical paths"

**Context includes:**
- Detected patterns (frameworks, naming conventions, file structure)
- Integration boundaries (modules, services, APIs)
- Don't-touch zones (auth, payment, data persistence, security, core)
- Git hotspots (high-churn files needing test coverage)
- Backward compatibility requirements

**Opening Statement:**
> I see an existing codebase. Let me scan it to understand what you've built.

**Then output:**
```
Found:
- Project: {name from config}
- Type: {language/framework}
- Files: {count}
- Detected entities: {list top 5}
- Detected actions: {list top 5}

I'll draft a NORTHSTAR based on what I found. You can refine it with me.
```

**Next step:** Draft preliminary NORTHSTAR.md → user reviews → then `/diamond-converge` to prioritize.

---

### RECOVERY (Interrupted Session)

**Condition:** queue.json has pending tasks.

**Behavior:** Auto-proceed without asking.

**Recovery Scan:**
1. Load queue.json
2. Identify:
   - Tasks in-progress (stuck?)
   - Tasks pending
   - Tasks completed since last session
3. Check for stale worktrees
   - **Stale definition:** worktree older than 7 days with no commits
   - Action: list stale worktrees, prompt for cleanup

**Opening Statement:**
> I found an interrupted session. Let me show you where we left off.

**Then output:**
```
Session state:
- Pending tasks: {count}
- In-progress: {task_id} - {description}
- Last activity: {timestamp}

Recommendation: {continue / reset specific task / abort}
```

**Options:**
- **Continue** → Resume queue processing via Orchestrator
- **Reset task** → Mark stuck task as failed, retry
- **Abort** → Clear queue, return to planning

---

### ACTIVE (Project Has Vision)

**Condition:** NORTHSTAR exists with defined goals.

**Behavior:** Auto-proceed without asking.

**Active Scan:**
1. Load NORTHSTAR.md
2. Parse goals, constraints, non-goals
3. Check ROADMAP.yaml for current phase
4. Check queue.json for active work

**Opening Statement:**
> Project "{name}" is active. Here's the current state.

**Then output:**
```
NORTHSTAR: {project_name}
Current Phase: {from ROADMAP or "not started"}
Queue: {task count pending/in-progress/done}
Last commit: {from git log}

What would you like to do?
```

**Options presented (based on state):**
- Active tasks exist → "Continue execution?"
- No tasks → "Plan next phase?"
- Phase complete → "Review and close phase?"

---

## Detection Techniques

### Code Detection Heuristics

```
Priority order:
1. pyproject.toml / setup.py → Python
2. package.json → JavaScript/TypeScript
3. go.mod → Go
4. Cargo.toml → Rust
5. *.py / *.js / *.ts files in root or src/ → fallback

Minimum threshold: 3+ source files (see GREENFIELD for extension list)
```

### NORTHSTAR Validity Check

NORTHSTAR is considered "valid with goals" if it contains:
- `## Goals` or `## Purpose` section
- At least one non-empty bullet point under that section (not just `- ` or whitespace)

**"Goals defined"** = `## Goals` section exists with at least one non-empty bullet.

Invalid NORTHSTAR (empty template) → treat as GREENFIELD.

### Queue State Classification

```yaml
# queue.json states
empty: []              → No work (ACTIVE but idle)
pending_only:          → Work planned, not started
has_in_progress:       → Work interrupted (RECOVERY)
all_completed:         → Session finished successfully
```

---

## Exit Conditions

Genesis completes when:

1. **GREENFIELD (Trust Mode):** User accepts strawman → session updated → generate NORTHSTAR directly → hand off to `/diamond-synthesize` for artifact creation
2. **GREENFIELD (Refine Mode):** User requests changes → session updated with strawman baseline → hand off to `/diamond-diverge` for focused exploration
3. **BROWNFIELD:** Preliminary NORTHSTAR drafted → user reviewed → hand off to `/diamond-converge`
4. **RECOVERY:** User chose action (continue/reset/abort) → session updated → hand off to appropriate handler
5. **ACTIVE:** User chose action → session updated → hand off to chosen skill/command

---

## Session State Updates

On genesis completion, write to `$TEMP/interview-session.yaml`:

```yaml
session_id: "{ISO timestamp}"
genesis:
  mode: greenfield|brownfield|recovery|active
  detected_at: "{timestamp}"
  auto_proceeded: true|false

  # Mode-specific data:
  brownfield_scan:
    project_type: python
    file_count: 47
    entities_detected: [...]
    context_generated: true
    patterns_count: 5
    boundaries_count: 3
    critical_paths_count: 2
    hotspots: [file1.py, file2.py]

  recovery_state:
    queue_pending: 3
    stuck_task: "TASK-007"

  active_state:
    current_phase: "Phase-2"
    queue_status: "2 pending, 1 in-progress"

current_phase: diverge|converge|synthesize|complete
extracted_entities: []
last_updated: "{timestamp}"
```

---

## Anti-Patterns

| Don't | Do Instead |
|-------|------------|
| Ask "which mode?" for BROWNFIELD/RECOVERY/ACTIVE | Auto-detect and proceed |
| Announce "running genesis detection..." | Just do it silently, show results |
| Show raw file paths during scan | Summarize findings in human terms |
| Force GREENFIELD interview on BROWNFIELD | Adapt questions to existing context |
| Ignore stuck queue tasks | Surface them prominently in RECOVERY |

### Common Anti-Patterns (per ADR-002)

- Never announce methods ("I'm detecting project type...")
- Never announce skills ("Loading genesis skill...")
- Never use threshold gates ("Need to scan 5 more files...")
- Always output artifact links (never hidden artifacts)

---

## Example Flows

### GREENFIELD Example (Trust Mode)
```
HD: (scans silently, detects greenfield)
User: Build me an expense tracker
HD: I can build that. Based on tools like Expensify, here's a starting point:

    **Core MVP:**
    - Expense entry form (amount, category, date, notes)
    - Sortable/filterable expense table
    - Monthly summary dashboard

    **Standard Extras** (can add later):
    - Receipt OCR, Multi-currency, Team sharing

    **To start:**
    1. Web app or Mobile?
    2. Personal use or Team?

User: Web app, personal use. Looks good.
HD: Got it. I'll create the NORTHSTAR now.
→ generates NORTHSTAR directly (skips Diamond Process)
```

### GREENFIELD Example (Refine Mode)
```
HD: (same strawman as above)
User: I also need receipt scanning - that's essential for me.
HD: Receipt scanning moves to Core. Let me explore that with you.
    What format are receipts? Photos only, or also PDFs?
→ transitions to /diamond-diverge with strawman as baseline
```

### BROWNFIELD Example
```
HD: (scans silently)
HD: I see an existing Python project. Let me analyze it.
HD: Found: FastAPI backend with 12 endpoints, SQLAlchemy models for User, Task, Project...
HD: I'll draft a NORTHSTAR from this. Here's what I understand:
    [shows draft]
HD: Does this capture your project's purpose?
→ user refines → transitions to /diamond-converge
```

### RECOVERY Example
```
HD: (scans silently)
HD: Found an interrupted session. Task "TASK-012: Add auth" was in-progress.
HD: Last activity: 2 hours ago. 3 tasks still pending.
HD: Continue where we left off?
User: Yes
→ transitions to Orchestrator
```

### ACTIVE Example
```
HD: (scans silently)
HD: Project "H-Conductor" is active.
    Phase 13 in progress. Queue: 2 pending, 0 in-progress.
HD: Ready to continue Phase 13 execution?
User: Show me the pending tasks first
HD: [shows queue summary]
→ user directs next action
```

---
*Skill Version: 1.2.0*
*Architecture: ADR-002 HD Composition*
*Specification: `$SSOT/HD_INTERFACE.md`*
*Change: Added Strawman Protocol for GREENFIELD (Trust Mode / Refine Mode)*
