import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
from orchestrator.execution import stage_run_verification, ExecutionContext, TaskPipeline, StageError
from orchestrator.models import TaskModel, TaskStatus, ExecutionRecord
from orchestrator.verification import VerificationResult

@pytest.fixture
def mock_ctx(tmp_path):
    task = TaskModel(
        id="T1",
        status=TaskStatus.OPEN,
        priority=1,
        description="test task",
        northstar_goal="goal",
        context={"verification": {"command": "echo success", "timeout_secs": 5}}
    )
    ctx = ExecutionContext(
        task=task,
        worktree_path=tmp_path,
        branch_name="test-branch",
        dispatcher=MagicMock(),
        config={},
        execution_record=ExecutionRecord(model="test", started_at=MagicMock())
    )
    return ctx

def test_stage_run_verification_success(mock_ctx):
    with patch("orchestrator.execution.run_verification_command") as mock_run:
        mock_run.return_value = VerificationResult(success=True, file_path="echo success")
        results, error = stage_run_verification(mock_ctx)
        assert len(results) == 1
        assert results[0].success is True
        assert error is None

def test_stage_run_verification_failure(mock_ctx):
    with patch("orchestrator.execution.run_verification_command") as mock_run:
        mock_run.return_value = VerificationResult(
            success=False, 
            file_path="echo failure", 
            error_type="VERIFICATION_FAILED",
            error_message="failed"
        )
        results, error = stage_run_verification(mock_ctx)
        assert len(results) == 1
        assert results[0].success is False
        assert "failed" in error

def test_stage_run_verification_skips_if_no_context(mock_ctx):
    mock_ctx.task.context = None
    results, error = stage_run_verification(mock_ctx)
    assert results == []
    assert error is None

def test_stage_run_verification_skips_if_no_spec(mock_ctx):
    mock_ctx.task.context = {}
    results, error = stage_run_verification(mock_ctx)
    assert results == []
    assert error is None
