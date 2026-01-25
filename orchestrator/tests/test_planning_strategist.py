"""Tests for Strategist GO and BLOCKED flows.

Tests verify:
GO Flow (PL-015):
1. When given a valid phase with met prerequisites -> returns GO verdict
2. STRATEGIC_BRIEF.yaml is generated with correct structure
3. Contains: validation, prerequisites, risks, decisions, verdict fields

BLOCKED Flow (PL-016):
1. When given a phase with unmet prerequisites -> returns BLOCKED verdict
2. BLOCKER_REPORT.md is generated with questions for user
3. Contains: what's blocking, questions needed, suggested actions

Run with: pytest orchestrator/tests/test_planning_strategist.py -v
"""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.planning.strategist import (
    StrategistResult,
    parse_strategist_response,
    save_blocker_report,
    save_brief,
    load_context_files,
    StrategistError,
)


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def blocked_yaml_response() -> str:
    """Sample BLOCKED response in YAML format."""
    return """```yaml
status: BLOCKED
blockers:
  - type: prerequisite
    description: ADR-003 not linked in NORTHSTAR
  - type: user_decision
    description: Deployment strategy not defined
questions:
  - What deployment approach should we use?
  - Should we prioritize speed or cost optimization?
suggested_actions:
  - Create ADR-003 and link it in NORTHSTAR
  - Schedule decision meeting with stakeholders
```"""


@pytest.fixture
def blocked_markdown_response() -> str:
    """Sample BLOCKED response in Markdown format."""
    return """# Blocker Report

## Status: BLOCKED

## What's Blocking
- ADR-003 not linked in NORTHSTAR
- Database migration strategy undefined

## Questions for User
1. What deployment approach should we use?
2. Should we prioritize speed or cost optimization?

## Suggested Actions
- Create ADR-003 and link it in NORTHSTAR
- Schedule decision meeting with stakeholders
"""


@pytest.fixture
def go_yaml_response() -> str:
    """Sample GO response in YAML format."""
    return """```yaml
status: GO
alignment: High
risks:
  - type: technical
    severity: low
    description: Minor performance concern
decisions:
  - decision: Use PostgreSQL
    rationale: Existing team expertise
```"""


@pytest.fixture
def go_full_brief_response() -> str:
    """Complete GO response with all required STRATEGIC_BRIEF fields."""
    return """```yaml
status: GO
validation:
  northstar_alignment: true
  phase_exists: true
  description: "Phase aligns with NORTHSTAR goals"
prerequisites:
  met: true
  items:
    - name: "ADR-001 exists"
      status: complete
    - name: "PHASE-010 complete"
      status: complete
risks:
  - id: RISK-001
    description: "Test coverage may be incomplete"
    mitigation: "Add integration tests"
    severity: medium
decisions:
  technical:
    - decision: "Use pytest for testing"
      rationale: "Project standard"
  user_facing: []
verdict: GO
```"""


# =============================================================================
# parse_strategist_response BLOCKED Tests
# =============================================================================


class TestParseStrategistResponseBlocked:
    """Tests for parsing BLOCKED responses."""

    def test_parse_blocked_yaml_response(self, blocked_yaml_response: str) -> None:
        """YAML with status: BLOCKED returns BLOCKED result."""
        result = parse_strategist_response(blocked_yaml_response)

        assert result.status == "BLOCKED"
        assert result.brief is None
        assert result.report is not None
        assert "BLOCKED" in result.report

    def test_parse_blocked_markdown_response(
        self, blocked_markdown_response: str
    ) -> None:
        """Markdown with Blocker Report header returns BLOCKED result."""
        result = parse_strategist_response(blocked_markdown_response)

        assert result.status == "BLOCKED"
        assert result.brief is None
        assert result.report == blocked_markdown_response

    def test_blocked_response_contains_blockers_info(
        self, blocked_yaml_response: str
    ) -> None:
        """BLOCKED report contains blocking information."""
        result = parse_strategist_response(blocked_yaml_response)

        assert "prerequisite" in result.report.lower() or "blocking" in result.report.lower()

    def test_blocked_response_contains_questions(
        self, blocked_yaml_response: str
    ) -> None:
        """BLOCKED report contains questions for user."""
        result = parse_strategist_response(blocked_yaml_response)

        assert "question" in result.report.lower()

    def test_blocked_response_contains_suggested_actions(
        self, blocked_yaml_response: str
    ) -> None:
        """BLOCKED report contains suggested actions."""
        result = parse_strategist_response(blocked_yaml_response)

        assert "suggested" in result.report.lower() or "action" in result.report.lower()


