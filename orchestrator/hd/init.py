"""Project initialization command for H-Claude.

Bootstraps a new project with the H-Claude two-loop architecture:
- Creates .claude/ directory structure
- Copies template files (NORTHSTAR, ROADMAP, context.yaml)
- Sets up prompts and agents
- Validates HC-Proxies availability

Usage:
    hc init                    # Interactive bootstrap
    hc init --minimal          # Minimal setup (SSoT only)
    hc init --force            # Overwrite existing files
"""

import shutil
import sys
from pathlib import Path
from typing import Optional

# Template source - relative to package installation
PACKAGE_ROOT = Path(__file__).parent.parent.parent
EXAMPLES_DIR = PACKAGE_ROOT / ".claude" / "examples"
PROMPTS_DIR = PACKAGE_ROOT / ".claude" / "prompts"
COMMANDS_DIR = PACKAGE_ROOT / ".claude" / "commands"


def _supports_color() -> bool:
    """Check if terminal supports color output."""
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _green(text: str) -> str:
    return f"\033[32m{text}\033[0m" if _supports_color() else text


def _yellow(text: str) -> str:
    return f"\033[33m{text}\033[0m" if _supports_color() else text


def _red(text: str) -> str:
    return f"\033[31m{text}\033[0m" if _supports_color() else text


def _dim(text: str) -> str:
    return f"\033[2m{text}\033[0m" if _supports_color() else text


def _create_directory(path: Path, dry_run: bool = False) -> bool:
    """Create directory if it doesn't exist."""
    if path.exists():
        return False
    if not dry_run:
        path.mkdir(parents=True, exist_ok=True)
    return True


def _copy_template(src: Path, dst: Path, force: bool = False, dry_run: bool = False) -> str:
    """Copy template file to destination.

    Returns:
        Status string: 'created', 'skipped', 'overwritten', or 'error'
    """
    if not src.exists():
        return "error:source_not_found"

    if dst.exists() and not force:
        return "skipped"

    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    return "overwritten" if dst.exists() else "created"


def _copy_directory(src: Path, dst: Path, force: bool = False, dry_run: bool = False) -> dict:
    """Recursively copy directory contents.

    Returns:
        Dict with counts: {'created': N, 'skipped': N, 'overwritten': N}
    """
    counts = {"created": 0, "skipped": 0, "overwritten": 0, "errors": 0}

    if not src.exists():
        return counts

    for src_file in src.rglob("*"):
        if src_file.is_dir():
            continue

        rel_path = src_file.relative_to(src)
        dst_file = dst / rel_path

        status = _copy_template(src_file, dst_file, force=force, dry_run=dry_run)
        if status in counts:
            counts[status] += 1
        elif status.startswith("error"):
            counts["errors"] += 1

    return counts


def check_proxies() -> dict:
    """Check if HC-Proxies are available."""
    import httpx

    proxies = {
        "flash": 2412,
        "pro": 2411,
        "opus": 2410,
    }

    results = {}
    for name, port in proxies.items():
        try:
            resp = httpx.get(f"http://localhost:{port}/health", timeout=2.0)
            results[name] = resp.status_code == 200
        except Exception:
            results[name] = False

    return results


