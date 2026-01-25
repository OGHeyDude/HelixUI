"""Tests for the project backup functionality.

These tests verify the backup system that creates timestamped archives
of projects, excluding common non-essential directories.

Run with: pytest orchestrator/tests/test_backup.py -v
"""

import tarfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from orchestrator.backup import (
    EXCLUDED_DIRS,
    BackupError,
    _get_timestamp,
    _should_exclude,
    backup_project,
    list_backups,
    restore_project,
)


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    """Create a sample project structure for testing."""
    project = tmp_path / "my_project"
    project.mkdir()

    # Create some source files
    src = project / "src"
    src.mkdir()
    (src / "main.py").write_text("print('hello')")
    (src / "utils.py").write_text("def helper(): pass")

    # Create tests
    tests = project / "tests"
    tests.mkdir()
    (tests / "test_main.py").write_text("def test_main(): pass")

    # Create config files
    (project / "pyproject.toml").write_text("[tool.pytest]")
    (project / "README.md").write_text("# My Project")

    return project


@pytest.fixture
def project_with_excludables(sample_project: Path) -> Path:
    """Extend sample project with directories that should be excluded."""
    # Add .git directory
    git = sample_project / ".git"
    git.mkdir()
    (git / "config").write_text("git config")
    objects = git / "objects"
    objects.mkdir()
    (objects / "pack").mkdir()

    # Add node_modules
    node = sample_project / "node_modules"
    node.mkdir()
    lodash = node / "lodash"
    lodash.mkdir()
    (lodash / "index.js").write_text("module.exports = {}")

    # Add __pycache__
    cache = sample_project / "src" / "__pycache__"
    cache.mkdir()
    (cache / "main.cpython-311.pyc").write_bytes(b"\x00\x00")

    # Add .venv
    venv = sample_project / ".venv"
    venv.mkdir()
    (venv / "bin").mkdir()
    (venv / "lib").mkdir()

    return sample_project


@pytest.fixture
def backup_dir(tmp_path: Path) -> Path:
    """Create a temporary backup directory."""
    backup = tmp_path / "backups"
    backup.mkdir()
    return backup


# =============================================================================
# BackupError Tests
# =============================================================================


class TestBackupError:
    """Test the BackupError exception class."""

    def test_error_with_message_only(self):
        """BackupError should work with just a message."""
        error = BackupError("Something went wrong")
        assert "Something went wrong" in str(error)
        assert error.message == "Something went wrong"
        assert error.path is None

    def test_error_with_message_and_path(self):
        """BackupError should include path in message."""
        error = BackupError("File not found", "/some/path")
        assert "File not found" in str(error)
        assert "/some/path" in str(error)
        assert error.message == "File not found"
        assert error.path == "/some/path"

    def test_error_is_exception(self):
        """BackupError should be an Exception."""
        error = BackupError("test")
        assert isinstance(error, Exception)


# =============================================================================
# _get_timestamp Tests
# =============================================================================


class TestGetTimestamp:
    """Test the timestamp generation helper."""

    def test_timestamp_format(self):
        """Timestamp should be in YYYYMMDD_HHMMSS format."""
        timestamp = _get_timestamp()
        # Should be 15 characters: 8 for date + 1 underscore + 6 for time
        assert len(timestamp) == 15
        assert timestamp[8] == "_"
        # Should be all digits except underscore
        assert timestamp[:8].isdigit()
        assert timestamp[9:].isdigit()

    def test_timestamp_parseable(self):
        """Timestamp should be parseable back to datetime."""
        timestamp = _get_timestamp()
        parsed = datetime.strptime(timestamp, "%Y%m%d_%H%M%S")
        assert isinstance(parsed, datetime)

    def test_timestamp_reflects_current_time(self):
        """Timestamp should reflect current time."""
        before = datetime.now()
        timestamp = _get_timestamp()
        after = datetime.now()

        parsed = datetime.strptime(timestamp, "%Y%m%d_%H%M%S")
        # Parsed time should be between before and after
        assert before.replace(microsecond=0) <= parsed <= after.replace(microsecond=0)


# =============================================================================
# _should_exclude Tests
# =============================================================================


