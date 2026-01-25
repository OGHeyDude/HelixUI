"""End-to-end tests for the planning flow (PL-018).

Tests: Strategist (Pro) -> [GO: Atomizer (Flash) -> queue.json | BLOCKED: report]
Run with: pytest orchestrator/tests/test_planning_e2e.py -v
"""

import json
from pathlib import Path
from unittest.mock import patch
import pytest
from orchestrator.planning import PlanningOrchestrator, StrategistResult, AtomizerResult
from orchestrator.planning.diffusion_validators import ValidationGateResult, ValidationStatus


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Create workspace with NORTHSTAR.md and ROADMAP.yaml."""
    (tmp_path / "NORTHSTAR.md").write_text("# NORTHSTAR\n## Goals\n- Test goal")
    (tmp_path / "ROADMAP.yaml").write_text("phases:\n  - id: PHASE-TEST")
    (tmp_path / "output").mkdir()
    return tmp_path


@pytest.fixture
def go_result() -> StrategistResult:
    return StrategistResult(
        status="GO", brief={"phase": "PHASE-TEST: Test", "status": "GO"},
        report=None, latency_ms=100,
    )


@pytest.fixture
def blocked_result() -> StrategistResult:
    return StrategistResult(
        status="BLOCKED", brief=None,
        report="# Blocker Report\n## Status: BLOCKED\nNeed input.", latency_ms=100,
    )


@pytest.fixture
def atomizer_tasks() -> AtomizerResult:
    return AtomizerResult(
        tasks=[
            {"id": "PL-001", "description": "Task 1", "goal": "Implement feature",
             "northstar_goal": "Goal", "target_file": "a.py", "dependencies": []},
            {"id": "PL-002", "description": "Task 2", "goal": "Add tests",
             "northstar_goal": "Goal", "target_file": "b.py", "dependencies": ["PL-001"]},
        ],
        raw_response="[]", latency_ms=50,
    )


@pytest.fixture
def passing_validation() -> ValidationGateResult:
    """Mock validation result that passes."""
    return ValidationGateResult(
        status=ValidationStatus.PASS,
        validator_name="mock_validator",
        timestamp="2026-01-23T00:00:00Z",
        confidence=1.0,
        summary="All checks passed",
    )


class TestGoPath:
    """GO path: Strategist -> Atomizer -> queue.json."""

    def test_full_flow_produces_valid_queue(
        self, workspace: Path, go_result: StrategistResult, atomizer_tasks: AtomizerResult,
        passing_validation: ValidationGateResult
    ) -> None:
        """Full GO flow produces loadable queue.json with correct structure."""
        queue_path = str(workspace / "output" / "queue.json")

        with patch("orchestrator.planning.planner.invoke_strategist") as m_strat, \
             patch("orchestrator.planning.planner.invoke_atomizer") as m_atom, \
             patch("orchestrator.planning.planner.run_physics_validation") as m_physics, \
             patch("orchestrator.planning.planner.run_resolution_validation") as m_resolution:
            m_strat.return_value = go_result
            m_atom.return_value = atomizer_tasks
            m_physics.return_value = passing_validation
            m_resolution.return_value = passing_validation

            planner = PlanningOrchestrator(
                output_dir=str(workspace / "output"), queue_path=queue_path, verbose=False)
            result = planner.plan_phase(
                phase_name="PHASE-TEST",
                northstar_path=str(workspace / "NORTHSTAR.md"),
                roadmap_path=str(workspace / "ROADMAP.yaml"),
            )

            # Verify success and both agents called
            assert result.success and result.status == "GO"
            m_strat.assert_called_once()
            m_atom.assert_called_once()

            # Verify queue.json valid and loadable
            assert Path(result.queue_path).exists()
            data = json.loads(Path(result.queue_path).read_text())
            assert len(data["tasks"]) == 2
            assert data["meta"]["phase"] == "PHASE-TEST"

            # Verify dependencies preserved
            task2 = next(t for t in data["tasks"] if t["id"] == "PL-002")
            assert "PL-001" in task2["dependencies"]

    def test_creates_strategic_brief(
        self, workspace: Path, go_result: StrategistResult, atomizer_tasks: AtomizerResult,
        passing_validation: ValidationGateResult
    ) -> None:
        """GO path saves STRATEGIC_BRIEF.yaml."""
        with patch("orchestrator.planning.planner.invoke_strategist", return_value=go_result), \
             patch("orchestrator.planning.planner.invoke_atomizer", return_value=atomizer_tasks), \
             patch("orchestrator.planning.planner.run_physics_validation", return_value=passing_validation), \
             patch("orchestrator.planning.planner.run_resolution_validation", return_value=passing_validation):
            planner = PlanningOrchestrator(
                output_dir=str(workspace / "output"),
                queue_path=str(workspace / "output" / "queue.json"), verbose=False)
            result = planner.plan_phase("PHASE-TEST",
                str(workspace / "NORTHSTAR.md"), str(workspace / "ROADMAP.yaml"))
            assert result.brief_path and Path(result.brief_path).exists()


class TestBlockedPath:
    """BLOCKED path: Strategist blocks, no Atomizer."""

    def test_stops_before_atomizer(self, workspace: Path, blocked_result: StrategistResult) -> None:
        """BLOCKED status prevents Atomizer call and queue creation."""
        with patch("orchestrator.planning.planner.invoke_strategist", return_value=blocked_result), \
             patch("orchestrator.planning.planner.invoke_atomizer") as m_atom:
            planner = PlanningOrchestrator(
                output_dir=str(workspace / "output"),
                queue_path=str(workspace / "output" / "queue.json"), verbose=False)
            result = planner.plan_phase("PHASE-TEST",
                str(workspace / "NORTHSTAR.md"), str(workspace / "ROADMAP.yaml"))

            assert not result.success and result.status == "BLOCKED"
            assert result.queue_path is None
            m_atom.assert_not_called()

    def test_creates_blocker_report(self, workspace: Path, blocked_result: StrategistResult) -> None:
        """BLOCKED path saves BLOCKER_REPORT.md."""
        with patch("orchestrator.planning.planner.invoke_strategist", return_value=blocked_result):
            planner = PlanningOrchestrator(
                output_dir=str(workspace / "output"),
                queue_path=str(workspace / "output" / "queue.json"), verbose=False)
            result = planner.plan_phase("PHASE-TEST",
                str(workspace / "NORTHSTAR.md"), str(workspace / "ROADMAP.yaml"))
            assert result.report_path and "BLOCKED" in Path(result.report_path).read_text()
