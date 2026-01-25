"""
Doc-test runner for executing code blocks in a sandbox.

Executes Python and Bash code blocks extracted from wiki pages,
with timeout protection and output capture.
"""

import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

from orchestrator.wiki.doctest.models import (
    CodeLanguage,
    DocTestBlock,
    DocTestReport,
    DocTestResult,
    DocTestStatus,
)


DEFAULT_TIMEOUT = 30  # seconds
MAX_OUTPUT_LENGTH = 10000  # characters


def run_python_block(
    block: DocTestBlock,
    timeout: int = DEFAULT_TIMEOUT,
    working_dir: Optional[Path] = None,
) -> DocTestResult:
    """
    Execute a Python code block and return result.

    Args:
        block: The code block to execute
        timeout: Maximum execution time in seconds
        working_dir: Working directory for execution (defaults to temp)

    Returns:
        DocTestResult with execution outcome
    """
    if block.should_skip:
        return DocTestResult(
            block=block,
            status=DocTestStatus.SKIPPED,
            output="",
            error_message=block.skip_reason or "Skipped",
        )

    start_time = time.time()
    temp_file = None

    try:
        # Write code to temp file
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".py",
            delete=False,
            encoding="utf-8",
        ) as f:
            f.write(block.code)
            temp_file = f.name

        # Determine working directory
        cwd = str(working_dir) if working_dir else tempfile.gettempdir()

        # Execute with timeout
        result = subprocess.run(
            ["python3", temp_file],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

        execution_time_ms = int((time.time() - start_time) * 1000)
        output = result.stdout + result.stderr
        output = output[:MAX_OUTPUT_LENGTH]  # Truncate

        # Check exit code
        if result.returncode != 0:
            return DocTestResult(
                block=block,
                status=DocTestStatus.FAILED,
                output=output,
                error_message=f"Exit code: {result.returncode}",
                execution_time_ms=execution_time_ms,
            )

        # Check expected output if provided
        if block.expected_output:
            actual = result.stdout.strip()
            expected = block.expected_output.strip()
            if actual != expected:
                return DocTestResult(
                    block=block,
                    status=DocTestStatus.FAILED,
                    output=output,
                    error_message=f"Output mismatch. Expected:\n{expected}\n\nGot:\n{actual}",
                    execution_time_ms=execution_time_ms,
                )

        return DocTestResult(
            block=block,
            status=DocTestStatus.PASSED,
            output=output,
            execution_time_ms=execution_time_ms,
        )

    except subprocess.TimeoutExpired:
        execution_time_ms = int((time.time() - start_time) * 1000)
        return DocTestResult(
            block=block,
            status=DocTestStatus.ERROR,
            output="",
            error_message=f"Timeout after {timeout}s",
            execution_time_ms=execution_time_ms,
        )

    except Exception as e:
        execution_time_ms = int((time.time() - start_time) * 1000)
        return DocTestResult(
            block=block,
            status=DocTestStatus.ERROR,
            output="",
            error_message=str(e),
            execution_time_ms=execution_time_ms,
        )

    finally:
        # Cleanup temp file
        if temp_file and os.path.exists(temp_file):
            try:
                os.unlink(temp_file)
            except OSError:
                pass


def run_bash_block(
    block: DocTestBlock,
    timeout: int = DEFAULT_TIMEOUT,
    working_dir: Optional[Path] = None,
) -> DocTestResult:
    """
    Execute a Bash code block and return result.

    Args:
        block: The code block to execute
        timeout: Maximum execution time in seconds
        working_dir: Working directory for execution (defaults to temp)

    Returns:
        DocTestResult with execution outcome
    """
    if block.should_skip:
        return DocTestResult(
            block=block,
            status=DocTestStatus.SKIPPED,
            output="",
            error_message=block.skip_reason or "Skipped",
        )

    start_time = time.time()

    try:
        # Determine working directory
        cwd = str(working_dir) if working_dir else tempfile.gettempdir()

        # Execute with timeout
        result = subprocess.run(
            ["bash", "-c", block.code],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
        )

        execution_time_ms = int((time.time() - start_time) * 1000)
        output = result.stdout + result.stderr
        output = output[:MAX_OUTPUT_LENGTH]  # Truncate

        # Check exit code
        if result.returncode != 0:
            return DocTestResult(
                block=block,
                status=DocTestStatus.FAILED,
                output=output,
                error_message=f"Exit code: {result.returncode}",
                execution_time_ms=execution_time_ms,
            )

        # Check expected output if provided
        if block.expected_output:
            actual = result.stdout.strip()
            expected = block.expected_output.strip()
            if actual != expected:
                return DocTestResult(
                    block=block,
                    status=DocTestStatus.FAILED,
                    output=output,
                    error_message=f"Output mismatch. Expected:\n{expected}\n\nGot:\n{actual}",
                    execution_time_ms=execution_time_ms,
                )

        return DocTestResult(
            block=block,
            status=DocTestStatus.PASSED,
            output=output,
            execution_time_ms=execution_time_ms,
        )

    except subprocess.TimeoutExpired:
        execution_time_ms = int((time.time() - start_time) * 1000)
        return DocTestResult(
            block=block,
            status=DocTestStatus.ERROR,
            output="",
            error_message=f"Timeout after {timeout}s",
            execution_time_ms=execution_time_ms,
        )

    except Exception as e:
        execution_time_ms = int((time.time() - start_time) * 1000)
        return DocTestResult(
            block=block,
            status=DocTestStatus.ERROR,
            output="",
            error_message=str(e),
            execution_time_ms=execution_time_ms,
        )


def run_block(
    block: DocTestBlock,
    timeout: int = DEFAULT_TIMEOUT,
    working_dir: Optional[Path] = None,
) -> DocTestResult:
    """
    Execute a code block based on its language.

    Args:
        block: The code block to execute
        timeout: Maximum execution time in seconds
        working_dir: Working directory for execution

    Returns:
        DocTestResult with execution outcome
    """
    if block.should_skip:
        return DocTestResult(
            block=block,
            status=DocTestStatus.SKIPPED,
            output="",
            error_message=block.skip_reason or "Non-executable",
        )

    if block.language == CodeLanguage.PYTHON:
        return run_python_block(block, timeout, working_dir)

    if block.language in (CodeLanguage.BASH, CodeLanguage.SHELL):
        return run_bash_block(block, timeout, working_dir)

    # Unsupported language
    return DocTestResult(
        block=block,
        status=DocTestStatus.SKIPPED,
        output="",
        error_message=f"Unsupported language: {block.language.value}",
    )


def run_all_blocks(
    blocks: list[DocTestBlock],
    timeout: int = DEFAULT_TIMEOUT,
    working_dir: Optional[Path] = None,
    stop_on_first_failure: bool = False,
) -> DocTestReport:
    """
    Execute all blocks and generate a report.

    Args:
        blocks: List of code blocks to execute
        timeout: Maximum execution time per block
        working_dir: Working directory for execution
        stop_on_first_failure: If True, stop after first failure

    Returns:
        DocTestReport with all results
    """
    report = DocTestReport()

    # Track unique pages
    pages = set()

    for block in blocks:
        pages.add(block.source_file)

        result = run_block(block, timeout, working_dir)
        report.add_result(result)

        if stop_on_first_failure and result.status in (
            DocTestStatus.FAILED,
            DocTestStatus.ERROR,
        ):
            break

    report.pages_tested = len(pages)
    return report


def run_wiki_doctests(
    wiki_root: Path,
    archetype_filter: Optional[str] = None,
    language_filter: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    stop_on_first_failure: bool = False,
) -> DocTestReport:
    """
    Run all doc-tests in a wiki directory.

    Convenience function that extracts and runs all executable blocks.

    Args:
        wiki_root: Root directory of wiki
        archetype_filter: Only test pages of this archetype
        language_filter: Only test blocks of this language
        timeout: Maximum execution time per block
        stop_on_first_failure: If True, stop after first failure

    Returns:
        DocTestReport with all results
    """
    from orchestrator.wiki.doctest.extractor import extract_from_directory

    blocks_by_file = extract_from_directory(
        wiki_root,
        archetype_filter=archetype_filter,
        language_filter=language_filter,
        executable_only=True,
    )

    # Flatten blocks
    all_blocks = []
    for blocks in blocks_by_file.values():
        all_blocks.extend(blocks)

    return run_all_blocks(
        all_blocks,
        timeout=timeout,
        stop_on_first_failure=stop_on_first_failure,
    )
