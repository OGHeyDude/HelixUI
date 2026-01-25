
import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path
from orchestrator.execution import stage_verify, ExecutionContext
from orchestrator.models import TaskModel, TaskStatus
from orchestrator.verification import VerificationResult

class TestVerificationIntegration:
    
    @pytest.fixture
    def mock_context(self, tmp_path):
        task = TaskModel(
            id="TEST-001",
            description="Test task",
            northstar_goal="Goal",
            files=["test.py"],
            status=TaskStatus.IN_PROGRESS,
            priority=1
        )
        ctx = MagicMock(spec=ExecutionContext)
        ctx.task = task
        ctx.worktree_path = tmp_path
        ctx.skip_verify = False
        return ctx

    @patch("orchestrator.verification.stage.VerifyStage")
    def test_stage_verify_blocks_on_failure(self, MockVerifyStage, mock_context):
        # Setup mock stage to fail
        mock_stage = MockVerifyStage.return_value
        mock_metric = MagicMock()
        mock_metric.score = 0.5
        mock_metric.verdict = "BLOCK"
        
        mock_result = MagicMock()
        mock_result.success = False
        mock_result.claim.description = "Test claim"
        
        # Return failure tuple: success, error, metric, results
        mock_stage.run.return_value = (False, "Verification failed", mock_metric, [mock_result])
        
        # Execute stage
        success, error, rejection = stage_verify(mock_context)
        
        # Assertions
        assert not success
        assert error == "Verification failed"
        assert rejection is not None
        assert rejection.task_id == "TEST-001"
        assert rejection.reality_score == 0.5

    @patch("orchestrator.verification.stage.VerifyStage")
    def test_stage_verify_passes_on_success(self, MockVerifyStage, mock_context):
        # Setup mock stage to pass
        mock_stage = MockVerifyStage.return_value
        mock_metric = MagicMock()
        mock_metric.score = 1.0
        mock_metric.verdict = "PASS"
        
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.claim.description = "Test claim"
        
        mock_stage.run.return_value = (True, None, mock_metric, [mock_result])
        
        # Execute stage
        success, error, rejection = stage_verify(mock_context)
        
        # Assertions
        assert success
        assert error is None
        assert rejection is None

    @patch("orchestrator.verification.stage.route_verification")
    @patch("orchestrator.verification.stage.VerifyStage")
    def test_task_specific_verification_routing(self, MockVerifyStage, MockRouteVerification, mock_context):
        # Arguments: (InnerPatch, OuterPatch) -> (VerifyStage, route_verification)
        # VerifyStage is inner (@patch below)
        # route_verification is outer (@patch above)
        # Args passed as: (OuterMock, InnerMock) -> (MockRouteVerification, MockVerifyStage)
        
        # Setup context with verification spec
        mock_context.task.verification = {
            "type": "command",
            "command": "echo test"
        }
        
        # Mock standard verify pass
        mock_stage = MockVerifyStage.return_value
        mock_metric = MagicMock()
        mock_metric.score = 1.0
        mock_metric.verdict = "PASS"
        mock_stage.run.return_value = (True, None, mock_metric, [])
        
        # Mock route verification pass
        mock_v_result = MagicMock()
        mock_v_result.success = True
        MockRouteVerification.return_value = mock_v_result
        
        # Run
        success, error, rejection = stage_verify(mock_context)
        
        # Assert route called
        assert MockRouteVerification.call_count == 1
        args = MockRouteVerification.call_args[1]
        assert args['verification_type'] == "command"
        assert args['spec']['command'] == "echo test"
