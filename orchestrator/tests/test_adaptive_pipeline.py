"""Tests for AdaptivePipeline (ADR-015 State Machine)."""

import pytest
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch

from orchestrator.execution import (
    AdaptivePipeline,
    AdaptivePipelineState,
    ExecutionResult,
)
from orchestrator.models import TaskModel, TaskStatus


@pytest.fixture
def mock_worktree_manager():
    """Create mock worktree manager."""
    manager = Mock()
    manager.create.return_value = "/tmp/worktree/test-task"
    manager.cleanup.return_value = None
    manager.merge.return_value = Mock(success=True, message="Merged")
    return manager


@pytest.fixture
def mock_dispatcher():
    """Create mock dispatcher."""
    return Mock()


@pytest.fixture
def mock_qa_agent():
    """Create mock QA agent."""
    agent = Mock()
    result = Mock()
    result.decision = "APPROVED"
    result.summary = "Code looks good"
    agent.review.return_value = result
    return agent


@pytest.fixture
def sample_task():
    """Create sample task for testing."""
    return TaskModel(
        id="TEST-001",
        description="Test task",
        status=TaskStatus.OPEN,
        files=["src/module.py", "tests/test_module.py"],
        priority=1,
        northstar_goal="Test goal for unit testing",
    )


@pytest.fixture
def pipeline(mock_worktree_manager, mock_dispatcher, mock_qa_agent, tmp_path):
    """Create AdaptivePipeline instance."""
    return AdaptivePipeline(
        worktree_manager=mock_worktree_manager,
        dispatcher=mock_dispatcher,
        qa_agent=mock_qa_agent,
        config={"ssot_root": str(tmp_path)},
    )


class TestAdaptivePipelineState:
    """Tests for state constants."""

    def test_all_states_defined(self):
        """Test all states are defined."""
        assert AdaptivePipelineState.PLAN == "PLAN"
        assert AdaptivePipelineState.DEV == "DEV"
        assert AdaptivePipelineState.REVIEW == "REVIEW"
        assert AdaptivePipelineState.DECIDE == "DECIDE"
        assert AdaptivePipelineState.FINISH == "FINISH"
        assert AdaptivePipelineState.BLOCKED == "BLOCKED"
        assert AdaptivePipelineState.COMPLETE == "COMPLETE"


class TestAdaptivePipelineInit:
    """Tests for AdaptivePipeline initialization."""

    def test_init_stores_components(
        self, mock_worktree_manager, mock_dispatcher, mock_qa_agent
    ):
        """Test initialization stores all components."""
        pipeline = AdaptivePipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            qa_agent=mock_qa_agent,
        )

        assert pipeline.worktree_manager == mock_worktree_manager
        assert pipeline.dispatcher == mock_dispatcher
        assert pipeline.qa_agent == mock_qa_agent

    def test_init_creates_adr015_components(
        self, mock_worktree_manager, mock_dispatcher
    ):
        """Test initialization creates ADR-015 components."""
        pipeline = AdaptivePipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
        )

        assert hasattr(pipeline, "qa_decision_agent")
        assert hasattr(pipeline, "tdd_resilience")
        assert hasattr(pipeline, "regression_detector")
        assert hasattr(pipeline, "cost_breaker")
        assert hasattr(pipeline, "simplify_guard")
        assert hasattr(pipeline, "ssot_searcher")
        assert hasattr(pipeline, "skeleton_searcher")

    def test_init_with_config(self, mock_worktree_manager, mock_dispatcher, tmp_path):
        """Test initialization with custom config."""
        config = {
            "ssot_root": str(tmp_path),
            "task_complexity": "complex",
        }

        pipeline = AdaptivePipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            config=config,
        )

        assert pipeline.config["task_complexity"] == "complex"


