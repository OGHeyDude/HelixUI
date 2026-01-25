"""Tests for PlanningOrchestrator (planner.py).

Tests cover:
- test_strategist_go_flow: GO verdict -> Atomizer invoked -> queue.json created
- test_strategist_blocked_flow: BLOCKED verdict -> Atomizer skipped -> blocker report saved
- test_atomizer_decomposition: Atomizer generates atomic tasks meeting criteria
- test_end_to_end_planning: Full GO flow with validation gates

Uses real NORTHSTAR.md and ROADMAP.yaml files (NO mocks on file I/O).
Run with: pytest orchestrator/tests/test_planner.py -v
"""

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.planning.planner import (
    PlanningOrchestrator,
    PlanningResult,
    PlanningError,
)
from orchestrator.planning.strategist import StrategistResult
from orchestrator.planning.atomizer import AtomizerResult
from orchestrator.planning.diffusion_validators import ValidationGateResult, ValidationStatus


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def real_northstar() -> str:
    """Path to real NORTHSTAR.md file."""
    return ".claude/PM/SSoT/NORTHSTAR.md"


@pytest.fixture
def real_roadmap() -> str:
    """Path to real ROADMAP.yaml file."""
    return ".claude/PM/SSoT/ROADMAP.yaml"


@pytest.fixture
def temp_workspace(tmp_path: Path) -> Path:
    """Create temporary workspace for output files."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    return output_dir


@pytest.fixture
def go_strategist_result() -> StrategistResult:
    """Mock GO result from Strategist."""
    return StrategistResult(
        status="GO",
        brief={
            "phase": "PHASE-TEST",
            "title": "Test Phase",
            "status": "GO",
            "verdict": "GO",
            "validation": {
                "northstar_alignment": True,
                "phase_exists": True,
            },
            "prerequisites": {
                "met": True,
                "items": [],
            },
            "risks": [],
            "decisions": {
                "technical": [],
                "user_facing": [],
            },
        },
        report=None,
        latency_ms=100,
    )


@pytest.fixture
def blocked_strategist_result() -> StrategistResult:
    """Mock BLOCKED result from Strategist."""
    return StrategistResult(
        status="BLOCKED",
        brief=None,
        report="""# Blocker Report

## Status: BLOCKED

## What's Blocking
- PHASE-010 not complete (prerequisite)
- ADR-005 missing

## Questions for User
1. Should we proceed without ADR-005?

