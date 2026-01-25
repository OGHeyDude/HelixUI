from dataclasses import dataclass
from pathlib import Path
from typing import Optional, List
import subprocess
import logging
import os

logger = logging.getLogger(__name__)

@dataclass
class VerificationResult:
    success: bool
    file_path: str
    error_type: Optional[str] = None  # MISSING, INVALID_SYNTAX, TOOL_UNAVAILABLE
    error_message: Optional[str] = None

def verify_artifact(file_path: Path, allow_empty: bool = False) -> VerificationResult:
    """Verify a single artifact exists and has valid syntax."""
    if not file_path.exists():
        return VerificationResult(
            success=False,
            file_path=str(file_path),
            error_type="MISSING",
            error_message=f"File not found: {file_path}"
        )

    if not allow_empty and file_path.stat().st_size == 0:
        return VerificationResult(
            success=False,
            file_path=str(file_path),
            error_type="EMPTY_FILE",
            error_message=f"File is empty: {file_path}"
        )

    return verify_syntax(file_path)

def verify_syntax(file_path: Path) -> VerificationResult:
    """Language-aware syntax validation."""
    ext = file_path.suffix.lower()
    
    if ext == ".py":
        return _verify_python_syntax(file_path)
    elif ext in [".ts", ".tsx"]:
        return _verify_typescript_syntax(file_path)
    elif ext in [".js", ".jsx"]:
        return _verify_javascript_syntax(file_path)
    
    # Fallback: Skip syntax check for unknown types
    return VerificationResult(success=True, file_path=str(file_path))

def _verify_python_syntax(file_path: Path) -> VerificationResult:
    try:
        result = subprocess.run(
            ["python3", "-m", "py_compile", str(file_path)],
            capture_output=True,
            text=True
        )
        if result.returncode != 0:
            return VerificationResult(
                success=False,
                file_path=str(file_path),
                error_type="INVALID_SYNTAX",
                error_message=result.stderr.strip()
            )
        return VerificationResult(success=True, file_path=str(file_path))
    except FileNotFoundError:
        logger.warning("python3 not found, cannot verify syntax")
        return VerificationResult(
            success=False,
            file_path=str(file_path),
            error_type="TOOL_UNAVAILABLE",
            error_message="Required verification tool not found. Install python3."
        )

def _verify_typescript_syntax(file_path: Path) -> VerificationResult:
    # Check for tsconfig.json in the same directory or parent
    tsconfig = _find_upwards(file_path.parent, "tsconfig.json")
    if not tsconfig:
        # Fallback to simple node --check if it's just JS-compatible or skip
        # For TS, we really want tsc.
        return _check_with_tsc(file_path)
    
    return _check_with_tsc(file_path, tsconfig)

def _check_with_tsc(file_path: Path, tsconfig: Optional[Path] = None) -> VerificationResult:
    try:
        cmd = ["npx", "tsc", "--noEmit"]
        if tsconfig:
            cmd.extend(["-p", str(tsconfig)])
        else:
            cmd.append(str(file_path))
            
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True
        )
        if result.returncode != 0:
            return VerificationResult(
                success=False,
                file_path=str(file_path),
                error_type="INVALID_SYNTAX",
                error_message=result.stdout.strip() or result.stderr.strip()
            )
        return VerificationResult(success=True, file_path=str(file_path))
    except FileNotFoundError:
        logger.warning("tsc/npx not found, cannot verify syntax")
        return VerificationResult(
            success=False,
            file_path=str(file_path),
            error_type="TOOL_UNAVAILABLE",
            error_message="Required verification tool not found. Install tsc via npm (npm install -g typescript)."
        )

