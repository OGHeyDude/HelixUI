"""Hotfix mode for lightweight bypass (ADR-006).

Provides a fast-track for trivial changes that don't need full 7-stage pipeline:
- Skips: Worktree isolation, QA review, DNA check
- Runs: Agent change, lint check, tests (relaxed retry), commit
- Guards: Max 3 files, max 50 lines diff, no test/config files

Usage:
    hc hotfix "Fix typo in button label" --file ui/button.tsx
"""

import logging
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# EscalationWriter for notifying HD - imported when needed to avoid circular imports
# from orchestrator.hd.escalation_writer import EscalationWriter
# EscalationCategory from hd module
try:
    from orchestrator.hd import EscalationWriter
except ImportError:
    EscalationWriter = None  # Type: ignore - graceful degradation

logger = logging.getLogger(__name__)


# Hotfix guardrails
MAX_FILES_CHANGED = 3
MAX_LINES_DIFF = 50
BLOCKED_PATTERNS = [
    "test_",
    "_test.",
    ".test.",
    "spec.",
    ".spec.",
    "config.",
    ".config.",
    ".env",
    "secrets",
    "credentials",
]


@dataclass
class HotfixGuardrailResult:
    """Result of hotfix guardrail checks."""

    allowed: bool
    reason: Optional[str] = None
    files_changed: int = 0
    lines_diff: int = 0


@dataclass
class HotfixResult:
    """Result of hotfix execution."""

    success: bool
    description: str
    files_changed: list[str]
    commit_sha: Optional[str] = None
    error: Optional[str] = None


def check_guardrails(
    files: list[str],
    working_dir: Path,
) -> HotfixGuardrailResult:
    """Check if hotfix mode is allowed for these files.

    Args:
        files: List of file paths to modify.
        working_dir: Working directory (project root).

    Returns:
        HotfixGuardrailResult with allowed status and reason.
    """
    # Check file count
    if len(files) > MAX_FILES_CHANGED:
        return HotfixGuardrailResult(
            allowed=False,
            reason=f"Too many files ({len(files)} > {MAX_FILES_CHANGED})",
            files_changed=len(files),
        )

    # Check for blocked file patterns
    for f in files:
        fname = Path(f).name.lower()
        for pattern in BLOCKED_PATTERNS:
            if pattern in fname:
                return HotfixGuardrailResult(
                    allowed=False,
                    reason=f"File '{f}' matches blocked pattern '{pattern}'",
                    files_changed=len(files),
                )

    # Check that files exist (for hotfix, we must be modifying existing files)
    for f in files:
        fpath = working_dir / f
        if not fpath.exists():
            return HotfixGuardrailResult(
                allowed=False,
                reason=f"File '{f}' does not exist (hotfix is for existing files only)",
                files_changed=len(files),
            )

    return HotfixGuardrailResult(
        allowed=True,
        files_changed=len(files),
    )


