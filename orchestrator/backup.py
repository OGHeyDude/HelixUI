"""Project backup and restore functionality for the H-Claude orchestrator.

This module provides backup and restore capabilities to create timestamped
archives of projects and restore them, excluding common non-essential directories.

Usage:
    from orchestrator.backup import backup_project, restore_project, list_backups

    # Create a backup
    backup_path = backup_project("/path/to/project", "/path/to/backups")

    # List available backups
    backups = list_backups("/path/to/backups")

    # Restore a backup
    restored_path = restore_project(backup_path, "/path/to/restore")
"""

import os
import shutil
import tarfile
from datetime import datetime
from pathlib import Path


# Directories to exclude from backups
EXCLUDED_DIRS = frozenset({
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".env",
    ".tox",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".next",
    ".nuxt",
    "coverage",
    ".coverage",
    "htmlcov",
    "*.egg-info",
})


class BackupError(Exception):
    """Raised when a backup operation fails.

    Attributes:
        message: Description of the error.
        path: The path that caused the error (if applicable).
    """

    def __init__(self, message: str, path: str | None = None) -> None:
        self.message = message
        self.path = path
        super().__init__(f"{message}" + (f": {path}" if path else ""))


def _should_exclude(path: Path, base_path: Path) -> bool:
    """Check if a path should be excluded from backup.

    Args:
        path: The path to check.
        base_path: The base project path for relative comparison.

    Returns:
        True if the path should be excluded, False otherwise.
    """
    try:
        rel_path = path.relative_to(base_path)
    except ValueError:
        return False

    # Check each part of the path against excluded directories
    for part in rel_path.parts:
        if part in EXCLUDED_DIRS:
            return True
        # Check for wildcard patterns like *.egg-info
        for excluded in EXCLUDED_DIRS:
            if "*" in excluded:
                pattern = excluded.replace("*", "")
                if part.endswith(pattern):
                    return True
    return False


def _get_timestamp() -> str:
    """Get a timestamp string in YYYYMMDD_HHMMSS format.

    Returns:
        Formatted timestamp string.
    """
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def backup_project(project_path: str, backup_dir: str) -> str:
    """Create a timestamped backup archive of a project.

    Creates a tar.gz archive of the specified project, excluding common
    non-essential directories like .git, node_modules, __pycache__, and .venv.

    Args:
        project_path: Path to the project directory to backup.
        backup_dir: Directory where the backup archive will be created.

    Returns:
        The absolute path to the created backup file.

    Raises:
        BackupError: If the project path doesn't exist, is not a directory,
            or if the backup operation fails.
    """
    project = Path(project_path).resolve()
    backup_base = Path(backup_dir).resolve()

    # Validate project path
    if not project.exists():
        raise BackupError("Project path does not exist", str(project))
    if not project.is_dir():
        raise BackupError("Project path is not a directory", str(project))

    # Create backup directory if it doesn't exist
    backup_base.mkdir(parents=True, exist_ok=True)

    # Generate backup filename
    project_name = project.name
    timestamp = _get_timestamp()
    backup_filename = f"{project_name}_{timestamp}.tar.gz"
    backup_path = backup_base / backup_filename

    try:
        with tarfile.open(backup_path, "w:gz") as tar:
            for root, dirs, files in os.walk(project):
                root_path = Path(root)

                # Filter out excluded directories in-place
                # This prevents os.walk from descending into them
                dirs[:] = [
                    d for d in dirs
                    if not _should_exclude(root_path / d, project)
                ]

                for file in files:
                    file_path = root_path / file
                    if not _should_exclude(file_path, project):
                        arcname = file_path.relative_to(project)
                        tar.add(file_path, arcname=str(arcname))

    except (OSError, tarfile.TarError) as e:
        # Clean up partial backup file if it exists
        try:
            if backup_path.exists():
                backup_path.unlink()
        except OSError:
            pass  # Ignore cleanup errors
        raise BackupError(f"Failed to create backup: {e}", str(backup_path)) from e

    return str(backup_path)


