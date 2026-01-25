"""
Tests for the doc-test module (ADR-016 Phase 5).

Tests extraction, execution, and reporting of code blocks from wiki pages.
"""

import tempfile
from pathlib import Path

import pytest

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
    is_executable_language,
    count_blocks_by_language,
)
from orchestrator.wiki.doctest.runner import (
    run_python_block,
    run_bash_block,
    run_block,
    run_all_blocks,
)


# =============================================================================
# Model Tests
# =============================================================================

class TestCodeLanguage:
    """Tests for CodeLanguage enum."""

    def test_from_string_python(self):
        assert CodeLanguage.from_string("python") == CodeLanguage.PYTHON
        assert CodeLanguage.from_string("py") == CodeLanguage.PYTHON
        assert CodeLanguage.from_string("python3") == CodeLanguage.PYTHON

    def test_from_string_bash(self):
        assert CodeLanguage.from_string("bash") == CodeLanguage.BASH
        assert CodeLanguage.from_string("sh") == CodeLanguage.BASH
        assert CodeLanguage.from_string("shell") == CodeLanguage.SHELL

    def test_from_string_other(self):
        assert CodeLanguage.from_string("unknown") == CodeLanguage.OTHER
        assert CodeLanguage.from_string("") == CodeLanguage.OTHER

    def test_is_executable(self):
        assert CodeLanguage.PYTHON.is_executable is True
        assert CodeLanguage.BASH.is_executable is True
        assert CodeLanguage.YAML.is_executable is False
        assert CodeLanguage.JSON.is_executable is False


class TestDocTestBlock:
    """Tests for DocTestBlock dataclass."""

    def test_should_skip_when_skip_reason(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print('hi')",
            line_number=10,
            skip_reason="Test skip",
        )
        assert block.should_skip is True

    def test_should_skip_when_not_executable(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print('hi')",
            line_number=10,
            is_executable=False,
        )
        assert block.should_skip is True

    def test_should_skip_when_non_executable_language(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.YAML,
            code="key: value",
            line_number=10,
        )
        assert block.should_skip is True

    def test_identifier(self):
        block = DocTestBlock(
            source_file="wiki/test.md",
            language=CodeLanguage.PYTHON,
            code="x = 1",
            line_number=42,
        )
        assert block.identifier == "wiki/test.md:42"


class TestDocTestReport:
    """Tests for DocTestReport dataclass."""

    def test_add_result_updates_counters(self):
        report = DocTestReport()
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="x = 1",
            line_number=1,
        )

        report.add_result(DocTestResult(block=block, status=DocTestStatus.PASSED))
        assert report.blocks_passed == 1
        assert report.blocks_total == 1

        report.add_result(DocTestResult(block=block, status=DocTestStatus.FAILED))
        assert report.blocks_failed == 1
        assert report.blocks_total == 2

    def test_pass_rate_all_passed(self):
        report = DocTestReport(
            blocks_total=10,
            blocks_passed=10,
            blocks_failed=0,
            blocks_skipped=0,
        )
        assert report.pass_rate == 100.0

    def test_pass_rate_excludes_skipped(self):
        report = DocTestReport(
            blocks_total=10,
            blocks_passed=5,
            blocks_failed=0,
            blocks_skipped=5,
        )
        assert report.pass_rate == 100.0  # 5 passed / 5 executable = 100%

    def test_all_passed_true(self):
        report = DocTestReport(
            blocks_total=5,
            blocks_passed=3,
            blocks_skipped=2,
        )
        assert report.all_passed is True

    def test_all_passed_false_on_failure(self):
        report = DocTestReport(
            blocks_total=5,
            blocks_passed=2,
            blocks_failed=1,
        )
        assert report.all_passed is False


# =============================================================================
# Extractor Tests
# =============================================================================

class TestExtractCodeBlocks:
    """Tests for code block extraction."""

    def test_extract_python_block(self):
        content = '''
# Title

```python
print("hello")
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 1
        assert blocks[0].language == CodeLanguage.PYTHON
        assert blocks[0].code == 'print("hello")'
        assert blocks[0].is_executable is True

    def test_extract_bash_block(self):
        content = '''
```bash
echo "hello"
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 1
        assert blocks[0].language == CodeLanguage.BASH

    def test_extract_yaml_block_not_executable(self):
        content = '''
```yaml
key: value
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 1
        assert blocks[0].language == CodeLanguage.YAML
        assert blocks[0].is_executable is False

    def test_extract_skip_marker(self):
        content = '''
<!-- doctest: skip -->
```python
print("skipped")
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 1
        assert blocks[0].skip_reason is not None
        assert blocks[0].should_skip is True

    def test_extract_skip_marker_with_reason(self):
        content = '''
<!-- doctest: skip: requires network -->
```python
import requests
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 1
        assert "requires network" in blocks[0].skip_reason

    def test_extract_no_exec_marker(self):
        content = '''
<!-- doctest: no-exec -->
```python
# display only
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 1
        assert blocks[0].is_executable is False

    def test_extract_multiple_blocks(self):
        content = '''
```python
x = 1
```

```bash
echo hi
```

```yaml
key: value
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 3
        assert blocks[0].language == CodeLanguage.PYTHON
        assert blocks[1].language == CodeLanguage.BASH
        assert blocks[2].language == CodeLanguage.YAML

    def test_extract_empty_block_skipped(self):
        content = '''