def check_diff_size(working_dir: Path) -> HotfixGuardrailResult:
    """Check that staged diff is within hotfix limits.

    Should be called AFTER changes are staged with git add.

    Args:
        working_dir: Working directory (project root).

    Returns:
        HotfixGuardrailResult with allowed status based on diff size.
    """
    try:
        result = subprocess.run(
            ["git", "diff", "--staged", "--stat"],
            cwd=working_dir,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return HotfixGuardrailResult(
                allowed=False,
                reason=f"git diff failed: {result.stderr}",
            )

        # Parse stat output for total lines
        # Last line looks like: " 3 files changed, 12 insertions(+), 5 deletions(-)"
        lines = result.stdout.strip().split("\n")
        if not lines or not lines[-1]:
            return HotfixGuardrailResult(
                allowed=True,
                lines_diff=0,
            )

        # Count insertions and deletions
        import re

        last_line = lines[-1]
        insertions = 0
        deletions = 0

        ins_match = re.search(r"(\d+) insertion", last_line)
        del_match = re.search(r"(\d+) deletion", last_line)

        if ins_match:
            insertions = int(ins_match.group(1))
        if del_match:
            deletions = int(del_match.group(1))

        total_diff = insertions + deletions

        if total_diff > MAX_LINES_DIFF:
            return HotfixGuardrailResult(
                allowed=False,
                reason=f"Diff too large ({total_diff} > {MAX_LINES_DIFF} lines)",
                lines_diff=total_diff,
            )

        return HotfixGuardrailResult(
            allowed=True,
            lines_diff=total_diff,
        )

    except subprocess.TimeoutExpired:
        return HotfixGuardrailResult(
            allowed=False,
            reason="git diff timed out",
        )
    except Exception as e:
        return HotfixGuardrailResult(
            allowed=False,
            reason=f"Error checking diff: {e}",
        )


def run_hotfix(
    description: str,
    files: list[str],
    working_dir: Path,
    dispatcher: Optional["ModelDispatcher"] = None,
    auto_merge: bool = False,
    dry_run: bool = False,
) -> HotfixResult:
    """Execute hotfix mode.

    Args:
        description: Description of the hotfix.
        files: List of files to modify.
        working_dir: Project root directory.
        dispatcher: Optional ModelDispatcher for AI-assisted changes.
        auto_merge: If True, merge without confirmation.
        dry_run: If True, show what would be done without executing.

    Returns:
        HotfixResult with success status and details.
    """
    from orchestrator.dispatcher import ModelDispatcher

    # Step 1: Check guardrails
    guardrail_result = check_guardrails(files, working_dir)
    if not guardrail_result.allowed:
        return HotfixResult(
            success=False,
            description=description,
            files_changed=files,
            error=f"Guardrail failed: {guardrail_result.reason}",
        )

    if dry_run:
        logger.info(f"[DRY RUN] Would apply hotfix: {description}")
        logger.info(f"[DRY RUN] Files: {files}")
        return HotfixResult(
            success=True,
            description=description,
            files_changed=files,
        )

    # Step 2: Create branch
    branch_name = f"hotfix/{description[:30].replace(' ', '-').lower()}"
    try:
        subprocess.run(
            ["git", "checkout", "-b", branch_name],
            cwd=working_dir,
            capture_output=True,
            text=True,
            check=True,
        )
        logger.info(f"Created hotfix branch: {branch_name}")
    except subprocess.CalledProcessError as e:
        return HotfixResult(
            success=False,
            description=description,
            files_changed=files,
            error=f"Failed to create branch: {e.stderr}",
        )

    # Step 3: Apply changes (if dispatcher provided, use AI; otherwise manual)
    if dispatcher:
        try:
            # Use Flash for quick hotfix changes
            prompt_vars = {
                "description": description,
                "files": "\n".join(files),
                "phase": "hotfix",
            }
            result = dispatcher.send_request("hotfix_worker", prompt_vars)
            if not result.success:
                _cleanup_branch(working_dir, branch_name)
                return HotfixResult(
                    success=False,
                    description=description,
                    files_changed=files,
                    error=f"AI change generation failed: {result.error}",
                )
            # Changes should be written by the dispatcher's response handler
            logger.info("AI changes applied")
        except Exception as e:
            _cleanup_branch(working_dir, branch_name)
            return HotfixResult(
                success=False,
                description=description,
                files_changed=files,
                error=f"Error applying AI changes: {e}",
            )
    else:
        # Manual mode - changes should already be staged
        logger.info("Manual mode: using existing staged changes")

    # Step 4: Stage and check diff size
    try:
        subprocess.run(
            ["git", "add"] + files,
            cwd=working_dir,
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        _cleanup_branch(working_dir, branch_name)
        return HotfixResult(
            success=False,
            description=description,
            files_changed=files,
            error=f"Failed to stage files: {e.stderr}",
        )

    diff_result = check_diff_size(working_dir)
    if not diff_result.allowed:
        _cleanup_branch(working_dir, branch_name)
        return HotfixResult(
            success=False,
            description=description,
            files_changed=files,
            error=f"Diff guardrail failed: {diff_result.reason}",
        )

    # Step 5: Run lint check (relaxed - warn but don't fail)
    lint_ok = _run_lint_check(working_dir, files)
    if not lint_ok:
        logger.warning("Lint check had issues (continuing anyway for hotfix)")

    # Step 6: Run tests (relaxed retry policy)
    test_ok = _run_tests(working_dir, files, max_retries=2)
    if not test_ok:
        _cleanup_branch(working_dir, branch_name)
        return HotfixResult(
            success=False,
            description=description,
            files_changed=files,
            error="Tests failed after retries",
        )

    # Step 7: Commit
    try:
        commit_msg = f"hotfix: {description}\n\n[hotfix mode - ADR-006]"
        subprocess.run(
            ["git", "commit", "-m", commit_msg],
            cwd=working_dir,
            capture_output=True,
            text=True,
            check=True,
        )

        # Get commit SHA
        sha_result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=working_dir,
            capture_output=True,
            text=True,
        )
        commit_sha = sha_result.stdout.strip() if sha_result.returncode == 0 else None

        logger.info(f"Committed hotfix: {commit_sha}")
    except subprocess.CalledProcessError as e:
        _cleanup_branch(working_dir, branch_name)
        return HotfixResult(
            success=False,
            description=description,
            files_changed=files,
            error=f"Commit failed: {e.stderr}",
        )

    # Step 8: Optionally merge
    if auto_merge:
        try:
            subprocess.run(
                ["git", "checkout", "main"],
                cwd=working_dir,
                capture_output=True,
                text=True,
                check=True,
            )
            subprocess.run(
                ["git", "merge", "--ff-only", branch_name],
                cwd=working_dir,
                capture_output=True,
                text=True,
                check=True,
            )
            logger.info("Merged hotfix to main")
        except subprocess.CalledProcessError as e:
            logger.warning(f"Merge failed (manual merge needed): {e.stderr}")

    # Log to ESCALATION.md that hotfix was used (per ADR-022)
    if EscalationWriter is not None:
        try:
            escalation_writer = EscalationWriter()
            escalation_writer.escalate(
                category="COMPLETE",
                task_id=f"HOTFIX-{commit_sha[:8] if commit_sha else 'local'}",
                title=f"Hotfix applied: {description}",
                what=f"Lightweight hotfix bypassed full pipeline.",
                context=[
                    f"Files modified: {', '.join(files)}",
                    f"Branch: {branch_name}",
                    f"Lines changed: {diff_result.lines_diff}",
                    f"Commit: {commit_sha or 'N/A'}",
                ],
            )
        except Exception as e:
            logger.warning(f"Failed to log hotfix to escalation: {e}")

    return HotfixResult(
        success=True,
        description=description,
        files_changed=files,
        commit_sha=commit_sha,
    )


def _cleanup_branch(working_dir: Path, branch_name: str) -> None:
    """Clean up failed hotfix branch."""
    try:
        subprocess.run(
            ["git", "checkout", "main"],
            cwd=working_dir,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "branch", "-D", branch_name],
            cwd=working_dir,
            capture_output=True,
            text=True,
        )
        logger.info(f"Cleaned up branch: {branch_name}")
    except Exception as e:
        logger.warning(f"Failed to cleanup branch {branch_name}: {e}")


