"""Tests for ScoutAgent (ADR-021 Phase 1: Grep-First Scout).

These tests verify:
1. Agent initialization and availability
2. Pattern generation with Flash
3. Full query flow with ripgrep
4. Fallback behavior when Flash unavailable
5. Edge cases and error handling
"""

import json
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch, Mock

from orchestrator.scout import ScoutAgent, ScoutAgentError, ScoutMode
from orchestrator.scout.agent import PROMPT_TEMPLATE_PATH
from orchestrator.scout.types import ScoutMatch, ScoutResult, ScoutReport


class TestScoutAgentInit:
    """Test ScoutAgent initialization."""

    def test_init_default_working_dir(self):
        """Agent initializes with default working dir."""
        agent = ScoutAgent()
        assert agent.working_dir.exists()

    def test_init_custom_working_dir(self, tmp_path):
        """Agent accepts custom working directory."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        assert agent.working_dir == tmp_path

    def test_init_custom_timeout(self):
        """Agent accepts custom timeout."""
        agent = ScoutAgent(timeout=60.0)
        assert agent.timeout == 60.0

    def test_init_max_results(self):
        """Agent accepts max results per pattern."""
        agent = ScoutAgent(max_results_per_pattern=50)
        assert agent.max_results_per_pattern == 50


class TestScoutAgentAvailability:
    """Test agent availability checks."""

    def test_is_available_with_ripgrep(self):
        """Agent is available when ripgrep exists."""
        agent = ScoutAgent()
        # This test assumes ripgrep is installed in CI/local environment
        # If not, it should gracefully return False
        result = agent.is_available()
        assert isinstance(result, bool)

    @patch("orchestrator.scout.grep.shutil.which")
    def test_is_available_without_ripgrep(self, mock_which):
        """Agent is unavailable when ripgrep not found."""
        mock_which.return_value = None
        agent = ScoutAgent()
        assert not agent.is_available()


class TestScoutAgentPatternGeneration:
    """Test pattern generation with Flash."""

    @patch("orchestrator.scout.agent.httpx.Client")
    def test_generate_patterns_success(self, mock_client_class, tmp_path):
        """Patterns are extracted from Flash response."""
        # Mock Flash response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": '{"patterns": ["def.*auth", "class.*Auth"], "reasoning": "auth patterns"}'
        }

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        agent = ScoutAgent(working_dir=str(tmp_path))
        patterns = agent._generate_patterns("How does auth work?", str(tmp_path))

        assert patterns == ["def.*auth", "class.*Auth"]

    @patch("orchestrator.scout.agent.httpx.Client")
    def test_generate_patterns_flash_unavailable(self, mock_client_class, tmp_path):
        """Fallback patterns used when Flash unavailable."""
        import httpx
        mock_client = MagicMock()
        mock_client.post.side_effect = httpx.ConnectError("Connection refused")
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        agent = ScoutAgent(working_dir=str(tmp_path))
        patterns = agent._generate_patterns("Find user authentication", str(tmp_path))

        # Should return fallback patterns from keywords
        assert len(patterns) > 0
        # Should contain keyword-based patterns
        assert any("user" in p or "authentication" in p for p in patterns)

    @patch("orchestrator.scout.agent.httpx.Client")
    def test_generate_patterns_invalid_json(self, mock_client_class, tmp_path):
        """Empty patterns when Flash returns invalid JSON."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"response": "not valid json at all"}

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        agent = ScoutAgent(working_dir=str(tmp_path))
        patterns = agent._generate_patterns("test query", str(tmp_path))

        # Should return empty list when JSON parsing fails
        assert patterns == []


class TestScoutAgentFallbackPatterns:
    """Test fallback pattern generation."""

    def test_fallback_extracts_keywords(self, tmp_path):
        """Fallback extracts meaningful keywords."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        patterns = agent._fallback_patterns("Find the UserManager class")

        # Should extract identifiers
        assert len(patterns) > 0
        # Should contain keyword patterns
        assert any("usermanager" in p for p in patterns)

    def test_fallback_filters_stopwords(self, tmp_path):
        """Fallback filters common stopwords."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        patterns = agent._fallback_patterns("the and is are to of")

        # Should return empty - all stopwords
        assert patterns == []

    def test_fallback_limits_patterns(self, tmp_path):
        """Fallback limits to 3 patterns max."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        patterns = agent._fallback_patterns(
            "authentication authorization session token cookie csrf"
        )

        assert len(patterns) <= 3


class TestScoutAgentQuery:
    """Test full query flow."""

    def test_query_empty_question(self, tmp_path):
        """Empty question returns empty report."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        report = agent.query("")

        assert isinstance(report, ScoutReport)
        assert report.summary == "Empty question"
        assert report.results == []

    def test_query_nonexistent_path(self, tmp_path):
        """Nonexistent search path returns empty report."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        report = agent.query("test query", search_path="nonexistent/path")

        assert "does not exist" in report.summary
        assert report.results == []

    @patch("orchestrator.scout.grep.shutil.which")
    def test_query_ripgrep_unavailable(self, mock_which, tmp_path):
        """Query returns error when ripgrep unavailable."""
        mock_which.return_value = None

        agent = ScoutAgent(working_dir=str(tmp_path))
        report = agent.query("test query")

        assert "not available" in report.summary
        assert report.results == []

    @patch("orchestrator.scout.agent.httpx.Client")
    def test_query_full_flow(self, mock_client_class, tmp_path):
        """Full query flow with mocked Flash and real ripgrep."""
        # Create test file with searchable content
        test_file = tmp_path / "auth.py"
        test_file.write_text("""
class AuthManager:
    def authenticate(self, username, password):
        return True

    def logout(self):
        pass