class TestAdaptivePipelineStatePlan:
    """Tests for PLAN state."""

    def test_plan_creates_worktree(self, pipeline, sample_task):
        """Test PLAN state creates worktree."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)

        with patch("orchestrator.execution.stage_preflight_checks") as mock_preflight:
            mock_preflight.return_value = (True, None)

            with patch("orchestrator.execution.stage_create_worktree") as mock_create:
                mock_ctx = Mock()
                mock_ctx.skip_verify = False
                mock_ctx.worktree_path = Path("/tmp/worktree")
                mock_create.return_value = (mock_ctx, None)

                with patch("orchestrator.execution.stage_run_seed_command") as mock_seed:
                    mock_seed.return_value = (mock_ctx, None)

                    with patch("orchestrator.execution.stage_check_dependencies") as mock_deps:
                        mock_deps.return_value = (mock_ctx, None)

                        with patch("orchestrator.execution.stage_resolve_context") as mock_resolve:
                            mock_resolve.return_value = (mock_ctx, None)

                            with patch("orchestrator.execution.stage_validate_secrets") as mock_secrets:
                                mock_secrets.return_value = (mock_ctx, None)

                                state, ctx = pipeline._state_plan(sample_task, iter_ctx)

        assert state == AdaptivePipelineState.DEV
        assert ctx is not None
        assert iter_ctx.attempt_number == 1

    def test_plan_handles_worktree_error(self, pipeline, sample_task):
        """Test PLAN state handles worktree creation error."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)

        with patch("orchestrator.execution.stage_preflight_checks") as mock_preflight:
            mock_preflight.return_value = (True, None)

            with patch("orchestrator.execution.stage_create_worktree") as mock_create:
                mock_create.return_value = (None, "Disk full")

                state, ctx = pipeline._state_plan(sample_task, iter_ctx)

        assert state == AdaptivePipelineState.BLOCKED
        assert iter_ctx.block_reason == "Disk full"

    def test_plan_enriches_with_ssot_on_search_strategy(self, pipeline, sample_task):
        """Test PLAN state enriches context when using search strategy."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        iter_ctx.current_strategy = "search"

        with patch("orchestrator.execution.stage_preflight_checks") as mock_preflight:
            mock_preflight.return_value = (True, None)

            with patch("orchestrator.execution.stage_create_worktree") as mock_create:
                mock_ctx = Mock()
                mock_ctx.skip_verify = False
                mock_ctx.worktree_path = Path("/tmp/worktree")
                mock_create.return_value = (mock_ctx, None)

                with patch("orchestrator.execution.stage_run_seed_command") as mock_seed:
                    mock_seed.return_value = (mock_ctx, None)

                    with patch("orchestrator.execution.stage_check_dependencies") as mock_deps:
                        mock_deps.return_value = (mock_ctx, None)

                        with patch("orchestrator.execution.stage_resolve_context") as mock_resolve:
                            mock_resolve.return_value = (mock_ctx, None)

                            with patch("orchestrator.execution.stage_validate_secrets") as mock_secrets:
                                mock_secrets.return_value = (mock_ctx, None)

                                with patch.object(pipeline, "_enrich_with_ssot") as mock_enrich:
                                    state, _ = pipeline._state_plan(sample_task, iter_ctx)

        mock_enrich.assert_called_once()


class TestAdaptivePipelineStateDev:
    """Tests for DEV state."""

    def test_dev_runs_tdd(self, pipeline, sample_task):
        """Test DEV state runs TDD cycle."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False
        mock_ctx.tdd_runner = Mock()
        mock_result = Mock()

        with patch.object(pipeline, "_run_tdd_with_feedback") as mock_tdd:
            mock_tdd.return_value = (mock_result, None)

            with patch("orchestrator.execution.stage_verify") as mock_verify:
                # stage_verify returns (success, error, rejection)
                mock_verify.return_value = (True, None, None)

                state, result, error = pipeline._state_dev(mock_ctx, iter_ctx)

        assert state == AdaptivePipelineState.REVIEW
        assert result == mock_result
        assert error is None

    def test_dev_handles_tdd_error(self, pipeline, sample_task):
        """Test DEV state handles TDD error."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False

        with patch.object(pipeline, "_run_tdd_with_feedback") as mock_tdd:
            mock_tdd.return_value = (None, "Test failed")

            state, result, error = pipeline._state_dev(mock_ctx, iter_ctx)

        assert state == AdaptivePipelineState.DECIDE
        assert error == "Test failed"
        assert len(iter_ctx.tdd_errors) == 1

    def test_dev_handles_verify_error(self, pipeline, sample_task):
        """Test DEV state handles verification error."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False

        with patch.object(pipeline, "_run_tdd_with_feedback") as mock_tdd:
            mock_tdd.return_value = (Mock(), None)

            with patch("orchestrator.execution.stage_verify") as mock_verify:
                # stage_verify returns (success, error, rejection)
                mock_verify.return_value = (False, "File missing", None)

                state, result, error = pipeline._state_dev(mock_ctx, iter_ctx)

        assert state == AdaptivePipelineState.DECIDE
        assert error == "File missing"


