"""
Data models for doc-test extraction and execution.

These models represent code blocks extracted from wiki pages and their
execution results.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class DocTestStatus(str, Enum):
    """Status of a doc-test execution."""
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ERROR = "error"  # Execution error (timeout, crash), not test failure


class CodeLanguage(str, Enum):
    """Supported code block languages."""
    PYTHON = "python"
    BASH = "bash"
    SHELL = "shell"  # Alias for bash
    JAVASCRIPT = "javascript"
    TYPESCRIPT = "typescript"
    YAML = "yaml"
    JSON = "json"
    MARKDOWN = "markdown"
    TEXT = "text"
    OTHER = "other"

    @classmethod
    def from_string(cls, lang: str) -> "CodeLanguage":
        """Parse language string to enum, handling aliases."""
        lang_lower = lang.lower().strip()
        aliases = {
            "py": cls.PYTHON,
            "python3": cls.PYTHON,
            "sh": cls.BASH,
            "bash": cls.BASH,
            "shell": cls.SHELL,
            "zsh": cls.BASH,
            "js": cls.JAVASCRIPT,
            "ts": cls.TYPESCRIPT,
            "yml": cls.YAML,
            "md": cls.MARKDOWN,
            "txt": cls.TEXT,
            "plaintext": cls.TEXT,
        }
        if lang_lower in aliases:
            return aliases[lang_lower]
        try:
            return cls(lang_lower)
        except ValueError:
            return cls.OTHER

    @property
    def is_executable(self) -> bool:
        """Check if this language can be executed."""
        return self in (
            CodeLanguage.PYTHON,
            CodeLanguage.BASH,
            CodeLanguage.SHELL,
        )


@dataclass
class DocTestBlock:
    """A code block extracted from a wiki page."""
    source_file: str  # Wiki page path relative to wiki root
    language: CodeLanguage
    code: str
    line_number: int  # Line number in the wiki page where block starts
    block_index: int = 0  # Index of this block in the source file
    is_executable: bool = True  # False for display-only blocks
    skip_reason: Optional[str] = None  # Reason if marked to skip
    expected_output: Optional[str] = None  # For doctest-style assertions

    @property
    def should_skip(self) -> bool:
        """Check if this block should be skipped."""
        return (
            self.skip_reason is not None
            or not self.is_executable
            or not self.language.is_executable
        )

    @property
    def identifier(self) -> str:
        """Unique identifier for this block."""
        return f"{self.source_file}:{self.line_number}"


@dataclass
class DocTestResult:
    """Result of executing a doc-test block."""
    block: DocTestBlock
    status: DocTestStatus
    output: str = ""
    error_message: Optional[str] = None
    execution_time_ms: int = 0

    @property
    def passed(self) -> bool:
        return self.status == DocTestStatus.PASSED

    @property
    def failed(self) -> bool:
        return self.status == DocTestStatus.FAILED

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "source_file": self.block.source_file,
            "line_number": self.block.line_number,
            "language": self.block.language.value,
            "status": self.status.value,
            "output": self.output,
            "error_message": self.error_message,
            "execution_time_ms": self.execution_time_ms,
        }


@dataclass
class DocTestReport:
    """Summary report for doc-tests across wiki pages."""
    pages_tested: int = 0
    blocks_total: int = 0
    blocks_passed: int = 0
    blocks_failed: int = 0
    blocks_skipped: int = 0
    blocks_error: int = 0
    results: list[DocTestResult] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        """Calculate pass rate (excluding skipped)."""
        executable = self.blocks_total - self.blocks_skipped
        if executable == 0:
            return 100.0
        return (self.blocks_passed / executable) * 100

    @property
    def all_passed(self) -> bool:
        """Check if all executable tests passed."""
        return self.blocks_failed == 0 and self.blocks_error == 0

    @property
    def failed_results(self) -> list[DocTestResult]:
        """Get only failed results."""
        return [r for r in self.results if r.status == DocTestStatus.FAILED]

    @property
    def error_results(self) -> list[DocTestResult]:
        """Get only error results."""
        return [r for r in self.results if r.status == DocTestStatus.ERROR]

    def add_result(self, result: DocTestResult) -> None:
        """Add a result and update counters."""
        self.results.append(result)
        self.blocks_total += 1
        if result.status == DocTestStatus.PASSED:
            self.blocks_passed += 1
        elif result.status == DocTestStatus.FAILED:
            self.blocks_failed += 1
        elif result.status == DocTestStatus.SKIPPED:
            self.blocks_skipped += 1
        elif result.status == DocTestStatus.ERROR:
            self.blocks_error += 1

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "pages_tested": self.pages_tested,
            "blocks_total": self.blocks_total,
            "blocks_passed": self.blocks_passed,
            "blocks_failed": self.blocks_failed,
            "blocks_skipped": self.blocks_skipped,
            "blocks_error": self.blocks_error,
            "pass_rate": round(self.pass_rate, 2),
            "all_passed": self.all_passed,
            "results": [r.to_dict() for r in self.results],
        }

    def to_markdown(self) -> str:
        """Generate markdown summary."""
        lines = [
            "# Doc-Test Report",
            "",
            f"**Pages Tested:** {self.pages_tested}",
            f"**Pass Rate:** {self.pass_rate:.1f}%",
            "",
            "| Metric | Count |",
            "|--------|-------|",
            f"| Total blocks | {self.blocks_total} |",
            f"| Passed | {self.blocks_passed} |",
            f"| Failed | {self.blocks_failed} |",
            f"| Skipped | {self.blocks_skipped} |",
            f"| Errors | {self.blocks_error} |",
            "",
        ]

        if self.failed_results:
            lines.extend([
                "## Failed Tests",
                "",
            ])
            for r in self.failed_results:
                lines.extend([
                    f"### {r.block.identifier}",
                    f"**Language:** {r.block.language.value}",
                    "```",
                    r.block.code[:500],  # Truncate long code
                    "```",
                    f"**Output:** {r.output[:200] if r.output else 'None'}",
                    f"**Error:** {r.error_message or 'None'}",
                    "",
                ])

        if self.error_results:
            lines.extend([
                "## Execution Errors",
                "",
            ])
            for r in self.error_results:
                lines.extend([
                    f"- `{r.block.identifier}`: {r.error_message}",
                ])

        return "\n".join(lines)