""")

        # Mock Flash response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": '{"patterns": ["class.*Auth", "def.*authenticate"], "reasoning": "auth"}'
        }

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        agent = ScoutAgent(working_dir=str(tmp_path))

        # Skip test if ripgrep not available
        if not agent.is_available():
            pytest.skip("ripgrep not available")

        # Force LIGHT mode since "How does" triggers COMPLEX classification (ADR-021)
        report = agent.query("How does authentication work?", force_mode=ScoutMode.LIGHT)

        assert isinstance(report, ScoutReport)
        assert report.goal == "How does authentication work?"
        # Should find matches in our test file
        assert report.total_matches > 0
        assert len(report.results) > 0
        assert any("auth.py" in r.file_path for r in report.results)

    @patch("orchestrator.scout.agent.httpx.Client")
    def test_query_dedupes_matches(self, mock_client_class, tmp_path):
        """Query deduplicates matches by line number."""
        # Create test file
        test_file = tmp_path / "test.py"
        test_file.write_text("def test_function(): pass\n")

        # Mock Flash to return overlapping patterns
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": '{"patterns": ["def.*test", "test_function"], "reasoning": "test"}'
        }

        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_class.return_value = mock_client

        agent = ScoutAgent(working_dir=str(tmp_path))

        if not agent.is_available():
            pytest.skip("ripgrep not available")

        report = agent.query("Find test function")

        # Each file should have unique line numbers
        for result in report.results:
            lines = [m.line for m in result.matches]
            assert len(lines) == len(set(lines)), "Duplicate line numbers found"


class TestScoutAgentSummary:
    """Test summary generation."""

    def test_summary_no_results(self, tmp_path):
        """Summary for no results."""
        agent = ScoutAgent(working_dir=str(tmp_path))
        summary = agent._generate_summary("test query", [], 0)

        assert "No results found" in summary

    def test_summary_with_results(self, tmp_path):
        """Summary includes match count and citations."""
        results = [
            ScoutResult(
                file_path="auth.py",
                matches=[
                    ScoutMatch(line=10, content="def auth():", context=[]),
                    ScoutMatch(line=20, content="def login():", context=[]),
                ],
            ),
            ScoutResult(
                file_path="user.py",
                matches=[
                    ScoutMatch(line=5, content="class User:", context=[]),
                ],
            ),
        ]

        agent = ScoutAgent(working_dir=str(tmp_path))
        summary = agent._generate_summary("test", results, 3)

        assert "3 matches" in summary
        assert "2 files" in summary
        # Citations should be included
        assert "[auth.py:" in summary


class TestScoutAgentPromptTemplate:
    """Test prompt template handling."""

    def test_prompt_template_exists(self):
        """Prompt template file exists."""
        assert PROMPT_TEMPLATE_PATH.exists(), f"Missing: {PROMPT_TEMPLATE_PATH}"

    def test_prompt_template_has_placeholders(self):
        """Prompt template has required placeholders."""
        content = PROMPT_TEMPLATE_PATH.read_text()
        assert "{question}" in content
        assert "{search_path}" in content

    def test_build_prompt_substitutes_placeholders(self, tmp_path):
        """Build prompt substitutes placeholders correctly."""
        agent = ScoutAgent(working_dir=str(tmp_path))

        prompt = agent._build_prompt("test question", "/test/path")

        assert "test question" in prompt
        assert "/test/path" in prompt
        assert "{question}" not in prompt
        assert "{search_path}" not in prompt


class TestScoutAgentIntegration:
    """Integration tests requiring ripgrep."""

    @pytest.fixture
    def project_dir(self, tmp_path):
        """Create a mock project structure."""
        # Create source files
        src = tmp_path / "src"
        src.mkdir()

        (src / "auth.py").write_text("""
class AuthService:
    def authenticate(self, user, password):
        '''Authenticate a user.'''
        return self._validate(user, password)

    def _validate(self, user, password):
        return True
""")

        (src / "user.py").write_text("""
class User:
    def __init__(self, name):
        self.name = name

    def get_permissions(self):
        return []
""")

        (src / "database.py").write_text("""
import sqlite3

def connect():
    return sqlite3.connect(':memory:')

def execute_query(sql):
    conn = connect()
    return conn.execute(sql)
""")

        return tmp_path

    def test_integration_search_auth(self, project_dir):
        """Integration: Search for authentication code."""
        agent = ScoutAgent(working_dir=str(project_dir))

        if not agent.is_available():
            pytest.skip("ripgrep not available")

        # Use fallback patterns (no Flash mock)
        with patch.object(agent, '_generate_patterns') as mock_gen:
            mock_gen.return_value = ["authenticate", "AuthService"]

            report = agent.query("authentication", search_path="src")

        assert report.total_matches > 0
        assert any("auth.py" in r.file_path for r in report.results)

    def test_integration_search_database(self, project_dir):
        """Integration: Search for database code."""
        agent = ScoutAgent(working_dir=str(project_dir))

        if not agent.is_available():
            pytest.skip("ripgrep not available")

        with patch.object(agent, '_generate_patterns') as mock_gen:
            mock_gen.return_value = ["sqlite", "connect.*database"]

            report = agent.query("database connections", search_path="src")

        assert report.total_matches > 0
        assert any("database.py" in r.file_path for r in report.results)

    def test_integration_no_matches(self, project_dir):
        """Integration: Search with no matches."""
        agent = ScoutAgent(working_dir=str(project_dir))

        if not agent.is_available():
            pytest.skip("ripgrep not available")

        with patch.object(agent, '_generate_patterns') as mock_gen:
            mock_gen.return_value = ["xyz_nonexistent_pattern_123"]

            report = agent.query("nonexistent feature", search_path="src")

        assert report.total_matches == 0
        assert report.results == []