def _verify_javascript_syntax(file_path: Path) -> VerificationResult:
    try:
        result = subprocess.run(
            ["node", "--check", str(file_path)],
            capture_output=True,
            text=True
        )
        if result.returncode != 0:
            return VerificationResult(
                success=False,
                file_path=str(file_path),
                error_type="INVALID_SYNTAX",
                error_message=result.stderr.strip()
            )
        return VerificationResult(success=True, file_path=str(file_path))
    except FileNotFoundError:
        logger.warning("node not found, cannot verify syntax")
        return VerificationResult(
            success=False,
            file_path=str(file_path),
            error_type="TOOL_UNAVAILABLE",
            error_message="Required verification tool not found. Install node."
        )

def _find_upwards(start_dir: Path, filename: str) -> Optional[Path]:
    current = start_dir
    while current != current.parent:
        target = current / filename
        if target.exists():
            return target
        current = current.parent
    return None

def _normalize_path(file_name: str) -> str:
    """Normalize a file path for consistent handling.

    Removes leading ./ prefix, handles both relative and absolute paths.
    """
    # Remove leading ./ prefix
    normalized = file_name.lstrip("./")
    # Remove any leading/trailing whitespace
    normalized = normalized.strip()
    return normalized


def _find_file_in_worktree(file_name: str, worktree_path: Path) -> Optional[Path]:
    """Search for a file in common locations within the worktree.

    Args:
        file_name: The file name/path to find (may be relative or just basename)
        worktree_path: The root of the worktree to search

    Returns:
        Path to the file if found, None otherwise
    """
    normalized = _normalize_path(file_name)
    basename = os.path.basename(normalized)

    # Build list of candidate locations to check
    candidates = [
        worktree_path / normalized,              # Exact relative path
        worktree_path / basename,                # Just the filename at root
    ]

    # For test files, also check tests/ directory
    if "test" in basename.lower() or normalized.startswith("tests/"):
        candidates.extend([
            worktree_path / "tests" / basename,
            worktree_path / "tests" / normalized.replace("tests/", ""),
        ])

    # If it looks like it has a directory structure, try variations
    if "/" in normalized:
        parts = normalized.split("/")
        # Try without the first directory (e.g., 'orchestrator/foo.py' -> 'foo.py')
        if len(parts) > 1:
            candidates.append(worktree_path / "/".join(parts[1:]))

    # Check each candidate
    for candidate in candidates:
        logger.debug(f"Checking candidate path: {candidate}")
        if candidate.exists():
            return candidate

    return None


def verify_task_artifacts(files: List[str], worktree_path: Path) -> List[VerificationResult]:
    """Verify all artifacts for a task.

    Handles path normalization and searches common locations if file not found
    at the expected path.

    Args:
        files: List of file paths to verify (relative to worktree)
        worktree_path: Path to the worktree root

    Returns:
        List of VerificationResult for each file
    """
    results = []
    worktree_path = Path(worktree_path)  # Ensure it's a Path object

    logger.info(f"Verifying {len(files)} artifacts in worktree: {worktree_path}")

    for file_name in files:
        normalized = _normalize_path(file_name)
        expected_path = worktree_path / normalized

        logger.debug(f"Checking for file '{file_name}' at path '{expected_path}'")

        # First try the expected path
        if expected_path.exists():
            allow_empty = file_name.endswith("__init__.py")
            results.append(verify_artifact(expected_path, allow_empty=allow_empty))
            continue

        # File not at expected location - search for it
        logger.debug(f"File not at expected path, searching common locations...")
        found_path = _find_file_in_worktree(file_name, worktree_path)

        if found_path:
            logger.info(f"Found '{file_name}' at alternate location: {found_path}")
            allow_empty = file_name.endswith("__init__.py")
            results.append(verify_artifact(found_path, allow_empty=allow_empty))
        else:
            # Build helpful error message with searched locations
            searched = [
                str(worktree_path / normalized),
                str(worktree_path / os.path.basename(normalized)),
            ]
            if "test" in file_name.lower():
                searched.append(str(worktree_path / "tests" / os.path.basename(normalized)))

            results.append(VerificationResult(
                success=False,
                file_path=file_name,
                error_type="MISSING",
                error_message=f"Expected file at '{expected_path}' but not found. "
                              f"Worktree: {worktree_path}. Searched: {searched}"
            ))

    return results

