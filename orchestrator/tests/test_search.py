"""Tests for the SSoT Search module (ADR-015 Phase 5)."""

import tempfile
from pathlib import Path

import pytest

from orchestrator.search import SSoTSearcher, SkeletonSearcher, ModuleRef, CodeReference


class TestSSoTSearcher:
    """Tests for SSoTSearcher class."""

    def test_search_adrs_finds_match(self, tmp_path: Path) -> None:
        """Test that ADR search finds matching documents."""
        # Setup: create SSoT structure with ADRs
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()

        (adr_dir / "ADR-001-test.md").write_text(
            "# ADR-001: Test Pipeline\n\n"
            "This document describes the test pipeline architecture.\n\n"
            "## Decision\n\n"
            "Use pytest for all testing.\n"
        )

        (adr_dir / "ADR-002-config.md").write_text(
            "# ADR-002: Configuration\n\n"
            "This document describes configuration management.\n"
        )

        searcher = SSoTSearcher(ssot_root=tmp_path)

        # Test: search for "pipeline"
        results = searcher.search_adrs(["pipeline"])

        assert len(results) == 1
        assert "ADR-001" in results[0].path
        assert results[0].match_count >= 1

    def test_search_adrs_returns_empty_for_no_match(self, tmp_path: Path) -> None:
        """Test that ADR search returns empty list when no matches."""
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()

        (adr_dir / "ADR-001.md").write_text("# Some unrelated content\n")

        searcher = SSoTSearcher(ssot_root=tmp_path)
        results = searcher.search_adrs(["nonexistent_keyword"])

        assert len(results) == 0

    def test_search_adrs_handles_missing_directory(self, tmp_path: Path) -> None:
        """Test that ADR search handles missing directory gracefully."""
        searcher = SSoTSearcher(ssot_root=tmp_path)
        results = searcher.search_adrs(["anything"])

        assert results == []

    def test_search_specs_searches_both_directories(self, tmp_path: Path) -> None:
        """Test that spec search covers UserStories and Specs."""
        # Setup
        user_stories = tmp_path / "UserStories"
        user_stories.mkdir()
        (user_stories / "US-001.md").write_text(
            "# User Story 001\n\nUser wants authentication.\n"
        )

        specs = tmp_path / "Specs"
        specs.mkdir()
        (specs / "SPEC-001.md").write_text(
            "# Spec 001\n\nAuthentication specification.\n"
        )

        searcher = SSoTSearcher(ssot_root=tmp_path)

        # Test
        results = searcher.search_specs(["authentication"])

        assert len(results) == 2
        # Both should match
        paths = [r.path for r in results]
        assert any("US-001" in p for p in paths)
        assert any("SPEC-001" in p for p in paths)

    def test_search_all_combines_results(self, tmp_path: Path) -> None:
        """Test that search_all combines ADRs and specs."""
        # Setup
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()
        (adr_dir / "ADR-001.md").write_text("# Pipeline design\n")

        user_stories = tmp_path / "UserStories"
        user_stories.mkdir()
        (user_stories / "US-001.md").write_text("# Pipeline requirements\n")

        searcher = SSoTSearcher(ssot_root=tmp_path)

        # Test
        results = searcher.search_all(["pipeline"])

        assert "adrs" in results
        assert "specs" in results
        assert len(results["adrs"]) == 1
        assert len(results["specs"]) == 1

    def test_extract_keywords_filters_stop_words(self) -> None:
        """Test that keyword extraction filters common words."""
        searcher = SSoTSearcher()

        keywords = searcher.extract_keywords(
            "The test failed because the authentication module is not working"
        )

        assert "authentication" in keywords
        assert "module" in keywords
        assert "working" in keywords
        # Stop words should be filtered
        assert "the" not in keywords
        assert "is" not in keywords
        assert "not" not in keywords
        assert "because" not in keywords

    def test_extract_keywords_handles_error_messages(self) -> None:
        """Test keyword extraction from typical error messages."""
        searcher = SSoTSearcher()

        # Typical Python error
        keywords = searcher.extract_keywords(
            "ImportError: cannot import name 'TaskModel' from 'orchestrator.models'"
        )

        assert "importerror" in keywords or "import" in keywords
        assert "taskmodel" in keywords
        assert "orchestrator" in keywords
        assert "models" in keywords

    def test_extract_keywords_removes_paths(self) -> None:
        """Test that file paths are removed from keywords."""
        searcher = SSoTSearcher()

        keywords = searcher.extract_keywords(
            "Error in /home/user/project/src/module.py at line 42"
        )

        # Path components should not be in keywords
        assert "home" not in keywords
        assert "user" not in keywords
        assert "project" not in keywords

    def test_extract_keywords_limits_results(self) -> None:
        """Test that keyword extraction limits results."""
        searcher = SSoTSearcher()

        # Very long text with many words
        text = " ".join([f"keyword{i}" for i in range(100)])
        keywords = searcher.extract_keywords(text)

        assert len(keywords) <= 20

    def test_strips_yaml_frontmatter(self, tmp_path: Path) -> None:
        """Test that YAML frontmatter is stripped to avoid false matches."""
        adr_dir = tmp_path / "ADRs"
        adr_dir.mkdir()

        # ADR with YAML frontmatter
        (adr_dir / "ADR-001.md").write_text(
            "---\n"
            "status: approved\n"
            "date: 2026-01-17\n"
            "---\n\n"
            "# ADR-001: Real Content\n\n"
            "This is the actual content.\n"
        )

        searcher = SSoTSearcher(ssot_root=tmp_path)

        # "status" is in frontmatter, should not match
        results = searcher.search_adrs(["status"])
        assert len(results) == 0

        # "actual" is in body, should match
        results = searcher.search_adrs(["actual"])
        assert len(results) == 1


