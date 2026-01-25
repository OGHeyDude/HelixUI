"""Shared constants for planning modules.

Prevents circular imports between atomizer.py and strategist.py.
"""

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Maximum skeleton size for Atomizer prompts (50KB prevents prompt bloat)
MAX_SKELETON_SIZE = 50 * 1024  # 50KB

# Maximum total prompt size for any proxy (200KB is a safe limit)
MAX_PROMPT_SIZE = 200 * 1024  # 200KB

# Warning threshold (log warning above this size)
PROMPT_SIZE_WARNING_THRESHOLD = 100 * 1024  # 100KB


def load_skeleton(
    skeleton_path: Optional[str] = None,
    ssot_path: Optional[str] = None,
    max_size: int = MAX_SKELETON_SIZE,
) -> str:
    """Load skeleton content for file tree context (ADR-012).

    Args:
        skeleton_path: Explicit path to SKELETON.yaml
        ssot_path: Path to SSoT directory to find default skeleton
        max_size: Maximum size in bytes before truncation (default: 50KB)

    Returns:
        Skeleton YAML content or fallback message. Large skeletons are
        truncated with a warning to prevent prompt bloat.
    """
    content = None
    source_path = None

    # Try explicit path first
    if skeleton_path:
        skel = Path(skeleton_path)
        if skel.exists():
            content = skel.read_text()
            source_path = skel

    # Try SSoT path
    if content is None and ssot_path:
        default = Path(ssot_path) / "SKELETON.yaml"
        if default.exists():
            content = default.read_text()
            source_path = default

    # Try common locations
    if content is None:
        common_paths = [
            Path(".claude/PM/SSoT/SKELETON.yaml"),
            Path("SKELETON.yaml"),
        ]
        for path in common_paths:
            if path.exists():
                content = path.read_text()
                source_path = path
                break

    if content is None:
        return "(No skeleton available - run 'hc skeleton generate')"

    # Check size and truncate if needed to prevent prompt bloat
    if len(content) > max_size:
        logger.warning(
            f"SKELETON at {source_path} is {len(content):,} bytes, "
            f"truncating to {max_size:,} bytes to prevent prompt bloat"
        )
        # Truncate to max_size, trying to end at a newline for clean YAML
        truncated = content[:max_size]
        last_newline = truncated.rfind('\n')
        if last_newline > max_size * 0.8:  # Only if we don't lose too much
            truncated = truncated[:last_newline]

        return (
            truncated +
            f"\n\n# ... TRUNCATED (original: {len(content):,} bytes, limit: {max_size:,}) ...\n"
            f"# Full skeleton at: {source_path}\n"
        )

    return content