def run_verification_command(
    command: str, worktree_path: Path, timeout_secs: int = 60
) -> VerificationResult:
    """Execute a verification command within the worktree.

    Args:
        command: The shell command to execute
        worktree_path: Directory to run the command in
        timeout_secs: Maximum execution time in seconds

    Returns:
        VerificationResult with success=True if command passes
    """
    logger.info(f"Running verification command: {command} in {worktree_path}")
    
    try:
        # We use shell=True because the command might be a complex pipeline
        # or use shell built-ins.
        result = subprocess.run(
            command,
            shell=True,
            cwd=str(worktree_path),
            capture_output=True,
            text=True,
            timeout=timeout_secs
        )
        
        success = result.returncode == 0
        
        if not success:
            error_msg = f"Command failed with exit code {result.returncode}.\nSTDOUT: {result.stdout.strip()}\nSTDERR: {result.stderr.strip()}"
            return VerificationResult(
                success=False,
                file_path=command,
                error_type="VERIFICATION_FAILED",
                error_message=error_msg.strip()
            )
            
        return VerificationResult(success=True, file_path=command)
        
    except subprocess.TimeoutExpired:
        logger.error(f"Verification command timed out after {timeout_secs}s: {command}")
        return VerificationResult(
            success=False,
            file_path=command,
            error_type="TIMEOUT",
            error_message=f"Verification command timed out after {timeout_secs}s"
        )
    except Exception as e:
        logger.error(f"Error executing verification command: {e}")
        return VerificationResult(
            success=False,
            file_path=command,
            error_type="EXECUTION_ERROR",
            error_message=str(e)
        )

from orchestrator.models.verification import VerifiableClaim, WitnessArtifact, ClaimResult

# ADR-020: Verification type constants
VERIFICATION_TYPE_COMMAND = "command"
VERIFICATION_TYPE_SCRIPT = "script"
VERIFICATION_TYPE_SCHEMA = "schema"
VERIFICATION_TYPE_LINT = "lint"
VERIFICATION_TYPE_MANUAL = "manual"
VERIFICATION_TYPE_LLM = "llm"

VALID_VERIFICATION_TYPES = frozenset({
    VERIFICATION_TYPE_COMMAND,
    VERIFICATION_TYPE_SCRIPT,
    VERIFICATION_TYPE_SCHEMA,
    VERIFICATION_TYPE_LINT,
    VERIFICATION_TYPE_MANUAL,
    VERIFICATION_TYPE_LLM,
})

def to_claim_result(
    verification_result: VerificationResult,
    claim_description: str = "Artifact verification"
) -> ClaimResult:
    """Convert legacy VerificationResult to ClaimResult with witness."""
    from datetime import datetime

    witness = WitnessArtifact(
        artifact_type="file_content" if verification_result.success else "stdout",
        captured_output=verification_result.error_message or f"File verified: {verification_result.file_path}",
        command_run=f"verify_artifact({verification_result.file_path})",
        timestamp=datetime.now()
    )

    claim = VerifiableClaim(
        claim_type="file_exists",
        description=claim_description,
        verification={"path": verification_result.file_path}
    )

    return ClaimResult(
        claim=claim,
        success=verification_result.success,
        witness=witness
    )