def list_backups(backup_dir: str) -> list[dict]:
    """List available backup files in the specified directory.

    Scans the backup directory for .tar.gz files and returns information
    about each backup.

    Args:
        backup_dir: Directory to scan for backup files.

    Returns:
        A list of dictionaries containing backup information, each with:
            - path: Absolute path to the backup file
            - filename: Name of the backup file
            - size_bytes: Size of the backup in bytes
            - created: ISO format timestamp of when the file was created

        The list is sorted by creation time, newest first.

    Raises:
        BackupError: If the backup directory doesn't exist.
    """
    backup_base = Path(backup_dir).resolve()

    if not backup_base.exists():
        raise BackupError("Backup directory does not exist", str(backup_base))

    if not backup_base.is_dir():
        raise BackupError("Backup path is not a directory", str(backup_base))

    backups = []

    for file_path in backup_base.glob("*.tar.gz"):
        if file_path.is_file():
            stat = file_path.stat()
            backups.append({
                "path": str(file_path),
                "filename": file_path.name,
                "size_bytes": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            })

    # Sort by creation time, newest first
    backups.sort(key=lambda x: x["created"], reverse=True)

    return backups


def restore_project(backup_path: str, target_dir: str) -> str:
    """Restore a project from a backup archive.

    Extracts the contents of a tar.gz backup archive to the specified target
    directory. If the target directory already exists, it is backed up first
    to prevent data loss.

    Args:
        backup_path: Path to the backup archive (.tar.gz file).
        target_dir: Directory where the project will be restored.

    Returns:
        The absolute path to the restored project directory.

    Raises:
        BackupError: If the backup file doesn't exist, is not a valid tar.gz,
            or if the restore operation fails.
    """
    backup_file = Path(backup_path).resolve()
    target = Path(target_dir).resolve()

    # Validate backup file exists
    if not backup_file.exists():
        raise BackupError("Backup file does not exist", str(backup_file))

    if not backup_file.is_file():
        raise BackupError("Backup path is not a file", str(backup_file))

    # Validate it's a tar.gz file
    if not backup_file.name.endswith(".tar.gz"):
        raise BackupError("Backup file is not a .tar.gz archive", str(backup_file))

    # Validate the archive is readable
    try:
        with tarfile.open(backup_file, "r:gz") as tar:
            # Security check: ensure no path traversal attacks
            for member in tar.getmembers():
                member_path = Path(member.name)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise BackupError(
                        f"Unsafe path in archive: {member.name}",
                        str(backup_file)
                    )
    except tarfile.TarError as e:
        raise BackupError(f"Invalid or corrupt backup archive: {e}", str(backup_file)) from e

    # Handle existing target directory
    existing_backup_path = None
    if target.exists():
        if not target.is_dir():
            raise BackupError("Target path exists but is not a directory", str(target))

        # Backup existing directory
        timestamp = _get_timestamp()
        existing_backup_path = target.parent / f"{target.name}_pre_restore_{timestamp}"

        try:
            shutil.move(str(target), str(existing_backup_path))
        except (OSError, shutil.Error) as e:
            raise BackupError(
                f"Failed to backup existing directory: {e}",
                str(target)
            ) from e

    # Create target directory
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # Restore the original directory if we moved it
        if existing_backup_path and existing_backup_path.exists():
            try:
                shutil.move(str(existing_backup_path), str(target))
            except (OSError, shutil.Error):
                pass  # Ignore cleanup errors
        raise BackupError(f"Failed to create target directory: {e}", str(target)) from e

    # Extract the archive
    try:
        with tarfile.open(backup_file, "r:gz") as tar:
            tar.extractall(path=target, filter="data")
    except (OSError, tarfile.TarError) as e:
        # Clean up partial extraction and restore original if present
        try:
            if target.exists():
                shutil.rmtree(target)
        except OSError:
            pass

        if existing_backup_path and existing_backup_path.exists():
            try:
                shutil.move(str(existing_backup_path), str(target))
            except (OSError, shutil.Error):
                pass

        raise BackupError(f"Failed to extract backup: {e}", str(backup_file)) from e

    # Clean up the pre-restore backup on success
    if existing_backup_path and existing_backup_path.exists():
        try:
            shutil.rmtree(existing_backup_path)
        except OSError:
            pass  # Non-critical, leave it for manual cleanup

    return str(target)
