"""Tests for wiki_agent approval workflow (ADR-009).

Tests cover:
- WikiProposal dataclass
- ApprovalResult dataclass
- WikiApprovalManager operations (mock git)
- Module-level convenience functions
"""

import pytest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
import tempfile
import shutil

from orchestrator.wiki_agent.approval import (
    WikiProposal,
    ApprovalResult,
    WikiApprovalManager,
    list_pending_wiki_updates,
    approve_wiki_update,
    reject_wiki_update,
    propose_wiki_update,
)
from orchestrator.wiki_agent.generator import WikiUpdate
from orchestrator.wiki_agent.publisher import PublishResult


class TestWikiProposal:
    """Test WikiProposal dataclass."""

    def test_basic_creation(self):
        """Create a basic proposal."""
        proposal = WikiProposal(
            branch="docs/wiki-sync-20260118-143000",
            task_id="BF-002",
        )
        assert proposal.branch == "docs/wiki-sync-20260118-143000"
        assert proposal.task_id == "BF-002"
        assert proposal.pages == []
        assert proposal.requires_review is True

    def test_with_all_fields(self):
        """Create a proposal with all fields."""
        created = datetime(2026, 1, 18, 14, 30, 0)
        proposal = WikiProposal(
            branch="docs/wiki-sync-20260118-143000",
            task_id="BF-002",
            pages=["wiki/architecture/foo.md", "wiki/reference/bar.md"],
            created_at=created,
            commit_message="Wiki update for BF-002",
            requires_review=False,
        )
        assert proposal.pages == ["wiki/architecture/foo.md", "wiki/reference/bar.md"]
        assert proposal.created_at == created
        assert proposal.commit_message == "Wiki update for BF-002"
        assert proposal.requires_review is False


class TestApprovalResult:
    """Test ApprovalResult dataclass."""

    def test_success_result(self):
        """Create a successful result."""
        result = ApprovalResult(
            success=True,
            message="Wiki update merged",
            branch="docs/wiki-sync-20260118-143000",
        )
        assert result.success is True
        assert result.message == "Wiki update merged"
        assert result.branch == "docs/wiki-sync-20260118-143000"
        assert result.error is None

    def test_failure_result(self):
        """Create a failed result."""
        result = ApprovalResult(
            success=False,
            message="Merge failed",
            branch="docs/wiki-sync-20260118-143000",
            error="Conflict in wiki/foo.md",
        )
        assert result.success is False
        assert result.error == "Conflict in wiki/foo.md"


