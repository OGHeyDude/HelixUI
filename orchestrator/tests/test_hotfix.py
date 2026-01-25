"""Tests for orchestrator/hotfix.py (ADR-006).

Tests the hotfix module which provides lightweight bypass for trivial changes:
- Skips: Worktree isolation, QA review, DNA check
- Runs: Agent change, lint check, tests (relaxed retry), commit
- Guards: Max 3 files, max 50 lines diff, no test/config files
"""
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from orchestrator.hotfix import (
    check_guardrails,
    check_diff_size,
    HotfixGuardrailResult,
    MAX_FILES_CHANGED,
    MAX_LINES_DIFF,
    BLOCKED_PATTERNS,
)


class TestCheckGuardrails:
    """Tests for check_guardrails function."""

    def test_allows_single_file(self, tmp_path):
        """Single existing file should be allowed."""
        test_file = tmp_path / "ui" / "button.tsx"
        test_file.parent.mkdir(parents=True)
        test_file.write_text("export const Button = () => {}")

        result = check_guardrails(["ui/button.tsx"], tmp_path)

        assert result.allowed is True
        assert result.files_changed == 1
        assert result.reason is None

    def test_allows_max_files(self, tmp_path):
        """Up to MAX_FILES_CHANGED files should be allowed."""
        files = []
        for i in range(MAX_FILES_CHANGED):
            f = tmp_path / f"file{i}.py"
            f.write_text(f"# file {i}")
            files.append(f"file{i}.py")

        result = check_guardrails(files, tmp_path)

        assert result.allowed is True
        assert result.files_changed == MAX_FILES_CHANGED

    def test_blocks_too_many_files(self, tmp_path):
        """More than MAX_FILES_CHANGED files should be blocked."""
        files = []
        for i in range(MAX_FILES_CHANGED + 1):
            f = tmp_path / f"file{i}.py"
            f.write_text(f"# file {i}")
            files.append(f"file{i}.py")

        result = check_guardrails(files, tmp_path)

        assert result.allowed is False
        assert "Too many files" in result.reason
        assert str(MAX_FILES_CHANGED + 1) in result.reason

    def test_blocks_test_files(self, tmp_path):
        """Test files should be blocked."""
        test_file = tmp_path / "test_something.py"
        test_file.write_text("def test_foo(): pass")

        result = check_guardrails(["test_something.py"], tmp_path)

        assert result.allowed is False
        assert "test_" in result.reason

    def test_blocks_spec_files(self, tmp_path):
        """Spec files should be blocked."""
        spec_file = tmp_path / "component.spec.tsx"
        spec_file.write_text("describe('Component', () => {})")

        result = check_guardrails(["component.spec.tsx"], tmp_path)

        assert result.allowed is False
        assert ".spec." in result.reason or "spec." in result.reason

    def test_blocks_config_files(self, tmp_path):
        """Config files should be blocked."""
        config_file = tmp_path / "app.config.ts"
        config_file.write_text("export default {}")

        result = check_guardrails(["app.config.ts"], tmp_path)

        assert result.allowed is False
        assert "config." in result.reason or ".config." in result.reason

    def test_blocks_env_files(self, tmp_path):
        """Environment files should be blocked."""
        env_file = tmp_path / ".env"
        env_file.write_text("SECRET_KEY=abc123")

        result = check_guardrails([".env"], tmp_path)

        assert result.allowed is False
        assert ".env" in result.reason

    def test_blocks_nonexistent_files(self, tmp_path):
        """Non-existent files should be blocked (hotfix is for existing files)."""
        result = check_guardrails(["does_not_exist.py"], tmp_path)

        assert result.allowed is False
        assert "does not exist" in result.reason


class TestCheckDiffSize:
    """Tests for check_diff_size function."""

    def test_allows_small_diff(self, tmp_path, monkeypatch):
        """Small diffs within limit should be allowed."""
        # Mock git diff output
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = " 1 file changed, 10 insertions(+), 5 deletions(-)"

        with patch("subprocess.run", return_value=mock_result):
            result = check_diff_size(tmp_path)

        assert result.allowed is True
        assert result.lines_diff == 15  # 10 + 5

    def test_blocks_large_diff(self, tmp_path):
        """Diffs exceeding MAX_LINES_DIFF should be blocked."""
        # Mock git diff output with large diff
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = f" 1 file changed, {MAX_LINES_DIFF + 10} insertions(+)"

        with patch("subprocess.run", return_value=mock_result):
            result = check_diff_size(tmp_path)

        assert result.allowed is False
        assert "Diff too large" in result.reason
        assert result.lines_diff == MAX_LINES_DIFF + 10

    def test_handles_empty_diff(self, tmp_path):
        """Empty diffs should be allowed."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = ""

        with patch("subprocess.run", return_value=mock_result):
            result = check_diff_size(tmp_path)

        assert result.allowed is True
        assert result.lines_diff == 0

    def test_handles_git_error(self, tmp_path):
        """Git errors should block the hotfix."""
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "fatal: not a git repository"

        with patch("subprocess.run", return_value=mock_result):
            result = check_diff_size(tmp_path)

        assert result.allowed is False
        assert "git diff failed" in result.reason


class TestBlockedPatterns:
    """Verify all blocked patterns are correctly defined."""

    def test_test_patterns_defined(self):
        """Test file patterns should be in blocked list."""
        assert any("test_" in p for p in BLOCKED_PATTERNS)
        assert any("_test." in p for p in BLOCKED_PATTERNS)
        assert any(".test." in p for p in BLOCKED_PATTERNS)

    def test_spec_patterns_defined(self):
        """Spec file patterns should be in blocked list."""
        assert any("spec." in p or ".spec." in p for p in BLOCKED_PATTERNS)

    def test_config_patterns_defined(self):
        """Config file patterns should be in blocked list."""
        assert any("config." in p or ".config." in p for p in BLOCKED_PATTERNS)

    def test_secrets_patterns_defined(self):
        """Secrets-related patterns should be in blocked list."""
        assert any(".env" in p for p in BLOCKED_PATTERNS)
        assert any("secrets" in p for p in BLOCKED_PATTERNS)
        assert any("credentials" in p for p in BLOCKED_PATTERNS)


class TestTaskTypeHotfix:
    """Test TaskType.HOTFIX integration."""

    def test_hotfix_type_exists(self):
        """TaskType.HOTFIX should be defined."""
        from orchestrator.models import TaskType

        assert hasattr(TaskType, "HOTFIX")
        assert TaskType.HOTFIX.value == "hotfix"

    def test_hotfix_type_in_enum(self):
        """TaskType.HOTFIX should be a valid enum member."""
        from orchestrator.models import TaskType

        assert TaskType.HOTFIX in TaskType
        assert TaskType("hotfix") == TaskType.HOTFIX
