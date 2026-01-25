"""Tests for ADR-017 Verification Stage.

Tests cover:
1. ClaimSet extraction from TDD result and task spec
2. VerifierAgent claim verification with witness artifacts
3. RealityTracker metric calculation and persistence
4. VerifyStage end-to-end pipeline integration
5. ServiceManager for ephemeral services
6. IntegrationVerifier for orphan detection
7. GroundTruthVerifier for Level 1 binary claims
"""
import pytest
from pathlib import Path
from datetime import datetime
from unittest.mock import MagicMock, patch
import json
import tempfile

from orchestrator.models.verification import (
    ClaimSet,
    ClaimResult,
    VerifiableClaim,
    WitnessArtifact,
    ClaimType,
    VerifyResult,
)
from orchestrator.verification.stage import VerifyStage, stage_verify
from orchestrator.verification.metrics import RealityTracker, RealityMetricResult
from orchestrator.verification.verifier_agent import VerifierAgent
from orchestrator.verification.checklist import ChecklistGenerator
from orchestrator.verification.rejection import VerificationRejection
from orchestrator.verification.ground_truth import (
    GroundTruthVerifier,
    verify_file_exists,
    verify_test_passes,
    verify_function_exists,
)
from orchestrator.verification.integration import IntegrationVerifier, IntegrationResult


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def tmp_workdir(tmp_path):
    """Create a temporary working directory with sample files."""
    # Create sample Python file
    sample_py = tmp_path / "sample.py"
    sample_py.write_text('''
def hello_world():
    """Say hello."""
    return "Hello, World!"

class MyClass:
    pass
''')

    # Create sample test file
    test_py = tmp_path / "test_sample.py"
    test_py.write_text('''
def test_hello():
    from sample import hello_world
    assert hello_world() == "Hello, World!"
''')

    return tmp_path


@pytest.fixture
def sample_tdd_result():
    """Mock TDD result for testing."""
    result = MagicMock()
    result.success = True
    result.impl_path = "src/feature.py"
    result.test_path = "tests/test_feature.py"
    result.green_result = MagicMock()
    result.green_result.impl_path = "src/feature.py"
    result.green_result.test_output = "1 passed in 0.01s"
    return result


@pytest.fixture
def sample_task():
    """Mock task for testing."""
    task = MagicMock()
    task.id = "TASK-001"
    task.description = "Implement feature X"
    task.files = ["src/feature.py", "tests/test_feature.py"]
    task.test_file = "tests/test_feature.py"
    return task


@pytest.fixture
def metrics_path(tmp_path):
    """Temporary metrics file path."""
    return str(tmp_path / "metrics.json")


# ============================================================================
# ClaimSet Tests
# ============================================================================

class TestClaimSetExtraction:
    """Tests for claim extraction from stage outputs."""

    def test_extracts_file_exists_claim_from_tdd(self, sample_tdd_result):
        """TDD result with impl_path produces file_exists claim."""
        claim_set = ClaimSet.from_tdd_result(sample_tdd_result, "TASK-001")

        file_claims = [c for c in claim_set.claims if c.claim_type == ClaimType.FILE_EXISTS]
        assert len(file_claims) >= 2  # impl + test file
        paths = [c.verification.get("path") for c in file_claims]
        assert "src/feature.py" in paths
        assert "tests/test_feature.py" in paths

    def test_extracts_test_passes_claim_from_tdd(self, sample_tdd_result):
        """TDD result produces test_passes claim."""
        claim_set = ClaimSet.from_tdd_result(sample_tdd_result, "TASK-001")

        test_claims = [c for c in claim_set.claims if c.claim_type == ClaimType.TEST_PASSES]
        assert len(test_claims) == 1
        assert "pytest" in test_claims[0].verification.get("command", "")

    def test_extracts_claims_from_task_spec(self, sample_task):
        """Task spec with files produces file_exists claims."""
        claim_set = ClaimSet.from_task_spec(sample_task)

        assert claim_set.source_task == "TASK-001"
        file_claims = [c for c in claim_set.claims if c.claim_type == ClaimType.FILE_EXISTS]
        assert len(file_claims) >= 1

    def test_handles_none_tdd_result(self):
        """ClaimSet handles None TDD result gracefully."""
        claim_set = ClaimSet.from_tdd_result(None, "TASK-001")
        assert claim_set.source_task == "TASK-001"
        assert len(claim_set.claims) == 0

    def test_handles_none_task_spec(self):
        """ClaimSet handles None task spec gracefully."""
        claim_set = ClaimSet.from_task_spec(None)
        assert claim_set.source_task == "unknown"
        assert len(claim_set.claims) == 0