class TestWikiApprovalManager:
    """Test WikiApprovalManager class."""

    @pytest.fixture
    def temp_project(self):
        """Create a temporary project directory."""
        temp_dir = tempfile.mkdtemp()
        yield Path(temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)

    @pytest.fixture
    def manager(self, temp_project):
        """Create a WikiApprovalManager instance."""
        return WikiApprovalManager(project_root=temp_project)

    def test_init_default_root(self):
        """Manager defaults to cwd when no project_root given."""
        manager = WikiApprovalManager()
        assert manager.project_root == Path.cwd()

    def test_init_custom_root(self, temp_project):
        """Manager uses custom project_root."""
        manager = WikiApprovalManager(project_root=temp_project)
        assert manager.project_root == temp_project

    def test_extract_task_id_from_for_pattern(self, manager):
        """Extract task ID from 'for TASK-ID' pattern."""
        commit_msg = "docs(wiki): Stage wiki updates for BF-002"
        task_id = manager._extract_task_id(commit_msg)
        assert task_id == "BF-002"

    def test_extract_task_id_from_colon_pattern(self, manager):
        """Extract task ID from 'TASK-ID:' pattern."""
        commit_msg = "T-001: Update wiki pages"
        task_id = manager._extract_task_id(commit_msg)
        assert task_id == "T-001"

    def test_extract_task_id_from_bracket_pattern(self, manager):
        """Extract task ID from '[TASK-ID]' pattern."""
        commit_msg = "[BF-003] Wiki sync"
        task_id = manager._extract_task_id(commit_msg)
        assert task_id == "BF-003"

    def test_extract_task_id_no_match(self, manager):
        """Return empty string when no task ID found."""
        commit_msg = "Generic commit message"
        task_id = manager._extract_task_id(commit_msg)
        assert task_id == ""

    def test_extract_pages_from_commit_bullet_list(self, manager):
        """Extract pages from bullet list in commit message."""
        commit_msg = """Pages affected:
- wiki/architecture/foo.md
- wiki/reference/bar.md"""
        pages = manager._extract_pages_from_commit(commit_msg)
        assert "wiki/architecture/foo.md" in pages
        assert "wiki/reference/bar.md" in pages

    def test_extract_pages_from_commit_inline(self, manager):
        """Extract pages from inline mention in commit message."""
        commit_msg = "Updated wiki/reference/cli.md"
        pages = manager._extract_pages_from_commit(commit_msg)
        assert "wiki/reference/cli.md" in pages

    @patch.object(WikiApprovalManager, "list_pending")
    def test_resolve_branch_full_name(self, mock_list, manager):
        """Resolve full branch name directly."""
        branch = manager._resolve_branch("docs/wiki-sync-20260118-143000")
        # Full name is returned as-is without checking pending
        assert branch == "docs/wiki-sync-20260118-143000"

    @patch.object(WikiApprovalManager, "list_pending")
    def test_resolve_branch_by_task_id(self, mock_list, manager):
        """Resolve branch by task ID."""
        mock_list.return_value = [
            WikiProposal(
                branch="docs/wiki-sync-20260118-143000",
                task_id="BF-002",
            )
        ]
        branch = manager._resolve_branch("BF-002")
        assert branch == "docs/wiki-sync-20260118-143000"

    @patch.object(WikiApprovalManager, "list_pending")
    def test_resolve_branch_not_found(self, mock_list, manager):
        """Return None when branch not found."""
        mock_list.return_value = []
        branch = manager._resolve_branch("UNKNOWN")
        assert branch is None

    @patch.object(WikiApprovalManager, "_resolve_branch")
    @patch.object(WikiApprovalManager, "_acknowledge_escalation")
    def test_approve_success(self, mock_ack, mock_resolve, manager):
        """Approve merges the branch."""
        mock_resolve.return_value = "docs/wiki-sync-20260118-143000"
        manager.publisher.merge_approved = Mock(return_value=True)

        result = manager.approve("BF-002")

        assert result.success is True
        assert "merged" in result.message.lower()
        manager.publisher.merge_approved.assert_called_once_with("docs/wiki-sync-20260118-143000")
        mock_ack.assert_called_once()

    @patch.object(WikiApprovalManager, "_resolve_branch")
    def test_approve_not_found(self, mock_resolve, manager):
        """Approve fails when branch not found."""
        mock_resolve.return_value = None

        result = manager.approve("UNKNOWN")

        assert result.success is False
        assert "no pending wiki update found" in result.message.lower()

    @patch.object(WikiApprovalManager, "_resolve_branch")
    @patch.object(WikiApprovalManager, "_acknowledge_escalation")
    @patch.object(WikiApprovalManager, "_log_rejection")
    def test_reject_success(self, mock_log, mock_ack, mock_resolve, manager):
        """Reject deletes the branch."""
        mock_resolve.return_value = "docs/wiki-sync-20260118-143000"
        manager.publisher.reject_update = Mock(return_value=True)

        result = manager.reject("BF-002", "Incorrect info")

        assert result.success is True
        assert "rejected" in result.message.lower()
        manager.publisher.reject_update.assert_called_once_with(
            "docs/wiki-sync-20260118-143000", "Incorrect info"
        )
        mock_ack.assert_called_once()
        mock_log.assert_called_once()

    @patch.object(WikiApprovalManager, "_resolve_branch")
    def test_reject_not_found(self, mock_resolve, manager):
        """Reject fails when branch not found."""
        mock_resolve.return_value = None

        result = manager.reject("UNKNOWN", "Some reason")

        assert result.success is False
        assert "no pending wiki update found" in result.message.lower()

    @patch.object(WikiApprovalManager, "_resolve_branch")
    def test_get_diff(self, mock_resolve, manager):
        """Get diff delegates to publisher."""
        mock_resolve.return_value = "docs/wiki-sync-20260118-143000"
        manager.publisher.get_branch_diff = Mock(return_value="diff output")

        diff = manager.get_diff("BF-002")

        assert diff == "diff output"
        manager.publisher.get_branch_diff.assert_called_once_with(
            "docs/wiki-sync-20260118-143000"
        )