def _run_lint_check(working_dir: Path, files: list[str]) -> bool:
    """Run lint check on hotfix files.

    Returns True if lint passes or only has warnings.
    """
    try:
        # Try ruff for Python files
        py_files = [f for f in files if f.endswith(".py")]
        if py_files:
            result = subprocess.run(
                ["ruff", "check"] + py_files,
                cwd=working_dir,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0:
                logger.warning(f"Ruff lint issues: {result.stdout}")
                return False

        # Try eslint for JS/TS files
        js_files = [f for f in files if f.endswith((".js", ".ts", ".tsx", ".jsx"))]
        if js_files:
            result = subprocess.run(
                ["npx", "eslint"] + js_files,
                cwd=working_dir,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0:
                logger.warning(f"ESLint issues: {result.stdout}")
                return False

        return True
    except FileNotFoundError:
        # Linter not installed - skip
        logger.debug("Linter not found, skipping lint check")
        return True
    except subprocess.TimeoutExpired:
        logger.warning("Lint check timed out")
        return True
    except Exception as e:
        logger.warning(f"Lint check error: {e}")
        return True


def _run_tests(working_dir: Path, files: list[str], max_retries: int = 2) -> bool:
    """Run tests with relaxed retry policy.

    For hotfix, we run a quick sanity test rather than full suite.
    """
    for attempt in range(max_retries + 1):
        try:
            # Check for Python tests
            py_files = [f for f in files if f.endswith(".py")]
            if py_files:
                result = subprocess.run(
                    ["python", "-m", "pytest", "-x", "--tb=short", "-q"],
                    cwd=working_dir,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if result.returncode == 0:
                    return True
                logger.warning(f"Test attempt {attempt + 1} failed: {result.stdout[:200]}")

            # Check for JS/TS tests
            js_files = [f for f in files if f.endswith((".js", ".ts", ".tsx", ".jsx"))]
            if js_files:
                result = subprocess.run(
                    ["npm", "test", "--", "--passWithNoTests"],
                    cwd=working_dir,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if result.returncode == 0:
                    return True
                logger.warning(f"Test attempt {attempt + 1} failed: {result.stdout[:200]}")

            # No tests or tests passed
            if not py_files and not js_files:
                return True

        except FileNotFoundError:
            logger.debug("Test runner not found")
            return True
        except subprocess.TimeoutExpired:
            logger.warning(f"Test attempt {attempt + 1} timed out")
        except Exception as e:
            logger.warning(f"Test attempt {attempt + 1} error: {e}")

    return False
