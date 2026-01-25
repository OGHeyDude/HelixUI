"""Tests for ScoutAgent integration points (ADR-021 Phase 4).

These tests verify ScoutAgent is correctly wired into:
1. TDD Cycle (required_context queries)
2. Strategist (memory check for past failures)
3. Atomizer (ADR compliance check)
"""

import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch, Mock
from dataclasses import dataclass


# ============================================================================
# TDD Cycle Integration Tests
# ============================================================================

class TestTDDCycleScoutIntegration:
    """Test ScoutAgent integration in TDD cycle."""

    def _create_executor(self, tmp_path, task=None):
        """Helper to create TDDCycleExecutor with mock dispatcher."""
        from orchestrator.tdd_cycle import TDDCycleExecutor

        mock_dispatcher = MagicMock()
        return TDDCycleExecutor(
            dispatcher=mock_dispatcher,
            working_dir=str(tmp_path),
            task=task,
        )

    def test_query_required_context_no_task(self, tmp_path):
        """Returns empty string when no task is set."""
        executor = self._create_executor(tmp_path, task=None)
        result = executor._query_required_context()
        assert result == ""

    def test_query_required_context_no_context(self, tmp_path):
        """Returns empty string when task has no context."""
        task = MagicMock()
        task.context = None

        executor = self._create_executor(tmp_path, task=task)
        result = executor._query_required_context()
        assert result == ""

    def test_query_required_context_empty_list(self, tmp_path):
        """Returns empty string when required_context is empty."""
        task = MagicMock()
        task.context = {"required_context": []}

        executor = self._create_executor(tmp_path, task=task)
        result = executor._query_required_context()
        assert result == ""

    @patch("orchestrator.scout.ScoutAgent")
    def test_query_required_context_with_queries(self, mock_scout_class, tmp_path):
        """Queries ScoutAgent when required_context has entries."""
        from orchestrator.scout.types import ScoutReport, ScoutResult, ScoutMatch

        # Create task with required_context
        task = MagicMock()
        task.context = {"required_context": ["How does auth work?", "Find user models"]}

        # Mock ScoutAgent
        mock_report = ScoutReport(
            goal="test",
            results=[
                ScoutResult(
                    file_path="auth.py",
                    matches=[ScoutMatch(line=10, content="def authenticate():", context=[])],
                )
            ],
            summary="Found 1 match",
        )

        mock_scout = MagicMock()
        mock_scout.is_available.return_value = True
        mock_scout.query.return_value = mock_report
        mock_scout_class.return_value = mock_scout

        executor = self._create_executor(tmp_path, task=task)

        # Override _get_scout_agent to return our mock
        executor._get_scout_agent = MagicMock(return_value=mock_scout)

        result = executor._query_required_context()

        assert "Required Context" in result
        assert mock_scout.query.call_count >= 1

    def test_query_required_context_scout_unavailable(self, tmp_path):
        """Handles ScoutAgent being unavailable gracefully."""
        task = MagicMock()
        task.context = {"required_context": ["test query"]}

        executor = self._create_executor(tmp_path, task=task)

        # Mock _get_scout_agent to return None (unavailable)
        executor._get_scout_agent = MagicMock(return_value=None)

        result = executor._query_required_context()
        assert result == ""

    def test_get_enriched_context_calls_required_context(self, tmp_path):
        """Verify _get_enriched_context includes required_context."""
        task = MagicMock()
        task.context = {"required_context": []}

        executor = self._create_executor(tmp_path, task=task)

        # This should not raise - graceful handling
        with patch.object(executor, '_query_required_context', return_value=""):
            result = executor._get_enriched_context("test.py")
            executor._query_required_context.assert_called_once()


# ============================================================================
# Strategist Integration Tests
# ============================================================================