def route_verification(
    verification_type: str,
    spec: dict,
    context: Optional[dict] = None,
    worktree_path: Optional[Path] = None,
) -> VerificationResult:
    """Route verification to appropriate verifier based on type.

    ADR-020: Central dispatcher for all verification types.

    Args:
        verification_type: One of: command, script, schema, lint, manual, llm
        spec: Verification specification (type-specific)
        context: Optional execution context
        worktree_path: Optional worktree path for command/script types

    Returns:
        VerificationResult with success status and details

    Raises:
        ValueError: If verification_type is not recognized
    """
    if verification_type not in VALID_VERIFICATION_TYPES:
        return VerificationResult(
            success=False,
            file_path=str(spec),
            error_type="INVALID_TYPE",
            error_message=f"Unknown verification type: {verification_type}. Valid: {VALID_VERIFICATION_TYPES}"
        )

    # Build context with worktree if provided
    if context is None:
        context = {}
    if worktree_path:
        context['workdir'] = str(worktree_path)

    try:
        if verification_type == VERIFICATION_TYPE_COMMAND:
            # Direct command execution
            command = spec.get('command') if isinstance(spec, dict) else str(spec)
            timeout = spec.get('timeout', 60) if isinstance(spec, dict) else 60
            wt_path = worktree_path or Path(context.get('workdir', '.'))
            return run_verification_command(command, wt_path, timeout)

        elif verification_type == VERIFICATION_TYPE_SCRIPT:
            # Script execution (similar to command but expects a script path)
            script_path = spec.get('script') if isinstance(spec, dict) else str(spec)
            timeout = spec.get('timeout', 120) if isinstance(spec, dict) else 120
            wt_path = worktree_path or Path(context.get('workdir', '.'))
            # Execute script
            full_script_path = wt_path / script_path
            if not full_script_path.exists():
                return VerificationResult(
                    success=False,
                    file_path=script_path,
                    error_type="MISSING",
                    error_message=f"Verification script not found: {full_script_path}"
                )
            return run_verification_command(f"bash {script_path}", wt_path, timeout)

        elif verification_type == VERIFICATION_TYPE_SCHEMA:
            from orchestrator.verification.schema_verifier import verify_schema
            result = verify_schema(spec, context)
            return _convert_to_legacy_result(result, "schema")

        elif verification_type == VERIFICATION_TYPE_LINT:
            from orchestrator.verification.lint_verifier import verify_lint
            result = verify_lint(spec, context)
            return _convert_to_legacy_result(result, "lint")

        elif verification_type == VERIFICATION_TYPE_MANUAL:
            from orchestrator.verification.manual_verifier import verify_manual
            result = verify_manual(spec, context)
            return _convert_to_legacy_result(result, "manual")

        elif verification_type == VERIFICATION_TYPE_LLM:
            from orchestrator.verification.llm_verifier import verify_llm
            result = verify_llm(spec, context)
            return _convert_to_legacy_result(result, "llm")

        else:
            # Should not reach here due to validation above
            return VerificationResult(
                success=False,
                file_path=str(spec),
                error_type="NOT_IMPLEMENTED",
                error_message=f"Verification type '{verification_type}' not implemented"
            )

    except Exception as e:
        logger.error(f"Verification routing error for type '{verification_type}': {e}")
        return VerificationResult(
            success=False,
            file_path=str(spec),
            error_type="EXECUTION_ERROR",
            error_message=f"Verification failed: {str(e)}"
        )


def _convert_to_legacy_result(result: object, verifier_type: str) -> VerificationResult:
    """Convert new-style VerificationResult to legacy format.

    The new verifiers return a different VerificationResult dataclass
    (with message/details instead of file_path/error_type/error_message).
    This converts them to the legacy format for pipeline compatibility.
    """
    # Handle the new-style result from schema/lint/manual/llm verifiers
    success = getattr(result, 'success', False)
    message = getattr(result, 'message', 'Unknown')
    details = getattr(result, 'details', {}) or {}

    if success:
        return VerificationResult(
            success=True,
            file_path=f"{verifier_type}_verification"
        )

    error_type = details.get('error_type', 'VERIFICATION_FAILED')
    return VerificationResult(
        success=False,
        file_path=f"{verifier_type}_verification",
        error_type=error_type,
        error_message=message
    )