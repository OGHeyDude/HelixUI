"""Lint Verifier - Runs linters for code quality verification.

Implements the 'lint' verification type per ADR-020.
Supports multiple linters: yamllint, markdownlint, pylint, eslint, etc.
"""

import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class VerificationResult:
    """Result of a verification operation."""
    success: bool
    message: str
    details: Optional[Dict[str, Any]] = None


# Linter configurations
LINTER_CONFIGS = {
    'yamllint': {
        'command': ['yamllint', '-f', 'parsable'],
        'extensions': ['.yaml', '.yml'],
        'install': 'pip install yamllint',
    },
    'markdownlint': {
        'command': ['markdownlint'],
        'extensions': ['.md'],
        'install': 'npm install -g markdownlint-cli',
    },
    'pylint': {
        'command': ['pylint', '--output-format=parseable', '--score=no'],
        'extensions': ['.py'],
        'install': 'pip install pylint',
    },
    'ruff': {
        'command': ['ruff', 'check'],
        'extensions': ['.py'],
        'install': 'pip install ruff',
    },
    'eslint': {
        'command': ['eslint', '--format', 'compact'],
        'extensions': ['.js', '.jsx', '.ts', '.tsx'],
        'install': 'npm install -g eslint',
    },
    'jsonlint': {
        'command': ['python', '-m', 'json.tool'],
        'extensions': ['.json'],
        'install': 'Built-in Python',
    },
}