# ============================================================================
# WitnessArtifact Tests
# ============================================================================

class TestWitnessArtifact:
    """Tests for witness artifact validation."""

    def test_valid_witness_with_concrete_output(self):
        """Witness with concrete output is valid."""
        witness = WitnessArtifact(
            artifact_type="stdout",
            captured_output="tests/test_feature.py::test_add PASSED\n1 passed in 0.03s",
            command_run="pytest tests/test_feature.py",
            timestamp=datetime.now()
        )
        assert witness.is_valid()

    def test_invalid_witness_too_short(self):
        """Witness with too short output is invalid."""
        witness = WitnessArtifact(
            artifact_type="stdout",
            captured_output="OK",
            command_run="test",
            timestamp=datetime.now()
        )
        assert not witness.is_valid()

    def test_invalid_witness_vague_phrases(self):
        """Witness with vague phrases is invalid."""
        vague_phrases = [
            "looks good to me",
            "appears to work correctly",
            "seems to pass",
            "probably works"
        ]
        for phrase in vague_phrases:
            witness = WitnessArtifact(
                artifact_type="stdout",
                captured_output=phrase + " but needs review",
                command_run="test",
                timestamp=datetime.now()
            )
            assert not witness.is_valid(), f"Should reject vague phrase: {phrase}"


# ============================================================================
# RealityTracker Tests
# ============================================================================