class TestShouldExclude:
    """Test the exclusion filter helper."""

    def test_excludes_git_directory(self, tmp_path: Path):
        """Should exclude .git directory."""
        git_path = tmp_path / ".git"
        assert _should_exclude(git_path, tmp_path) is True

    def test_excludes_node_modules(self, tmp_path: Path):
        """Should exclude node_modules directory."""
        node_path = tmp_path / "node_modules"
        assert _should_exclude(node_path, tmp_path) is True

    def test_excludes_pycache(self, tmp_path: Path):
        """Should exclude __pycache__ directory."""
        cache_path = tmp_path / "src" / "__pycache__"
        assert _should_exclude(cache_path, tmp_path) is True

    def test_excludes_venv(self, tmp_path: Path):
        """Should exclude .venv directory."""
        venv_path = tmp_path / ".venv"
        assert _should_exclude(venv_path, tmp_path) is True

    def test_excludes_nested_excluded_dir(self, tmp_path: Path):
        """Should exclude nested directories like node_modules/pkg/__pycache__."""
        nested = tmp_path / "node_modules" / "pkg" / "lib"
        assert _should_exclude(nested, tmp_path) is True

    def test_includes_regular_file(self, tmp_path: Path):
        """Should not exclude regular files."""
        regular = tmp_path / "src" / "main.py"
        assert _should_exclude(regular, tmp_path) is False

    def test_includes_regular_directory(self, tmp_path: Path):
        """Should not exclude regular directories."""
        regular = tmp_path / "src" / "utils"
        assert _should_exclude(regular, tmp_path) is False

    def test_excludes_egg_info(self, tmp_path: Path):
        """Should exclude *.egg-info directories."""
        egg_info = tmp_path / "mypackage.egg-info"
        assert _should_exclude(egg_info, tmp_path) is True

    def test_handles_path_outside_base(self, tmp_path: Path):
        """Should handle paths outside base path gracefully."""
        outside = Path("/completely/different/path")
        assert _should_exclude(outside, tmp_path) is False


# =============================================================================
# backup_project Tests - Happy Path
# =============================================================================