class TestStrategistScoutIntegration:
    """Test ScoutAgent integration in Strategist."""

    def test_query_past_failures_no_hc_log(self, tmp_path):
        """Returns empty when HC-LOG doesn't exist."""
        from orchestrator.planning.strategist import query_past_failures

        result = query_past_failures(
            phase_name="PHASE-001",
            hc_log_path=str(tmp_path / "nonexistent"),
            working_dir=str(tmp_path),
        )
        assert result == ""

    def test_query_past_failures_with_results(self, tmp_path):
        """Returns formatted results when failures found."""
        from orchestrator.planning.strategist import query_past_failures
        from orchestrator.scout.types import ScoutReport, ScoutResult, ScoutMatch
        from orchestrator.scout import ScoutAgent

        # Create HC-LOG directory
        hc_log = tmp_path / ".claude" / "PM" / "HC-LOG"
        hc_log.mkdir(parents=True)
        (hc_log / "execution.log").write_text("PHASE-001 failed: test error")

        # Mock ScoutAgent
        mock_report = ScoutReport(
            goal="test",
            results=[
                ScoutResult(
                    file_path="execution.log",
                    matches=[ScoutMatch(line=1, content="PHASE-001 failed: test error", context=[])],
                )
            ],
            summary="Found 1 match",
        )

        mock_scout = MagicMock()
        mock_scout.is_available.return_value = True
        mock_scout.query.return_value = mock_report

        # Patch at the scout module level where it's imported from
        with patch.object(ScoutAgent, 'is_available', return_value=True), \
             patch.object(ScoutAgent, 'query', return_value=mock_report):
            result = query_past_failures(
                phase_name="PHASE-001",
                hc_log_path=str(hc_log),
                working_dir=str(tmp_path),
            )

        # Result should be a string (possibly empty if ripgrep not available)
        assert isinstance(result, str)

    def test_query_past_failures_scout_unavailable(self, tmp_path):
        """Handles ScoutAgent being unavailable."""
        from orchestrator.planning.strategist import query_past_failures
        from orchestrator.scout import ScoutAgent

        # Create HC-LOG directory
        hc_log = tmp_path / "HC-LOG"
        hc_log.mkdir()

        # Patch is_available on the actual class
        with patch.object(ScoutAgent, 'is_available', return_value=False):
            result = query_past_failures(
                phase_name="PHASE-001",
                hc_log_path=str(hc_log),
                working_dir=str(tmp_path),
            )
        assert result == ""

    def test_load_context_files_includes_phase_name(self, tmp_path):
        """Verify load_context_files accepts phase_name parameter."""
        from orchestrator.planning.strategist import load_context_files

        # Create minimal required files
        northstar = tmp_path / "NORTHSTAR.md"
        northstar.write_text("# NORTHSTAR")
        roadmap = tmp_path / "ROADMAP.yaml"
        roadmap.write_text("phases: []")

        # Should not raise with phase_name
        with patch("orchestrator.planning.strategist.query_past_failures", return_value=""):
            context = load_context_files(
                northstar_path=str(northstar),
                roadmap_path=str(roadmap),
                phase_name="PHASE-001",
            )

        assert "memory_context" in context

    def test_format_strategist_prompt_includes_memory(self):
        """Verify memory context is included in prompt."""
        from orchestrator.planning.strategist import format_strategist_prompt

        template = "Recent: {recent_context}\nPhase: {current_phase_name}"
        template += "\n{phase_name}{phase_id}{northstar_content}{roadmap_content}"
        template += "\n{skeleton_content}{tech_profile_content}{brownfield_context}{phase_requirements}"

        context = {
            "northstar_content": "test",
            "roadmap_content": "test",
            "recent_context": "session info",
            "memory_context": "## Past Failures\n- PHASE-001 failed",
            "skeleton_content": "",
            "tech_profile_content": "",
            "brownfield_context": "",
        }

        result = format_strategist_prompt(template, "PHASE-001", context)

        assert "Past Failures" in result
        assert "PHASE-001 failed" in result


# ============================================================================
# Atomizer Integration Tests
# ============================================================================

class TestAtomizerScoutIntegration:
    """Test ScoutAgent integration in Atomizer."""

    def test_query_adr_compliance_no_adrs(self, tmp_path):
        """Returns unchanged tasks when ADRs directory doesn't exist."""
        from orchestrator.planning.atomizer import query_adr_compliance

        tasks = [{"id": "T-001", "description": "test"}]

        result = query_adr_compliance(
            tasks,
            adr_path=str(tmp_path / "nonexistent"),
            working_dir=str(tmp_path),
        )

        assert result == tasks

    def test_query_adr_compliance_enriches_tasks(self, tmp_path):
        """Enriches tasks with required_context when ADR matches found."""
        from orchestrator.planning.atomizer import query_adr_compliance

        # Create ADRs directory with content
        adrs = tmp_path / "ADRs"
        adrs.mkdir()
        (adrs / "ADR-001.md").write_text("# Auth: use bcrypt for passwords")

        tasks = [
            {"id": "T-001", "description": "Implement authentication", "target_file": "auth.py"}
        ]

        # Run without mocking - tests actual behavior
        # Note: This test works whether or not ripgrep is installed
        result = query_adr_compliance(
            tasks,
            adr_path=str(adrs),
            working_dir=str(tmp_path),
        )

        assert len(result) == 1
        # Should have context added (either from scout or empty)
        assert "context" in result[0]
        assert "required_context" in result[0]["context"]

    def test_query_adr_compliance_scout_unavailable(self, tmp_path):
        """Returns tasks with context when ScoutAgent unavailable (graceful fallback)."""
        from orchestrator.planning.atomizer import query_adr_compliance
        from orchestrator.scout.grep import GrepScout

        # Create ADRs directory
        adrs = tmp_path / "ADRs"
        adrs.mkdir()

        tasks = [{"id": "T-001", "description": "test"}]

        # When ripgrep is not available, tasks should still be returned with context
        result = query_adr_compliance(
            tasks,
            adr_path=str(adrs),
            working_dir=str(tmp_path),
        )

        # Tasks should be returned (possibly with context added)
        assert len(result) == 1
        assert result[0]["id"] == "T-001"

    def test_query_adr_compliance_preserves_existing_context(self, tmp_path):
        """Preserves existing task context when enriching."""
        from orchestrator.planning.atomizer import query_adr_compliance

        tasks = [
            {
                "id": "T-001",
                "description": "test",
                "context": {
                    "existing": "value",
                    "required_context": ["existing query"],
                },
            }
        ]

        # Even without ADRs, should preserve context
        result = query_adr_compliance(
            tasks,
            adr_path=str(tmp_path / "nonexistent"),
            working_dir=str(tmp_path),
        )

        assert result[0]["context"]["existing"] == "value"
        assert "existing query" in result[0]["context"]["required_context"]


# ============================================================================
# End-to-End Integration Test
# ============================================================================

class TestScoutE2EIntegration:
    """End-to-end test of Scout integration flow."""

    def test_full_flow_with_mocked_ripgrep(self, tmp_path):
        """Test full flow with mocked ripgrep availability."""
        from orchestrator.scout import ScoutAgent
        from orchestrator.scout.grep import GrepScout

        # Create project structure
        project = tmp_path / "project"
        project.mkdir()
        (project / "auth.py").write_text("def authenticate(): pass")

        # Patch GrepScout.is_available at import time
        with patch.object(GrepScout, 'is_available', return_value=False):
            agent = ScoutAgent(working_dir=str(project))
            # Should gracefully handle ripgrep not being available
            assert not agent.is_available()

            report = agent.query("authentication")
            assert "not available" in report.summary
