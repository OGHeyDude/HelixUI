import pytest
from pathlib import Path
import os
import shutil
from unittest.mock import MagicMock
from orchestrator.verification import verify_artifact, verify_task_artifacts, VerificationResult, run_verification_command
from orchestrator.execution import stage_verify_artifacts, ExecutionContext, StageError
from orchestrator.models import TaskModel, TaskStatus

@pytest.fixture
def temp_worktree(tmp_path):
    wt = tmp_path / "worktree"
    wt.mkdir()
    return wt

def test_verify_existing_file_passes(temp_worktree):
    f = temp_worktree / "test.py"
    f.write_text("print('hello')")
    result = verify_artifact(f)
    assert result.success is True
    assert result.file_path == str(f)

def test_verify_missing_file_fails(temp_worktree):
    f = temp_worktree / "missing.py"
    result = verify_artifact(f)
    assert result.success is False
    assert result.error_type == "MISSING"

def test_verify_empty_init_py_passes(temp_worktree):
    f = temp_worktree / "__init__.py"
    f.write_text("")
    # verify_task_artifacts handles the allow_empty for __init__.py
    results = verify_task_artifacts(["__init__.py"], temp_worktree)
    assert results[0].success is True

def test_verify_empty_other_py_fails(temp_worktree):
    f = temp_worktree / "empty.py"
    f.write_text("")
    result = verify_artifact(f, allow_empty=False)
    assert result.success is False
    assert result.error_type == "EMPTY_FILE"

def test_verify_invalid_python_syntax_fails(temp_worktree):
    f = temp_worktree / "invalid.py"
    f.write_text("if True\n    print('missing colon')")
    result = verify_artifact(f)
    assert result.success is False
    assert result.error_type == "INVALID_SYNTAX"

def test_verify_typescript_syntax(temp_worktree):
    # This might skip if tsc is not installed, but let's try to simulate success/failure
    # or at least check it doesn't crash
    f = temp_worktree / "test.ts"
    f.write_text("const x: number = 1;")
    result = verify_artifact(f)
    # If tsc is installed, it should succeed. If missing, it should fail with TOOL_UNAVAILABLE.
    if result.error_type == "TOOL_UNAVAILABLE":
        assert result.success is False
        assert "tsc" in result.error_message.lower() or "typescript" in result.error_message.lower()
    else:
        assert result.success is True

def test_stage_integration(temp_worktree):
    task = TaskModel(
        id="task-1",
        status=TaskStatus.OPEN,
        priority=1,
        description="test task",
        northstar_goal="goal",
        files=["valid.py", "missing.py"]
    )
    
    (temp_worktree / "valid.py").write_text("x = 1")
    
    ctx = MagicMock(spec=ExecutionContext)
    ctx.task = task
    ctx.worktree_path = temp_worktree
    
    results, error = stage_verify_artifacts(ctx)

    assert error is not None
    assert "MISSING" in error
    assert "missing.py" in error

def test_stage_integration_success(temp_worktree):
    task = TaskModel(
        id="task-1",
        status=TaskStatus.OPEN,
        priority=1,
        description="test task",
        northstar_goal="goal",
        files=["valid.py"]
    )
    
    (temp_worktree / "valid.py").write_text("x = 1")
    
    ctx = MagicMock(spec=ExecutionContext)
    ctx.task = task
    ctx.worktree_path = temp_worktree
    
    results, error = stage_verify_artifacts(ctx)

    assert error is None
    assert len(results) == 1
    assert results[0].success is True
def test_run_verification_command_success(temp_worktree):
    result = run_verification_command('echo hello', temp_worktree)
    assert result.success is True
    assert result.file_path == 'echo hello'

def test_run_verification_command_failure(temp_worktree):
    result = run_verification_command('exit 1', temp_worktree)
    assert result.success is False
    assert result.error_type == 'VERIFICATION_FAILED'
    assert 'exit code 1' in result.error_message.lower()

def test_run_verification_command_timeout(temp_worktree):
    # We use a very short timeout for testing
    result = run_verification_command('sleep 2', temp_worktree, timeout_secs=1)
    assert result.success is False
    assert result.error_type == 'TIMEOUT'
