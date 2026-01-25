"""Factory/Product Separation Validation (ADR-001).

This module validates that code changes respect the factory vs product boundary:
- Factory: orchestrator/, .claude/ - build infrastructure
- Product: [ProductName]/ - what ships to users

Validation gates ensure these boundaries are maintained.
"""

import logging
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class SeparationResult:
    """Result of factory/product separation validation.

    Attributes:
        valid: Whether separation is maintained.
        factory_files: Files in factory paths.
        product_files: Files in product paths.
        violations: List of violation descriptions.
    """

    valid: bool
    factory_files: list[str]
    product_files: list[str]
    violations: list[str]


# Factory paths - build infrastructure
FACTORY_PATTERNS = [
    r"^orchestrator/",
    r"^\.claude/",
    r"^HC-Proxies/",
    r"^\.github/",
    r"^wiki/",
    r"^CLAUDE\.md$",
    r"^setup\.py$",
    r"^pyproject\.toml$",
    r"^requirements.*\.txt$",
]

# Files that are explicitly shared/both
SHARED_PATTERNS = [
    r"^README\.md$",
    r"^LICENSE$",
    r"^\.gitignore$",
]


def is_factory_file(path: str) -> bool:
    """Check if a path is in factory territory.

    Args:
        path: Relative file path from project root.

    Returns:
        True if file is part of the factory (build) infrastructure.
    """
    for pattern in FACTORY_PATTERNS:
        if re.match(pattern, path):
            return True
    return False


def is_shared_file(path: str) -> bool:
    """Check if a path is explicitly shared between factory/product.

    Args:
        path: Relative file path from project root.

    Returns:
        True if file is shared (not subject to separation rules).
    """
    for pattern in SHARED_PATTERNS:
        if re.match(pattern, path):
            return True
    return False


def is_product_file(path: str, product_dirs: Optional[list[str]] = None) -> bool:
    """Check if a path is in product territory.

    Args:
        path: Relative file path from project root.
        product_dirs: Optional list of product directory names.
                      If not provided, assumes anything not factory/shared is product.

    Returns:
        True if file is part of the product.
    """
    if is_factory_file(path) or is_shared_file(path):
        return False

    if product_dirs:
        for product_dir in product_dirs:
            if path.startswith(f"{product_dir}/"):
                return True
        return False

    # Default: anything not factory/shared is product
    return True


def validate_separation(
    changed_files: list[str],
    product_dirs: Optional[list[str]] = None,
    allow_mixed: bool = False,
) -> SeparationResult:
    """Validate that changed files respect factory/product separation.

    The default rule is: a commit should not mix factory and product changes
    unless explicitly allowed. This prevents accidental coupling.

    Args:
        changed_files: List of relative paths that changed.
        product_dirs: Optional list of product directory names.
        allow_mixed: If True, allow mixed factory/product changes.

    Returns:
        SeparationResult with validation outcome.
    """
    factory_files = []
    product_files = []
    violations = []

    for path in changed_files:
        # Skip shared files
        if is_shared_file(path):
            continue

        if is_factory_file(path):
            factory_files.append(path)
        elif is_product_file(path, product_dirs):
            product_files.append(path)
        # Files that match neither are ignored (e.g., top-level unknown files)

    # Check for mixing
    has_factory = len(factory_files) > 0
    has_product = len(product_files) > 0

    if has_factory and has_product and not allow_mixed:
        violations.append(
            f"Mixed factory/product changes: {len(factory_files)} factory files "
            f"and {len(product_files)} product files changed together. "
            "Consider separate commits."
        )

    valid = len(violations) == 0

    if not valid:
        logger.warning(f"Separation validation failed: {violations}")
    else:
        logger.debug(
            f"Separation validation passed: {len(factory_files)} factory, "
            f"{len(product_files)} product files"
        )

    return SeparationResult(
        valid=valid,
        factory_files=factory_files,
        product_files=product_files,
        violations=violations,
    )


def validate_commit_separation(
    project_root: str,
    product_dirs: Optional[list[str]] = None,
) -> SeparationResult:
    """Validate staged git changes for factory/product separation.

    Intended for use in pre-commit hooks.

    Args:
        project_root: Path to project root (git repo root).
        product_dirs: Optional list of product directory names.

    Returns:
        SeparationResult for staged changes.
    """
    import subprocess

    try:
        # Get list of staged files
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            cwd=project_root,
            capture_output=True,
            text=True,
            check=True,
        )
        staged_files = [
            f.strip() for f in result.stdout.strip().split("\n") if f.strip()
        ]

        if not staged_files:
            return SeparationResult(
                valid=True,
                factory_files=[],
                product_files=[],
                violations=[],
            )

        return validate_separation(staged_files, product_dirs)

    except subprocess.CalledProcessError as e:
        logger.error(f"Git command failed: {e}")
        return SeparationResult(
            valid=False,
            factory_files=[],
            product_files=[],
            violations=[f"Failed to get staged files: {e}"],
        )
    except FileNotFoundError:
        logger.error("Git not found in PATH")
        return SeparationResult(
            valid=False,
            factory_files=[],
            product_files=[],
            violations=["Git not found in PATH"],
        )