class LintVerifier:
    """Runs linters for code quality verification.

    Supports:
    - Auto-detection of linter based on file extension
    - Explicit linter specification
    - Custom linter commands
    - Configurable error thresholds

    Usage:
        verifier = LintVerifier()
        result = verifier.verify(
            spec={'files': ['config.yaml'], 'linter': 'yamllint'},
            context={'workdir': '/path/to/project'}
        )
    """

    def __init__(self, timeout: int = 60):
        """Initialize the lint verifier.

        Args:
            timeout: Command timeout in seconds
        """
        self.timeout = timeout
        self._available_linters = self._detect_linters()

    def _detect_linters(self) -> Dict[str, bool]:
        """Detect which linters are available on the system."""
        available = {}
        for name, config in LINTER_CONFIGS.items():
            cmd = config['command'][0]
            available[name] = shutil.which(cmd) is not None
        return available

    def verify(
        self,
        spec: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> VerificationResult:
        """Run linter verification on specified files.

        Args:
            spec: Verification specification containing:
                - files: List of files to lint (required)
                - linter: Specific linter to use (optional, auto-detected)
                - command: Custom lint command (optional)
                - max_errors: Maximum allowed errors (default: 0)
                - max_warnings: Maximum allowed warnings (default: None)
            context: Optional context with:
                - workdir: Working directory for resolving paths

        Returns:
            VerificationResult with lint status and issue details
        """
        try:
            workdir = Path(context.get('workdir', '.')) if context else Path('.')
            files = spec.get('files', [])

            if not files:
                return VerificationResult(
                    success=False,
                    message="No files specified for linting",
                    details={"error_type": "MISSING_FILES"}
                )

            # Resolve file paths
            resolved_files = self._resolve_files(files, workdir)
            if not resolved_files:
                return VerificationResult(
                    success=False,
                    message=f"No files found matching: {files}",
                    details={"error_type": "FILES_NOT_FOUND", "patterns": files}
                )

            # Determine linter
            if 'command' in spec:
                return self._run_custom_lint(spec['command'], resolved_files, workdir)

            linter = spec.get('linter')
            if not linter:
                linter = self._detect_linter_for_files(resolved_files)

            if not linter:
                return VerificationResult(
                    success=False,
                    message=f"Could not determine linter for files: {[f.name for f in resolved_files]}",
                    details={"error_type": "NO_LINTER_DETECTED"}
                )

            if not self._available_linters.get(linter):
                config = LINTER_CONFIGS.get(linter, {})
                install_hint = config.get('install', 'Check documentation')
                return VerificationResult(
                    success=False,
                    message=f"Linter '{linter}' not available. Install: {install_hint}",
                    details={"error_type": "TOOL_UNAVAILABLE", "linter": linter, "install": install_hint}
                )

            # Run linter
            max_errors = spec.get('max_errors', 0)
            max_warnings = spec.get('max_warnings')

            return self._run_linter(linter, resolved_files, workdir, max_errors, max_warnings)

        except Exception as e:
            logger.error(f"Lint verification error: {e}")
            return VerificationResult(
                success=False,
                message=f"Lint verification failed: {str(e)}",
                details={"error_type": "EXECUTION_ERROR", "exception": str(e)}
            )

    def _resolve_files(self, files: List[str], workdir: Path) -> List[Path]:
        """Resolve file paths, supporting glob patterns."""
        resolved = []
        for pattern in files:
            path = workdir / pattern
            if '*' in pattern:
                resolved.extend(workdir.glob(pattern))
            elif path.exists():
                resolved.append(path)
        return list(set(resolved))  # Remove duplicates

    def _detect_linter_for_files(self, files: List[Path]) -> Optional[str]:
        """Auto-detect appropriate linter based on file extensions."""
        if not files:
            return None

        # Get most common extension
        extensions = [f.suffix.lower() for f in files]
        most_common = max(set(extensions), key=extensions.count)

        # Find matching linter
        for name, config in LINTER_CONFIGS.items():
            if most_common in config['extensions'] and self._available_linters.get(name):
                return name

        return None

    def _run_linter(
        self,
        linter: str,
        files: List[Path],
        workdir: Path,
        max_errors: int,
        max_warnings: Optional[int]
    ) -> VerificationResult:
        """Run a specific linter on files."""
        config = LINTER_CONFIGS[linter]
        command = config['command'] + [str(f) for f in files]

        try:
            result = subprocess.run(
                command,
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=self.timeout
            )

            output = (result.stdout + result.stderr).strip()
            issues = self._parse_lint_output(linter, output)

            error_count = sum(1 for i in issues if i.get('severity') == 'error')
            warning_count = sum(1 for i in issues if i.get('severity') == 'warning')

            # Determine success based on thresholds
            success = error_count <= max_errors
            if max_warnings is not None:
                success = success and warning_count <= max_warnings

            if success and result.returncode == 0:
                return VerificationResult(
                    success=True,
                    message=f"Lint passed: {len(files)} file(s) checked with {linter}",
                    details={
                        "linter": linter,
                        "files_checked": len(files),
                        "errors": error_count,
                        "warnings": warning_count
                    }
                )

            # Build failure message
            issue_summary = []
            for issue in issues[:10]:
                loc = f"{issue.get('file', '?')}:{issue.get('line', '?')}"
                issue_summary.append(f"  {loc}: {issue.get('message', 'Unknown issue')}")

            if len(issues) > 10:
                issue_summary.append(f"  ... and {len(issues) - 10} more issues")

            return VerificationResult(
                success=False,
                message=f"Lint failed: {error_count} error(s), {warning_count} warning(s)\n" + '\n'.join(issue_summary),
                details={
                    "linter": linter,
                    "files_checked": len(files),
                    "errors": error_count,
                    "warnings": warning_count,
                    "issues": issues[:20],
                    "raw_output": output[:2000] if output else None
                }
            )

        except subprocess.TimeoutExpired:
            return VerificationResult(
                success=False,
                message=f"Lint command timed out after {self.timeout}s",
                details={"error_type": "TIMEOUT", "linter": linter}
            )

    def _run_custom_lint(
        self,
        command: str,
        files: List[Path],
        workdir: Path
    ) -> VerificationResult:
        """Run a custom lint command."""
        # Replace {files} placeholder if present
        if '{files}' in command:
            file_list = ' '.join(str(f) for f in files)
            full_command = command.replace('{files}', file_list)
        else:
            full_command = f"{command} {' '.join(str(f) for f in files)}"

        try:
            result = subprocess.run(
                full_command,
                shell=True,
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=self.timeout
            )

            output = (result.stdout + result.stderr).strip()

            if result.returncode == 0:
                return VerificationResult(
                    success=True,
                    message=f"Custom lint passed: {len(files)} file(s) checked",
                    details={"command": command, "files_checked": len(files)}
                )

            return VerificationResult(
                success=False,
                message=f"Custom lint failed (exit code {result.returncode}):\n{output[:500]}",
                details={
                    "error_type": "LINT_FAILED",
                    "command": command,
                    "exit_code": result.returncode,
                    "output": output[:2000]
                }
            )

        except subprocess.TimeoutExpired:
            return VerificationResult(
                success=False,
                message=f"Custom lint command timed out after {self.timeout}s",
                details={"error_type": "TIMEOUT", "command": command}
            )

    def _parse_lint_output(self, linter: str, output: str) -> List[Dict[str, Any]]:
        """Parse linter output into structured issues."""
        issues = []
        if not output:
            return issues

        lines = output.strip().split('\n')

        for line in lines:
            if not line.strip():
                continue

            issue = self._parse_lint_line(linter, line)
            if issue:
                issues.append(issue)

        return issues

    def _parse_lint_line(self, linter: str, line: str) -> Optional[Dict[str, Any]]:
        """Parse a single lint output line."""
        # Generic parsable format: file:line:col: message
        import re

        # Common pattern: file:line:column: severity: message
        match = re.match(r'^([^:]+):(\d+):(\d+)?:?\s*(\w+)?:?\s*(.+)$', line)
        if match:
            severity = match.group(4) or 'error'
            if severity.lower() in ['warning', 'warn', 'w']:
                severity = 'warning'
            elif severity.lower() in ['error', 'err', 'e']:
                severity = 'error'
            else:
                severity = 'info'

            return {
                'file': match.group(1),
                'line': int(match.group(2)),
                'column': int(match.group(3)) if match.group(3) else None,
                'severity': severity,
                'message': match.group(5).strip()
            }

        # Fallback: just capture the line as a message
        return {'message': line, 'severity': 'info'}


def verify_lint(
    spec: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None
) -> VerificationResult:
    """Module-level function for lint verification.

    Args:
        spec: Verification specification
        context: Optional execution context

    Returns:
        VerificationResult
    """
    verifier = LintVerifier()
    return verifier.verify(spec, context)