class TestAdaptivePipelineStateReview:
    """Tests for REVIEW state."""

    def test_review_passes_on_approval(self, pipeline, sample_task):
        """Test REVIEW state passes on QA approval."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False
        mock_tdd_result = Mock()
        mock_qa_result = Mock()
        mock_qa_result.decision = "APPROVED"

        with patch("orchestrator.execution.stage_qa_review") as mock_review:
            mock_review.return_value = (mock_qa_result, None)

            state, result, error = pipeline._state_review(
                mock_ctx, iter_ctx, mock_tdd_result
            )

        assert state == AdaptivePipelineState.FINISH
        assert error is None

    def test_review_rejects_on_rejection(self, pipeline, sample_task):
        """Test REVIEW state handles QA rejection."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False
        mock_tdd_result = Mock()
        mock_qa_result = Mock()

        with patch("orchestrator.execution.stage_qa_review") as mock_review:
            mock_review.return_value = (mock_qa_result, "QA REJECTED: Logic error")

            state, result, error = pipeline._state_review(
                mock_ctx, iter_ctx, mock_tdd_result
            )

        assert state == AdaptivePipelineState.DECIDE
        assert "QA REJECTED" in error

    def test_review_skips_when_skip_qa_flag_set(self, mock_worktree_manager, mock_dispatcher):
        """Test REVIEW state skips when skip_qa=True is explicitly set."""
        from orchestrator.context import IterationContext

        pipeline = AdaptivePipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            qa_agent=None,
            skip_qa=True,  # Explicit skip required
        )

        task = TaskModel(
            id="TEST-001",
            description="Test",
            status=TaskStatus.OPEN,
            files=["test.py"],
            priority=1,
            northstar_goal="Test goal",
        )
        iter_ctx = IterationContext(task=task)

        state, result, error = pipeline._state_review(Mock(), iter_ctx, Mock())

        assert state == AdaptivePipelineState.FINISH

    def test_review_raises_when_no_qa_agent_and_no_skip_flag(
        self, mock_worktree_manager, mock_dispatcher
    ):
        """Test REVIEW state raises ConfigurationError when qa_agent=None and skip_qa=False."""
        from orchestrator.context import IterationContext
        from orchestrator.execution import ConfigurationError

        pipeline = AdaptivePipeline(
            worktree_manager=mock_worktree_manager,
            dispatcher=mock_dispatcher,
            qa_agent=None,
            skip_qa=False,  # No explicit skip
        )

        task = TaskModel(
            id="TEST-001",
            description="Test",
            status=TaskStatus.OPEN,
            files=["test.py"],
            priority=1,
            northstar_goal="Test goal",
        )
        iter_ctx = IterationContext(task=task)

        with pytest.raises(ConfigurationError) as exc_info:
            pipeline._state_review(Mock(), iter_ctx, Mock())

        assert "QA agent required" in str(exc_info.value)


