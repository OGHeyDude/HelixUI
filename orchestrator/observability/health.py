"""System health checks for H-Claude orchestrator (hc doctor).

Provides pre-flight validation to ensure the system is ready for execution:
- Queue integrity (structure, dependencies, circular deps)
- Disk space (warn/fail thresholds)
- Proxy connectivity (model availability)
- Worktree state (orphan detection)
- Git state (clean working directory)
- NORTHSTAR existence and validity
- Ripgrep availability (for RAG search)

Each check is independent - one failing does not prevent others from running.

Reference: ADR-008 (Observability Module), ADR-021 (Ripgrep Prerequisite)
"""

import json
import logging
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import httpx

from orchestrator.config import get_proxy_config, DEFAULT_PORTS

logger = logging.getLogger(__name__)


@dataclass
class CheckResult:
    """Result of a single health check.

    Attributes:
        passed: Whether the check passed.
        message: Human-readable summary.
        details: Optional structured data for programmatic use.
    """

    passed: bool
    message: str
    details: Optional[dict] = None


@dataclass
class HealthReport:
    """Aggregate health status of all system components.

    Attributes:
        queue: Queue.json integrity check result.
        disk: Disk space check result.
        proxies: Model proxy connectivity check result.
        worktrees: Git worktree state check result.
        git: Git repository state check result.
        northstar: NORTHSTAR.md existence/validity check result.
        ripgrep: Ripgrep availability check result.
    """

    queue: CheckResult
    disk: CheckResult
    proxies: CheckResult
    worktrees: CheckResult
    git: CheckResult
    northstar: CheckResult
    ripgrep: CheckResult

    @property
    def all_passed(self) -> bool:
        """Return True if all checks passed."""
        return all(
            [
                self.queue.passed,
                self.disk.passed,
                self.proxies.passed,
                self.worktrees.passed,
                self.git.passed,
                self.northstar.passed,
                self.ripgrep.passed,
            ]
        )

    @property
    def passed_count(self) -> int:
        """Return the number of checks that passed."""
        return sum(
            1
            for check in [
                self.queue,
                self.disk,
                self.proxies,
                self.worktrees,
                self.git,
                self.northstar,
                self.ripgrep,
            ]
            if check.passed
        )

    @property
    def total_count(self) -> int:
        """Return the total number of checks."""
        return 7

    def summary(self) -> str:
        """Return a human-readable summary of all checks."""
        lines = [f"Health Check: {self.passed_count}/{self.total_count} passed"]
        lines.append("")

        checks = [
            ("Queue", self.queue),
            ("Disk", self.disk),
            ("Proxies", self.proxies),
            ("Worktrees", self.worktrees),
            ("Git", self.git),
            ("NORTHSTAR", self.northstar),
            ("Ripgrep", self.ripgrep),
        ]

        for name, check in checks:
            status = "PASS" if check.passed else "FAIL"
            lines.append(f"  [{status}] {name}: {check.message}")

        return "\n".join(lines)