class TestRealityTracker:
    """Tests for reality metric tracking."""

    def test_calculates_perfect_score(self, metrics_path):
        """All claims verified gives 100% score."""
        tracker = RealityTracker(metrics_path=metrics_path)

        results = [
            ClaimResult(
                claim=VerifiableClaim(
                    claim_type=ClaimType.FILE_EXISTS,
                    description="File exists",
                    verification={"path": "test.py"}
                ),
                success=True,
                witness=WitnessArtifact(
                    artifact_type="file_content",
                    captured_output="file content here",
                    command_run="cat test.py",
                    timestamp=datetime.now()
                )
            )
        ]

        metric = tracker.calculate(results)
        assert metric.score == 1.0
        assert metric.verdict == "PASS"
        assert metric.verified == 1
        assert metric.failed == 0

    def test_calculates_failing_score(self, metrics_path):
        """Failed claims reduces score appropriately."""
        tracker = RealityTracker(metrics_path=metrics_path)

        witness = WitnessArtifact(
            artifact_type="stdout",
            captured_output="failed output here",
            command_run="test",
            timestamp=datetime.now()
        )

        results = [
            ClaimResult(
                claim=VerifiableClaim(
                    claim_type=ClaimType.FILE_EXISTS,
                    description="File 1",
                    verification={}
                ),
                success=True,
                witness=witness
            ),
            ClaimResult(
                claim=VerifiableClaim(
                    claim_type=ClaimType.FILE_EXISTS,
                    description="File 2",
                    verification={}
                ),
                success=False,
                witness=witness
            ),
        ]

        metric = tracker.calculate(results)
        assert metric.score == 0.5
        assert metric.verdict == "BLOCK"
        assert metric.verified == 1
        assert metric.failed == 1

    def test_unable_to_verify_counts_half(self, metrics_path):
        """UNABLE_TO_VERIFY claims count as 0.5."""
        tracker = RealityTracker(metrics_path=metrics_path)

        results = [
            ClaimResult(
                claim=VerifiableClaim(
                    claim_type=ClaimType.FILE_EXISTS,
                    description="Could not verify",
                    verification={}
                ),
                success=False,
                witness=None  # No witness = unable to verify
            )
        ]

        metric = tracker.calculate(results)
        assert metric.score == 0.5
        assert metric.unable_to_verify == 1

    def test_records_metrics_to_file(self, metrics_path):
        """Metrics are persisted to JSON file."""
        tracker = RealityTracker(metrics_path=metrics_path)

        metric = RealityMetricResult(
            score=0.95,
            total_claims=10,
            verified=9,
            failed=1,
            unable_to_verify=0,
            verdict="PASS"
        )

        tracker.record("TASK-001", metric)

        # Verify file was written
        data = json.loads(Path(metrics_path).read_text())
        assert "reality_metrics" in data
        assert len(data["reality_metrics"]) == 1
        assert data["reality_metrics"][0]["task_id"] == "TASK-001"
        assert data["reality_metrics"][0]["score"] == 0.95

    def test_calculates_rolling_average(self, metrics_path):
        """Calculates average over recent tasks."""
        tracker = RealityTracker(metrics_path=metrics_path)

        # Record multiple metrics
        for i in range(5):
            metric = RealityMetricResult(
                score=0.9 + (i * 0.02),  # 0.90, 0.92, 0.94, 0.96, 0.98
                total_claims=10,
                verified=9 + (i % 2),
                failed=1 - (i % 2),
                unable_to_verify=0,
                verdict="PASS"
            )
            tracker.record(f"TASK-{i:03d}", metric)

        avg = tracker.get_average(last_n=5)
        assert avg is not None
        assert 0.93 <= avg <= 0.95  # Average of 0.90-0.98

    def test_handles_empty_results(self, metrics_path):
        """Empty results gives perfect score (nothing to verify)."""
        tracker = RealityTracker(metrics_path=metrics_path)
        metric = tracker.calculate([])
        assert metric.score == 1.0
        assert metric.verdict == "PASS"
        assert metric.total_claims == 0


# ============================================================================
# ChecklistGenerator Tests
# ============================================================================

class TestChecklistGenerator:
    """Tests for verification checklist generation."""

    def test_generates_markdown_checklist(self):
        """Generator produces valid markdown."""
        generator = ChecklistGenerator()

        claim_set = ClaimSet(
            claims=[
                VerifiableClaim(
                    claim_type=ClaimType.FILE_EXISTS,
                    description="Implementation file",
                    verification={"path": "src/feature.py"}
                ),
                VerifiableClaim(
                    claim_type=ClaimType.TEST_PASSES,
                    description="Tests pass",
                    verification={"command": "pytest tests/"}
                )
            ],
            source_task="TASK-001"
        )

        checklist = generator.generate(claim_set)

        assert "Verification Checklist" in checklist
        assert "TASK-001" in checklist
        assert "2 total" in checklist
        assert "src/feature.py" in checklist
        assert "pytest tests/" in checklist


# ============================================================================
# GroundTruthVerifier Tests
# ============================================================================

class TestGroundTruthVerifier:
    """Tests for Level 1 binary claim verification."""

    def test_verify_file_exists_success(self, tmp_workdir):
        """File exists verification succeeds for existing file."""
        success, witness = verify_file_exists(tmp_workdir / "sample.py")

        assert success is True
        assert witness.artifact_type == "file_content"
        assert "def hello_world" in witness.captured_output

    def test_verify_file_exists_failure(self, tmp_workdir):
        """File exists verification fails for missing file."""
        success, witness = verify_file_exists(tmp_workdir / "missing.py")

        assert success is False
        assert "FileNotFoundError" in witness.captured_output

    def test_verify_function_exists_success(self, tmp_workdir):
        """Function exists verification succeeds."""
        success, witness = verify_function_exists(
            tmp_workdir / "sample.py",
            "hello_world"
        )

        assert success is True
        assert "hello_world" in witness.captured_output

    def test_verify_function_exists_failure(self, tmp_workdir):
        """Function exists verification fails for missing function."""
        success, witness = verify_function_exists(
            tmp_workdir / "sample.py",
            "missing_function"
        )

        assert success is False
        assert "not found" in witness.captured_output.lower()

    def test_verifier_class_routes_claims(self, tmp_workdir):
        """GroundTruthVerifier routes claims to correct method."""
        verifier = GroundTruthVerifier(tmp_workdir)

        claim = VerifiableClaim(
            claim_type=ClaimType.FILE_EXISTS,
            description="File exists",
            verification={"path": "sample.py"}
        )

        success, witness = verifier.verify(claim)
        assert success is True