## Suggested Actions
- Complete PHASE-010 first
- Draft ADR-005
""",
        latency_ms=100,
    )


@pytest.fixture
def atomizer_result() -> AtomizerResult:
    """Mock atomic tasks from Atomizer."""
    return AtomizerResult(
        tasks=[
            {
                "id": "PL-001",
                "action": "BUILD",
                "description": "Implement core feature",
                "goal": "Add functionality",
                "northstar_goal": "Reliable Phase Cycles",
                "target_file": "orchestrator/feature.py",
                "test_file": "orchestrator/tests/test_feature.py",
                "dependencies": [],
                "status": "open",
            },
            {
                "id": "PL-002",
                "action": "BUILD",
                "description": "Add integration tests",
                "goal": "Verify integration",
                "northstar_goal": "Adversarial Quality",
                "target_file": "orchestrator/tests/test_integration.py",
                "test_file": "orchestrator/tests/test_integration.py",
                "dependencies": ["PL-001"],
                "status": "open",
            },
        ],
        raw_response='{"tasks": [...]}',
        latency_ms=200,
    )


@pytest.fixture
def passing_validation() -> ValidationGateResult:
    """Mock validation result that passes."""
    return ValidationGateResult(
        status=ValidationStatus.PASS,
        validator_name="test_validator",
        timestamp="2026-01-24T00:00:00Z",
        confidence=1.0,
        summary="All validation checks passed",
        failures=[],
        warnings=[],
    )


# =============================================================================
# TEST: Strategist GO Flow
# =============================================================================


class TestStrategistGoFlow:
    """Tests for GO verdict -> Atomizer invoked -> queue.json created."""

    def test_go_verdict_invokes_atomizer(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """GO verdict from Strategist triggers Atomizer invocation."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist") as mock_strategist, \
             patch("orchestrator.planning.planner.invoke_atomizer") as mock_atomizer, \
             patch("orchestrator.planning.planner.run_physics_validation") as mock_physics, \
             patch("orchestrator.planning.planner.run_resolution_validation") as mock_resolution:

            mock_strategist.return_value = go_strategist_result
            mock_atomizer.return_value = atomizer_result
            mock_physics.return_value = passing_validation
            mock_resolution.return_value = passing_validation

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify GO result
            assert result.success is True
            assert result.status == "GO"

            # Verify Atomizer was called
            mock_atomizer.assert_called_once()
            assert result.atomizer_result is not None
            assert len(result.atomizer_result.tasks) == 2

    def test_go_flow_creates_queue_json(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """GO flow creates valid queue.json with correct structure."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify queue.json exists and is valid
            assert result.queue_path is not None
            assert Path(result.queue_path).exists()

            queue_data = json.loads(Path(result.queue_path).read_text())
            assert "tasks" in queue_data
            assert "meta" in queue_data
            assert len(queue_data["tasks"]) == 2

    def test_go_flow_creates_strategic_brief(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """GO flow saves STRATEGIC_BRIEF.yaml."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify brief exists
            assert result.brief_path is not None
            assert Path(result.brief_path).exists()

            # Verify it's valid YAML
            brief_content = Path(result.brief_path).read_text()
            assert "status: GO" in brief_content or "verdict: GO" in brief_content


# =============================================================================
# TEST: Strategist BLOCKED Flow
# =============================================================================


class TestStrategistBlockedFlow:
    """Tests for BLOCKED verdict -> Atomizer skipped -> blocker report saved."""

    def test_blocked_verdict_skips_atomizer(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        blocked_strategist_result: StrategistResult,
    ) -> None:
        """BLOCKED verdict prevents Atomizer invocation."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist") as mock_strategist, \
             patch("orchestrator.planning.planner.invoke_atomizer") as mock_atomizer:

            mock_strategist.return_value = blocked_strategist_result

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify BLOCKED result
            assert result.success is False
            assert result.status == "BLOCKED"

            # Verify Atomizer was NOT called
            mock_atomizer.assert_not_called()
            assert result.atomizer_result is None

    def test_blocked_flow_no_queue_json(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        blocked_strategist_result: StrategistResult,
    ) -> None:
        """BLOCKED flow does not create queue.json."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=blocked_strategist_result):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify no queue.json created
            assert result.queue_path is None
            assert not Path(queue_path).exists()

    def test_blocked_flow_creates_blocker_report(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        blocked_strategist_result: StrategistResult,
    ) -> None:
        """BLOCKED flow saves BLOCKER_REPORT.md with blocking information."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=blocked_strategist_result):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify blocker report exists
            assert result.report_path is not None
            assert Path(result.report_path).exists()

            # Verify report contains blocking information
            report_content = Path(result.report_path).read_text()
            assert "BLOCKED" in report_content
            assert "What's Blocking" in report_content or "Blocking" in report_content


# =============================================================================
# TEST: Atomizer Decomposition
# =============================================================================


class TestAtomizerDecomposition:
    """Tests for Atomizer generating atomic tasks meeting criteria."""

    def test_atomizer_generates_atomic_tasks(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """Atomizer generates tasks meeting atomic criteria."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify tasks meet atomic criteria
            assert result.atomizer_result is not None
            tasks = result.atomizer_result.tasks

            for task in tasks:
                # Single File: has target_file
                assert "target_file" in task
                assert task["target_file"]

                # Testable: has test_file or is a test
                assert "test_file" in task
                assert task["test_file"]

                # Unambiguous: has clear description and goal
                assert "description" in task
                assert "goal" in task
                assert len(task["description"]) > 0
                assert len(task["goal"]) > 0

    def test_atomizer_tasks_have_dependencies(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """Atomizer tasks include dependency information."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify tasks have dependencies field
            tasks = result.atomizer_result.tasks
            assert all("dependencies" in task for task in tasks)

            # Verify dependency structure (PL-002 depends on PL-001)
            task2 = next(t for t in tasks if t["id"] == "PL-002")
            assert "PL-001" in task2["dependencies"]

    def test_validation_checks_executed(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """Validation gates are executed after atomization."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation") as mock_physics, \
             patch("orchestrator.planning.planner.run_resolution_validation") as mock_resolution:

            mock_physics.return_value = passing_validation
            mock_resolution.return_value = passing_validation

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify validation gates were called
            mock_physics.assert_called_once()
            mock_resolution.assert_called_once()

            # Verify result is valid
            assert result.validation_result is not None
            assert result.validation_result.valid


# =============================================================================
# TEST: End-to-End Planning
# =============================================================================


class TestEndToEndPlanning:
    """Tests for full GO flow with validation gates."""

    def test_full_planning_flow_success(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """Full planning flow executes all stages successfully."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify all stages completed
            assert result.success is True
            assert result.status == "GO"
            assert result.strategist_result is not None
            assert result.atomizer_result is not None
            assert result.validation_result is not None
            assert result.resolution_result is not None

            # Verify artifacts created
            assert result.queue_path is not None
            assert Path(result.queue_path).exists()
            assert result.brief_path is not None
            assert Path(result.brief_path).exists()

    def test_queue_json_structure_valid(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """Generated queue.json has correct structure and fields."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Load and verify queue.json structure
            queue_data = json.loads(Path(result.queue_path).read_text())

            # Verify top-level structure
            assert "tasks" in queue_data
            assert "meta" in queue_data

            # Verify meta fields
            assert "phase" in queue_data["meta"]
            assert queue_data["meta"]["phase"] == "PHASE-TEST"

            # Verify task structure
            for task in queue_data["tasks"]:
                assert "id" in task
                assert "description" in task
                assert "target_file" in task
                assert "dependencies" in task
                assert "status" in task
                assert task["status"] == "open"

    def test_dependency_resolution_creates_waves(
        self,
        real_northstar: str,
        real_roadmap: str,
        temp_workspace: Path,
        go_strategist_result: StrategistResult,
        atomizer_result: AtomizerResult,
        passing_validation: ValidationGateResult,
    ) -> None:
        """Dependency resolution organizes tasks into parallel execution waves."""
        queue_path = str(temp_workspace / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_strategist_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_result), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):

            planner = PlanningOrchestrator(
                output_dir=str(temp_workspace),
                queue_path=queue_path,
                verbose=False,
            )

            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=real_northstar,
                roadmap_path=real_roadmap,
            )

            # Verify resolution result
            assert result.resolution_result is not None
            assert len(result.resolution_result.parallel_groups) > 0

            # Verify message includes wave count
            assert "waves" in result.message.lower()