class TestParseStrategistResponseGo:
    """Tests for parsing GO responses (contrast with BLOCKED)."""

    def test_parse_go_yaml_response(self, go_yaml_response: str) -> None:
        """YAML with status: GO returns GO result with brief."""
        result = parse_strategist_response(go_yaml_response)

        assert result.status == "GO"
        assert result.brief is not None
        assert result.report is None


# =============================================================================
# GO Flow Tests (PL-015)
# =============================================================================


class TestStrategistGoFlowBriefStructure:
    """Tests for STRATEGIC_BRIEF structure in GO flow."""

    def test_go_brief_has_validation_field(
        self, go_full_brief_response: str
    ) -> None:
        """STRATEGIC_BRIEF contains validation section."""
        result = parse_strategist_response(go_full_brief_response)

        assert result.status == "GO"
        assert "validation" in result.brief
        assert result.brief["validation"]["northstar_alignment"] is True

    def test_go_brief_has_prerequisites_field(
        self, go_full_brief_response: str
    ) -> None:
        """STRATEGIC_BRIEF contains prerequisites section."""
        result = parse_strategist_response(go_full_brief_response)

        prereqs = result.brief["prerequisites"]
        assert prereqs["met"] is True
        assert "items" in prereqs
        assert len(prereqs["items"]) == 2

    def test_go_brief_has_risks_field(
        self, go_full_brief_response: str
    ) -> None:
        """STRATEGIC_BRIEF contains risks section."""
        result = parse_strategist_response(go_full_brief_response)

        risks = result.brief["risks"]
        assert isinstance(risks, list)
        assert len(risks) > 0

        risk = risks[0]
        assert "id" in risk
        assert "description" in risk
        assert "mitigation" in risk
        assert "severity" in risk

    def test_go_brief_has_decisions_field(
        self, go_full_brief_response: str
    ) -> None:
        """STRATEGIC_BRIEF contains decisions section."""
        result = parse_strategist_response(go_full_brief_response)

        decisions = result.brief["decisions"]
        assert "technical" in decisions
        assert "user_facing" in decisions

    def test_go_brief_has_verdict_field(
        self, go_full_brief_response: str
    ) -> None:
        """STRATEGIC_BRIEF contains verdict field."""
        result = parse_strategist_response(go_full_brief_response)

        assert result.brief["verdict"] == "GO"


class TestSaveBrief:
    """Tests for STRATEGIC_BRIEF.yaml file generation."""

    def test_save_brief_creates_file(self, go_full_brief_response: str) -> None:
        """save_brief creates YAML file at specified path."""
        result = parse_strategist_response(go_full_brief_response)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "STRATEGIC_BRIEF.yaml"
            result_path = save_brief(result.brief, str(output_path))

            assert Path(result_path).exists()
            content = Path(result_path).read_text()
            assert "status: GO" in content

    def test_save_brief_creates_parent_dirs(
        self, go_full_brief_response: str
    ) -> None:
        """save_brief creates parent directories if needed."""
        result = parse_strategist_response(go_full_brief_response)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "nested" / "path" / "BRIEF.yaml"
            result_path = save_brief(result.brief, str(output_path))

            assert Path(result_path).exists()