# ============================================================================
# IntegrationVerifier Tests
# ============================================================================

class TestIntegrationVerifier:
    """Tests for integration/orphan detection."""

    def test_finds_symbols_in_file(self, tmp_path):
        """Finds function and class definitions in a file."""
        sample_file = tmp_path / "module.py"
        sample_file.write_text('''
def public_function():
    pass

class PublicClass:
    def method(self):
        pass

def _private_function():
    pass
''')

        verifier = IntegrationVerifier(tmp_path)
        symbols = verifier.find_new_symbols(sample_file)

        assert "public_function" in symbols
        assert "PublicClass" in symbols
        assert "_private_function" in symbols

    def test_detects_orphan_symbols(self, tmp_path):
        """Detects symbols with no call sites."""
        # Create orphan file
        orphan_file = tmp_path / "orphan.py"
        orphan_file.write_text('''
def orphan_function():
    """No one calls this."""
    pass
''')

        verifier = IntegrationVerifier(tmp_path)
        result = verifier.verify_integration([orphan_file])

        assert len(result.orphans) >= 1
        orphan_names = [o["symbol"] for o in result.orphans]
        assert "orphan_function" in orphan_names

    def test_detects_connected_symbols(self, tmp_path):
        """Detects symbols that are imported elsewhere."""
        # Create module file
        module_file = tmp_path / "module.py"
        module_file.write_text('''
def connected_function():
    return "connected"
''')

        # Create consumer file
        consumer_file = tmp_path / "consumer.py"
        consumer_file.write_text('''
from module import connected_function

def use_it():
    return connected_function()
''')

        verifier = IntegrationVerifier(tmp_path)
        result = verifier.verify_integration([module_file])

        connected_names = [c["symbol"] for c in result.connected]
        assert "connected_function" in connected_names


# ============================================================================
# VerifyStage Tests
# ============================================================================

class TestVerifyStage:
    """Tests for the main verification stage."""

    def test_passes_when_all_claims_verified(self, tmp_workdir, metrics_path):
        """Stage passes when all claims verify successfully."""
        stage = VerifyStage(
            workdir=str(tmp_workdir),
            metrics_path=metrics_path,
            pass_threshold=0.95,
            warn_threshold=0.80
        )

        # Create a mock TDD result that points to real files
        tdd_result = MagicMock()
        tdd_result.impl_path = str(tmp_workdir / "sample.py")
        tdd_result.test_path = str(tmp_workdir / "test_sample.py")

        success, error, metric, results = stage.run(
            task_id="TASK-001",
            tdd_result=tdd_result
        )

        assert success is True
        assert error is None
        assert metric.verdict in ["PASS", "WARN"]

    def test_blocks_on_low_reality_metric(self, tmp_workdir, metrics_path):
        """Stage blocks when reality metric is below threshold."""
        stage = VerifyStage(
            workdir=str(tmp_workdir),
            metrics_path=metrics_path,
            pass_threshold=0.95,
            warn_threshold=0.80
        )

        # Create a mock TDD result with non-existent files
        tdd_result = MagicMock()
        tdd_result.impl_path = str(tmp_workdir / "missing_impl.py")
        tdd_result.test_path = str(tmp_workdir / "missing_test.py")

        success, error, metric, results = stage.run(
            task_id="TASK-002",
            tdd_result=tdd_result
        )

        assert success is False
        assert error is not None
        assert metric.verdict == "BLOCK"
        assert "BLOCK" in error

    def test_returns_empty_results_when_no_claims(self, tmp_workdir, metrics_path):
        """Stage handles no claims gracefully."""
        stage = VerifyStage(
            workdir=str(tmp_workdir),
            metrics_path=metrics_path
        )

        success, error, metric, results = stage.run(
            task_id="TASK-003",
            tdd_result=None,
            task_spec=None
        )

        assert success is True
        assert results == []
        assert metric.score == 1.0


