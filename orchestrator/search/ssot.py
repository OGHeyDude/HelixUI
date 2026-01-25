"""SSoT (Single Source of Truth) search functionality.

Searches ADRs, Specs, and UserStories for keywords to provide
guidance during self-healing retries (ADR-015).
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Common words to filter out during keyword extraction
STOP_WORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "must", "shall", "can", "need", "dare",
    "to", "of", "in", "for", "on", "with", "at", "by", "from", "as",
    "into", "through", "during", "before", "after", "above", "below",
    "between", "under", "again", "further", "then", "once", "here",
    "there", "when", "where", "why", "how", "all", "each", "few",
    "more", "most", "other", "some", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "just",
    "and", "but", "if", "or", "because", "until", "while", "although",
    "this", "that", "these", "those", "it", "its", "i", "you", "he",
    "she", "we", "they", "what", "which", "who", "whom", "whose",
    "error", "failed", "failure", "exception", "none", "null", "true",
    "false", "test", "tests", "testing", "expected", "actual", "got",
})

# Maximum results per category
MAX_RESULTS = 10

# Maximum excerpt length
MAX_EXCERPT_LEN = 200


@dataclass
class SearchResult:
    """A single search result with path and excerpt."""

    path: str
    excerpt: str
    match_count: int = 1


class SSoTSearcher:
    """Searches SSoT documents (ADRs, Specs, UserStories) for keywords.

    Used by the Self-Healing Pipeline (ADR-015) to find guidance
    when tasks fail. Searches for keywords from error messages in
    SSoT documents and returns relevant excerpts.
    """

    def __init__(
        self,
        ssot_root: Optional[Path] = None,
    ) -> None:
        """Initialize the SSoT searcher.

        Args:
            ssot_root: Path to SSoT directory. Defaults to .claude/PM/SSoT/
        """
        self.ssot_root = ssot_root or Path(".claude/PM/SSoT")

    def search_adrs(self, keywords: list[str]) -> list[SearchResult]:
        """Search ADR files for keywords.

        Args:
            keywords: List of keywords to search for.

        Returns:
            List of SearchResult with paths and excerpts.
        """
        adr_dir = self.ssot_root / "ADRs"
        return self._search_directory(adr_dir, keywords, "*.md")

    def search_specs(self, keywords: list[str]) -> list[SearchResult]:
        """Search Specs and UserStories for keywords.

        Args:
            keywords: List of keywords to search for.

        Returns:
            List of SearchResult with paths and excerpts.
        """
        results: list[SearchResult] = []

        # Search UserStories
        user_stories_dir = self.ssot_root / "UserStories"
        results.extend(self._search_directory(user_stories_dir, keywords, "*.md"))

        # Search Specs
        specs_dir = self.ssot_root / "Specs"
        results.extend(self._search_directory(specs_dir, keywords, "*.md"))

        # Sort by match count and limit
        results.sort(key=lambda r: r.match_count, reverse=True)
        return results[:MAX_RESULTS]

    def search_all(self, keywords: list[str]) -> dict[str, list[SearchResult]]:
        """Search all SSoT documents for keywords.

        Args:
            keywords: List of keywords to search for.

        Returns:
            Dict with 'adrs' and 'specs' lists of SearchResult.
        """
        return {
            "adrs": self.search_adrs(keywords),
            "specs": self.search_specs(keywords),
        }

    def extract_keywords(self, text: str) -> list[str]:
        """Extract meaningful keywords from error messages or text.

        Filters out common words and short tokens, keeping
        technical terms that are useful for searching.

        Args:
            text: Error message or other text to extract keywords from.

        Returns:
            List of unique, meaningful keywords.
        """
        # Lowercase first
        normalized = text.lower()

        # Remove file paths BEFORE replacing separators (so paths are intact)
        normalized = re.sub(r"\b[a-z]:\\[^\s]+", "", normalized)  # Windows paths
        normalized = re.sub(r"/[^\s]+", "", normalized)  # Unix paths

        # Remove line numbers and common error prefixes
        normalized = re.sub(r"line\s*\d+", "", normalized)
        normalized = re.sub(r"at\s+\d+:\d+", "", normalized)
        normalized = re.sub(r"error:", "", normalized)

        # Now replace common separators with spaces
        normalized = re.sub(r"[_\-./\\:;,(){}[\]\"'`]", " ", normalized)

        # Split into words
        words = normalized.split()

        # Filter and deduplicate
        keywords: list[str] = []
        seen: set[str] = set()

        for word in words:
            # Skip short words, numbers, stop words
            if len(word) < 3:
                continue
            if word.isdigit():
                continue
            if word in STOP_WORDS:
                continue
            if word in seen:
                continue

            seen.add(word)
            keywords.append(word)

        return keywords[:20]  # Limit to top 20 keywords

    def _search_directory(
        self,
        directory: Path,
        keywords: list[str],
        pattern: str,
    ) -> list[SearchResult]:
        """Search markdown files in a directory for keywords.

        Args:
            directory: Directory to search in.
            keywords: Keywords to search for.
            pattern: Glob pattern for files (e.g., "*.md").

        Returns:
            List of SearchResult, sorted by match count.
        """
        if not directory.exists():
            return []

        results: list[SearchResult] = []
        keywords_lower = [kw.lower() for kw in keywords if kw]

        if not keywords_lower:
            return []

        for file_path in directory.glob(pattern):
            if file_path.name.startswith("."):
                continue

            try:
                content = file_path.read_text(encoding="utf-8")
            except OSError:
                continue

            # Strip YAML frontmatter to avoid false matches
            content = self._strip_yaml_header(content)
            content_lower = content.lower()

            # Count keyword matches
            match_count = sum(
                1 for kw in keywords_lower if kw in content_lower
            )

            if match_count > 0:
                excerpt = self._extract_excerpt(content, keywords_lower)
                results.append(SearchResult(
                    path=str(file_path),
                    excerpt=excerpt,
                    match_count=match_count,
                ))

        # Sort by match count descending
        results.sort(key=lambda r: r.match_count, reverse=True)
        return results[:MAX_RESULTS]

    def _strip_yaml_header(self, content: str) -> str:
        """Strip YAML frontmatter from markdown content.

        Removes content between --- markers at the start of the file
        to avoid false matches on metadata fields.

        Args:
            content: Raw markdown content.

        Returns:
            Content with YAML frontmatter removed.
        """
        if not content.startswith("---"):
            return content

        # Find closing ---
        end_match = re.search(r"\n---\s*\n", content[3:])
        if end_match:
            return content[3 + end_match.end():]

        return content

    def _extract_excerpt(
        self,
        content: str,
        keywords: list[str],
    ) -> str:
        """Extract a relevant excerpt containing keyword matches.

        Finds the first section of content that contains keywords
        and returns a snippet around it.

        Args:
            content: Document content.
            keywords: Keywords to find (lowercase).

        Returns:
            Excerpt string with context around matches.
        """
        content_lower = content.lower()

        # Find the first keyword match
        first_match_pos = len(content)
        for kw in keywords:
            pos = content_lower.find(kw)
            if pos != -1 and pos < first_match_pos:
                first_match_pos = pos

        if first_match_pos == len(content):
            # No match found, return start of content
            return content[:MAX_EXCERPT_LEN].strip() + "..."

        # Extract context around the match
        start = max(0, first_match_pos - 50)
        end = min(len(content), first_match_pos + MAX_EXCERPT_LEN - 50)

        excerpt = content[start:end].strip()

        # Clean up: remove incomplete words at boundaries
        if start > 0:
            excerpt = "..." + excerpt.split(None, 1)[-1] if " " in excerpt else "..." + excerpt
        if end < len(content):
            excerpt = excerpt.rsplit(None, 1)[0] + "..." if " " in excerpt else excerpt + "..."

        return excerpt