```python
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert len(blocks) == 0

    def test_line_numbers_correct(self):
        content = '''Line 1
Line 2
Line 3
```python
code here
```
'''
        blocks = extract_code_blocks(content, "test.md")
        assert blocks[0].line_number == 4


class TestIsExecutableLanguage:
    """Tests for is_executable_language helper."""

    def test_python_executable(self):
        assert is_executable_language("python") is True
        assert is_executable_language("py") is True

    def test_bash_executable(self):
        assert is_executable_language("bash") is True
        assert is_executable_language("sh") is True

    def test_yaml_not_executable(self):
        assert is_executable_language("yaml") is False
        assert is_executable_language("json") is False


class TestCountBlocksByLanguage:
    """Tests for count_blocks_by_language helper."""

    def test_count_by_language(self):
        blocks = [
            DocTestBlock("a.md", CodeLanguage.PYTHON, "x=1", 1),
            DocTestBlock("b.md", CodeLanguage.PYTHON, "y=2", 2),
            DocTestBlock("c.md", CodeLanguage.BASH, "echo", 3),
        ]
        counts = count_blocks_by_language(blocks)
        assert counts["python"] == 2
        assert counts["bash"] == 1


# =============================================================================
# Runner Tests
# =============================================================================

class TestRunPythonBlock:
    """Tests for Python block execution."""

    def test_run_simple_python(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print('hello')",
            line_number=1,
        )
        result = run_python_block(block, timeout=5)
        assert result.status == DocTestStatus.PASSED
        assert "hello" in result.output

    def test_run_python_with_error(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="raise ValueError('oops')",
            line_number=1,
        )
        result = run_python_block(block, timeout=5)
        assert result.status == DocTestStatus.FAILED
        assert "ValueError" in result.output

    def test_run_python_syntax_error(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="def broken(",
            line_number=1,
        )
        result = run_python_block(block, timeout=5)
        assert result.status == DocTestStatus.FAILED

    def test_run_skipped_block(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print('hi')",
            line_number=1,
            skip_reason="Test skip",
        )
        result = run_python_block(block)
        assert result.status == DocTestStatus.SKIPPED

    def test_run_with_expected_output_match(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print('hello world')",
            line_number=1,
            expected_output="hello world",
        )
        result = run_python_block(block, timeout=5)
        assert result.status == DocTestStatus.PASSED

    def test_run_with_expected_output_mismatch(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print('wrong')",
            line_number=1,
            expected_output="expected",
        )
        result = run_python_block(block, timeout=5)
        assert result.status == DocTestStatus.FAILED
        assert "mismatch" in result.error_message.lower()


class TestRunBashBlock:
    """Tests for Bash block execution."""

    def test_run_simple_bash(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.BASH,
            code="echo 'hello'",
            line_number=1,
        )
        result = run_bash_block(block, timeout=5)
        assert result.status == DocTestStatus.PASSED
        assert "hello" in result.output

    def test_run_bash_with_error(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.BASH,
            code="exit 1",
            line_number=1,
        )
        result = run_bash_block(block, timeout=5)
        assert result.status == DocTestStatus.FAILED


class TestRunBlock:
    """Tests for generic block execution."""

    def test_run_block_python(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.PYTHON,
            code="print(1+1)",
            line_number=1,
        )
        result = run_block(block, timeout=5)
        assert result.status == DocTestStatus.PASSED

    def test_run_block_bash(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.BASH,
            code="echo ok",
            line_number=1,
        )
        result = run_block(block, timeout=5)
        assert result.status == DocTestStatus.PASSED

    def test_run_block_unsupported_language(self):
        block = DocTestBlock(
            source_file="test.md",
            language=CodeLanguage.YAML,
            code="key: value",
            line_number=1,
        )
        result = run_block(block)
        assert result.status == DocTestStatus.SKIPPED


class TestRunAllBlocks:
    """Tests for batch execution."""

    def test_run_all_blocks(self):
        blocks = [
            DocTestBlock("a.md", CodeLanguage.PYTHON, "print(1)", 1),
            DocTestBlock("b.md", CodeLanguage.BASH, "echo 2", 2),
        ]
        report = run_all_blocks(blocks, timeout=5)
        assert report.blocks_total == 2
        assert report.blocks_passed == 2
        assert report.all_passed is True

    def test_run_all_blocks_with_failure(self):
        blocks = [
            DocTestBlock("a.md", CodeLanguage.PYTHON, "print(1)", 1),
            DocTestBlock("b.md", CodeLanguage.PYTHON, "raise Error", 2),
        ]
        report = run_all_blocks(blocks, timeout=5)
        assert report.blocks_failed == 1
        assert report.all_passed is False

    def test_run_all_blocks_stop_on_failure(self):
        blocks = [
            DocTestBlock("a.md", CodeLanguage.PYTHON, "raise Error", 1),
            DocTestBlock("b.md", CodeLanguage.PYTHON, "print(1)", 2),
        ]
        report = run_all_blocks(blocks, timeout=5, stop_on_first_failure=True)
        assert report.blocks_total == 1  # Stopped after first


# =============================================================================
# Integration Tests
# =============================================================================

class TestExtractFromFile:
    """Tests for file-based extraction."""

    def test_extract_from_file(self):
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".md", delete=False
        ) as f:
            f.write('''
# Test Page

```python
print("test")
```
''')
            f.flush()
            path = Path(f.name)

        try:
            blocks = extract_from_file(path)
            assert len(blocks) == 1
            assert blocks[0].language == CodeLanguage.PYTHON
        finally:
            path.unlink()

    def test_extract_from_nonexistent_file(self):
        blocks = extract_from_file(Path("/nonexistent/file.md"))
        assert blocks == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