class TestLoadContextFiles:
    """Tests for loading NORTHSTAR and ROADMAP context files."""

    def test_loads_northstar_content(self) -> None:
        """Loads NORTHSTAR.md content successfully."""
        with tempfile.TemporaryDirectory() as tmpdir:
            northstar = Path(tmpdir) / "NORTHSTAR.md"
            roadmap = Path(tmpdir) / "ROADMAP.yaml"
            northstar.write_text("# Goals\n- Build orchestrator")
            roadmap.write_text("phases: []")

            result = load_context_files(str(northstar), str(roadmap))

            assert "Build orchestrator" in result["northstar_content"]

    def test_missing_northstar_raises_error(self) -> None:
        """Raises StrategistError when NORTHSTAR not found."""
        with tempfile.TemporaryDirectory() as tmpdir:
            roadmap = Path(tmpdir) / "ROADMAP.yaml"
            roadmap.write_text("phases: []")

            with pytest.raises(StrategistError, match="NORTHSTAR not found"):
                load_context_files("/nonexistent/NORTHSTAR.md", str(roadmap))


class TestStrategistGoWithMockedProxy:
    """Integration tests for GO flow with mocked HC-Pro proxy."""

    @patch("orchestrator.planning.strategist.httpx.Client")
    @patch("orchestrator.planning.strategist.load_prompt_template")
    def test_strategist_returns_go_on_valid_phase(
        self,
        mock_load_template: MagicMock,
        mock_httpx_client: MagicMock,
    ) -> None:
        """Strategist returns GO when prerequisites are met."""
        from orchestrator.planning.strategist import invoke_strategist

        mock_load_template.return_value = "Test template {northstar_content}"

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": """```yaml
status: GO
validation:
  northstar_alignment: true
  phase_exists: true
prerequisites:
  met: true
  items: []
risks: []
decisions:
  technical: []
  user_facing: []
verdict: GO
```"""
        }

        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        with tempfile.TemporaryDirectory() as tmpdir:
            northstar_path = Path(tmpdir) / "NORTHSTAR.md"
            roadmap_path = Path(tmpdir) / "ROADMAP.yaml"
            northstar_path.write_text("# NORTHSTAR\n- Goal 1")
            roadmap_path.write_text("phases:\n  - name: PHASE-015")

            result = invoke_strategist(
                phase_name="PHASE-015: Test Strategist GO",
                northstar_path=str(northstar_path),
                roadmap_path=str(roadmap_path),
            )

        assert result.status == "GO"
        assert result.brief is not None
        assert result.brief["verdict"] == "GO"
        assert result.latency_ms >= 0

    @patch("orchestrator.planning.strategist.httpx.Client")
    @patch("orchestrator.planning.strategist.load_prompt_template")
    def test_go_result_has_latency(
        self,
        mock_load_template: MagicMock,
        mock_httpx_client: MagicMock,
    ) -> None:
        """GO result includes latency measurement."""
        from orchestrator.planning.strategist import invoke_strategist

        mock_load_template.return_value = "Test template {northstar_content}"

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "```yaml\nstatus: GO\nverdict: GO\n```"
        }

        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        with tempfile.TemporaryDirectory() as tmpdir:
            northstar_path = Path(tmpdir) / "NORTHSTAR.md"
            roadmap_path = Path(tmpdir) / "ROADMAP.yaml"
            northstar_path.write_text("# NORTHSTAR")
            roadmap_path.write_text("phases: []")

            result = invoke_strategist(
                phase_name="TEST-PHASE",
                northstar_path=str(northstar_path),
                roadmap_path=str(roadmap_path),
            )

        assert result.latency_ms >= 0


# =============================================================================
# save_blocker_report Tests
# =============================================================================


class TestSaveBlockerReport:
    """Tests for BLOCKER_REPORT.md file generation."""

    def test_save_blocker_report_creates_file(
        self, blocked_markdown_response: str
    ) -> None:
        """save_blocker_report creates file at specified path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "BLOCKER_REPORT.md"

            result_path = save_blocker_report(
                blocked_markdown_response, str(output_path)
            )

            assert Path(result_path).exists()
            assert Path(result_path).read_text() == blocked_markdown_response

    def test_save_blocker_report_creates_parent_dirs(
        self, blocked_markdown_response: str
    ) -> None:
        """save_blocker_report creates parent directories if needed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "nested" / "path" / "BLOCKER_REPORT.md"

            result_path = save_blocker_report(
                blocked_markdown_response, str(output_path)
            )

            assert Path(result_path).exists()

    def test_blocker_report_contains_required_sections(
        self, blocked_markdown_response: str
    ) -> None:
        """Saved BLOCKER_REPORT contains blocking info, questions, actions."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "BLOCKER_REPORT.md"
            save_blocker_report(blocked_markdown_response, str(output_path))

            content = output_path.read_text()

            # Check for required sections
            assert "What's Blocking" in content or "Blocking" in content
            assert "Questions" in content
            assert "Actions" in content or "Suggested" in content


