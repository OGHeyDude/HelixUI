from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


class TestStatus(str, Enum):
    """Unified test status across all runners."""
    __test__ = False
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"      # Collection/import/syntax error
    TIMEOUT = "timeout"
    SKIPPED = "skipped"


@dataclass
class TestResult:
    """Unified test result from any runner."""
    __test__ = False
    status: TestStatus
    stdout: str
    stderr: str
    exit_code: int
    passed_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    duration_ms: int = 0
    error_message: Optional[str] = None
    
    def get_collection_error_message(self) -> Optional[str]:
        """Extract collection error for ERROR status."""
        if self.status == TestStatus.ERROR:
            return self.error_message or "Unknown collection error"
        return None


class TestRunner(ABC):
    """Abstract base class for test runners.
    
    Implementations:
    - PytestRunner: Python/pytest
    - VitestRunner: TypeScript/JavaScript/Vitest
    """
    __test__ = False
    
    @abstractmethod
    def run_tests(
        self,
        test_path: str,
        working_dir: Optional[Path] = None,
        timeout_seconds: Optional[int] = None,
    ) -> TestResult:
        """Run tests and return unified result.
        
        Args:
            test_path: Path to test file or directory
            working_dir: Working directory for test execution
            timeout_seconds: Maximum time for test run. If None, uses default_timeout.
            
        Returns:
            TestResult with status and output
        """
        pass
    
    @abstractmethod
    def parse_results(self, raw_output: str) -> TestResult:
        """Parse raw test output into TestResult.
        
        Args:
            raw_output: Raw stdout/stderr from test command
            
        Returns:
            Parsed TestResult
        """
        pass
    
    @property
    @abstractmethod
    def supported_extensions(self) -> list[str]:
        """File extensions this runner supports (e.g., [".py"])."""
        pass
    
    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable runner name (e.g., "pytest")."""
        pass

    @property
    def default_timeout(self) -> int:
        """Default timeout in seconds for this runner."""
        return 30
