import subprocess
import re
import logging
import requests
from pathlib import Path
from datetime import datetime
from typing import Tuple, Optional, Any
from orchestrator.models.verification import (
    WitnessArtifact,
    VerifiableClaim,
    ClaimResult,
    ClaimType
)

logger = logging.getLogger(__name__)

def verify_file_exists(path: Path) -> Tuple[bool, WitnessArtifact]:
    """Ground-truth: Does file exist?"""
    exists = path.exists()
    if exists:
        try:
            content = path.read_text(errors='replace')[:500]
        except Exception as e:
            content = f"Error reading file: {e}"
    else:
        content = f"FileNotFoundError: {path}"

    return exists, WitnessArtifact(
        artifact_type="file_content",
        captured_output=content,
        command_run=f"Path('{path}').exists()",
        timestamp=datetime.now(),
        exit_code=0 if exists else 1
    )

def verify_lines_changed(file: Path, expected_added: int, expected_removed: int, cwd: Optional[Path] = None) -> Tuple[bool, WitnessArtifact]:
    """Ground-truth: Did lines change as claimed?"""
    cmd = ["git", "diff", "--stat", str(file)]
    result = subprocess.run(
        cmd,
        capture_output=True, text=True, cwd=str(cwd) if cwd else None
    )

    stdout = result.stdout.strip()
    actual_added = 0
    actual_removed = 0
    
    if stdout:
        if "|" in stdout:
            line = stdout.split('\n')[0]
            parts = line.split("|")
            if len(parts) > 1:
                stats = parts[1]
                actual_added = stats.count('+')
                actual_removed = stats.count('-')

    added_ok = abs(actual_added - expected_added) <= max(2, int(expected_added * 0.2))
    removed_ok = abs(actual_removed - expected_removed) <= max(2, int(expected_removed * 0.2))

    return (added_ok and removed_ok), WitnessArtifact(
        artifact_type="stdout",
        captured_output=stdout if stdout else "No changes detected",
        command_run=" ".join(cmd),
        timestamp=datetime.now(),
        exit_code=result.returncode
    )

def verify_test_passes(command: str, cwd: Path, timeout: int = 120) -> Tuple[bool, WitnessArtifact]:
    """Ground-truth: Does test pass?"""
    try:
        cmd_args = command.split() if isinstance(command, str) else command
        result = subprocess.run(
            cmd_args,
            capture_output=True, text=True, cwd=str(cwd), timeout=timeout
        )
        success = result.returncode == 0
        output = result.stdout + result.stderr
        return success, WitnessArtifact(
            artifact_type="stdout",
            captured_output=output,
            command_run=" ".join(cmd_args) if isinstance(cmd_args, list) else cmd_args,
            timestamp=datetime.now(),
            exit_code=result.returncode
        )
    except Exception as e:
        return False, WitnessArtifact(
            artifact_type="stdout",
            captured_output=f"Execution error: {e}",
            command_run=str(command),
            timestamp=datetime.now(),
            exit_code=1
        )

def verify_function_exists(file: Path, function_name: str) -> Tuple[bool, WitnessArtifact]:
    """Ground-truth: Does function exist?"""
    try:
        if not file.exists():
            return False, WitnessArtifact(
                artifact_type="error",
                captured_output=f"File not found: {file}",
                command_run=f"grep {function_name} {file}",
                timestamp=datetime.now(),
                exit_code=1
            )
        
        content = file.read_text()
        pattern = rf"def\s+{function_name}\s*\("
        match = re.search(pattern, content)
        
        if match:
            line_no = content.count('\n', 0, match.start()) + 1
            return True, WitnessArtifact(
                artifact_type="stdout",
                captured_output=f"Found '{function_name}' at line {line_no}",
                command_run=f"grep -n 'def {function_name}' {file}",
                timestamp=datetime.now(),
                exit_code=0
            )
        else:
            return False, WitnessArtifact(
                artifact_type="stdout",
                captured_output=f"Function '{function_name}' not found",
                command_run=f"grep 'def {function_name}' {file}",
                timestamp=datetime.now(),
                exit_code=1
            )
    except Exception as e:
        return False, WitnessArtifact(
            artifact_type="error",
            captured_output=str(e),
            command_run=f"grep {function_name}",
            timestamp=datetime.now(),
            exit_code=1
        )

def verify_endpoint_returns(method: str, url: str, expected_status: int, payload: dict = None) -> Tuple[bool, WitnessArtifact]:
    """Ground-truth: Endpoint check."""
    try:
        resp = requests.request(method, url, json=payload, timeout=10)
        success = resp.status_code == expected_status
        return success, WitnessArtifact(
            artifact_type="http_response",
            captured_output=f"HTTP {resp.status_code}\n{resp.text[:500]}",
            command_run=f"{method} {url}",
            timestamp=datetime.now(),
            exit_code=0
        )
    except Exception as e:
        return False, WitnessArtifact(
            artifact_type="error",
            captured_output=str(e),
            command_run=f"{method} {url}",
            timestamp=datetime.now(),
            exit_code=1
        )

class GroundTruthVerifier:
    def __init__(self, worktree_path: Path):
        self.worktree_path = Path(worktree_path)

    def verify(self, claim: VerifiableClaim) -> Tuple[bool, WitnessArtifact]:
        """Verify a claim and return (success, witness)."""
        if claim.claim_type == ClaimType.FILE_EXISTS:
            path = Path(claim.verification.get("path") or claim.target)
            return self.verify_file_exists(path)
        elif claim.claim_type == ClaimType.LINES_CHANGED:
            file_path = Path(claim.verification.get("file") or claim.target)
            added = claim.verification.get("added", 0)
            removed = claim.verification.get("removed", 0)
            return self.verify_lines_changed(file_path, added, removed)
        elif claim.claim_type == ClaimType.TEST_PASSES:
            command = claim.verification.get("command") or f"pytest {claim.target}"
            return self.verify_test_passes(command)
        elif claim.claim_type == ClaimType.FUNCTION_EXISTS:
            target = claim.target
            return self.verify_function_exists(target)
            
        return False, WitnessArtifact(
            timestamp=datetime.now(),
            command_run="unknown",
            captured_output=f"Unsupported claim: {claim.claim_type}",
            artifact_type="error",
            exit_code=1
        )

    def verify_file_exists(self, path: Path) -> Tuple[bool, WitnessArtifact]:
        return verify_file_exists(self.worktree_path / path)

    def verify_lines_changed(self, file: Path, expected_added: int, expected_removed: int) -> Tuple[bool, WitnessArtifact]:
        return verify_lines_changed(file, expected_added, expected_removed, cwd=self.worktree_path)

    def verify_test_passes(self, command: str, timeout: int = 120) -> Tuple[bool, WitnessArtifact]:
        return verify_test_passes(command, self.worktree_path, timeout)

    def verify_function_exists(self, target: str) -> Tuple[bool, WitnessArtifact]:
        if ":" not in target:
             return False, WitnessArtifact(timestamp=datetime.now(), command_run=target, captured_output="Invalid target", artifact_type="error", exit_code=1)
        file_path, func_name = target.split(":", 1)
        return verify_function_exists(self.worktree_path / file_path, func_name)
