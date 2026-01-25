# /hc-init - Initialize H-Claude Project

Initialize a new project with the H-Claude framework (V0.4.0+).

---

## Agent Todo List

**Use TodoWrite immediately with these items:**

```
1. Confirm target folder and check prerequisites
2. Setup folder structure (Factory folders)
3. Copy Orchestrator engine and requirements
4. Initialize infrastructure files (CLAUDE.md, .gitignore, context.yaml)
5. Phase 2: Discovery Interview (Identity, Purpose, Vision, Goals, Constraints, Non-Goals)
6. Phase 3: Finalize (Generate NORTHSTAR.md, Update context.yaml, Update CLAUDE.md)
7. Suggest next steps (/think-tank --roadmap)
```

Mark each todo as you complete it. Update documents as the user provides information.

---

## Configuration

```yaml
H_CLAUDE_TEMPLATE: ~/.claude/H-Claude
```

**Dev override:** If `$HC_TEMPLATE` env var is set, use that instead.

---

## Workflow

### Phase 1: Setup

1. **Confirm target folder:**
   - Use current working directory by default, or the provided argument.
   - Confirm with user before proceeding.

2. **Check prerequisites:**
   - Target folder exists (or create it).
   - Target folder is a git repo (or offer to `git init`).
   - If `.claude/` exists, warn the user: "Existing .claude folder detected. SSoT documents will be preserved, but infrastructure files will be updated."

3. **Copy template structure:**
   ```bash
   TEMPLATE="${HC_TEMPLATE:-$HOME/.claude/H-Claude}"
   TARGET="." # Default to current dir if no arg

   # 1. Create base .claude folder
   mkdir -p "$TARGET/.claude"

   # 2. Copy Factory infrastructure (commands, agents, skills, etc.)
   for dir in commands agents templates skills docs scripts examples hooks; do
     if [ -d "$TEMPLATE/.claude/$dir" ]; then
       cp -r "$TEMPLATE/.claude/$dir" "$TARGET/.claude/"
     fi
   done

   # 3. Setup PM structure
   # Note: {SSoT/ADRs,SSoT/UserStories,SSoT/Specs,GIT,HC-LOG,TEMP,think-tank,hc-glass,red-team}
   mkdir -p "$TARGET/.claude/PM/SSoT/ADRs"
   mkdir -p "$TARGET/.claude/PM/SSoT/UserStories"
   mkdir -p "$TARGET/.claude/PM/SSoT/Specs"
   mkdir -p "$TARGET/.claude/PM/GIT"
   mkdir -p "$TARGET/.claude/PM/HC-LOG"
   mkdir -p "$TARGET/.claude/PM/TEMP"
   mkdir -p "$TARGET/.claude/PM/think-tank"
   mkdir -p "$TARGET/.claude/PM/hc-glass"
   mkdir -p "$TARGET/.claude/PM/red-team"

   # 4. Copy SSoT templates/infrastructure (preserve existing if any)
   cp -n "$TEMPLATE/.claude/PM/SSoT/AGENT_ROLES.md" "$TARGET/.claude/PM/SSoT/" 2>/dev/null || true
   cp -n "$TEMPLATE/.claude/PM/SSoT/HD_INTERFACE.md" "$TARGET/.claude/PM/SSoT/" 2>/dev/null || true
   cp -n "$TEMPLATE/.claude/PM/SSoT/roadmap-view.md" "$TARGET/.claude/PM/SSoT/" 2>/dev/null || true

   # 5. Copy Orchestrator Engine (The Factory)
   if [ -d "$TEMPLATE/orchestrator" ]; then
     cp -r "$TEMPLATE/orchestrator" "$TARGET/"
     cp "$TEMPLATE/requirements.txt" "$TARGET/" 2>/dev/null || true
   fi

   # 6. Initialize Example Files
   cp "$TEMPLATE/.claude/context.yaml.example" "$TARGET/.claude/context.yaml"
   cp -n "$TEMPLATE/CHANGELOG.md" "$TARGET/.claude/PM/CHANGELOG.md" 2>/dev/null || true
   # If CHANGELOG.md doesn't exist in template root, create a placeholder
   [ ! -f "$TARGET/.claude/PM/CHANGELOG.md" ] && echo "# Changelog" > "$TARGET/.claude/PM/CHANGELOG.md"

   # 7. Initialize GIT protocols from examples
   cp "$TEMPLATE/.claude/PM/GIT/GIT_PLAN.md.example" "$TARGET/.claude/PM/GIT/GIT_PLAN.md" 2>/dev/null || true
   cp "$TEMPLATE/.claude/PM/GIT/PROTOCOLS.md.example" "$TARGET/.claude/PM/GIT/PROTOCOLS.md" 2>/dev/null || true
   cp "$TEMPLATE/.claude/PM/GIT/REFERENCE_GUIDE.md" "$TARGET/.claude/PM/GIT/" 2>/dev/null || true

   # 8. Initialize HC-LOG files from examples
   cp "$TEMPLATE/.claude/PM/HC-LOG/HC-FAILURES.md.example" "$TARGET/.claude/PM/HC-LOG/HC-FAILURES.md" 2>/dev/null || true
   cp "$TEMPLATE/.claude/PM/HC-LOG/USER-PREFERENCES.md.example" "$TARGET/.claude/PM/HC-LOG/USER-PREFERENCES.md" 2>/dev/null || true
   ```

