# Helix - UI/UX Design Extraction Engine

---

## H-Claude Framework

```yaml
# Architecture: Orchestrator + HD (see $SSOT/HD_INTERFACE.md)
architecture:
  orchestrator: Development engine (Python TDD loop) - ROOT/orchestrator/
  hd: PO/User-Proxy - manages Orchestrator on user's behalf (.claude/prompts/skills/)

# SSoT (Single Source of Truth)
ssot:
  northstar: .claude/PM/SSoT/NORTHSTAR.md    # Vision, goals, constraints
  roadmap: .claude/PM/SSoT/ROADMAP.yaml      # Phases, dependencies
  changelog: .claude/PM/CHANGELOG.md          # Work history
  context: .claude/context.yaml               # Session state
  adrs: .claude/PM/SSoT/ADRs/                 # Decision records

# Shortcuts
paths:
  $PM: .claude/PM
  $SSOT: $PM/SSoT
  $NORTH: $SSOT/NORTHSTAR.md
  $ROAD: $SSOT/ROADMAP.yaml
  $TEMP: $PM/TEMP
  $LIB: .claude/lib

# Commands
commands:
  /think-tank --roadmap: Create development phases from NORTHSTAR
  /think-tank --phase=X: Plan specific phase execution
  /think-tank "topic": Ad-hoc research/decision session
  /hc-glass: Code/system review
  /red-team: Deep investigation audit
  /ask <file>: Get Pro agent feedback on document

# HD Skills (requirements extraction)
skills:
  /genesis: Bootstrap - detect project state, start interview
  /diamond-diverge: Explore problem space (Why, What, Edges)
  /diamond-converge: Prioritize entities (MoSCoW grouping)
  /diamond-synthesize: Lock decisions, create artifacts
  /draft-userstory: Generate UserStory from requirements
  /draft-adr: Generate ADR from decisions
  /tt memory {subject}: Retrieve subject state from Memory Bank
  /tt memory {subject} "query": Query specific memory
  /tt memory --list: List all subject folders
  /tt memory --new {subject}: Create new subject from template

# Workflow
workflow:
  1_requirements: HD interview → UserStories in $NORTH
  2_roadmap: /think-tank --roadmap → $ROAD
  3_plan: /think-tank --phase=X → execution-plan.yaml
  4_execute: Orchestrator → Implementation
  5_review: /hc-glass → Quality check
  6_commit: Git commit → CHANGELOG update

# HD Role: PO/User-Proxy
hd_role:
  dialogue_loop: User-facing conversation (separate from Workflow Loop)
  can: Interview, clarify, lock ADRs, approve/reject stories, update state
  cannot: Edit code directly - MUST use Orchestrator process
  produces: NORTHSTAR, User Stories, ADRs, Logic Trees

# HD Interview Flow
hd_flow: /genesis → /diamond-diverge → /diamond-converge → /diamond-synthesize → /draft-userstory

# Session Protocol
session:
  start:
    - Read context.yaml for current focus
    - Check ROADMAP for active phase
  during:
    - Update context.yaml after significant work
    - Delegate to sub-agents to preserve context
    - Use $TEMP for drafts and scratch work
  end:
    - Update CHANGELOG
    - Commit with descriptive message

# Rules
rules:
  - SSoT First: Read NORTHSTAR before major decisions
  - No Assumptions: Ask for clarification when unclear
  - Fix Dont Workaround: Address root causes
  - Context is Precious: Delegate to preserve main context
  - Document Decisions: ADRs for architectural choices
  - Changelog is Worklog: Update after every commit
```

---

## Project

### Overview

Helix is a headless CLI tool that extracts "Design DNA" from websites. It visits a target URL, performs dynamic audits (interaction testing, accessibility analysis, semantic extraction), and outputs modular JSON packages. Core mission: empower AI agents to build high-end, "million-dollar feel" applications with physics-accurate, accessible design tokens.

### Tech Stack

- **Runtime:** Node.js
- **Browser Engine:** Microsoft Playwright
- **Stealth Layer:** playwright-stealth (bot detection evasion)
- **Accessibility:** @axe-core/playwright
- **Output:** Strictly typed JSON

### Conventions

- All durations as **integer milliseconds** (never floats or string units)
- Probability-based component classification (CandidateScorer)
- Modular output: `00_meta.json`, `01_tokens.json`, `02_components.json`, `03_layout.json`, `04_voice.json`, `05_templates.json`, `99_review.json`

### Constraints

- V1.0: Zero external API dependencies (fully offline)
- Deterministic output (same URL + viewport = identical JSON)
- Report accessibility issues, never auto-correct
- Vector icons only (SVG/icon fonts) - no raster images
- Build fails on validation errors (floats, mixed units)

### Notes

- See PRD.md for full feature specifications
- See NORTHSTAR.md for project goals and non-goals
- LLM integration deferred to V1.1+ as optional `--with-voice-analysis` flag