class TestBackupProjectHappyPath:
    """Test successful backup operations."""

    def test_creates_backup_file(
        self, sample_project: Path, backup_dir: Path
    ):
        """backup_project should create a .tar.gz file."""
        result = backup_project(str(sample_project), str(backup_dir))

        assert Path(result).exists()
        assert result.endswith(".tar.gz")

    def test_backup_contains_project_name(
        self, sample_project: Path, backup_dir: Path
    ):
        """Backup filename should contain project name."""
        result = backup_project(str(sample_project), str(backup_dir))

        filename = Path(result).name
        assert "my_project" in filename

    def test_backup_contains_timestamp(
        self, sample_project: Path, backup_dir: Path
    ):
        """Backup filename should contain timestamp."""
        with patch("orchestrator.backup._get_timestamp") as mock_ts:
            mock_ts.return_value = "20260118_120000"
            result = backup_project(str(sample_project), str(backup_dir))

        filename = Path(result).name
        assert "20260118_120000" in filename

    def test_backup_is_valid_tarfile(
        self, sample_project: Path, backup_dir: Path
    ):
        """Created backup should be a valid tar.gz file."""
        result = backup_project(str(sample_project), str(backup_dir))

        assert tarfile.is_tarfile(result)

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            assert len(names) > 0

    def test_backup_contains_source_files(
        self, sample_project: Path, backup_dir: Path
    ):
        """Backup should contain source files."""
        result = backup_project(str(sample_project), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            assert "src/main.py" in names
            assert "src/utils.py" in names
            assert "tests/test_main.py" in names

    def test_backup_contains_config_files(
        self, sample_project: Path, backup_dir: Path
    ):
        """Backup should contain config files."""
        result = backup_project(str(sample_project), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            assert "pyproject.toml" in names
            assert "README.md" in names

    def test_returns_absolute_path(
        self, sample_project: Path, backup_dir: Path
    ):
        """backup_project should return an absolute path."""
        result = backup_project(str(sample_project), str(backup_dir))

        assert Path(result).is_absolute()

    def test_creates_backup_dir_if_not_exists(
        self, sample_project: Path, tmp_path: Path
    ):
        """backup_project should create backup directory if it doesn't exist."""
        new_backup_dir = tmp_path / "new" / "backup" / "dir"
        assert not new_backup_dir.exists()

        result = backup_project(str(sample_project), str(new_backup_dir))

        assert new_backup_dir.exists()
        assert Path(result).exists()


# =============================================================================
# backup_project Tests - Exclusions
# =============================================================================


class TestBackupProjectExclusions:
    """Test that backup properly excludes directories."""

    def test_excludes_git_directory(
        self, project_with_excludables: Path, backup_dir: Path
    ):
        """Backup should not contain .git directory."""
        result = backup_project(str(project_with_excludables), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            git_files = [n for n in names if ".git" in n]
            assert len(git_files) == 0

    def test_excludes_node_modules(
        self, project_with_excludables: Path, backup_dir: Path
    ):
        """Backup should not contain node_modules."""
        result = backup_project(str(project_with_excludables), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            node_files = [n for n in names if "node_modules" in n]
            assert len(node_files) == 0

    def test_excludes_pycache(
        self, project_with_excludables: Path, backup_dir: Path
    ):
        """Backup should not contain __pycache__."""
        result = backup_project(str(project_with_excludables), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            cache_files = [n for n in names if "__pycache__" in n]
            assert len(cache_files) == 0

    def test_excludes_venv(
        self, project_with_excludables: Path, backup_dir: Path
    ):
        """Backup should not contain .venv."""
        result = backup_project(str(project_with_excludables), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            venv_files = [n for n in names if ".venv" in n]
            assert len(venv_files) == 0

    def test_still_includes_source_files(
        self, project_with_excludables: Path, backup_dir: Path
    ):
        """Backup should still contain source files after exclusions."""
        result = backup_project(str(project_with_excludables), str(backup_dir))

        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            assert "src/main.py" in names
            assert "README.md" in names


# =============================================================================
# backup_project Tests - Error Handling
# =============================================================================


class TestBackupProjectErrors:
    """Test backup error handling."""

    def test_raises_on_nonexistent_project(self, backup_dir: Path):
        """backup_project should raise BackupError for nonexistent project."""
        with pytest.raises(BackupError) as exc_info:
            backup_project("/nonexistent/project", str(backup_dir))

        assert "does not exist" in str(exc_info.value)

    def test_raises_on_file_as_project(
        self, tmp_path: Path, backup_dir: Path
    ):
        """backup_project should raise BackupError if project is a file."""
        file_path = tmp_path / "not_a_dir.txt"
        file_path.write_text("content")

        with pytest.raises(BackupError) as exc_info:
            backup_project(str(file_path), str(backup_dir))

        assert "not a directory" in str(exc_info.value)

    def test_raises_on_permission_error(
        self, sample_project: Path, tmp_path: Path
    ):
        """backup_project should raise BackupError on write permission error."""
        # Create a directory we can't write to
        readonly_dir = tmp_path / "readonly"
        readonly_dir.mkdir()
        readonly_dir.chmod(0o444)

        try:
            with pytest.raises(BackupError) as exc_info:
                backup_project(str(sample_project), str(readonly_dir))

            assert "Failed to create backup" in str(exc_info.value)
        finally:
            # Restore permissions for cleanup
            readonly_dir.chmod(0o755)


# =============================================================================
# list_backups Tests
# =============================================================================


class TestListBackups:
    """Test backup listing functionality."""

    def test_returns_empty_list_for_empty_dir(self, backup_dir: Path):
        """list_backups should return empty list for directory with no backups."""
        result = list_backups(str(backup_dir))

        assert result == []

    def test_returns_backup_info(
        self, sample_project: Path, backup_dir: Path
    ):
        """list_backups should return info about backups."""
        # Create a backup first
        backup_path = backup_project(str(sample_project), str(backup_dir))

        result = list_backups(str(backup_dir))

        assert len(result) == 1
        assert result[0]["path"] == backup_path
        assert "my_project" in result[0]["filename"]
        assert result[0]["size_bytes"] > 0
        assert "created" in result[0]

    def test_lists_multiple_backups(
        self, sample_project: Path, backup_dir: Path
    ):
        """list_backups should list multiple backup files."""
        # Create multiple backups with different timestamps
        with patch("orchestrator.backup._get_timestamp") as mock_ts:
            mock_ts.return_value = "20260118_100000"
            backup_project(str(sample_project), str(backup_dir))

            mock_ts.return_value = "20260118_110000"
            backup_project(str(sample_project), str(backup_dir))

            mock_ts.return_value = "20260118_120000"
            backup_project(str(sample_project), str(backup_dir))

        result = list_backups(str(backup_dir))

        assert len(result) == 3

    def test_sorted_by_creation_time_newest_first(
        self, sample_project: Path, backup_dir: Path
    ):
        """list_backups should sort backups newest first."""
        import os

        with patch("orchestrator.backup._get_timestamp") as mock_ts:
            mock_ts.return_value = "20260118_100000"
            path1 = backup_project(str(sample_project), str(backup_dir))
            # Set mtime to oldest
            os.utime(path1, (1000000, 1000000))

            mock_ts.return_value = "20260118_120000"
            path2 = backup_project(str(sample_project), str(backup_dir))
            # Set mtime to newest
            os.utime(path2, (3000000, 3000000))

            mock_ts.return_value = "20260118_110000"
            path3 = backup_project(str(sample_project), str(backup_dir))
            # Set mtime to middle
            os.utime(path3, (2000000, 2000000))

        result = list_backups(str(backup_dir))

        # Newest should be first (120000 - mtime 3000000)
        assert "120000" in result[0]["filename"]
        # Middle should be second (110000 - mtime 2000000)
        assert "110000" in result[1]["filename"]
        # Oldest should be last (100000 - mtime 1000000)
        assert "100000" in result[-1]["filename"]

    def test_ignores_non_targz_files(self, backup_dir: Path):
        """list_backups should ignore non-.tar.gz files."""
        # Create some non-backup files
        (backup_dir / "notes.txt").write_text("some notes")
        (backup_dir / "data.json").write_text("{}")
        (backup_dir / "backup.tar").write_bytes(b"")  # Not .tar.gz

        result = list_backups(str(backup_dir))

        assert len(result) == 0

    def test_includes_size_bytes(
        self, sample_project: Path, backup_dir: Path
    ):
        """list_backups should include accurate file size."""
        backup_path = backup_project(str(sample_project), str(backup_dir))
        expected_size = Path(backup_path).stat().st_size

        result = list_backups(str(backup_dir))

        assert result[0]["size_bytes"] == expected_size

    def test_includes_iso_timestamp(
        self, sample_project: Path, backup_dir: Path
    ):
        """list_backups should include ISO format timestamp."""
        backup_project(str(sample_project), str(backup_dir))

        result = list_backups(str(backup_dir))

        # ISO format should be parseable
        created = result[0]["created"]
        parsed = datetime.fromisoformat(created)
        assert isinstance(parsed, datetime)

    def test_raises_on_nonexistent_dir(self):
        """list_backups should raise BackupError for nonexistent directory."""
        with pytest.raises(BackupError) as exc_info:
            list_backups("/nonexistent/backup/dir")

        assert "does not exist" in str(exc_info.value)

    def test_raises_on_file_as_dir(self, tmp_path: Path):
        """list_backups should raise BackupError if path is a file."""
        file_path = tmp_path / "not_a_dir.txt"
        file_path.write_text("content")

        with pytest.raises(BackupError) as exc_info:
            list_backups(str(file_path))

        assert "not a directory" in str(exc_info.value)


# =============================================================================
# EXCLUDED_DIRS Constant Tests
# =============================================================================


class TestExcludedDirs:
    """Test the EXCLUDED_DIRS constant."""

    def test_contains_git(self):
        """EXCLUDED_DIRS should contain .git."""
        assert ".git" in EXCLUDED_DIRS

    def test_contains_node_modules(self):
        """EXCLUDED_DIRS should contain node_modules."""
        assert "node_modules" in EXCLUDED_DIRS

    def test_contains_pycache(self):
        """EXCLUDED_DIRS should contain __pycache__."""
        assert "__pycache__" in EXCLUDED_DIRS

    def test_contains_venv(self):
        """EXCLUDED_DIRS should contain .venv."""
        assert ".venv" in EXCLUDED_DIRS

    def test_is_frozenset(self):
        """EXCLUDED_DIRS should be a frozenset (immutable)."""
        assert isinstance(EXCLUDED_DIRS, frozenset)


# =============================================================================
# Integration Tests
# =============================================================================


class TestBackupIntegration:
    """Integration tests for backup workflow."""

    def test_full_backup_and_list_workflow(
        self, project_with_excludables: Path, backup_dir: Path
    ):
        """Test complete backup creation and listing workflow."""
        # Create backup
        backup_path = backup_project(
            str(project_with_excludables), str(backup_dir)
        )

        # Verify backup was created
        assert Path(backup_path).exists()

        # List backups
        backups = list_backups(str(backup_dir))
        assert len(backups) == 1
        assert backups[0]["path"] == backup_path

        # Verify backup contents
        with tarfile.open(backup_path, "r:gz") as tar:
            names = tar.getnames()
            # Should have source files
            assert "src/main.py" in names
            # Should NOT have excluded dirs
            assert not any(".git" in n for n in names)
            assert not any("node_modules" in n for n in names)

    def test_multiple_projects_backup(
        self, tmp_path: Path, backup_dir: Path
    ):
        """Test backing up multiple different projects."""
        # Create two projects
        project_a = tmp_path / "project_a"
        project_a.mkdir()
        (project_a / "main.py").write_text("print('a')")

        project_b = tmp_path / "project_b"
        project_b.mkdir()
        (project_b / "main.py").write_text("print('b')")

        # Backup both
        backup_a = backup_project(str(project_a), str(backup_dir))
        backup_b = backup_project(str(project_b), str(backup_dir))

        # List should show both
        backups = list_backups(str(backup_dir))
        assert len(backups) == 2

        filenames = [b["filename"] for b in backups]
        assert any("project_a" in f for f in filenames)
        assert any("project_b" in f for f in filenames)

    def test_backup_preserves_file_content(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """Test that backup preserves exact file contents."""
        # Add a file with specific content
        test_content = "specific test content\nwith multiple lines\n"
        (sample_project / "test_content.txt").write_text(test_content)

        # Create backup
        backup_path = backup_project(str(sample_project), str(backup_dir))

        # Extract and verify
        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()

        with tarfile.open(backup_path, "r:gz") as tar:
            tar.extractall(extract_dir)

        extracted_file = extract_dir / "test_content.txt"
        assert extracted_file.read_text() == test_content


# =============================================================================
# restore_project Tests - Happy Path
# =============================================================================


class TestRestoreProjectHappyPath:
    """Test successful restore operations."""

    def test_restores_to_target_directory(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should extract backup to target directory."""
        backup_path = backup_project(str(sample_project), str(backup_dir))
        restore_dir = tmp_path / "restored"

        result = restore_project(backup_path, str(restore_dir))

        assert Path(result).exists()
        assert Path(result).is_dir()

    def test_restores_file_contents(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should restore file contents correctly."""
        backup_path = backup_project(str(sample_project), str(backup_dir))
        restore_dir = tmp_path / "restored"

        restore_project(backup_path, str(restore_dir))

        assert (restore_dir / "src" / "main.py").read_text() == "print('hello')"
        assert (restore_dir / "README.md").read_text() == "# My Project"

    def test_restores_directory_structure(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should restore directory structure."""
        backup_path = backup_project(str(sample_project), str(backup_dir))
        restore_dir = tmp_path / "restored"

        restore_project(backup_path, str(restore_dir))

        assert (restore_dir / "src").is_dir()
        assert (restore_dir / "tests").is_dir()
        assert (restore_dir / "src" / "main.py").exists()
        assert (restore_dir / "tests" / "test_main.py").exists()

    def test_returns_absolute_path(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should return an absolute path."""
        backup_path = backup_project(str(sample_project), str(backup_dir))
        restore_dir = tmp_path / "restored"

        result = restore_project(backup_path, str(restore_dir))

        assert Path(result).is_absolute()

    def test_creates_target_parent_dirs(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should create parent directories if needed."""
        backup_path = backup_project(str(sample_project), str(backup_dir))
        restore_dir = tmp_path / "deep" / "nested" / "path" / "restored"

        result = restore_project(backup_path, str(restore_dir))

        assert Path(result).exists()
        assert (restore_dir / "src" / "main.py").exists()


# =============================================================================
# restore_project Tests - Overwrite Handling
# =============================================================================


class TestRestoreProjectOverwrite:
    """Test restore handling of existing target directories."""

    def test_handles_existing_target_dir(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should handle existing target directory."""
        backup_path = backup_project(str(sample_project), str(backup_dir))

        # Create target dir with some content
        restore_dir = tmp_path / "existing_target"
        restore_dir.mkdir()
        (restore_dir / "old_file.txt").write_text("old content")

        result = restore_project(backup_path, str(restore_dir))

        # Should have restored files
        assert (restore_dir / "src" / "main.py").exists()
        # Old content should be gone (was backed up temporarily, then removed)
        assert not (restore_dir / "old_file.txt").exists()
        assert Path(result) == restore_dir

    def test_backup_existing_is_cleaned_on_success(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """Pre-restore backup should be cleaned up after successful restore."""
        backup_path = backup_project(str(sample_project), str(backup_dir))

        restore_dir = tmp_path / "existing_target"
        restore_dir.mkdir()
        (restore_dir / "old_file.txt").write_text("old content")

        restore_project(backup_path, str(restore_dir))

        # Should not have any _pre_restore_ directories left
        parent = restore_dir.parent
        pre_restore_dirs = list(parent.glob("*_pre_restore_*"))
        assert len(pre_restore_dirs) == 0

    def test_restores_to_empty_dir(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should work with empty existing directory."""
        backup_path = backup_project(str(sample_project), str(backup_dir))

        restore_dir = tmp_path / "empty_dir"
        restore_dir.mkdir()

        result = restore_project(backup_path, str(restore_dir))

        assert (restore_dir / "src" / "main.py").exists()
        assert Path(result) == restore_dir


# =============================================================================
# restore_project Tests - Error Handling
# =============================================================================


class TestRestoreProjectErrors:
    """Test restore error handling."""

    def test_raises_on_nonexistent_backup(self, tmp_path: Path):
        """restore_project should raise BackupError for nonexistent backup."""
        restore_dir = tmp_path / "restored"

        with pytest.raises(BackupError) as exc_info:
            restore_project("/nonexistent/backup.tar.gz", str(restore_dir))

        assert "does not exist" in str(exc_info.value)

    def test_raises_on_directory_as_backup(self, tmp_path: Path):
        """restore_project should raise BackupError if backup path is a directory."""
        backup_dir = tmp_path / "not_a_file"
        backup_dir.mkdir()
        restore_dir = tmp_path / "restored"

        with pytest.raises(BackupError) as exc_info:
            restore_project(str(backup_dir), str(restore_dir))

        assert "not a file" in str(exc_info.value)

    def test_raises_on_non_targz_file(self, tmp_path: Path):
        """restore_project should raise BackupError for non-.tar.gz files."""
        wrong_file = tmp_path / "backup.zip"
        wrong_file.write_bytes(b"not a tar")
        restore_dir = tmp_path / "restored"

        with pytest.raises(BackupError) as exc_info:
            restore_project(str(wrong_file), str(restore_dir))

        assert "not a .tar.gz archive" in str(exc_info.value)

    def test_raises_on_corrupt_archive(self, tmp_path: Path):
        """restore_project should raise BackupError for corrupt archives."""
        corrupt_file = tmp_path / "corrupt.tar.gz"
        corrupt_file.write_bytes(b"definitely not a valid tar.gz file")
        restore_dir = tmp_path / "restored"

        with pytest.raises(BackupError) as exc_info:
            restore_project(str(corrupt_file), str(restore_dir))

        assert "Invalid or corrupt" in str(exc_info.value)

    def test_raises_on_target_is_file(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """restore_project should raise BackupError if target exists as file."""
        backup_path = backup_project(str(sample_project), str(backup_dir))

        # Create a file where target should be
        target_file = tmp_path / "target_is_file"
        target_file.write_text("I am a file")

        with pytest.raises(BackupError) as exc_info:
            restore_project(backup_path, str(target_file))

        assert "not a directory" in str(exc_info.value)


# =============================================================================
# restore_project Tests - Security
# =============================================================================


class TestRestoreProjectSecurity:
    """Test restore security features."""

    def test_rejects_absolute_paths_in_archive(self, tmp_path: Path):
        """restore_project should reject archives with absolute paths."""
        # Create a malicious archive with absolute path
        malicious_archive = tmp_path / "malicious.tar.gz"
        with tarfile.open(malicious_archive, "w:gz") as tar:
            # Create a tarinfo with absolute path
            info = tarfile.TarInfo(name="/etc/passwd")
            info.size = 4
            import io
            tar.addfile(info, io.BytesIO(b"evil"))

        restore_dir = tmp_path / "restored"

        with pytest.raises(BackupError) as exc_info:
            restore_project(str(malicious_archive), str(restore_dir))

        assert "Unsafe path" in str(exc_info.value)

    def test_rejects_path_traversal_in_archive(self, tmp_path: Path):
        """restore_project should reject archives with path traversal."""
        malicious_archive = tmp_path / "traversal.tar.gz"
        with tarfile.open(malicious_archive, "w:gz") as tar:
            # Create a tarinfo with path traversal
            info = tarfile.TarInfo(name="../../../etc/passwd")
            info.size = 4
            import io
            tar.addfile(info, io.BytesIO(b"evil"))

        restore_dir = tmp_path / "restored"

        with pytest.raises(BackupError) as exc_info:
            restore_project(str(malicious_archive), str(restore_dir))

        assert "Unsafe path" in str(exc_info.value)


# =============================================================================
# restore_project Integration Tests
# =============================================================================


class TestRestoreIntegration:
    """Integration tests for restore workflow."""

    def test_full_backup_and_restore_workflow(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """Test complete backup and restore workflow."""
        # Backup the project
        backup_path = backup_project(str(sample_project), str(backup_dir))

        # Restore to new location
        restore_dir = tmp_path / "restored_project"
        result = restore_project(backup_path, str(restore_dir))

        # Verify all files restored
        assert Path(result).exists()
        assert (restore_dir / "src" / "main.py").exists()
        assert (restore_dir / "src" / "utils.py").exists()
        assert (restore_dir / "tests" / "test_main.py").exists()
        assert (restore_dir / "pyproject.toml").exists()
        assert (restore_dir / "README.md").exists()

        # Verify content integrity
        assert (restore_dir / "src" / "main.py").read_text() == "print('hello')"

    def test_restore_preserves_all_original_content(
        self, tmp_path: Path, backup_dir: Path
    ):
        """Test that restore preserves exact content from original."""
        # Create project with specific content
        project = tmp_path / "original"
        project.mkdir()
        (project / "data.json").write_text('{"key": "value", "num": 42}')
        (project / "binary.bin").write_bytes(b"\x00\x01\x02\x03")

        # Backup
        backup_path = backup_project(str(project), str(backup_dir))

        # Restore
        restore_dir = tmp_path / "restored"
        restore_project(backup_path, str(restore_dir))

        # Verify exact content
        assert (restore_dir / "data.json").read_text() == '{"key": "value", "num": 42}'
        assert (restore_dir / "binary.bin").read_bytes() == b"\x00\x01\x02\x03"

    def test_restore_from_backup_list(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """Test restoring from a backup found via list_backups."""
        # Create backup
        backup_project(str(sample_project), str(backup_dir))

        # Get backup via list
        backups = list_backups(str(backup_dir))
        assert len(backups) == 1
        backup_path = backups[0]["path"]

        # Restore using path from list
        restore_dir = tmp_path / "restored"
        result = restore_project(backup_path, str(restore_dir))

        assert Path(result).exists()
        assert (restore_dir / "src" / "main.py").exists()

    def test_multiple_restore_cycles(
        self, sample_project: Path, backup_dir: Path, tmp_path: Path
    ):
        """Test multiple backup-restore cycles maintain integrity."""
        # Initial backup
        backup1 = backup_project(str(sample_project), str(backup_dir))

        # First restore
        restore1 = tmp_path / "restore1"
        restore_project(backup1, str(restore1))

        # Modify restored project
        (restore1 / "new_file.txt").write_text("new content")

        # Backup the restored project
        backup2 = backup_project(str(restore1), str(backup_dir))

        # Second restore
        restore2 = tmp_path / "restore2"
        restore_project(backup2, str(restore2))

        # Should have original files plus new file
        assert (restore2 / "src" / "main.py").exists()
        assert (restore2 / "new_file.txt").read_text() == "new content"