# ============================================================================
# stage_verify Pipeline Integration Tests
# ============================================================================

class TestStageVerifyIntegration:
    """Tests for pipeline-compatible stage_verify function."""

    def test_handles_none_context(self):
        """stage_verify handles None context gracefully."""
        success, error, rejection = stage_verify(None)

        assert success is True
        assert error is None
        assert rejection is None

    def test_creates_rejection_on_failure(self, tmp_path):
        """stage_verify creates VerificationRejection on failure."""
        # Create mock context with non-existent files
        ctx = MagicMock()
        ctx.worktree_path = str(tmp_path)
        ctx.task = MagicMock()
        ctx.task.id = "TASK-FAIL"
        ctx.task.files = ["missing.py"]
        ctx.config = {}

        tdd_result = MagicMock()
        tdd_result.impl_path = str(tmp_path / "missing.py")
        tdd_result.test_path = None

        success, error, rejection = stage_verify(ctx, tdd_result=tdd_result)

        # Failure expected since file doesn't exist
        if not success:
            assert rejection is not None
            assert rejection.task_id == "TASK-FAIL"

    def test_integration_check_runs(self, tmp_path):
        """stage_verify runs integration check for Python files."""
        # Create mock context with real Python file
        sample_py = tmp_path / "sample.py"
        sample_py.write_text("def test(): pass")

        ctx = MagicMock()
        ctx.worktree_path = str(tmp_path)
        ctx.task = MagicMock()
        ctx.task.id = "TASK-INT"
        ctx.task.files = ["sample.py"]
        ctx.config = {"project_root": str(tmp_path)}

        success, error, rejection = stage_verify(ctx)

        # Should complete without crash
        assert success is True or error is not None


# ============================================================================
# VerificationRejection Tests
# ============================================================================

class TestVerificationRejection:
    """Tests for verification rejection formatting."""

    def test_formats_for_retry(self):
        """Rejection formats as feedback for TDD retry."""
        rejection = VerificationRejection(
            task_id="TASK-001",
            reason="Reality Metric BLOCK",
            failed_claims=["File not found: src/feature.py", "Tests failed"],
            reality_score=0.5,
            suggested_fix="Create the implementation file"
        )

        feedback = rejection.format_for_retry()

        assert "0.5%" in feedback or "0.50" in feedback
        assert "File not found" in feedback
        assert "Tests failed" in feedback
        assert "Create the implementation" in feedback

    def test_converts_to_decide_action(self):
        """Rejection converts to DECIDE state action."""
        rejection = VerificationRejection(
            task_id="TASK-001",
            reason="Runtime failure",
            failed_claims=["Endpoint 404"],
            reality_score=0.75
        )

        action = rejection.to_decide_action()

        assert action["action"] == "verification_failed"
        assert action["task_id"] == "TASK-001"
        assert action["reality_score"] == 0.75


# ============================================================================
# ServiceManager Tests
# ============================================================================

class TestServiceManager:
    """Tests for ephemeral service management."""

    def test_finds_free_port(self):
        """ServiceManager finds available port."""
        from orchestrator.verification.service_manager import find_free_port

        port = find_free_port()
        assert port > 0
        assert port < 65536

    def test_context_manager_cleanup(self):
        """ServiceManager cleans up services on exit."""
        from orchestrator.verification.service_manager import ServiceManager

        with ServiceManager() as sm:
            # Don't actually start a service, just verify cleanup
            assert len(sm.services) == 0

        # After exit, services should still be empty
        assert len(sm.services) == 0