class TestSkeletonSearcher:
    """Tests for SkeletonSearcher class."""

    def test_load_skeleton_returns_data(self, tmp_path: Path) -> None:
        """Test that skeleton loading works."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "metadata:\n"
            "  generated_at: '2026-01-17'\n"
            "modules:\n"
            "  test_module:\n"
            "    path: test/module.py\n"
            "    functions:\n"
            "    - test_func()\n"
            "types:\n"
            "  TestType:\n"
            "    fields:\n"
            "    - name: str\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        data = searcher.load_skeleton()

        assert "test_module" in data.modules
        assert "TestType" in data.types

    def test_load_skeleton_handles_missing_file(self, tmp_path: Path) -> None:
        """Test that missing skeleton file is handled gracefully."""
        skeleton_path = tmp_path / "nonexistent.yaml"

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        data = searcher.load_skeleton()

        assert data.modules == {}
        assert data.types == {}

    def test_load_skeleton_caches_result(self, tmp_path: Path) -> None:
        """Test that skeleton is cached after first load."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text("modules: {}\n")

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)

        # First load
        data1 = searcher.load_skeleton()

        # Modify file
        skeleton_path.write_text("modules:\n  new_module: {}\n")

        # Second load should return cached data
        data2 = searcher.load_skeleton()

        assert data1 is data2
        assert "new_module" not in data2.modules

    def test_find_by_keywords_matches_module_names(self, tmp_path: Path) -> None:
        """Test that keyword search matches module names."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "modules:\n"
            "  orchestrator.pipeline:\n"
            "    path: orchestrator/pipeline.py\n"
            "  orchestrator.config:\n"
            "    path: orchestrator/config.py\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_by_keywords(["pipeline"])

        assert len(results) == 1
        assert results[0].path == "orchestrator/pipeline.py"

    def test_find_by_keywords_matches_class_names(self, tmp_path: Path) -> None:
        """Test that keyword search matches class names."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "modules:\n"
            "  mymodule:\n"
            "    path: mymodule.py\n"
            "    classes:\n"
            "      AuthenticationHandler:\n"
            "        docstring: Handles user authentication\n"
            "        methods:\n"
            "        - login()\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_by_keywords(["authentication"])

        assert len(results) == 1
        assert "AuthenticationHandler" in results[0].description

    def test_find_by_keywords_matches_functions(self, tmp_path: Path) -> None:
        """Test that keyword search matches function names."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "modules:\n"
            "  utils:\n"
            "    path: utils.py\n"
            "    functions:\n"
            "    - 'validate_token(token: str) -> bool'\n"
            "    - 'parse_config(path: str) -> dict'\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_by_keywords(["validate"])

        assert len(results) == 1
        assert "validate_token" in (results[0].functions or [])

    def test_find_by_keywords_sorts_by_relevance(self, tmp_path: Path) -> None:
        """Test that results are sorted by match score."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "modules:\n"
            "  auth:\n"
            "    path: auth.py\n"
            "    classes:\n"
            "      AuthManager:\n"
            "        docstring: Main auth manager\n"
            "  config:\n"
            "    path: config.py\n"
            "    classes:\n"
            "      Config:\n"
            "        docstring: Configuration with auth settings\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_by_keywords(["auth"])

        # auth module should be first (matches module name + class name)
        assert len(results) == 2
        assert "auth" in results[0].path

    def test_find_by_keywords_limits_results(self, tmp_path: Path) -> None:
        """Test that results are limited to MAX_RESULTS."""
        skeleton_path = tmp_path / "SKELETON.yaml"

        # Create many modules
        modules_yaml = "modules:\n"
        for i in range(20):
            modules_yaml += f"  module{i}:\n    path: module{i}.py\n"

        skeleton_path.write_text(modules_yaml)

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_by_keywords(["module"])

        assert len(results) <= 10

    def test_find_similar_patterns_extracts_concepts(self, tmp_path: Path) -> None:
        """Test that similar patterns are found from task description."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "modules:\n"
            "  orchestrator.execution:\n"
            "    path: orchestrator/execution.py\n"
            "    classes:\n"
            "      TaskPipeline:\n"
            "        docstring: Executes tasks in a pipeline\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_similar_patterns(
            "Implement a task execution pipeline with retry logic"
        )

        assert len(results) >= 1
        assert isinstance(results[0], CodeReference)
        assert "execution" in results[0].file

    def test_find_similar_patterns_returns_code_references(
        self, tmp_path: Path
    ) -> None:
        """Test that find_similar_patterns returns CodeReference objects."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text(
            "modules:\n"
            "  search:\n"
            "    path: search.py\n"
            "    classes:\n"
            "      Searcher:\n"
            "        docstring: Searches for patterns\n"
        )

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)
        results = searcher.find_similar_patterns("search for patterns")

        assert all(isinstance(r, CodeReference) for r in results)
        if results:
            assert results[0].file == "search.py"
            assert results[0].summary != ""

    def test_empty_keywords_returns_empty(self, tmp_path: Path) -> None:
        """Test that empty keywords return empty results."""
        skeleton_path = tmp_path / "SKELETON.yaml"
        skeleton_path.write_text("modules:\n  test:\n    path: test.py\n")

        searcher = SkeletonSearcher(skeleton_path=skeleton_path)

        # Empty list
        assert searcher.find_by_keywords([]) == []

        # List with only empty strings
        assert searcher.find_by_keywords(["", ""]) == []


class TestModuleRef:
    """Tests for ModuleRef dataclass."""

    def test_module_ref_creation(self) -> None:
        """Test ModuleRef can be created with all fields."""
        ref = ModuleRef(
            path="src/module.py",
            description="Test module",
            functions=["func1", "func2"],
        )

        assert ref.path == "src/module.py"
        assert ref.description == "Test module"
        assert ref.functions == ["func1", "func2"]

    def test_module_ref_optional_functions(self) -> None:
        """Test ModuleRef works without functions."""
        ref = ModuleRef(path="src/module.py", description="Test")

        assert ref.functions is None


class TestCodeReference:
    """Tests for CodeReference dataclass."""

    def test_code_reference_creation(self) -> None:
        """Test CodeReference can be created with all fields."""
        ref = CodeReference(
            file="src/module.py",
            line=42,
            summary="Does something",
            description="Longer description",
        )

        assert ref.file == "src/module.py"
        assert ref.line == 42
        assert ref.summary == "Does something"

    def test_code_reference_defaults(self) -> None:
        """Test CodeReference has sensible defaults."""
        ref = CodeReference(file="test.py")

        assert ref.line == 0
        assert ref.summary == ""
        assert ref.description == ""