class TestModuleFunctions:
    """Test module-level convenience functions."""

    @patch("orchestrator.wiki_agent.approval.WikiApprovalManager")
    def test_list_pending_wiki_updates(self, mock_manager_class):
        """list_pending_wiki_updates delegates to manager."""
        mock_manager = Mock()
        mock_manager.list_pending.return_value = [
            WikiProposal(branch="docs/wiki-sync-123")
        ]
        mock_manager_class.return_value = mock_manager

        result = list_pending_wiki_updates()

        assert len(result) == 1
        assert result[0].branch == "docs/wiki-sync-123"

    @patch("orchestrator.wiki_agent.approval.WikiApprovalManager")
    def test_approve_wiki_update(self, mock_manager_class):
        """approve_wiki_update delegates to manager."""
        mock_manager = Mock()
        mock_manager.approve.return_value = ApprovalResult(
            success=True, message="Merged"
        )
        mock_manager_class.return_value = mock_manager

        result = approve_wiki_update("BF-002")

        assert result.success is True
        mock_manager.approve.assert_called_once_with("BF-002")

    @patch("orchestrator.wiki_agent.approval.WikiApprovalManager")
    def test_reject_wiki_update(self, mock_manager_class):
        """reject_wiki_update delegates to manager."""
        mock_manager = Mock()
        mock_manager.reject.return_value = ApprovalResult(
            success=True, message="Rejected"
        )
        mock_manager_class.return_value = mock_manager

        result = reject_wiki_update("BF-002", "Bad info")

        assert result.success is True
        mock_manager.reject.assert_called_once_with("BF-002", "Bad info")

    @patch("orchestrator.wiki_agent.approval.WikiApprovalManager")
    def test_propose_wiki_update(self, mock_manager_class):
        """propose_wiki_update delegates to manager."""
        mock_manager = Mock()
        mock_manager.propose.return_value = ApprovalResult(
            success=True,
            message="Staged",
            branch="docs/wiki-sync-123",
        )
        mock_manager_class.return_value = mock_manager

        result = propose_wiki_update(
            task_id="BF-002",
            task_description="Add feature",
            files_changed=["src/foo.py"],
        )

        assert result.success is True
        mock_manager.propose.assert_called_once()


class TestIntegrationWithPublisher:
    """Integration tests with WikiPublisher (mocked git)."""

    @pytest.fixture
    def temp_project(self):
        """Create a temporary project directory."""
        temp_dir = tempfile.mkdtemp()
        yield Path(temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)

    @patch("orchestrator.wiki_agent.publisher.WikiPublisher._run_git")
    def test_list_pending_parses_branches(self, mock_git, temp_project):
        """list_pending parses git branch output."""
        mock_git.return_value = "docs/wiki-sync-20260118-143000\ndocs/wiki-sync-20260119-100000"

        manager = WikiApprovalManager(project_root=temp_project)
        # Mock the log call for task info
        def git_side_effect(args):
            if args[0] == "branch":
                return "docs/wiki-sync-20260118-143000\ndocs/wiki-sync-20260119-100000"
            elif args[0] == "log":
                return "docs(wiki): Stage wiki updates for BF-002"
            return ""

        mock_git.side_effect = git_side_effect

        proposals = manager.list_pending()

        # Should return 2 proposals
        assert len(proposals) == 2
        assert proposals[0].branch == "docs/wiki-sync-20260118-143000"
        assert proposals[1].branch == "docs/wiki-sync-20260119-100000"