class HealthChecker:
    """System health validator for pre-flight checks.

    Validates all system components required for orchestrator execution.
    Each check is independent and will run regardless of other check results.

    Example:
        checker = HealthChecker()
        report = checker.check_all()
        if not report.all_passed:
            print(report.summary())
            sys.exit(1)
    """

    # Disk space thresholds (percentage)
    DISK_WARN_THRESHOLD = 70.0
    DISK_FAIL_THRESHOLD = 85.0

    # Proxy check timeout (seconds)
    PROXY_TIMEOUT = 5.0

    def __init__(
        self,
        queue_path: str = "queue.json",
        northstar_path: str = ".claude/PM/SSoT/NORTHSTAR.md",
        repo_path: Optional[str] = None,
    ) -> None:
        """Initialize the health checker.

        Args:
            queue_path: Path to the queue.json file.
            northstar_path: Path to the NORTHSTAR.md file.
            repo_path: Path to the git repository (defaults to cwd).
        """
        self.queue_path = Path(queue_path)
        self.northstar_path = Path(northstar_path)
        self.repo_path = Path(repo_path) if repo_path else Path.cwd()

    def check_all(self) -> HealthReport:
        """Run all health checks and return aggregate report.

        Returns:
            HealthReport with results of all checks.
        """
        return HealthReport(
            queue=self.check_queue(),
            disk=self.check_disk(),
            proxies=self.check_proxies(),
            worktrees=self.check_worktrees(),
            git=self.check_git(),
            northstar=self.check_northstar(),
            ripgrep=self.check_ripgrep(),
        )

    def check_queue(self) -> CheckResult:
        """Validate queue.json integrity.

        Checks:
        - File exists and is valid JSON
        - No duplicate task IDs
        - Dependencies resolve (all depends_on tasks exist)
        - No circular dependencies
        - Source files exist (if source_file specified)

        Returns:
            CheckResult with validation status.
        """
        # Check file exists
        if not self.queue_path.exists():
            return CheckResult(
                passed=False,
                message=f"Queue file not found: {self.queue_path}",
                details={"path": str(self.queue_path)},
            )

        # Parse JSON
        try:
            with open(self.queue_path, "r") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            return CheckResult(
                passed=False,
                message=f"Invalid JSON in queue file: {e}",
                details={"error": str(e)},
            )
        except Exception as e:
            return CheckResult(
                passed=False,
                message=f"Failed to read queue file: {e}",
                details={"error": str(e)},
            )

        # Validate structure
        if not isinstance(data, dict) or "tasks" not in data:
            return CheckResult(
                passed=False,
                message="Queue file missing 'tasks' key",
                details={"keys_found": list(data.keys()) if isinstance(data, dict) else None},
            )

        tasks = data.get("tasks", [])
        if not isinstance(tasks, list):
            return CheckResult(
                passed=False,
                message="'tasks' must be a list",
                details={"type_found": type(tasks).__name__},
            )

        # Check for duplicate IDs
        task_ids = set()
        duplicates = []
        for task in tasks:
            if not isinstance(task, dict):
                continue
            task_id = task.get("id")
            if task_id in task_ids:
                duplicates.append(task_id)
            task_ids.add(task_id)

        if duplicates:
            return CheckResult(
                passed=False,
                message=f"Duplicate task IDs: {', '.join(duplicates)}",
                details={"duplicates": duplicates},
            )

        # Check dependencies resolve
        missing_deps = []
        for task in tasks:
            if not isinstance(task, dict):
                continue
            task_id = task.get("id", "unknown")
            deps = task.get("dependencies", [])
            for dep in deps:
                if dep not in task_ids:
                    missing_deps.append({"task": task_id, "missing": dep})

        if missing_deps:
            return CheckResult(
                passed=False,
                message=f"Unresolved dependencies: {len(missing_deps)} found",
                details={"missing_dependencies": missing_deps},
            )

        # Check for circular dependencies
        cycle = self._detect_circular_deps(tasks)
        if cycle:
            return CheckResult(
                passed=False,
                message=f"Circular dependency: {' -> '.join(cycle)}",
                details={"cycle": cycle},
            )

        # Check source files exist
        missing_files = []
        for task in tasks:
            if not isinstance(task, dict):
                continue
            source_file = task.get("source_file")
            if source_file and not Path(source_file).exists():
                missing_files.append({
                    "task": task.get("id", "unknown"),
                    "source_file": source_file,
                })

        if missing_files:
            return CheckResult(
                passed=False,
                message=f"Missing source files: {len(missing_files)} not found",
                details={"missing_files": missing_files},
            )

        # All checks passed
        task_count = len(tasks)
        return CheckResult(
            passed=True,
            message=f"Queue valid: {task_count} tasks",
            details={"task_count": task_count, "task_ids": list(task_ids)},
        )

    def _detect_circular_deps(self, tasks: list) -> Optional[list[str]]:
        """Detect circular dependencies using DFS.

        Args:
            tasks: List of task dicts.

        Returns:
            List of task IDs forming a cycle, or None if no cycle.
        """
        # Build dependency graph
        dep_map: dict[str, list[str]] = {}
        for task in tasks:
            if not isinstance(task, dict):
                continue
            task_id = task.get("id")
            if task_id:
                dep_map[task_id] = task.get("dependencies", [])

        # DFS with cycle detection
        # States: 0 = unvisited, 1 = visiting, 2 = visited
        state: dict[str, int] = {tid: 0 for tid in dep_map}

        def dfs(task_id: str, path: list[str]) -> Optional[list[str]]:
            if task_id not in state:
                return None  # External dependency, ignore

            if state[task_id] == 1:
                # Found cycle - return the cycle path
                cycle_start = path.index(task_id)
                return path[cycle_start:] + [task_id]

            if state[task_id] == 2:
                return None  # Already fully processed

            state[task_id] = 1
            path.append(task_id)

            for dep in dep_map.get(task_id, []):
                cycle = dfs(dep, path)
                if cycle:
                    return cycle

            path.pop()
            state[task_id] = 2
            return None

        for task_id in dep_map:
            if state[task_id] == 0:
                cycle = dfs(task_id, [])
                if cycle:
                    return cycle

        return None

    def check_disk(self) -> CheckResult:
        """Check disk space on critical partitions.

        Checks:
        - Root partition (/): warn >70%, fail >85%
        - Temp directory (via tempfile.gettempdir()): warn >70%, fail >85%

        Returns:
            CheckResult with disk space status.
        """
        results = {}
        warnings = []
        failures = []

        # Check root partition
        try:
            root_usage = shutil.disk_usage("/")
            root_percent = (root_usage.used / root_usage.total) * 100
            results["root"] = {
                "percent": round(root_percent, 1),
                "used_gb": round(root_usage.used / (1024**3), 2),
                "total_gb": round(root_usage.total / (1024**3), 2),
            }

            if root_percent > self.DISK_FAIL_THRESHOLD:
                failures.append(f"Root: {root_percent:.1f}% (>{self.DISK_FAIL_THRESHOLD}%)")
            elif root_percent > self.DISK_WARN_THRESHOLD:
                warnings.append(f"Root: {root_percent:.1f}% (>{self.DISK_WARN_THRESHOLD}%)")
        except Exception as e:
            failures.append(f"Root: failed to check ({e})")
            results["root"] = {"error": str(e)}

        # Check temp partition (respects TMPDIR, TEMP, TMP env vars)
        tmp_dir = tempfile.gettempdir()
        try:
            tmp_usage = shutil.disk_usage(tmp_dir)
            tmp_percent = (tmp_usage.used / tmp_usage.total) * 100
            results["tmp"] = {
                "percent": round(tmp_percent, 1),
                "used_gb": round(tmp_usage.used / (1024**3), 2),
                "total_gb": round(tmp_usage.total / (1024**3), 2),
            }

            if tmp_percent > self.DISK_FAIL_THRESHOLD:
                failures.append(f"{tmp_dir}: {tmp_percent:.1f}% (>{self.DISK_FAIL_THRESHOLD}%)")
            elif tmp_percent > self.DISK_WARN_THRESHOLD:
                warnings.append(f"{tmp_dir}: {tmp_percent:.1f}% (>{self.DISK_WARN_THRESHOLD}%)")
        except Exception as e:
            failures.append(f"{tmp_dir}: failed to check ({e})")
            results["tmp"] = {"error": str(e)}

        # Build result
        if failures:
            return CheckResult(
                passed=False,
                message=f"Disk space critical: {'; '.join(failures)}",
                details=results,
            )
        elif warnings:
            # Pass with warning - execution can proceed but should be monitored
            return CheckResult(
                passed=True,
                message=f"Disk space warning: {'; '.join(warnings)}",
                details=results,
            )
        else:
            root_pct = results.get("root", {}).get("percent", "?")
            tmp_pct = results.get("tmp", {}).get("percent", "?")
            return CheckResult(
                passed=True,
                message=f"Disk OK: root={root_pct}%, tmp={tmp_pct}%",
                details=results,
            )

    def check_proxies(self) -> CheckResult:
        """Check model proxy connectivity.

        Checks all configured proxies (flash, pro, opus, flash_light, open)
        respond within the timeout period. Uses concurrent requests for efficiency.

        Returns:
            CheckResult with proxy connectivity status.
        """
        proxies_to_check = ["flash", "pro", "opus", "flash_light", "open"]
        results: dict[str, dict] = {}
        failures: list[str] = []

        def check_single_proxy(proxy_name: str) -> tuple[str, dict, str | None]:
            """Check a single proxy. Returns (name, result_dict, failure_msg)."""
            try:
                config = get_proxy_config(proxy_name)
                start = time.time()

                with httpx.Client(timeout=self.PROXY_TIMEOUT) as client:
                    # Simple GET to check connectivity
                    client.get(config.base_url)
                    latency_ms = int((time.time() - start) * 1000)

                    return (
                        proxy_name,
                        {"healthy": True, "latency_ms": latency_ms, "port": config.port},
                        None,
                    )

            except httpx.TimeoutException:
                latency_ms = int((time.time() - start) * 1000)
                port = DEFAULT_PORTS.get(proxy_name)
                return (
                    proxy_name,
                    {"healthy": False, "latency_ms": latency_ms, "error": "timeout", "port": port},
                    f"{proxy_name} (port {port}): timeout",
                )

            except httpx.ConnectError:
                port = DEFAULT_PORTS.get(proxy_name)
                return (
                    proxy_name,
                    {"healthy": False, "latency_ms": 0, "error": "connection_refused", "port": port},
                    f"{proxy_name} (port {port}): not running",
                )

            except Exception as e:
                port = DEFAULT_PORTS.get(proxy_name)
                return (
                    proxy_name,
                    {"healthy": False, "latency_ms": 0, "error": str(e), "port": port},
                    f"{proxy_name}: {e}",
                )

        # Execute proxy checks concurrently
        with ThreadPoolExecutor(max_workers=len(proxies_to_check)) as executor:
            futures = {executor.submit(check_single_proxy, name): name for name in proxies_to_check}
            for future in as_completed(futures):
                proxy_name, result_dict, failure_msg = future.result()
                results[proxy_name] = result_dict
                if failure_msg:
                    failures.append(failure_msg)

        # Build result
        healthy_count = sum(1 for r in results.values() if r.get("healthy"))

        if failures:
            return CheckResult(
                passed=False,
                message=f"Proxies: {healthy_count}/{len(proxies_to_check)} available ({', '.join(failures)})",
                details=results,
            )
        else:
            latencies = [f"{k}={v.get('latency_ms', '?')}ms" for k, v in results.items()]
            return CheckResult(
                passed=True,
                message=f"Proxies: all available ({', '.join(latencies)})",
                details=results,
            )

    def check_worktrees(self) -> CheckResult:
        """Check git worktree state.

        Checks:
        - Count of active worktrees
        - Detection of orphaned worktrees (exist on disk but not in git)

        Returns:
            CheckResult with worktree status.
        """
        try:
            # Get registered worktrees from git
            result = subprocess.run(
                ["git", "worktree", "list", "--porcelain"],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )

            if result.returncode != 0:
                return CheckResult(
                    passed=False,
                    message=f"Failed to list worktrees: {result.stderr}",
                    details={"error": result.stderr},
                )

            # Parse worktree list
            worktrees = []
            current_worktree = {}
            for line in result.stdout.split("\n"):
                if line.startswith("worktree "):
                    if current_worktree:
                        worktrees.append(current_worktree)
                    current_worktree = {"path": line.split(" ", 1)[1]}
                elif line.startswith("HEAD "):
                    current_worktree["head"] = line.split(" ", 1)[1]
                elif line.startswith("branch "):
                    current_worktree["branch"] = line.split(" ", 1)[1]
                elif line == "bare":
                    current_worktree["bare"] = True
                elif line == "detached":
                    current_worktree["detached"] = True

            if current_worktree:
                worktrees.append(current_worktree)

            # Filter to hc_worktree_* (orchestrator worktrees)
            hc_worktrees = [w for w in worktrees if "hc_worktree_" in w.get("path", "")]

            # Check for orphaned worktrees (on disk but not in git)
            orphaned = []
            tmp_path = Path(tempfile.gettempdir())
            if tmp_path.exists():
                registered_paths = {w.get("path") for w in worktrees}
                for path in tmp_path.glob("hc_worktree_*"):
                    if path.is_dir() and str(path.resolve()) not in registered_paths:
                        orphaned.append(str(path))

            # Build result
            details = {
                "total_worktrees": len(worktrees),
                "hc_worktrees": len(hc_worktrees),
                "orphaned_count": len(orphaned),
                "orphaned_paths": orphaned,
            }

            if orphaned:
                return CheckResult(
                    passed=False,
                    message=f"Worktrees: {len(hc_worktrees)} active, {len(orphaned)} orphaned (need cleanup)",
                    details=details,
                )
            else:
                return CheckResult(
                    passed=True,
                    message=f"Worktrees: {len(hc_worktrees)} active, 0 orphaned",
                    details=details,
                )

        except FileNotFoundError:
            return CheckResult(
                passed=False,
                message="Git not found",
                details={"error": "git command not found"},
            )
        except Exception as e:
            return CheckResult(
                passed=False,
                message=f"Worktree check failed: {e}",
                details={"error": str(e)},
            )

    def check_git(self) -> CheckResult:
        """Check git repository state.

        Checks:
        - Clean working directory (no uncommitted changes that block execution)
        - Current branch detection

        Returns:
            CheckResult with git status.
        """
        try:
            # Get current branch
            branch_result = subprocess.run(
                ["git", "branch", "--show-current"],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )

            current_branch = branch_result.stdout.strip() or "(detached HEAD)"

            # Check for uncommitted changes
            status_result = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )

            if status_result.returncode != 0:
                return CheckResult(
                    passed=False,
                    message=f"Git status failed: {status_result.stderr}",
                    details={"error": status_result.stderr},
                )

            # Parse status output
            changes = status_result.stdout.strip().split("\n") if status_result.stdout.strip() else []
            changes = [c for c in changes if c]  # Remove empty lines

            # Categorize changes
            staged = []
            unstaged = []
            untracked = []

            for change in changes:
                if len(change) >= 2:
                    index_status = change[0]
                    worktree_status = change[1]
                    filename = change[3:] if len(change) > 3 else ""

                    if index_status == "?":
                        untracked.append(filename)
                    elif index_status != " ":
                        staged.append(filename)
                    elif worktree_status != " ":
                        unstaged.append(filename)

            details = {
                "branch": current_branch,
                "staged_count": len(staged),
                "unstaged_count": len(unstaged),
                "untracked_count": len(untracked),
                "staged": staged[:10],  # Limit for details
                "unstaged": unstaged[:10],
                "untracked": untracked[:10],
            }

            # For execution purposes, staged/unstaged changes are concerning
            # Untracked files are generally OK
            if staged or unstaged:
                return CheckResult(
                    passed=True,  # Warning but not blocking
                    message=f"Git: {current_branch} ({len(staged)} staged, {len(unstaged)} unstaged changes)",
                    details=details,
                )
            else:
                return CheckResult(
                    passed=True,
                    message=f"Git: {current_branch} (clean)",
                    details=details,
                )

        except FileNotFoundError:
            return CheckResult(
                passed=False,
                message="Git not found",
                details={"error": "git command not found"},
            )
        except Exception as e:
            return CheckResult(
                passed=False,
                message=f"Git check failed: {e}",
                details={"error": str(e)},
            )

    def check_northstar(self) -> CheckResult:
        """Check NORTHSTAR.md existence and validity.

        Checks:
        - File exists
        - File is readable
        - Has "Activated Work" section

        Returns:
            CheckResult with NORTHSTAR status.
        """
        # Check file exists
        if not self.northstar_path.exists():
            return CheckResult(
                passed=False,
                message=f"NORTHSTAR not found: {self.northstar_path}",
                details={"path": str(self.northstar_path)},
            )

        # Check file is readable
        try:
            content = self.northstar_path.read_text()
        except Exception as e:
            return CheckResult(
                passed=False,
                message=f"NORTHSTAR not readable: {e}",
                details={"path": str(self.northstar_path), "error": str(e)},
            )

        # Check for "Activated Work" section
        has_activated = "activated work" in content.lower()

        # Count activated items (unchecked checkboxes with links)
        import re

        # Pattern: - [ ] Text -> [Link](path)
        # Lenient: allows variable spacing (e.g. "-[ ]", "- [ ]", "-  [ ]")
        activated_pattern = r"-\s*\[\s*\]\s*.+\[.+\]\(.+\)"
        activated_matches = re.findall(activated_pattern, content)
        activated_count = len(activated_matches)

        # Pattern: - [x] Text -> [Link](path)
        # Lenient: allows variable spacing and x/X
        completed_pattern = r"-\s*\[[xX]\]\s*.+\[.+\]\(.+\)"
        completed_matches = re.findall(completed_pattern, content)
        completed_count = len(completed_matches)

        details = {
            "path": str(self.northstar_path),
            "has_activated_section": has_activated,
            "activated_count": activated_count,
            "completed_count": completed_count,
        }

        if not has_activated:
            return CheckResult(
                passed=False,
                message="NORTHSTAR missing 'Activated Work' section",
                details=details,
            )

        return CheckResult(
            passed=True,
            message=f"NORTHSTAR valid: {activated_count} activated, {completed_count} complete",
            details=details,
        )

    def check_ripgrep(self) -> CheckResult:
        """Verify ripgrep (rg) is installed.

        Returns:
            CheckResult with ripgrep status.
        """
        rg_path = shutil.which("rg")
        if rg_path:
            return CheckResult(
                passed=True,
                message="ripgrep (rg) is available",
                details={"path": rg_path},
            )
        else:
            return CheckResult(
                passed=False,
                message="ripgrep (rg) not found",
                details={"error": "Install ripgrep for better search performance"},
            )