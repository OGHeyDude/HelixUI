# /hc-update - Update H-Claude Framework

Update framework files from the H-Claude template while preserving project-specific SSoT documents and configurations.

---

## Agent Todo List

**Use TodoWrite immediately with these items:**

```
1. Confirm template availability (~/.claude/H-Claude) and project state
2. Create backup of current framework files in .claude/PM/TEMP/
3. Perform dry-run to show diff summary of pending changes
4. Update framework folders (commands, agents, templates, scripts, skills, lib, docs)
5. Update PM infrastructure (AGENT_ROLES.md, index files)
6. Verify update and log in CHANGELOG.md
```

Mark each todo as you complete it.

---

## Configuration

```yaml
H_CLAUDE_TEMPLATE: ~/.claude/H-Claude
PRESERVE:
  - .claude/PM/SSoT/NORTHSTAR.md
  - .claude/PM/SSoT/ROADMAP.yaml
  - .claude/PM/SSoT/ADRs/*
  - .claude/PM/SSoT/UserStories/*
  - .claude/PM/CHANGELOG.md
  - .claude/context.yaml
  - CLAUDE.md
UPDATE_DIRS:
  - commands
  - agents
  - templates
  - scripts
  - skills
  - lib
  - docs
  - examples
```

**Dev override:** If `$HC_TEMPLATE` env var is set, use that instead.

---

## Workflow

### Phase 1: Pre-flight & Backup

1. **Verify Template:**
   ```bash
   TEMPLATE="${HC_TEMPLATE:-$HOME/.claude/H-Claude}"
   if [ ! -d "$TEMPLATE/.claude" ]; then
     echo "ERROR: Template not found at $TEMPLATE"
     exit 1
   fi
   ```

2. **Verify Project:**
   Confirm `.claude/PM` exists to ensure this is an H-Claude project.

3. **Create Backup:**
   ```bash
   BACKUP_DIR=".claude/PM/TEMP/hc-update-backup-$(date +%Y%m%d-%H%M%S)"
   mkdir -p "$BACKUP_DIR"
   for dir in commands agents templates scripts skills lib docs examples; do
     [ -d ".claude/$dir" ] && cp -r ".claude/$dir" "$BACKUP_DIR/"
   done
   ```

### Phase 2: Diff Summary

If `--dry-run` is specified, or as a mandatory step before execution:
1. **Generate Diff:**
   Compare `.claude/` in current project with `.claude/` in template, excluding preserved paths.
   ```bash
   diff -rq --exclude="PM" --exclude="context.yaml" "$TEMPLATE/.claude" ".claude"
   ```

### Phase 3: Execution

1. **Update Framework Folders:**
   For each directory in `UPDATE_DIRS`:
   ```bash
   rm -rf ".claude/$dir"
   cp -r "$TEMPLATE/.claude/$dir" ".claude/"
   ```

2. **Update Hooks:**
   Update existing hooks, add new ones as `.disabled`.
   ```bash
   for hook in "$TEMPLATE/.claude/hooks/"*.sh; do
     hookname=$(basename "$hook")
     if [ -f ".claude/hooks/$hookname" ]; then
       cp "$hook" ".claude/hooks/$hookname"
     elif [ ! -f ".claude/hooks/${hookname}.disabled" ]; then
       cp "$hook" ".claude/hooks/${hookname}.disabled"
     fi
   done
   ```

3. **Update PM Infrastructure:**
   ```bash
   cp "$TEMPLATE/.claude/PM/SSoT/AGENT_ROLES.md" ".claude/PM/SSoT/"
   cp "$TEMPLATE/.claude/PM/SSoT/HD_INTERFACE.md" ".claude/PM/SSoT/"
   # Update index files in PM subfolders if they exist in template
   ```

4. **Update CLAUDE.md (Merge):**
   Update framework-specific sections (Identity, Loops, Skills, Commands) while preserving project-specific custom sections.

### Phase 4: Finalize

1. **Verify:**
   Check that commands work (e.g., `/hc-sys --version`).

2. **Log Change:**
   Add entry to `.claude/PM/CHANGELOG.md` detailing the update from version X to Y.

3. **Cleanup:**
   Advise user to delete backup after verification: `rm -rf .claude/PM/TEMP/hc-update-backup-*`

---

## Usage

```bash
/hc-update           # Execute update with backup
/hc-update --dry-run # Show what would change without applying
```