class TestAdaptivePipelineStateDecide:
    """Tests for DECIDE state."""

    def test_decide_blocks_on_max_attempts(self, pipeline, sample_task):
        """Test DECIDE state blocks when max attempts exceeded."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        iter_ctx.attempt_number = 5  # Max attempts
        iter_ctx.max_attempts = 5

        state = pipeline._state_decide(iter_ctx)

        assert state == AdaptivePipelineState.BLOCKED
        assert "Max attempts exhausted" in iter_ctx.block_reason

    def test_decide_escalates_strategy(self, pipeline, sample_task):
        """Test DECIDE state escalates strategy on failure."""
        from orchestrator.context import IterationContext
        from orchestrator.decision import RetryStrategy

        iter_ctx = IterationContext(task=sample_task)
        iter_ctx.attempt_number = 1

        with patch.object(pipeline.tdd_resilience, "get_strategy") as mock_get:
            mock_get.return_value = RetryStrategy(name="search", search_codebase=True)

            state = pipeline._state_decide(iter_ctx)

        assert state == AdaptivePipelineState.PLAN
        assert iter_ctx.current_strategy == "search"

    def test_decide_blocks_on_simplify_without_approval(self, pipeline, sample_task):
        """Test DECIDE state blocks when simplify needs approval."""
        from orchestrator.context import IterationContext
        from orchestrator.decision import RetryStrategy

        iter_ctx = IterationContext(task=sample_task)
        iter_ctx.attempt_number = 1

        with patch.object(pipeline.tdd_resilience, "get_strategy") as mock_get:
            mock_get.return_value = RetryStrategy(
                name="simplify",
                requires_human_approval=True,
                experimental=True,
            )

            with patch.object(pipeline, "_check_simplify_approval") as mock_check:
                mock_check.return_value = False

                state = pipeline._state_decide(iter_ctx)

        assert state == AdaptivePipelineState.BLOCKED
        assert iter_ctx.needs_user_input is True


class TestAdaptivePipelineStateFinish:
    """Tests for FINISH state."""

    def test_finish_merges_on_success(self, pipeline, sample_task):
        """Test FINISH state merges on success."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False
        mock_ctx.worktree_path = "/tmp/worktree"

        with patch("orchestrator.execution.stage_dna_check") as mock_dna:
            mock_dna.return_value = (None, None)

            with patch("orchestrator.execution.stage_merge") as mock_merge:
                mock_merge.return_value = (Mock(success=True), None)

                with patch("orchestrator.execution.stage_update_memory"):
                    with patch("orchestrator.execution.stage_cleanup"):
                        state, result, error = pipeline._state_finish(
                            mock_ctx, iter_ctx
                        )

        assert state == AdaptivePipelineState.COMPLETE

    def test_finish_blocks_on_merge_error(self, pipeline, sample_task):
        """Test FINISH state blocks on merge error."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        mock_ctx = Mock()
        mock_ctx.skip_verify = False
        mock_ctx.worktree_path = "/tmp/worktree"

        with patch("orchestrator.execution.stage_dna_check") as mock_dna:
            mock_dna.return_value = (None, None)

            with patch("orchestrator.execution.stage_merge") as mock_merge:
                mock_merge.return_value = (None, "Merge conflict")

                state, result, error = pipeline._state_finish(mock_ctx, iter_ctx)

        assert state == AdaptivePipelineState.BLOCKED
        assert "Merge conflict" in error


class TestAdaptivePipelineExecute:
    """Tests for execute method."""

    def test_execute_success_flow(self, pipeline, sample_task):
        """Test successful execution flow."""
        with patch.object(pipeline, "_state_plan") as mock_plan:
            mock_ctx = Mock()
            mock_ctx.skip_verify = False
            mock_plan.return_value = (AdaptivePipelineState.DEV, mock_ctx)

            with patch.object(pipeline, "_state_dev") as mock_dev:
                tdd_mock = Mock()
                tdd_mock.verifiable_claims = []
                mock_dev.return_value = (AdaptivePipelineState.REVIEW, tdd_mock, None)

                with patch.object(pipeline, "_state_review") as mock_review:
                    mock_review.return_value = (
                        AdaptivePipelineState.FINISH,
                        Mock(),
                        None,
                    )

                    with patch.object(pipeline, "_state_finish") as mock_finish:
                        mock_finish.return_value = (
                            AdaptivePipelineState.COMPLETE,
                            Mock(success=True),
                            None,
                        )

                        result = pipeline.execute(sample_task)

        assert result.success is True
        assert result.task_id == sample_task.id

    def test_execute_blocks_on_transition_limit(self, pipeline, sample_task):
        """Test execution blocks when transition limit exceeded."""
        from orchestrator.context import IterationContext

        with patch(
            "orchestrator.context.IterationContext.load_checkpoint"
        ) as mock_load:
            # Create context with exceeded transitions
            iter_ctx = IterationContext(task=sample_task)
            iter_ctx.total_transitions = 16  # Over limit
            iter_ctx.max_total_transitions = 15
            mock_load.return_value = iter_ctx

            result = pipeline.execute(sample_task)

        assert result.success is False
        assert "transition" in result.error.lower()

    def test_execute_blocks_on_cost_budget(self, pipeline, sample_task):
        """Test execution blocks when cost budget exceeded."""
        from orchestrator.context import IterationContext

        with patch(
            "orchestrator.context.IterationContext.load_checkpoint"
        ) as mock_load:
            # Create context with exceeded cost
            iter_ctx = IterationContext(task=sample_task)
            iter_ctx.token_cost = 2.0  # Over budget
            iter_ctx.max_token_budget = 1.5
            mock_load.return_value = iter_ctx

            result = pipeline.execute(sample_task)

        assert result.success is False
        assert "cost" in result.error.lower()

    def test_execute_resumes_from_checkpoint(self, pipeline, sample_task):
        """Test execution resumes from checkpoint."""
        from orchestrator.context import IterationContext

        with patch(
            "orchestrator.context.IterationContext.load_checkpoint"
        ) as mock_load:
            iter_ctx = IterationContext(task=sample_task)
            iter_ctx.current_state = AdaptivePipelineState.DEV
            iter_ctx.attempt_number = 2
            mock_load.return_value = iter_ctx

            with patch.object(pipeline, "_state_dev") as mock_dev:
                tdd_mock = Mock()
                tdd_mock.verifiable_claims = []
                tdd_mock.impl_file = None
                tdd_mock.test_file = None
                mock_dev.return_value = (AdaptivePipelineState.REVIEW, tdd_mock, None)

                with patch.object(pipeline, "_state_review") as mock_review:
                    mock_review.return_value = (
                        AdaptivePipelineState.FINISH,
                        Mock(),
                        None,
                    )

                    with patch.object(pipeline, "_state_finish") as mock_finish:
                        mock_finish.return_value = (
                            AdaptivePipelineState.COMPLETE,
                            Mock(success=True),
                            None,
                        )

                        result = pipeline.execute(sample_task)

        # Should start from DEV state (not PLAN)
        mock_dev.assert_called()
        assert result.success is True


class TestAdaptivePipelineSsoTEnrichment:
    """Tests for SSoT enrichment."""

    def test_enrich_with_ssot_adds_adrs(self, pipeline, sample_task, tmp_path):
        """Test SSoT enrichment adds relevant ADRs."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)
        iter_ctx.tdd_errors = []

        # Create ADR directory
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()
        (adr_dir / "ADR-001.md").write_text("# Pipeline Architecture\n")

        pipeline._enrich_with_ssot(iter_ctx, "implement pipeline")

        # Should search but may not find depending on keywords
        assert isinstance(iter_ctx.relevant_adrs, list)
        assert isinstance(iter_ctx.similar_code, list)

    def test_enrich_with_ssot_handles_errors(self, pipeline, sample_task):
        """Test SSoT enrichment handles errors gracefully."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)

        with patch.object(
            pipeline.ssot_searcher, "extract_keywords", side_effect=Exception("Error")
        ):
            # Should not raise
            pipeline._enrich_with_ssot(iter_ctx, "test")


class TestAdaptivePipelineSimplifyApproval:
    """Tests for simplify approval workflow."""

    def test_check_simplify_approval_returns_false_by_default(
        self, pipeline, sample_task, tmp_path
    ):
        """Test simplify approval returns false when no flag exists."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)

        # Mock Path to return a path that doesn't exist
        with patch("orchestrator.execution.Path") as mock_path:
            mock_path.return_value.exists.return_value = False
            with patch.object(pipeline, "_write_simplify_request"):
                with patch("orchestrator.safeguards.create_approval_request", return_value="request"):
                    result = pipeline._check_simplify_approval(iter_ctx)

        assert result is False

    def test_check_simplify_approval_returns_true_with_flag(
        self, pipeline, sample_task, tmp_path
    ):
        """Test simplify approval returns true when flag exists."""
        from orchestrator.context import IterationContext

        iter_ctx = IterationContext(task=sample_task)

        # Mock Path to simulate flag file exists
        with patch("orchestrator.execution.Path") as mock_path:
            mock_path.return_value.exists.return_value = True

            result = pipeline._check_simplify_approval(iter_ctx)

        assert result is True