def init_project(
    target_dir: Optional[Path] = None,
    minimal: bool = False,
    force: bool = False,
    dry_run: bool = False,
    skip_proxy_check: bool = False,
) -> int:
    """Initialize a new H-Claude project.

    Args:
        target_dir: Directory to initialize (default: current directory)
        minimal: Only create SSoT files, skip prompts/agents
        force: Overwrite existing files
        dry_run: Show what would be done without making changes
        skip_proxy_check: Don't check for HC-Proxies availability

    Returns:
        Exit code (0 = success)
    """
    target = Path(target_dir) if target_dir else Path.cwd()
    claude_dir = target / ".claude"
    pm_dir = claude_dir / "PM"
    ssot_dir = pm_dir / "SSoT"

    print(f"\n{'='*60}")
    print(f"H-Claude Project Initialization")
    print(f"{'='*60}")
    print(f"Target: {target}")
    if dry_run:
        print(f"{_yellow('DRY RUN')} - No files will be created\n")
    else:
        print()

    # Create directory structure
    dirs_to_create = [
        claude_dir,
        pm_dir,
        ssot_dir,
        ssot_dir / "ADRs",
        ssot_dir / "UserStories",
        ssot_dir / "Specs",
        pm_dir / "TEMP",
        pm_dir / "HC-LOG",
    ]

    if not minimal:
        dirs_to_create.extend([
            claude_dir / "prompts",
            claude_dir / "prompts" / "skills",
            claude_dir / "prompts" / "agents",
            claude_dir / "prompts" / "workers",
            claude_dir / "commands",
        ])

    print("Creating directories...")
    for d in dirs_to_create:
        created = _create_directory(d, dry_run=dry_run)
        status = _green("created") if created else _dim("exists")
        print(f"  {status}: {d.relative_to(target)}")

    # Copy SSoT templates
    print("\nCopying SSoT templates...")
    templates = [
        ("NORTHSTAR.md.example", ssot_dir / "NORTHSTAR.md"),
        ("ROADMAP-example.yaml", ssot_dir / "ROADMAP.yaml"),
        ("ADR-example.md", ssot_dir / "ADRs" / "ADR-000-template.md"),
        ("CLAUDE.md.example", target / "CLAUDE.md"),
    ]

    for src_name, dst_path in templates:
        src_path = EXAMPLES_DIR / src_name
        status = _copy_template(src_path, dst_path, force=force, dry_run=dry_run)

        if status == "created":
            print(f"  {_green('created')}: {dst_path.relative_to(target)}")
        elif status == "skipped":
            print(f"  {_dim('skipped')}: {dst_path.relative_to(target)} (exists, use --force)")
        elif status == "overwritten":
            print(f"  {_yellow('overwritten')}: {dst_path.relative_to(target)}")
        else:
            print(f"  {_red('error')}: {dst_path.relative_to(target)} - {status}")

    # Create context.yaml
    context_path = claude_dir / "context.yaml"
    if not context_path.exists() or force:
        context_content = """# H-Claude Session Context
# Auto-updated by Memory Agent

current_phase: null
focus: "Project initialization"

recent_actions: []

next_steps:
  - "Run /genesis to detect project state"
  - "Use /diamond-diverge to extract requirements"

session_notes: ""
"""
        if not dry_run:
            context_path.write_text(context_content)
        status = _green("created") if not context_path.exists() else _yellow("overwritten")
        print(f"  {status}: {context_path.relative_to(target)}")

    # Create CHANGELOG.md
    changelog_path = pm_dir / "CHANGELOG.md"
    if not changelog_path.exists() or force:
        changelog_content = """# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/).

---

## [Unreleased]

---
"""
        if not dry_run:
            changelog_path.write_text(changelog_content)
        status = _green("created") if not changelog_path.exists() else _yellow("overwritten")
        print(f"  {status}: {changelog_path.relative_to(target)}")

    # Create ESCALATION.md
    escalation_path = pm_dir / "ESCALATION.md"
    if not escalation_path.exists() or force:
        escalation_content = """# Escalations

Human-actionable items from the Orchestrator.

---

<!-- No escalations pending -->
"""
        if not dry_run:
            escalation_path.write_text(escalation_content)
        status = _green("created") if not escalation_path.exists() else _yellow("overwritten")
        print(f"  {status}: {escalation_path.relative_to(target)}")

    # Copy prompts and agents (unless minimal)
    if not minimal:
        print("\nCopying prompts and agents...")

        if PROMPTS_DIR.exists():
            counts = _copy_directory(
                PROMPTS_DIR,
                claude_dir / "prompts",
                force=force,
                dry_run=dry_run
            )
            print(f"  Prompts: {counts['created']} created, {counts['skipped']} skipped")
        else:
            print(f"  {_yellow('warning')}: Prompts directory not found in package")

        if COMMANDS_DIR.exists():
            counts = _copy_directory(
                COMMANDS_DIR,
                claude_dir / "commands",
                force=force,
                dry_run=dry_run
            )
            print(f"  Commands: {counts['created']} created, {counts['skipped']} skipped")

    # Check proxy availability
    if not skip_proxy_check:
        print("\nChecking HC-Proxies...")
        proxy_status = check_proxies()

        all_available = all(proxy_status.values())
        for name, available in proxy_status.items():
            status = _green("available") if available else _red("not running")
            print(f"  {name}: {status}")

        if not all_available:
            print(f"\n{_yellow('Warning')}: Some proxies are not running.")
            print("  The Orchestrator requires HC-Proxies for AI model access.")
            print("  See: ~/.claude/HC-Proxies/README.md")

    # Summary
    print(f"\n{'='*60}")
    if dry_run:
        print(f"{_yellow('DRY RUN COMPLETE')} - No files were created")
    else:
        print(f"{_green('Initialization complete!')}")

    print(f"""
Next steps:
  1. Edit {ssot_dir.relative_to(target)}/NORTHSTAR.md with your project goals
  2. Run 'hc daemon start' to watch for activated work
  3. Or manually: 'hc scan' to see activated items

For interactive requirements extraction:
  /genesis         - Detect project state
  /diamond-diverge - Explore possibilities

Documentation: https://github.com/HyerAI/H-Claude/wiki
""")

    return 0


def cmd_init(args) -> int:
    """CLI handler for init command."""
    return init_project(
        target_dir=Path(args.path) if hasattr(args, 'path') and args.path else None,
        minimal=getattr(args, 'minimal', False),
        force=getattr(args, 'force', False),
        dry_run=getattr(args, 'dry_run', False),
        skip_proxy_check=getattr(args, 'skip_proxy_check', False),
    )


def register_init_command(subparsers) -> None:
    """Register init command on argparse subparsers."""
    init_parser = subparsers.add_parser(
        "init",
        help="Initialize a new H-Claude project",
        description="Bootstrap a project with H-Claude two-loop architecture"
    )
    init_parser.add_argument(
        "path",
        nargs="?",
        help="Target directory (default: current directory)"
    )
    init_parser.add_argument(
        "--minimal", "-m",
        action="store_true",
        help="Minimal setup - SSoT files only, skip prompts/agents"
    )
    init_parser.add_argument(
        "--force", "-f",
        action="store_true",
        help="Overwrite existing files"
    )
    init_parser.add_argument(
        "--dry-run", "-n",
        action="store_true",
        help="Show what would be done without making changes"
    )
    init_parser.add_argument(
        "--skip-proxy-check",
        action="store_true",
        help="Don't check for HC-Proxies availability"
    )
    init_parser.set_defaults(func=cmd_init)
