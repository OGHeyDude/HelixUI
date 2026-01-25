"""Tests for wiki link checker module."""

import pytest
import tempfile
from pathlib import Path

from orchestrator.wiki.link_checker import (
    BrokenLink,
    LinkCheckResult,
    check_file_links,
    check_wiki_links,
    is_external_link,
    resolve_link_path,
)


class TestIsExternalLink:
    """Tests for is_external_link function."""

    def test_http_link(self):
        assert is_external_link("http://example.com")

    def test_https_link(self):
        assert is_external_link("https://example.com")

    def test_mailto_link(self):
        assert is_external_link("mailto:test@example.com")

    def test_anchor_link(self):
        assert is_external_link("#section")

    def test_relative_link_not_external(self):
        assert not is_external_link("../page.md")

    def test_absolute_path_not_external(self):
        assert not is_external_link("/docs/page.md")


class TestResolveLinkPath:
    """Tests for resolve_link_path function."""

    def test_relative_path(self, tmp_path):
        source = tmp_path / "wiki" / "subdir" / "page.md"
        source.parent.mkdir(parents=True)
        wiki_root = tmp_path / "wiki"

        resolved = resolve_link_path("../other.md", source, wiki_root)
        expected = tmp_path / "wiki" / "other.md"
        # Compare resolved paths to handle .. in paths
        assert resolved.resolve() == expected.resolve()

    def test_absolute_path_from_root(self, tmp_path):
        source = tmp_path / "wiki" / "subdir" / "page.md"
        source.parent.mkdir(parents=True)
        wiki_root = tmp_path / "wiki"

        resolved = resolve_link_path("/index.md", source, wiki_root)
        expected = tmp_path / "wiki" / "index.md"
        assert resolved == expected

    def test_anchor_returns_none(self, tmp_path):
        source = tmp_path / "wiki" / "page.md"
        wiki_root = tmp_path / "wiki"

        resolved = resolve_link_path("#anchor", source, wiki_root)
        assert resolved is None


class TestCheckFileLinks:
    """Tests for check_file_links function."""

    def test_valid_links(self, tmp_path):
        wiki_root = tmp_path / "wiki"
        wiki_root.mkdir()

        # Create target file
        target = wiki_root / "target.md"
        target.write_text("# Target")

        # Create source file with valid link
        source = wiki_root / "source.md"
        source.write_text("Link to [target](target.md)")

        broken = check_file_links(source, wiki_root)
        assert len(broken) == 0

    def test_broken_link(self, tmp_path):
        wiki_root = tmp_path / "wiki"
        wiki_root.mkdir()

        # Create source file with broken link (no target)
        source = wiki_root / "source.md"
        source.write_text("Link to [missing](missing.md)")

        broken = check_file_links(source, wiki_root)
        assert len(broken) == 1
        assert broken[0].link_target == "missing.md"
        assert "not found" in broken[0].reason

    def test_external_links_skipped(self, tmp_path):
        wiki_root = tmp_path / "wiki"
        wiki_root.mkdir()

        source = wiki_root / "source.md"
        source.write_text("Link to [google](https://google.com)")

        broken = check_file_links(source, wiki_root)
        assert len(broken) == 0


class TestCheckWikiLinks:
    """Tests for check_wiki_links function."""

    def test_empty_wiki(self, tmp_path):
        wiki_root = tmp_path / "wiki"
        wiki_root.mkdir()

        result = check_wiki_links(wiki_root)
        assert result.total_links == 0
        assert not result.has_broken_links

    def test_wiki_with_valid_links(self, tmp_path):
        wiki_root = tmp_path / "wiki"
        wiki_root.mkdir()

        # Create two files that link to each other
        page1 = wiki_root / "page1.md"
        page2 = wiki_root / "page2.md"
        page1.write_text("Go to [page 2](page2.md)")
        page2.write_text("Go to [page 1](page1.md)")

        result = check_wiki_links(wiki_root)
        assert result.total_links == 2
        assert result.valid_links == 2
        assert not result.has_broken_links

    def test_wiki_with_broken_links(self, tmp_path):
        wiki_root = tmp_path / "wiki"
        wiki_root.mkdir()

        page = wiki_root / "page.md"
        page.write_text("Go to [missing](does-not-exist.md)")

        result = check_wiki_links(wiki_root)
        assert result.total_links == 1
        assert result.has_broken_links
        assert result.broken_count == 1


class TestLinkCheckResult:
    """Tests for LinkCheckResult class."""

    def test_to_markdown(self):
        result = LinkCheckResult(
            total_links=10,
            valid_links=8,
            skipped_links=1,
        )
        result.broken_links = [
            BrokenLink(
                source_file="wiki/test.md",
                line_number=5,
                link_text="broken",
                link_target="missing.md",
                reason="File not found",
            )
        ]

        md = result.to_markdown()
        assert "Link Check Report" in md
        assert "Total links" in md
        assert "Broken Links" in md
        assert "missing.md" in md
