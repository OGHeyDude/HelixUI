"""
Doc-test module for wiki governance (ADR-016 Phase 5).

Extracts and executes code examples from wiki pages to ensure documentation
stays in sync with working code.
"""

from orchestrator.wiki.doctest.models import (
    CodeLanguage,
    DocTestStatus,
    DocTestBlock,
    DocTestResult,
    DocTestReport,
)
from orchestrator.wiki.doctest.extractor import (
    extract_code_blocks,
    extract_from_file,
    extract_from_directory,
    is_executable_language,
    get_executable_blocks,
    count_blocks_by_language,
)
from orchestrator.wiki.doctest.runner import (
    run_block,
    run_python_block,
    run_bash_block,
    run_all_blocks,
    run_wiki_doctests,
)

__all__ = [
    # Models
    "CodeLanguage",
    "DocTestStatus",
    "DocTestBlock",
    "DocTestResult",
    "DocTestReport",
    # Extractor
    "extract_code_blocks",
    "extract_from_file",
    "extract_from_directory",
    "is_executable_language",
    "get_executable_blocks",
    "count_blocks_by_language",
    # Runner
    "run_block",
    "run_python_block",
    "run_bash_block",
    "run_all_blocks",
    "run_wiki_doctests",
]