4. **Initialize Root Files:**

   **CLAUDE.md:**
   ```bash
   cp "$TEMPLATE/.claude/examples/CLAUDE.md.example" "$TARGET/CLAUDE.md"
   ```

   **.gitignore:**
   Append H-Claude patterns if .gitignore exists, else create:
   ```bash
   cat >> "$TARGET/.gitignore" << 'EOF'

   # H-Claude (Factory)
   .claude/context.yaml
   .claude/PM/CHANGELOG.md
   .claude/PM/BACKLOG.yaml
   .claude/PM/TEMP/
   .claude/PM/think-tank/*/
   .claude/PM/hc-glass/*/
   .claude/PM/red-team/*/
   .claude/PM/SSoT/ADRs/ADR-*.md
   .claude/PM/SSoT/UserStories/US-*.md
   .claude/PM/HC-LOG/*.md
   .claude/PM/GIT/GIT_PLAN.md
   .claude/PM/GIT/PROTOCOLS.md
   queue.json
   EOF
   ```

---

### Phase 2: Discovery Interview

Guide the user through a natural conversation to extract project "soul".

**Discovery Points (prompt one by one or in small groups):**

1. **Project Identity:** Name and one-line description.
2. **Purpose:** What problem does this solve? Who is it for?
3. **Vision:** What does success look like? What value is provided when complete?
4. **Goals:** 3-5 key features or capabilities.
5. **Constraints:** Technical (language/framework) or scope limitations.
6. **Non-Goals:** What is explicitly out of scope? What are we deferring?

---

### Phase 3: Finalize

1. **Draft NORTHSTAR.md** in `$TARGET/.claude/PM/SSoT/NORTHSTAR.md`:

```markdown
# Project NORTHSTAR: [Project Name]

**The guiding document for all agents working on this project.**

---

## Purpose

[Paragraph based on Discovery: Purpose]

---

## Vision

[Paragraph based on Discovery: Vision]

---

## Goals

[List based on Discovery: Goals]

---

## Constraints

[List based on Discovery: Constraints]

---

## Non-Goals

[List based on Discovery: Non-Goals]

---

## Quality Standards

| Aspect | Standard |
|--------|----------|
| Documentation | Clear, concise, actionable |
| TDD | Red-Green-Refactor with coverage |
| Decisions | Documented as ADRs |
| Changes | Logged in CHANGELOG.md |

---

## Activated Work

<!-- 
Pattern: - [ ] Title → [ID](Path)
Unchecked [ ] = Activated (ready for Orchestrator)
Checked [x] = Complete
-->

- [ ] Initial project roadmap → [ROADMAP](ROADMAP.yaml)
```

2. **Update CLAUDE.md:**
   - Replace `[PROJECT_NAME]` placeholder.
   - Insert technical constraints discovered.

3. **Update context.yaml:**
   - Fill in `project` section (name, description, type).
   - Set `focus.current_objective` to "Project initialized - ready for roadmap".
   - Log initialization in `recent_actions`.

4. **Initialize ROADMAP.yaml:**
   - Use `$TEMPLATE/.claude/PM/SSoT/ROADMAP.yaml` if it exists.
   - Update project name/description in the file.

---

### Next Steps

- Suggest running `/think-tank --roadmap` to define development phases.
- Suggest installing python dependencies: `pip install -r requirements.txt`.
- Mention proxies: `start-proxies.sh` must be running for advanced features.