# =============================================================================
# Integration: Mock Proxy Call Tests
# =============================================================================


class TestStrategistBlockedWithMockedProxy:
    """Integration tests with mocked HC-Pro proxy call."""

    @patch("orchestrator.planning.strategist.httpx.Client")
    @patch("orchestrator.planning.strategist.load_prompt_template")
    def test_strategist_returns_blocked_on_unmet_prerequisites(
        self,
        mock_load_template: MagicMock,
        mock_httpx_client: MagicMock,
    ) -> None:
        """Strategist returns BLOCKED when prerequisites aren't met."""
        from orchestrator.planning.strategist import invoke_strategist

        # Setup mocks
        mock_load_template.return_value = "Test template {northstar_content}"

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": """# Blocker Report

## Status: BLOCKED

## What's Blocking
- PHASE-010 not complete (prerequisite)
- ADR-005 missing

## Questions for User
1. Should we proceed without ADR-005?

## Suggested Actions
- Complete PHASE-010 first
- Draft ADR-005
"""
        }

        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        # Create temp files for context
        with tempfile.TemporaryDirectory() as tmpdir:
            northstar_path = Path(tmpdir) / "NORTHSTAR.md"
            roadmap_path = Path(tmpdir) / "ROADMAP.yaml"
            northstar_path.write_text("# NORTHSTAR\n- Goal 1")
            roadmap_path.write_text("phases:\n  - name: PHASE-011")

            result = invoke_strategist(
                phase_name="PHASE-011",
                northstar_path=str(northstar_path),
                roadmap_path=str(roadmap_path),
            )

        # Verify BLOCKED result
        assert result.status == "BLOCKED"
        assert result.report is not None
        assert "PHASE-010" in result.report or "prerequisite" in result.report.lower()

    @patch("orchestrator.planning.strategist.httpx.Client")
    @patch("orchestrator.planning.strategist.load_prompt_template")
    def test_blocked_result_has_latency(
        self,
        mock_load_template: MagicMock,
        mock_httpx_client: MagicMock,
    ) -> None:
        """BLOCKED result includes latency measurement."""
        from orchestrator.planning.strategist import invoke_strategist

        mock_load_template.return_value = "Test template {northstar_content}"

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": "## Status: BLOCKED\n\n## What's Blocking\n- Test"
        }

        mock_client_instance = MagicMock()
        mock_client_instance.__enter__ = MagicMock(return_value=mock_client_instance)
        mock_client_instance.__exit__ = MagicMock(return_value=False)
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value = mock_client_instance

        with tempfile.TemporaryDirectory() as tmpdir:
            northstar_path = Path(tmpdir) / "NORTHSTAR.md"
            roadmap_path = Path(tmpdir) / "ROADMAP.yaml"
            northstar_path.write_text("# NORTHSTAR")
            roadmap_path.write_text("phases: []")

            result = invoke_strategist(
                phase_name="TEST-PHASE",
                northstar_path=str(northstar_path),
                roadmap_path=str(roadmap_path),
            )

        assert result.latency_ms >= 0
